"""Qt overlay UI for Pool Aim.

A passive, transparent always-on-top overlay: it draws guides on screen and never
reads, injects into, or modifies any other process.
"""

from __future__ import annotations

import argparse
import json
import logging
import math
import sys
import time
from datetime import datetime
from pathlib import Path

from PyQt5 import QtCore, QtGui, QtWidgets

from . import __version__, config, geometry
from .themes import THEMES, next_theme

log = logging.getLogger("pool_aim")

DEFAULT_FLAGS = {
    "lines": True,
    "single": True,
    "bank": True,
    "double_bank": True,
    "ghost": True,
    "hud": True,
    "animate": True,
    "snap": True,
}
CORNER_KEYS = ("tl", "tr", "br", "bl")
DIAGONAL_KEYS = ("tr", "bl")
TRACK_KEYS = (*DIAGONAL_KEYS, "cue")
PICK_LABELS = {
    "tl": "top-left pocket",
    "tr": "top-right pocket",
    "br": "bottom-right pocket",
    "bl": "bottom-left pocket",
    "cue": "cue ball",
}

FLAG_LABELS = [
    ("lines", "Pocket lines"),
    ("single", "Single aim line"),
    ("bank", "Bank shot"),
    ("double_bank", "Double bank shot"),
    ("ghost", "Ghost ball + cut angle"),
    ("hud", "Shot info HUD"),
    ("animate", "Animations"),
    ("snap", "Snap balls to pockets"),
]
SHORTCUTS = [
    ("Enter", "Lock / unlock the table"),
    ("Click ball", "Pick up, move, click again to drop"),
    ("T", "Snap mirror, then click TR then BL"),
    ("Space", "Suggest 3 shots"),
    ("1 - 3", "Choose a suggested shot"),
    ("Shift+1 - 6", "Send last-moved ball to a pocket"),
    ("X", "Swap cue and object ball"),
    ("G", "Toggle ghost ball + cut angle"),
    ("C", "Cycle colour theme"),
    ("A", "Toggle animations"),
    ("H", "Toggle shot info HUD"),
    ("O", "Open / close settings"),
    ("R", "Reset table and balls"),
    ("F11", "Cover the whole screen"),
    ("F12", "Show / hide the debug inspector"),
    ("Ctrl+S / Ctrl+L", "Save / load settings"),
    ("F1  or  ?", "Show / hide this help"),
    ("Esc", "Cancel pick or carry, then quit"),
]

PANEL_QSS = """
QFrame#panel { background: rgba(24,26,33,235); border: 1px solid rgba(255,255,255,40); border-radius: 14px; }
QLabel { color: #e8eaf0; font-size: 12px; }
QLabel#title { font-size: 15px; font-weight: 600; }
QLabel#muted { color: #8a90a2; font-size: 11px; }
QPushButton { background: rgba(255,255,255,18); color: #e8eaf0; border: 1px solid rgba(255,255,255,30);
              border-radius: 8px; padding: 6px 10px; }
QPushButton:hover { background: rgba(255,255,255,34); }
QSlider::groove:horizontal { height: 4px; background: rgba(255,255,255,40); border-radius: 2px; }
QSlider::handle:horizontal { background: #fff; width: 14px; margin: -6px 0; border-radius: 7px; }
QSlider::sub-page:horizontal { background: #4cd964; border-radius: 2px; }
"""


def dist(a: QtCore.QPointF, b: QtCore.QPointF) -> float:
    return math.hypot(a.x() - b.x(), a.y() - b.y())


def _pt(p: geometry.Point) -> QtCore.QPointF:
    return QtCore.QPointF(*p)


def _xy(p: QtCore.QPointF) -> geometry.Point:
    return (p.x(), p.y())


class Grip:
    def __init__(self, pos_getter, pos_setter):
        self.pos_getter = pos_getter
        self.pos_setter = pos_setter


class IOSSwitch(QtWidgets.QAbstractButton):
    toggledImmediately = QtCore.pyqtSignal(bool)

    def __init__(self, checked=False, parent=None):
        super().__init__(parent)
        self.setCheckable(True)
        self.setChecked(checked)
        self.setCursor(QtCore.Qt.PointingHandCursor)
        self._w, self._h = 40, 22
        self.setFixedSize(self._w, self._h)
        self.toggled.connect(self.toggledImmediately.emit)

    def sizeHint(self):
        return QtCore.QSize(self._w, self._h)

    def paintEvent(self, _):
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.Antialiasing, True)
        r = QtCore.QRectF(0, 0, self.width(), self.height())
        radius = r.height() / 2
        p.setPen(QtCore.Qt.NoPen)
        p.setBrush(QtGui.QColor(76, 217, 100) if self.isChecked() else QtGui.QColor(90, 94, 108))
        p.drawRoundedRect(r, radius, radius)
        m = 2
        d = r.height() - m * 2
        x = r.width() - m - d if self.isChecked() else m
        p.setBrush(QtGui.QColor("white"))
        p.drawEllipse(QtCore.QRectF(x, m, d, d))


class Overlay(QtWidgets.QWidget):
    DEFAULT_TABLE = (34, 171, 1133, 569)

    def __init__(self, animate: bool | None = None, recording: bool = False, debug: bool = False):
        super().__init__()
        self.setFocusPolicy(QtCore.Qt.StrongFocus)
        self.setAttribute(QtCore.Qt.WA_TranslucentBackground, True)
        self.setWindowFlags(QtCore.Qt.FramelessWindowHint | QtCore.Qt.WindowStaysOnTopHint | QtCore.Qt.Tool)
        self.setMouseTracking(True)
        self.setWindowTitle("Pool Aim")

        self.corner_radius = 22.0
        self.border_pen = QtGui.QPen(QtCore.Qt.white, 3, cap=QtCore.Qt.RoundCap, join=QtCore.Qt.RoundJoin)
        self.pocket_radius = 14.0
        self.handle_radius = 12.0
        self.grip_size = 10
        self.snap_thresh = 24.0

        self.flags = dict(DEFAULT_FLAGS)
        self.locked = False
        self.show_help = False
        self.line_thickness = 3
        self.window_opacity = 0.95
        self.color_universal = QtGui.QColor(255, 255, 255)
        self.setWindowOpacity(self.window_opacity)

        self.carrying = None
        self.carry_offset = QtCore.QPointF(0, 0)
        self.dragging_handle = None
        self._snap_endpoint = None
        self._snap_active = False
        self._fullscreen = False
        self._saved_geometry = None
        self._toasts: list[tuple[str, float]] = []
        self._t0 = time.monotonic()
        self.player_side = "left"
        self.vision_enabled = True
        self.window_title_hint = ""
        self.suggestions: list = []
        self.suggestion_index = 0
        self.fitted = False
        self.pick_target: str | None = None
        self._pick_queue: list[str] = []
        self.track_locks: dict[str, dict] = {}
        self._track_lost = False
        self._debug_win = None
        self._last_frame = None
        self._last_frame_t = 0.0
        self._last_scan: dict = {}
        self._debug_cursor: dict = {"image": None, "overlay": None, "table": None, "live": False}
        self._manual_balls: list[dict] = []
        self._debug_pick_number = 0

        self.reset_layout()
        self._build_grips()

        self.menu_button = QtWidgets.QPushButton("☰", self)
        self.menu_button.setFixedSize(44, 44)
        self.menu_button.setToolTip("Settings (O)")
        self.menu_button.setStyleSheet(
            "QPushButton{border-radius:22px;background:rgba(24,26,33,235);color:white;"
            "border:1px solid rgba(255,255,255,90);font-size:18px;}"
            "QPushButton:hover{background:rgba(60,64,80,240);}"
        )
        self.menu_button.move(40, 40)
        self.menu_button.clicked.connect(self._toggle_panel)

        self._record_dir: Path | None = None
        self._record_index = 0
        self._record_last_toast = 0.0
        self.load_config()
        if animate is not None:
            self.flags["animate"] = animate
        self._build_panel()

        self._timer = QtCore.QTimer(self)
        self._timer.setInterval(33)
        self._timer.timeout.connect(self.update)
        self._sync_timer()
        self._track_timer = QtCore.QTimer(self)
        self._track_timer.setInterval(1000)
        self._track_timer.timeout.connect(self._tick_track)
        self._record_timer = QtCore.QTimer(self)
        self._record_timer.setInterval(500)
        self._record_timer.timeout.connect(self._tick_record)
        if recording:
            self._start_recording()
        self._debug_timer = QtCore.QTimer(self)
        self._debug_timer.setInterval(1000)
        self._debug_timer.timeout.connect(self._tick_debug)
        if debug:
            QtCore.QTimer.singleShot(0, self.show_debug)
        self.resize(1200, 800)

    # ---------------- State helpers -----------------
    @property
    def t(self) -> float:
        """Seconds since start (drives all animations)."""
        return time.monotonic() - self._t0

    @property
    def ball_radius(self) -> float:
        return self.table_rect.width() * 0.0125

    def reset_layout(self):
        self.table_rect = QtCore.QRectF(*self.DEFAULT_TABLE)
        r = self.table_rect
        self.p1 = QtCore.QPointF(r.left() + r.width() * 0.25, r.center().y())
        self.p2 = QtCore.QPointF(r.right() - r.width() * 0.25, r.center().y())
        self.marker = QtCore.QPointF(r.center())
        self.fitted = False
        self.pick_target = None
        self._pick_queue = []
        self.track_locks = {}
        self._manual_balls = []
        self._stop_track()
        self.last_target = "p2"
        self._snap_active = False
        self._snap_endpoint = None

    def _sync_timer(self):
        if not hasattr(self, "_timer"):
            return
        if self.flags["animate"]:
            self._timer.start()
        else:
            self._timer.stop()
        self.update()

    def toast(self, text: str):
        self._toasts.append((text, time.monotonic()))
        self._toasts = self._toasts[-3:]
        self.update()
        QtCore.QTimer.singleShot(2100, self.update)

    def set_flag(self, name: str, value: bool, notify: bool = False):
        self.flags[name] = value
        if name == "animate":
            self._sync_timer()
        if name in self._switches:
            sw = self._switches[name]
            if sw.isChecked() != value:
                sw.blockSignals(True)
                sw.setChecked(value)
                sw.blockSignals(False)
        if notify:
            label = dict(FLAG_LABELS)[name]
            self.toast(f"{label}: {'ON' if value else 'OFF'}")
        self.update()

    def set_player_side(self, side: str, notify: bool = False):
        self.player_side = "right" if side == "right" else "left"
        self._style_side_buttons()
        if notify:
            self.toast(f"Your side: {self.player_side}")
        self.update()

    def set_vision_enabled(self, value: bool, notify: bool = False):
        self.vision_enabled = bool(value)
        switch = getattr(self, "_vision_switch", None)
        if switch is not None and switch.isChecked() != self.vision_enabled:
            switch.blockSignals(True)
            switch.setChecked(self.vision_enabled)
            switch.blockSignals(False)
        if not self.vision_enabled:
            self._stop_track()
        if notify:
            self.toast("Vision: ON" if self.vision_enabled else "Vision: OFF")
        self._refresh_track_status()

    def _style_side_buttons(self):
        if not hasattr(self, "_side_left"):
            return
        on = "QPushButton{background:rgba(76,217,100,180);color:#111;font-weight:600;}"
        off = ""
        self._side_left.setStyleSheet(on if self.player_side == "left" else off)
        self._side_right.setStyleSheet(on if self.player_side == "right" else off)

    def _on_title_hint(self):
        self.window_title_hint = self._title_hint.text().strip()[:80]

    def _defocus_keys(self, root: QtWidgets.QWidget):
        """Keep Space/number keys on the overlay, except the title hint field."""
        widgets = [root, *root.findChildren(QtWidgets.QWidget)]
        for widget in widgets:
            if isinstance(widget, QtWidgets.QLineEdit):
                widget.setFocusPolicy(QtCore.Qt.ClickFocus)
            else:
                widget.setFocusPolicy(QtCore.Qt.NoFocus)

    def _clear_suggestions(self):
        self.suggestions = []
        self.suggestion_index = 0

    def _stop_track(self):
        timer = getattr(self, "_track_timer", None)
        if timer is not None:
            timer.stop()
        self._refresh_track_status()

    def _refresh_track_status(self):
        label = getattr(self, "_track_status", None)
        if label is None:
            return
        parts = []
        for key in TRACK_KEYS:
            mark = "✓" if key in self.track_locks else "·"
            parts.append(f"{key.upper()}{mark}")
        tracking = getattr(self, "_track_timer", None) is not None and self._track_timer.isActive()
        extra = "tracking" if tracking else "pick TR + BL + cue"
        label.setText("  ".join(parts) + f"  ·  {extra}")

    # ---------------- Panel -----------------
    def _build_panel(self):
        self._switches: dict[str, IOSSwitch] = {}
        self.panel = QtWidgets.QFrame(self)
        self.panel.setObjectName("panel")
        self.panel.setStyleSheet(PANEL_QSS)
        self.panel.setVisible(False)
        v = QtWidgets.QVBoxLayout(self.panel)
        v.setContentsMargins(14, 12, 14, 12)
        v.setSpacing(8)

        head = QtWidgets.QHBoxLayout()
        title = QtWidgets.QLabel("🎱  Pool Aim")
        title.setObjectName("title")
        ver = QtWidgets.QLabel(f"v{__version__}")
        ver.setObjectName("muted")
        head.addWidget(title, 1)
        head.addWidget(ver)
        v.addLayout(head)

        for key, label in FLAG_LABELS:
            row = QtWidgets.QHBoxLayout()
            row.addWidget(QtWidgets.QLabel(label), 1)
            sw = IOSSwitch(checked=self.flags[key])
            sw.toggledImmediately.connect(lambda val, k=key: self.set_flag(k, val))
            self._switches[key] = sw
            row.addWidget(sw, 0, QtCore.Qt.AlignRight)
            v.addLayout(row)

        self._thick_slider = self._add_slider(v, "Line thickness", 1, 10, self.line_thickness, self._on_thickness)
        self._opac_slider = self._add_slider(
            v, "Overlay opacity", 30, 100, int(self.window_opacity * 100), self._on_opacity_changed
        )

        v.addWidget(QtWidgets.QLabel("Colour theme"))
        sw_row = QtWidgets.QHBoxLayout()
        sw_row.setSpacing(6)
        for name, rgb in THEMES:
            b = QtWidgets.QPushButton()
            b.setFixedSize(24, 24)
            b.setToolTip(name)
            b.setCursor(QtCore.Qt.PointingHandCursor)
            b.setStyleSheet(
                f"QPushButton{{background:rgb{rgb};border-radius:12px;"
                "border:2px solid rgba(255,255,255,120);padding:0;}}"
                "QPushButton:hover{border:2px solid white;}"
            )
            b.clicked.connect(lambda _=False, c=rgb, n=name: self.set_theme(c, n))
            sw_row.addWidget(b)
        custom = QtWidgets.QPushButton("…")
        custom.setFixedSize(24, 24)
        custom.setToolTip("Custom colour")
        custom.setStyleSheet("QPushButton{border-radius:12px;padding:0;}")
        custom.clicked.connect(self._pick_universal_color)
        sw_row.addWidget(custom)
        sw_row.addStretch(1)
        v.addLayout(sw_row)

        grid = QtWidgets.QGridLayout()
        grid.setSpacing(6)
        for i, (text, slot) in enumerate(
            [
                ("Swap balls (X)", self.swap_balls),
                ("Reset (R)", self.reset_all),
                ("Save", self.save_config),
                ("Load", self.load_config),
                ("Help (F1)", self.toggle_help),
                ("Fullscreen (F11)", self.toggle_fullscreen),
            ]
        ):
            b = QtWidgets.QPushButton(text)
            b.clicked.connect(slot)
            grid.addWidget(b, i // 2, i % 2)
        v.addLayout(grid)

        v.addWidget(QtWidgets.QLabel("Your HUD side"))
        side_row = QtWidgets.QHBoxLayout()
        self._side_left = QtWidgets.QPushButton("Left")
        self._side_right = QtWidgets.QPushButton("Right")
        self._side_left.clicked.connect(lambda: self.set_player_side("left", notify=True))
        self._side_right.clicked.connect(lambda: self.set_player_side("right", notify=True))
        side_row.addWidget(self._side_left)
        side_row.addWidget(self._side_right)
        v.addLayout(side_row)

        vis_row = QtWidgets.QHBoxLayout()
        vis_row.addWidget(QtWidgets.QLabel("Vision scan"), 1)
        self._vision_switch = IOSSwitch(checked=self.vision_enabled)
        self._vision_switch.toggledImmediately.connect(lambda val: self.set_vision_enabled(val, notify=True))
        vis_row.addWidget(self._vision_switch, 0, QtCore.Qt.AlignRight)
        v.addLayout(vis_row)

        self._title_hint = QtWidgets.QLineEdit(self.window_title_hint)
        self._title_hint.setPlaceholderText("Window title contains… (optional)")
        self._title_hint.editingFinished.connect(self._on_title_hint)
        v.addWidget(self._title_hint)

        v.addWidget(QtWidgets.QLabel("Pick to track"))
        pick_row = QtWidgets.QHBoxLayout()
        pick_row.setSpacing(4)
        for key, label in (("tr", "TR"), ("bl", "BL"), ("cue", "Cue"), ("tl", "TL"), ("br", "BR")):
            b = QtWidgets.QPushButton(label)
            b.clicked.connect(lambda _=False, k=key: self._on_pick_button(k))
            pick_row.addWidget(b)
        v.addLayout(pick_row)
        self._track_status = QtWidgets.QLabel("")
        self._track_status.setObjectName("muted")
        self._track_status.setWordWrap(True)
        v.addWidget(self._track_status)
        self._refresh_track_status()
        scan_btn = QtWidgets.QPushButton("Shots (Space)")
        scan_btn.clicked.connect(self.suggest_shots)
        v.addWidget(scan_btn)

        note = QtWidgets.QLabel("Play on the phone · PC mouse is for this overlay only")
        note.setObjectName("muted")
        note.setWordWrap(True)
        v.addWidget(note)
        self.panel.setFixedWidth(300)
        self._style_side_buttons()
        self._defocus_keys(self.panel)
        self._defocus_keys(self.menu_button)

    def _add_slider(self, layout, label, lo, hi, val, slot):
        h = QtWidgets.QHBoxLayout()
        h.addWidget(QtWidgets.QLabel(label), 1)
        s = QtWidgets.QSlider(QtCore.Qt.Horizontal)
        s.setRange(lo, hi)
        s.setValue(val)
        s.setFixedWidth(140)
        s.valueChanged.connect(slot)
        h.addWidget(s)
        layout.addLayout(h)
        return s

    def _sync_panel(self):
        for key, sw in self._switches.items():
            sw.blockSignals(True)
            sw.setChecked(self.flags[key])
            sw.blockSignals(False)
        for slider, val in (
            (self._thick_slider, self.line_thickness),
            (self._opac_slider, int(self.window_opacity * 100)),
        ):
            slider.blockSignals(True)
            slider.setValue(val)
            slider.blockSignals(False)

    def _on_thickness(self, val: int):
        self.line_thickness = val
        self.update()

    def set_theme(self, rgb, name=""):
        self.color_universal = QtGui.QColor(*rgb)
        if name:
            self.toast(f"Theme: {name}")
        self.update()

    def cycle_theme(self):
        name, rgb = next_theme((self.color_universal.red(), self.color_universal.green(), self.color_universal.blue()))
        self.set_theme(rgb, name)

    def _pick_universal_color(self):
        col = QtWidgets.QColorDialog.getColor(self.color_universal, self, "Choose Line Color")
        if col.isValid():
            self.color_universal = col
            self.update()

    def _on_opacity_changed(self, val: int):
        self.window_opacity = max(0.3, val / 100.0)
        self.setWindowOpacity(self.window_opacity)
        self.update()

    def _toggle_panel(self):
        if self.panel.isVisible():
            self.panel.hide()
            return
        self.panel.adjustSize()
        pw, ph = self.panel.width(), self.panel.sizeHint().height()
        b = self.menu_button.geometry()
        x = b.right() + 8 if (b.right() + 8 + pw <= self.width()) else max(0, b.left() - 8 - pw)
        y = min(max(b.top(), 0), max(self.height() - ph, 0))
        self.panel.move(x, y)
        self.panel.raise_()
        self.panel.show()
        self.setFocus()

    # ---------------- Actions -----------------
    def swap_balls(self):
        self._clear_suggestions()
        self.p1, self.p2 = self.p2, self.p1
        self.last_target = "p1" if self.last_target == "p2" else "p2"
        self.toast("Swapped cue and object ball")

    def reset_all(self):
        self._clear_suggestions()
        self.reset_layout()
        self.toast("Reset table and balls")

    def toggle_help(self):
        self.show_help = not self.show_help
        self.update()

    def toggle_fullscreen(self):
        screen = self.screen() or QtWidgets.QApplication.primaryScreen()
        if not self._fullscreen:
            self._saved_geometry = self.geometry()
            self.setGeometry(screen.geometry())
        elif self._saved_geometry is not None:
            self.setGeometry(self._saved_geometry)
        self._fullscreen = not self._fullscreen
        self.toast("Covering screen" if self._fullscreen else "Windowed")

    def toggle_lock(self):
        self.locked = not self.locked
        self.toast("Locked 🔒" if self.locked else "Unlocked 🔓")

    # ------------- Geometry helpers -------------
    def _build_grips(self):
        r = lambda: self.table_rect  # noqa: E731
        spec = [
            (lambda: r().topLeft(), lambda p: self._resize_from_points(p, "BR")),
            (lambda: QtCore.QPointF(r().center().x(), r().top()), lambda p: self._resize_edge("top", p)),
            (lambda: r().topRight(), lambda p: self._resize_from_points(p, "BL")),
            (lambda: QtCore.QPointF(r().left(), r().center().y()), lambda p: self._resize_edge("left", p)),
            (lambda: QtCore.QPointF(r().right(), r().center().y()), lambda p: self._resize_edge("right", p)),
            (lambda: r().bottomLeft(), lambda p: self._resize_from_points(p, "TR")),
            (lambda: QtCore.QPointF(r().center().x(), r().bottom()), lambda p: self._resize_edge("bottom", p)),
            (lambda: r().bottomRight(), lambda p: self._resize_from_points(p, "TL")),
        ]
        self.grips = [Grip(g, s) for g, s in spec]

    def _normalize_rect(self):
        r = self.table_rect.normalized()
        if r.width() < 120:
            r.setWidth(120)
        if r.height() < 80:
            r.setHeight(80)
        self.table_rect = r

    def _clamp_to_window(self, p):
        """Keep a grip on this monitor. Grow the overlay if the table needs more room."""
        screen = self.screen() or QtWidgets.QApplication.primaryScreen()
        geo = screen.geometry() if screen is not None else QtCore.QRect(0, 0, 1920, 1080)
        global_pt = self.mapToGlobal(QtCore.QPoint(int(round(p.x())), int(round(p.y()))))
        gx = min(max(global_pt.x(), geo.left()), geo.right())
        gy = min(max(global_pt.y(), geo.top()), geo.bottom())
        local = self.mapFromGlobal(QtCore.QPoint(gx, gy))
        self._grow_overlay_to(local)
        local = self.mapFromGlobal(QtCore.QPoint(gx, gy))
        return QtCore.QPointF(local)

    def _grow_overlay_to(self, local: QtCore.QPoint):
        dx0 = min(0, local.x())
        dy0 = min(0, local.y())
        dx1 = max(0, local.x() - self.width())
        dy1 = max(0, local.y() - self.height())
        if not (dx0 or dy0 or dx1 or dy1):
            return
        r = self.geometry()
        self.setGeometry(r.x() + dx0, r.y() + dy0, r.width() - dx0 + dx1, r.height() - dy0 + dy1)
        if dx0 or dy0:
            self._shift_local_content(-dx0, -dy0)

    def _shift_local_content(self, dx: float, dy: float):
        delta = QtCore.QPointF(dx, dy)
        self.table_rect.translate(delta)
        self.p1 += delta
        self.p2 += delta
        self.marker += delta
        for lock in self.track_locks.values():
            pt = lock.get("local")
            if pt is not None:
                lock["local"] = QtCore.QPointF(pt.x() + dx, pt.y() + dy)

    def _clamp_point_to_table(self, p: QtCore.QPointF) -> QtCore.QPointF:
        return _pt(geometry.clamp_to_rect(_xy(p), self._rect_tuple()))

    def _rect_tuple(self) -> geometry.Rect:
        r = self.table_rect
        return (r.left(), r.top(), r.right(), r.bottom())

    def _keep_points_inside(self):
        self.p1 = self._clamp_point_to_table(self.p1)
        self.p2 = self._clamp_point_to_table(self.p2)
        self.marker = self._clamp_point_to_table(self.marker)

    def _resize_from_points(self, new_pos, anchor="TL"):
        r = QtCore.QRectF(self.table_rect)
        p = self._clamp_to_window(new_pos)
        {"TL": r.setTopLeft, "TR": r.setTopRight, "BL": r.setBottomLeft, "BR": r.setBottomRight}[anchor](p)
        self.table_rect = r.normalized()
        self._keep_points_inside()
        self.update()

    def _resize_edge(self, edge, p):
        p = self._clamp_to_window(p)
        r = QtCore.QRectF(self.table_rect)
        {
            "left": lambda: r.setLeft(p.x()),
            "right": lambda: r.setRight(p.x()),
            "top": lambda: r.setTop(p.y()),
            "bottom": lambda: r.setBottom(p.y()),
        }[edge]()
        self.table_rect = r.normalized()
        self._keep_points_inside()
        self.update()

    # ------------- Pockets -------------
    def pocket_centers(self):
        return [_pt(c) for c in geometry.pocket_centers(self._rect_tuple())]

    def _maybe_snap(self, p: QtCore.QPointF) -> QtCore.QPointF:
        if not self.flags["snap"]:
            return p
        c, d = geometry.nearest_pocket(_xy(p), self._rect_tuple())
        return _pt(c) if d <= self.snap_thresh else p

    def _nearest_pocket_if_close(self, pt: QtCore.QPointF):
        c, d = geometry.nearest_pocket(_xy(pt), self._rect_tuple())
        return _pt(c), d

    # ------------- Bank math -------------
    def _calculate_bank_shots(self, start_point, direction_x, direction_y, max_banks=2):
        segs = geometry.bank_segments(_xy(start_point), (direction_x, direction_y), self._rect_tuple(), max_banks)
        return [(_pt(p), _pt(q)) for p, q in segs]

    # ------------- Painting helpers -------------
    def _rgba(self, alpha: int) -> QtGui.QColor:
        c = QtGui.QColor(self.color_universal)
        c.setAlpha(alpha)
        return c

    def _draw_shadow_line(self, painter: QtGui.QPainter, a: QtCore.QPointF, b: QtCore.QPointF):
        outer = max(2, int(self.pocket_radius))
        inner = max(2, int(self.pocket_radius * 0.6))
        painter.setPen(QtGui.QPen(self._rgba(30), outer, cap=QtCore.Qt.RoundCap))
        painter.drawLine(a, b)
        painter.setPen(QtGui.QPen(self._rgba(70), inner, cap=QtCore.Qt.RoundCap))
        painter.drawLine(a, b)

    def _draw_flow(self, painter, a, b, speed=60.0, alpha=230):
        """Animated light pulses travelling along a segment."""
        if not self.flags["animate"]:
            return
        pen = QtGui.QPen(
            QtGui.QColor(255, 255, 255, alpha), max(1.5, self.line_thickness * 0.6), cap=QtCore.Qt.RoundCap
        )
        pen.setDashPattern([0.1, 16.0])
        pen.setDashOffset(-self.t * speed / max(pen.widthF(), 1.0))
        painter.setPen(pen)
        painter.drawLine(a, b)

    def _pulse(self) -> float:
        return 0.5 + 0.5 * math.sin(self.t * 4.0) if self.flags["animate"] else 0.5

    def _ring(self, painter, c, radius, alpha=255, width=2, color=None):
        painter.setBrush(QtCore.Qt.NoBrush)
        painter.setPen(QtGui.QPen(color or QtGui.QColor(255, 255, 255, alpha), width))
        painter.drawEllipse(c, radius, radius)

    # ------------- Painting -------------
    def paintEvent(self, e: QtGui.QPaintEvent):
        painter = QtGui.QPainter(self)
        painter.setRenderHint(QtGui.QPainter.Antialiasing, True)
        self.paint_scene(painter)

    def paint_scene(self, painter: QtGui.QPainter):
        thick = self.line_thickness
        pen_main = QtGui.QPen(self.color_universal, thick, cap=QtCore.Qt.RoundCap)
        # 1/255 alpha so Windows hit-tests empty pixels instead of clicking through to scrcpy.
        painter.fillRect(self.rect(), QtGui.QColor(0, 0, 0, 1))

        # Table outline
        painter.setPen(self.border_pen)
        painter.setBrush(QtCore.Qt.NoBrush)
        path = QtGui.QPainterPath()
        path.addRoundedRect(self.table_rect, self.corner_radius, self.corner_radius)
        painter.drawPath(path)

        # Pockets
        painter.setPen(QtGui.QPen(self.color_universal, 1))
        for c in self.pocket_centers():
            painter.drawEllipse(c, self.pocket_radius, self.pocket_radius)

        # Pocket lines. A fitted scan draws them from the shot, not from the table center.
        show_manual = not self.fitted
        if self.flags["lines"] and (self.suggestions or show_manual):
            for c in self.pocket_centers():
                self._draw_shadow_line(painter, self.marker, c)
            painter.setPen(pen_main)
            painter.setBrush(QtCore.Qt.NoBrush)
            painter.drawEllipse(self.marker, self.pocket_radius, self.pocket_radius)
            for c in self.pocket_centers():
                painter.drawLine(self.marker, c)

        # Bank / double bank
        segments = []
        dx, dy = self.p2.x() - self.p1.x(), self.p2.y() - self.p1.y()
        snapped = False
        if show_manual and (self.flags["bank"] or self.flags["double_bank"]) and (dx or dy) and not self.suggestions:
            length = math.hypot(dx, dy)
            vx, vy = dx / length, dy / length
            max_banks = 4 if self.flags["double_bank"] else 2
            bank_pen = QtGui.QPen(self.color_universal, max(2, thick + 1), cap=QtCore.Qt.RoundCap)

            self._draw_shadow_line(painter, self.p1, self.p2)
            painter.setPen(bank_pen)
            painter.drawLine(self.p1, self.p2)
            self._draw_flow(painter, self.p1, self.p2)

            segments = self._calculate_bank_shots(self.p2, vx, vy, max_banks)
            lock_r = self.pocket_radius * 1.4
            unlock_r = lock_r * 2.2

            if segments:
                s_last, e_last = segments[-1]
                nearest, d_last = self._nearest_pocket_if_close(e_last)
                if self._snap_active and self._snap_endpoint is not None:
                    if dist(e_last, self._snap_endpoint) <= unlock_r:
                        segments[-1] = (s_last, QtCore.QPointF(self._snap_endpoint))
                        nearest, d_last = self._snap_endpoint, 0.0
                    else:
                        self._snap_active = False
                        self._snap_endpoint = None
                if not self._snap_active and d_last <= lock_r:
                    self._snap_active = True
                    self._snap_endpoint = QtCore.QPointF(nearest)
                    segments[-1] = (s_last, QtCore.QPointF(self._snap_endpoint))
                snapped = self._snap_active and self._snap_endpoint is not None
                if snapped:
                    pr = self.pocket_radius + 3 + 5 * self._pulse()
                    self._ring(
                        painter, self._snap_endpoint, pr, color=self._rgba(int(120 + 130 * self._pulse())), width=2
                    )
                    self._ring(painter, self._snap_endpoint, self.pocket_radius + 2, color=self._rgba(255), width=1)

            for i, (s, e2) in enumerate(segments):
                self._draw_shadow_line(painter, s, e2)
                painter.setPen(bank_pen)
                painter.drawLine(s, e2)
                self._draw_flow(painter, s, e2, speed=60 + 10 * i)
                if i < len(segments) - 1:
                    # rail impact marker
                    painter.setBrush(self._rgba(200))
                    painter.setPen(QtCore.Qt.NoPen)
                    painter.drawEllipse(e2, 3.5, 3.5)

        # Cue line through the ghost-ball crosshair. Falls back to the plain aim line.
        info = self._paint_ghost(painter, segments) if self.flags["ghost"] else None
        if self.flags["single"] and info is None:
            self._draw_shadow_line(painter, self.p1, self.p2)
            painter.setPen(pen_main)
            painter.drawLine(self.p1, self.p2)

        # Handles. A scanned shot draws the crosshair instead of the C / 8 markers.
        if not self.suggestions:
            painter.setBrush(QtCore.Qt.NoBrush)
            painter.setPen(QtGui.QPen(QtCore.Qt.white, 2))
            painter.drawEllipse(self.p1, self.pocket_radius, self.pocket_radius)
            painter.drawEllipse(self.p2, self.pocket_radius, self.pocket_radius)
            if self.carrying is not None:
                c = self.p1 if self.carrying == "p1" else self.p2
                self._ring(painter, c, self.pocket_radius + 4 + 4 * self._pulse(), color=self._rgba(210), width=2)
            painter.setPen(QtGui.QColor(255, 255, 255, 230))
            small = QtGui.QFont(self.font())
            small.setPointSizeF(8.0)
            small.setBold(True)
            painter.setFont(small)
            painter.drawText(QtCore.QRectF(self.p1.x() - 12, self.p1.y() - 12, 24, 24), QtCore.Qt.AlignCenter, "C")
            painter.drawText(QtCore.QRectF(self.p2.x() - 12, self.p2.y() - 12, 24, 24), QtCore.Qt.AlignCenter, "8")

        # Grips
        if not self.locked:
            painter.setBrush(QtCore.Qt.white)
            painter.setPen(QtCore.Qt.NoPen)
            for g in self.grips:
                gp = g.pos_getter()
                painter.drawRoundedRect(
                    QtCore.QRectF(
                        gp.x() - self.grip_size / 2, gp.y() - self.grip_size / 2, self.grip_size, self.grip_size
                    ),
                    2,
                    2,
                )

        if self.track_locks or self.pick_target or self._manual_balls:
            self._paint_track_locks(painter)
        if self.flags["hud"]:
            self._paint_hud(painter, info, segments, snapped)
        self._paint_toasts(painter)
        if self.show_help:
            self._paint_help(painter)

    def _paint_track_locks(self, painter: QtGui.QPainter):
        """Crosshairs on locked corners and the cue sample."""
        pen = QtGui.QPen(self.color_universal, 2, cap=QtCore.Qt.RoundCap)
        painter.setPen(pen)
        painter.setBrush(QtCore.Qt.NoBrush)
        font = QtGui.QFont(self.font())
        font.setPointSizeF(9.0)
        font.setBold(True)
        painter.setFont(font)
        for key, lock in self.track_locks.items():
            pt = lock.get("local")
            if pt is None:
                continue
            arm = 14.0
            painter.drawLine(QtCore.QPointF(pt.x() - arm, pt.y()), QtCore.QPointF(pt.x() + arm, pt.y()))
            painter.drawLine(QtCore.QPointF(pt.x(), pt.y() - arm), QtCore.QPointF(pt.x(), pt.y() + arm))
            painter.drawText(QtCore.QRectF(pt.x() + 10, pt.y() - 18, 36, 16), QtCore.Qt.AlignLeft, key.upper())
        for ball in self._manual_balls:
            ov = ball.get("overlay")
            if ov is None:
                continue
            pt = QtCore.QPointF(ov[0], ov[1])
            painter.setPen(QtGui.QPen(QtGui.QColor(255, 210, 70), 2))
            painter.drawEllipse(pt, 11, 11)
            painter.drawText(QtCore.QRectF(pt.x() + 12, pt.y() - 16, 28, 16), QtCore.Qt.AlignLeft, str(ball.get("n", "?")))

    def _paint_crosshair_aim(self, painter, cue, ghost, obj):
        """Solid line from the cue through a crosshair ghost, a short way past the object ball."""
        ux, uy = geometry.unit(cue, ghost)
        reach = geometry.dist(ghost, obj) + self.ball_radius * 1.8
        end = _pt(ghost) if abs(ux) + abs(uy) < 1e-6 else QtCore.QPointF(ghost[0] + ux * reach, ghost[1] + uy * reach)
        start = _pt(cue)
        pen = QtGui.QPen(self.color_universal, max(2, self.line_thickness), cap=QtCore.Qt.RoundCap)
        self._draw_shadow_line(painter, start, end)
        painter.setPen(pen)
        painter.setBrush(QtCore.Qt.NoBrush)
        painter.drawLine(start, end)
        center = _pt(ghost)
        radius = self.ball_radius
        painter.drawEllipse(center, radius, radius)
        painter.drawLine(
            QtCore.QPointF(center.x() - radius, center.y()), QtCore.QPointF(center.x() + radius, center.y())
        )
        painter.drawLine(
            QtCore.QPointF(center.x(), center.y() - radius), QtCore.QPointF(center.x(), center.y() + radius)
        )

    def _marker_beside_pocket(self, pocket, toward) -> QtCore.QPointF:
        """Open circle where the pocket lines meet, just inside the target pocket."""
        ux, uy = geometry.unit(pocket, toward)
        gap = max(48.0, self.ball_radius * 5.5)
        return self._clamp_point_to_table(QtCore.QPointF(pocket[0] + ux * gap, pocket[1] + uy * gap))

    def _paint_ghost(self, painter, segments):
        if self.suggestions:
            return self._paint_suggestion(painter)
        rect = self._rect_tuple()
        cue, obj = _xy(self.p1), _xy(self.p2)
        if geometry.dist(cue, obj) < 1:
            return None
        best = geometry.best_pocket(cue, obj, rect, self.ball_radius)
        if best is None:
            return None
        idx, angle = best
        pocket = geometry.pocket_centers(rect)[idx]
        ghost = geometry.ghost_ball(obj, pocket, self.ball_radius)
        self._paint_crosshair_aim(painter, cue, ghost, obj)
        length = geometry.dist(cue, obj) + geometry.dist(obj, pocket)
        return {"pocket": idx + 1, "angle": angle, "length": length}

    def _paint_suggestion(self, painter):
        shot = self.suggestions[self.suggestion_index]
        cue, obj = _xy(self.p1), shot.ball
        pockets = geometry.pocket_centers(self._rect_tuple())
        if not 0 <= shot.pocket_index < len(pockets):
            return None
        pocket = pockets[shot.pocket_index]
        aim = shot.bounce if shot.mode == "bank" and shot.bounce is not None else pocket
        ghost = geometry.ghost_ball(obj, aim, self.ball_radius)
        self._paint_crosshair_aim(painter, cue, ghost, obj)
        if shot.mode == "bank" and shot.bounce is not None:
            pen = QtGui.QPen(self.color_universal, max(2, self.line_thickness), cap=QtCore.Qt.RoundCap)
            painter.setPen(pen)
            painter.setBrush(QtCore.Qt.NoBrush)
            painter.drawLine(_pt(obj), _pt(shot.bounce))
            painter.drawLine(_pt(shot.bounce), _pt(pocket))
        length = geometry.dist(cue, obj) + shot.length
        return {
            "pocket": shot.pocket_index + 1,
            "angle": shot.angle,
            "length": length,
            "suggestion": f"Shot {self.suggestion_index + 1}/{len(self.suggestions)} {shot.mode}",
        }

    def _pill(self, painter, rect, text, alpha=215, accent=False):
        painter.setPen(QtCore.Qt.NoPen)
        painter.setBrush(QtGui.QColor(15, 17, 23, alpha))
        painter.drawRoundedRect(rect, rect.height() / 2, rect.height() / 2)
        if accent:
            painter.setPen(QtGui.QPen(self._rgba(160), 1))
            painter.setBrush(QtCore.Qt.NoBrush)
            painter.drawRoundedRect(rect, rect.height() / 2, rect.height() / 2)
        painter.setPen(QtGui.QColor(240, 242, 248))
        painter.drawText(rect, QtCore.Qt.AlignCenter, text)

    def _paint_hud(self, painter, info, segments, snapped):
        font = QtGui.QFont(self.font())
        font.setPointSizeF(9.5)
        painter.setFont(font)
        parts = ["🔒 Locked" if self.locked else "🔓 Unlocked"]
        if info:
            diff = geometry.difficulty(info["angle"], info["length"], self.table_rect.width())
            parts.append(f"Cut {info['angle']:.0f}° → pocket {info['pocket']}")
            parts.append(diff)
            if info.get("suggestion"):
                parts.append(info["suggestion"])
        if segments:
            parts.append(f"{max(0, len(segments) - 1)} bank{'s' if len(segments) != 2 else ''}")
            if snapped:
                parts.append("pocketed ✔")
        text = "   ·   ".join(parts)
        fm = QtGui.QFontMetricsF(font)
        w = fm.horizontalAdvance(text) + 36
        rect = QtCore.QRectF((self.width() - w) / 2, 12, w, 28)
        self._pill(painter, rect, text, accent=True)

    def _paint_toasts(self, painter):
        now = time.monotonic()
        self._toasts = [(t, b) for t, b in self._toasts if now - b < 2.0]
        font = QtGui.QFont(self.font())
        font.setPointSizeF(10.0)
        painter.setFont(font)
        fm = QtGui.QFontMetricsF(font)
        for i, (text, born) in enumerate(reversed(self._toasts)):
            age = now - born
            a = 1.0 if age < 1.4 else max(0.0, 1 - (age - 1.4) / 0.6)
            rise = min(age / 0.2, 1.0)
            w = fm.horizontalAdvance(text) + 34
            y = self.height() - 56 - i * 36 + (1 - rise) * 12
            painter.setOpacity(a)
            self._pill(painter, QtCore.QRectF((self.width() - w) / 2, y, w, 28), text, alpha=235, accent=True)
        painter.setOpacity(1.0)

    def _paint_help(self, painter):
        w, h = 520.0, 60.0 + 26.0 * len(SHORTCUTS)
        box = QtCore.QRectF((self.width() - w) / 2, max(60.0, (self.height() - h) / 2), w, h)
        painter.setPen(QtGui.QPen(self._rgba(120), 1))
        painter.setBrush(QtGui.QColor(18, 20, 27, 240))
        painter.drawRoundedRect(box, 16, 16)
        title = QtGui.QFont(self.font())
        title.setPointSizeF(13.0)
        title.setBold(True)
        painter.setFont(title)
        painter.setPen(QtGui.QColor(255, 255, 255))
        painter.drawText(
            QtCore.QRectF(box.left() + 20, box.top() + 10, w - 40, 30), QtCore.Qt.AlignVCenter, "Pool Aim — shortcuts"
        )
        body = QtGui.QFont(self.font())
        body.setPointSizeF(10.0)
        painter.setFont(body)
        for i, (key, desc) in enumerate(SHORTCUTS):
            y = box.top() + 48 + i * 26
            painter.setPen(self._rgba(255))
            painter.drawText(QtCore.QRectF(box.left() + 20, y, 160, 22), QtCore.Qt.AlignVCenter, key)
            painter.setPen(QtGui.QColor(215, 218, 228))
            painter.drawText(QtCore.QRectF(box.left() + 190, y, w - 210, 22), QtCore.Qt.AlignVCenter, desc)

    # ------------- Input -------------
    def keyPressEvent(self, e: QtGui.QKeyEvent):
        k = e.key()
        ctrl = e.modifiers() & QtCore.Qt.ControlModifier
        if ctrl and k == QtCore.Qt.Key_S:
            self.save_config()
            return
        if ctrl and k == QtCore.Qt.Key_L:
            self.load_config()
            return
        simple = {
            QtCore.Qt.Key_O: self._toggle_panel,
            QtCore.Qt.Key_X: self.swap_balls,
            QtCore.Qt.Key_R: self.reset_all,
            QtCore.Qt.Key_C: self.cycle_theme,
            QtCore.Qt.Key_F1: self.toggle_help,
            QtCore.Qt.Key_Question: self.toggle_help,
            QtCore.Qt.Key_F11: self.toggle_fullscreen,
            QtCore.Qt.Key_F12: self.toggle_debug,
            QtCore.Qt.Key_Return: self.toggle_lock,
            QtCore.Qt.Key_Enter: self.toggle_lock,
            QtCore.Qt.Key_G: lambda: self.set_flag("ghost", not self.flags["ghost"], notify=True),
            QtCore.Qt.Key_H: lambda: self.set_flag("hud", not self.flags["hud"], notify=True),
            QtCore.Qt.Key_A: lambda: self.set_flag("animate", not self.flags["animate"], notify=True),
        }
        if k in simple and not ctrl:
            simple[k]()
            return
        if k == QtCore.Qt.Key_T and not ctrl:
            self.center_on_mirror()
            return
        if k == QtCore.Qt.Key_Space and not ctrl:
            self.suggest_shots()
            return
        if k == QtCore.Qt.Key_Escape:
            if self.show_help:
                self.toggle_help()
            elif self.pick_target is not None:
                self._cancel_pick()
            elif self.carrying is not None:
                self.carrying = None
                self.update()
            else:
                self.close()
            return

        shift = e.modifiers() & QtCore.Qt.ShiftModifier
        if QtCore.Qt.Key_1 <= k <= QtCore.Qt.Key_6 and not ctrl:
            if shift:
                self._clear_suggestions()
                target = self.pocket_centers()[k - QtCore.Qt.Key_1]
                if self.last_target == "p1":
                    self.p1 = QtCore.QPointF(target)
                else:
                    self.p2 = QtCore.QPointF(target)
                self.update()
                return
            if k <= QtCore.Qt.Key_3 and self.suggestions:
                self._apply_suggestion(k - QtCore.Qt.Key_1)
                return
            if k <= QtCore.Qt.Key_3:
                self.toast("Press Space to scan")
            return
        super().keyPressEvent(e)

    def _event_pos(self, e):
        return QtCore.QPointF(
            e.position() if hasattr(e, "position") else (e.localPos() if hasattr(e, "localPos") else e.pos())
        )

    def _place(self, which: str, pt: QtCore.QPointF):
        pt = self._maybe_snap(self._clamp_point_to_table(pt))
        if which == "p1":
            self.p1 = pt
        else:
            self.p2 = pt

    def mousePressEvent(self, e: QtGui.QMouseEvent):
        pos = self._event_pos(e)
        left = e.button() == QtCore.Qt.LeftButton

        if self.pick_target is not None and left:
            self._commit_pick(pos)
            return

        if self.carrying is not None and left:
            which = self.carrying
            self._place(which, pos)
            self.carrying = None
            if which == "p1":
                self._reanchor_cue_lock()
            self.update()
            return

        if left:
            for name in ("p1", "p2"):
                if dist(pos, getattr(self, name)) <= self.handle_radius:
                    self._clear_suggestions()
                    self.carrying = name
                    self.last_target = name
                    self.carry_offset = pos - getattr(self, name)
                    self.update()
                    return

        if self.carrying is None:
            if dist(pos, self.marker) <= self.pocket_radius:
                self.dragging_handle = "marker"
                return
            if not self.locked:
                for i, g in enumerate(self.grips):
                    if dist(pos, g.pos_getter()) <= self.grip_size:
                        self._clear_suggestions()
                        self.dragging_handle = ("grip", i)
                        return
                if self.table_rect.contains(pos):
                    self._clear_suggestions()
                    self.dragging_handle = ("table", pos - self.table_rect.topLeft())
                    return

        self.dragging_handle = None
        super().mousePressEvent(e)

    def mouseMoveEvent(self, e: QtGui.QMouseEvent):
        pos = self._event_pos(e)
        self._update_debug_cursor(pos, live=True)

        if self.pick_target is not None:
            return

        if self.carrying is not None:
            self._place(self.carrying, pos - self.carry_offset)
            self.update()
            return

        if self.dragging_handle == "marker":
            self.marker = self._clamp_point_to_table(pos)
            self.update()
            return
        if isinstance(self.dragging_handle, tuple):
            kind, arg = self.dragging_handle
            if kind == "grip":
                self.grips[arg].pos_setter(pos)
                self._normalize_rect()
                self.update()
                return
            if kind == "table":
                moved = QtCore.QRectF(self.table_rect)
                new_tl = pos - arg
                moved.translate(new_tl.x() - moved.left(), new_tl.y() - moved.top())
                if moved.left() < 0:
                    moved.translate(-moved.left(), 0)
                if moved.top() < 0:
                    moved.translate(0, -moved.top())
                if moved.right() > self.width():
                    moved.translate(self.width() - moved.right(), 0)
                if moved.bottom() > self.height():
                    moved.translate(0, self.height() - moved.bottom())
                dp = QtCore.QPointF(moved.left() - self.table_rect.left(), moved.top() - self.table_rect.top())
                self.table_rect = moved
                self.p1 += dp
                self.p2 += dp
                self.marker += dp
                self.update()
                return
        super().mouseMoveEvent(e)

    def mouseReleaseEvent(self, e: QtGui.QMouseEvent):
        self.dragging_handle = None
        super().mouseReleaseEvent(e)

    def leaveEvent(self, e: QtCore.QEvent):
        self._update_debug_cursor(None, live=False)
        super().leaveEvent(e)

    def closeEvent(self, e: QtGui.QCloseEvent):
        log.info("Overlay closing")
        if self._debug_win is not None:
            self._debug_win.hide()
        app = QtWidgets.QApplication.instance()
        if app is not None:
            app.quit()
        e.accept()

    def toggle_debug(self):
        self._ensure_debug()
        if self._debug_win.isVisible():
            self._debug_win.hide()
            self._debug_timer.stop()
        else:
            self.show_debug()

    def show_debug(self):
        self._ensure_debug()
        self._debug_win.show()
        self._debug_win.raise_()
        self._debug_win.activateWindow()
        if not self._debug_timer.isActive():
            self._debug_timer.start()
        self._tick_debug()

    def _ensure_debug(self):
        if self._debug_win is not None:
            return
        from pool_aim.debug_window import DebugWindow

        self._debug_win = DebugWindow(self)

    def _debug_visible(self) -> bool:
        return self._debug_win is not None and self._debug_win.isVisible()

    def _tick_debug(self):
        if not self._debug_visible():
            self._debug_timer.stop()
            return
        from pool_aim.vision.debugsnap import build_snapshot, empty_snapshot

        now = time.monotonic()
        frame = self._live_frame(quiet=True)
        if frame is not None:
            self._last_frame = frame
            self._last_frame_t = now
        age_ms = 0.0 if self._last_frame_t <= 0 else (now - self._last_frame_t) * 1000.0
        frame = self._last_frame
        capture = {"age_ms": round(age_ms), "scale": None if frame is None else frame.scale}
        if frame is not None and frame.bgr is not None:
            height, width = frame.bgr.shape[:2]
            capture["size"] = [int(width), int(height)]
            cue_img = self._local_to_image(frame, self.p1.x(), self.p1.y())
            snap = build_snapshot(
                frame.bgr,
                self._table_image_rect(frame),
                player_side=self.player_side,
                corners=self._debug_corners(),
                cue_tracked=cue_img,
                last_scan=self._last_scan,
                capture=capture,
                suggestion_index=self.suggestion_index,
                ball_radius=self.ball_radius * (frame.scale if frame.scale else 1.0),
            )
        else:
            snap = empty_snapshot(
                last_scan=self._last_scan,
                capture=capture,
                player_side=self.player_side,
                corners=self._debug_corners(),
                suggestion_index=self.suggestion_index,
            )
        snap.manual_balls = [dict(item) for item in self._manual_balls]
        self._debug_win.set_snapshot(snap)

    def _debug_corners(self) -> dict:
        out = {}
        for name in CORNER_KEYS:
            lock = self.track_locks.get(name)
            if lock is None:
                continue
            out[name] = {"local": lock.get("local"), "image": lock.get("image_xy")}
        return out

    def _update_debug_cursor(self, pos, live: bool):
        overlay = None if pos is None else (pos.x(), pos.y())
        image = None
        table = None
        if pos is not None and self._last_frame is not None:
            image = self._local_to_image(self._last_frame, pos.x(), pos.y())
        if pos is not None:
            r = self.table_rect
            if r.width() > 1 and r.height() > 1:
                table = ((pos.x() - r.left()) / r.width(), (pos.y() - r.top()) / r.height())
        payload = {"image": image, "overlay": overlay, "table": table, "live": live and overlay is not None}
        if live or overlay is not None:
            self._debug_cursor = payload
        else:
            self._debug_cursor = {**self._debug_cursor, "live": False}
        if self._debug_visible():
            self._debug_win.set_cursor(self._debug_cursor)

    # ------------- Vision scan -------------
    def _on_mirror(self, frame) -> bool:
        return abs(self.x() - int(round(frame.origin_x))) <= 2 and abs(self.y() - int(round(frame.origin_y))) <= 2

    def _image_to_local(self, frame, x: float, y: float) -> tuple[float, float]:
        scale = frame.scale if frame.scale else 1.0
        if self._on_mirror(frame):
            return (x / scale, y / scale)
        sx, sy = frame.to_screen(x, y)
        point = self.mapFromGlobal(QtCore.QPoint(int(round(sx)), int(round(sy))))
        return (float(point.x()), float(point.y()))

    def _apply_suggestion(self, index: int, announce: bool = True):
        if not self.suggestions:
            return
        index = max(0, min(index, len(self.suggestions) - 1))
        self.suggestion_index = index
        shot = self.suggestions[index]
        self.p2 = QtCore.QPointF(*shot.ball)
        self.last_target = "p2"
        pockets = geometry.pocket_centers(self._rect_tuple())
        if 0 <= shot.pocket_index < len(pockets):
            self.marker = self._marker_beside_pocket(pockets[shot.pocket_index], shot.ball)
        if announce:
            self.toast(f"Shot {index + 1}/{len(self.suggestions)} · {shot.mode}")
        self.update()

    def _local_to_image(self, frame, x: float, y: float) -> tuple[float, float]:
        scale = frame.scale if frame.scale else 1.0
        if self._on_mirror(frame):
            return (x * scale, y * scale)
        point = self.mapToGlobal(QtCore.QPoint(int(round(x)), int(round(y))))
        return ((point.x() - frame.origin_x) * scale, (point.y() - frame.origin_y) * scale)

    def _capture(self, action: str, use_frame):
        """Hide the overlay, grab the mirror, then call ``use_frame``."""
        from pool_aim.vision.scanlog import record

        if not self.vision_enabled:
            record(action, "vision_off")
            self.toast("Vision is off")
            return
        try:
            import cv2

            from pool_aim.vision.capture import CaptureError, grab
        except ImportError:
            record(action, "missing_opencv")
            self.toast("Vision needs opencv and numpy")
            return
        scale = float(self.devicePixelRatioF()) if hasattr(self, "devicePixelRatioF") else 1.0
        was_visible = self.isVisible()
        self.hide()
        QtWidgets.QApplication.processEvents()
        try:
            try:
                frame = grab(self.window_title_hint, scale)
            except CaptureError as ex:
                record(action, "no_window", detail=str(ex))
                self.toast(str(ex))
                return
            except (cv2.error, OSError, RuntimeError, ValueError) as ex:
                log.error("Scan failed: %s", ex)
                record(action, "scan_failed", detail=str(ex))
                self.toast("Scan failed")
                return
            use_frame(frame)
        finally:
            if was_visible:
                self.show()
                self.raise_()
                self.setFocus()

    def center_on_mirror(self):
        """Snap onto the mirror, then pick TR and BL (one diagonal)."""
        frame = self._live_frame()
        if frame is None:
            return
        self._snap_overlay_to_frame(frame)
        self.raise_()
        self.activateWindow()
        self.setFocus()
        self._pick_queue = list(DIAGONAL_KEYS)
        self._arm_pick("tr")

    def _snap_overlay_to_frame(self, frame):
        """Cover the whole monitor the mirror is on so pockets are not clipped."""
        ox, oy = int(round(frame.origin_x)), int(round(frame.origin_y))
        screen = QtWidgets.QApplication.screenAt(QtCore.QPoint(ox + 8, oy + 8))
        screen = screen or self.screen() or QtWidgets.QApplication.primaryScreen()
        geo = screen.geometry() if screen is not None else QtCore.QRect(ox, oy, 1280, 720)
        self.setGeometry(geo)
        if not self.fitted:
            w, h = float(self.width()), float(self.height())
            self.table_rect = QtCore.QRectF(w * 0.04, h * 0.16, w * 0.92, h * 0.78)
            self._normalize_rect()
            self._keep_points_inside()
        QtWidgets.QApplication.processEvents()

    def _live_frame(self, quiet: bool = False):
        if not self.vision_enabled:
            if not quiet:
                self.toast("Vision is off")
            return None
        try:
            from pool_aim.vision.capture import CaptureError, grab_hwnd
        except ImportError:
            if not quiet:
                self.toast("Vision needs opencv and numpy")
            return None
        scale = float(self.devicePixelRatioF()) if hasattr(self, "devicePixelRatioF") else 1.0
        try:
            return grab_hwnd(self.window_title_hint, scale)
        except CaptureError as ex:
            if not quiet:
                self.toast(str(ex))
            return None

    def _start_recording(self):
        root = Path(__file__).resolve().parents[2] / "recordings"
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        self._record_dir = root / stamp
        (self._record_dir / "frames").mkdir(parents=True, exist_ok=True)
        self._write_session_json()
        self._record_timer.start()
        self.toast("Recording 2 frames/s")

    def _write_session_json(self, frame=None):
        if self._record_dir is None:
            return
        payload: dict = {}
        if frame is not None and frame.bgr is not None:
            h, w = frame.bgr.shape[:2]
            payload["mirror"] = [int(w), int(h)]
            payload["table_rect_image"] = list(self._table_image_rect(frame))
        r = self.table_rect
        payload["table_rect"] = [r.left(), r.top(), r.right(), r.bottom()]
        (self._record_dir / "session.json").write_text(json.dumps(payload, indent=2), encoding="utf-8")

    def _tick_record(self):
        if self._record_dir is None:
            return
        try:
            import cv2
        except ImportError:
            return
        frame = self._live_frame(quiet=True)
        if frame is None or frame.bgr is None:
            return
        self._record_index += 1
        dest = self._record_dir / "frames" / f"{self._record_index:06d}.jpg"
        cv2.imwrite(str(dest), frame.bgr, [int(cv2.IMWRITE_JPEG_QUALITY), 85])
        if self._record_index == 1 or self.fitted:
            self._write_session_json(frame)
        now = time.monotonic()
        if now - self._record_last_toast >= 30:
            self._record_last_toast = now
            self.toast(f"Recorded {self._record_index} frames")

    def _on_pick_button(self, key: str):
        if key in DIAGONAL_KEYS:
            self._pick_queue = [key] + [k for k in DIAGONAL_KEYS if k != key and k not in self.track_locks]
        else:
            self._pick_queue = []
        self._arm_pick(key)

    def _arm_pick(self, key: str):
        if key not in CORNER_KEYS and key != "cue":
            return
        if not self.vision_enabled:
            self.toast("Vision is off")
            return
        self.pick_target = key
        self.carrying = None
        self.dragging_handle = None
        self.toast(f"Click {PICK_LABELS[key]}")
        self.update()

    def _cancel_pick(self):
        self.pick_target = None
        self._pick_queue = []
        self.toast("Pick cancelled")
        self.update()

    def start_debug_ball_pick(self, number: int):
        """Next click on the overlay records that ball's image coordinates."""
        try:
            self._debug_pick_number = max(0, min(15, int(number)))
            self._pick_queue = []
            self.pick_target = "ball"
            self.carrying = None
            self.dragging_handle = None
            log.info("Debug pick armed for ball %s", self._debug_pick_number)
            self.toast(f"Click ball {self._debug_pick_number} on the table")
            self.update()
        except Exception as ex:
            from pool_aim.vision.applog import log_exc

            log_exc("start_debug_ball_pick", ex)
            self.toast("Ball pick failed · see logs/pool-aim.log")

    def _commit_debug_ball(self, pos: QtCore.QPointF):
        from pool_aim.vision.applog import log_exc
        from pool_aim.vision.balls import crop_ball
        from pool_aim.vision.track import crop_patch

        try:
            number = self._debug_pick_number
            log.info("Debug pick click ball=%s overlay=(%.1f, %.1f)", number, pos.x(), pos.y())
            frame = self._last_frame or self._live_frame(quiet=True)
            image = None
            crop = None
            if frame is not None:
                image = self._local_to_image(frame, pos.x(), pos.y())
                crop = crop_ball(frame.bgr, image[0], image[1], 16)
                if crop is None:
                    crop = crop_patch(frame.bgr, image[0], image[1])
                self._last_frame = frame
            entry = {
                "n": number,
                "overlay": (round(pos.x(), 1), round(pos.y(), 1)),
                "image": None if image is None else (round(image[0], 1), round(image[1], 1)),
                "crop_bgr": crop,
            }
            self._manual_balls = [b for b in self._manual_balls if b.get("n") != number]
            self._manual_balls.append(entry)
            self.pick_target = None
            xy = entry["image"] or entry["overlay"]
            log.info("Debug pick saved ball=%s image=%s", number, xy)
            self.toast(f"Ball {number} @ image={xy}")
            if self._debug_visible():
                self._tick_debug()
                self._debug_win.record_manual_ball(entry)
                self._debug_win.raise_()
            self.update()
        except Exception as ex:
            self.pick_target = None
            log_exc("_commit_debug_ball", ex)
            self.toast("Ball pick failed · see logs/pool-aim.log")

    def _commit_pick(self, pos: QtCore.QPointF):
        key = self.pick_target
        if key is None:
            return
        if key == "ball":
            self._commit_debug_ball(pos)
            return
        from pool_aim.vision.track import crop_patch

        frame = self._live_frame()
        if frame is None:
            return
        ix, iy = self._local_to_image(frame, pos.x(), pos.y())
        kind = "cue"
        if key == "cue":
            ix, iy, kind = self._snap_pick_to_ball(frame, ix, iy)
        patch = crop_patch(frame.bgr, ix, iy)
        if patch is None and key == "cue":
            self.toast("Could not sample that click")
            return
        local = QtCore.QPointF(*self._image_to_local(frame, ix, iy)) if key == "cue" else QtCore.QPointF(pos)
        self.track_locks[key] = {"image_xy": (ix, iy), "local": local, "patch": patch, "kind": kind}
        if key == "cue":
            self.p1 = local
            self.last_target = "p1"
        self._apply_tracked_corners(notify=True)
        self.pick_target = None
        self._clear_suggestions()
        self._track_lost = False
        self.raise_()
        self.activateWindow()
        self.setFocus()
        if self._pick_queue:
            if key in self._pick_queue:
                self._pick_queue = [item for item in self._pick_queue if item != key]
            if self._pick_queue:
                self._arm_pick(self._pick_queue[0])
            else:
                self.toast("TR+BL set · pick Cue to track")
        else:
            self.toast(f"{PICK_LABELS[key]} locked")
        self._maybe_start_track()
        self._refresh_track_status()
        self.update()

    def _apply_tracked_corners(self, notify: bool = False):
        rect = self._rect_from_locks()
        if rect is None:
            return
        left, top, right, bottom = rect
        if right - left < 40 or bottom - top < 40:
            if notify:
                self.toast("Corners too close")
            return
        self.table_rect = QtCore.QRectF(left, top, right - left, bottom - top)
        self._normalize_rect()
        self._keep_points_inside()
        self.fitted = True
        if getattr(self, "_record_dir", None) is not None:
            self._write_session_json(self._live_frame(quiet=True))

    def _rect_from_locks(self) -> geometry.Rect | None:
        locks = self.track_locks
        if "tr" in locks and "bl" in locks:
            return geometry.rect_from_diagonal(_xy(locks["tr"]["local"]), _xy(locks["bl"]["local"]))
        if "tl" in locks and "br" in locks:
            return geometry.rect_from_diagonal(_xy(locks["tl"]["local"]), _xy(locks["br"]["local"]))
        if all(name in locks for name in CORNER_KEYS):
            points = {name: _xy(locks[name]["local"]) for name in CORNER_KEYS}
            return geometry.rect_from_corners(points["tl"], points["tr"], points["br"], points["bl"])
        return None

    def _maybe_start_track(self):
        if not self.vision_enabled:
            return
        if self._rect_from_locks() is None or "cue" not in self.track_locks:
            return
        if not self._track_timer.isActive():
            self._track_timer.start()
            self.toast("Tracking every second")
        self._refresh_track_status()

    def _tick_track(self):
        from pool_aim.vision.track import find_patch

        frame = self._live_frame(quiet=True)
        if frame is None:
            self._stop_track()
            if not self._track_lost:
                self._track_lost = True
                self.toast("Lost the mirror · tracking stopped")
            return
        self._track_lost = False
        for key, lock in list(self.track_locks.items()):
            if key == "cue":
                continue
            if lock.get("patch") is None or lock.get("image_xy") is None:
                continue
            found = find_patch(frame.bgr, lock["patch"], lock["image_xy"])
            if found is None:
                continue
            cx, cy, _score = found
            lock["image_xy"] = (cx, cy)
            lx, ly = self._image_to_local(frame, cx, cy)
            lock["local"] = QtCore.QPointF(lx, ly)
        self._apply_tracked_corners()
        from pool_aim.vision.table import is_game_frame

        if self.carrying != "p1" and is_game_frame(frame.bgr):
            self._update_tracked_cue(frame)
        self.update()

    def _reanchor_cue_lock(self):
        """After you drag C onto the real cue, tracking must follow that spot, not the old 6."""
        lock = self.track_locks.get("cue")
        if lock is None:
            return
        lock["local"] = QtCore.QPointF(self.p1)
        lock["kind"] = "cue"

    def _snap_pick_to_ball(self, frame, ix: float, iy: float) -> tuple[float, float, str]:
        """Snap Cue onto a nearby ball labelled cue, else leave the click."""
        from pool_aim.vision.balls import detect_balls
        from pool_aim.vision.table import is_game_frame
        from pool_aim.vision.track import pick_labelled_cue

        if not is_game_frame(frame.bgr):
            return (ix, iy, "cue")
        image_rect = self._table_image_rect(frame)
        balls = detect_balls(frame.bgr, image_rect, keep_unknown=True)
        ball = pick_labelled_cue(balls, (ix, iy))
        if ball is None:
            return (ix, iy, "cue")
        max_dist = max(36.0, (image_rect[2] - image_rect[0]) * 0.08)
        if math.hypot(ball.x - ix, ball.y - iy) > max_dist and len([b for b in balls if b.kind == "cue"]) > 1:
            return (ix, iy, "cue")
        return (ball.x, ball.y, "cue")

    def _update_tracked_cue(self, frame):
        """One labelled cue, else the nearest labelled cue to last C, else keep C."""
        lock = self.track_locks.get("cue")
        if lock is None:
            return
        from pool_aim.vision.balls import detect_balls, fit_to_hud
        from pool_aim.vision.hud import read_hud
        from pool_aim.vision.table import is_game_frame
        from pool_aim.vision.track import crop_patch, pick_labelled_cue

        if not is_game_frame(frame.bgr):
            return
        image_rect = self._table_image_rect(frame)
        balls = detect_balls(frame.bgr, image_rect, keep_unknown=True)
        hud = read_hud(frame.bgr, image_rect, self.player_side)
        balls = fit_to_hud(balls, hud.expected_solids, hud.expected_stripes, frame.bgr)
        ix, iy = self._local_to_image(frame, self.p1.x(), self.p1.y())
        ball = pick_labelled_cue(balls, (ix, iy))
        if ball is None:
            return
        lock["kind"] = "cue"
        lock["image_xy"] = (ball.x, ball.y)
        lx, ly = self._image_to_local(frame, ball.x, ball.y)
        lock["local"] = QtCore.QPointF(lx, ly)
        self.p1 = QtCore.QPointF(lx, ly)
        patch = crop_patch(frame.bgr, ball.x, ball.y)
        if patch is not None:
            lock["patch"] = patch

    def suggest_shots(self):
        """Rank three shots for the balls inside the current table rectangle."""

        def apply(frame):
            code, text = self._fill_shots(frame, "Space")
            self.toast(text if code == "shots" else f"{text} · {code}")
            self.update()

        self._capture("Space", apply)

    def _fill_shots(self, frame, action: str) -> tuple[str, str]:
        """Put the cue line on the real cue ball and aim the pocket lines at the best pocket."""
        from pool_aim.vision.agentlog import write_event
        from pool_aim.vision.balls import Ball, detect_balls, fit_to_hud
        from pool_aim.vision.hud import read_hud
        from pool_aim.vision.scanlog import record
        from pool_aim.vision.shots import top_shots
        from pool_aim.vision.table import is_game_frame

        def emit(code: str, text: str, **extra):
            self._last_scan = {"code": code, "msg": text, "action": action}
            write_event({"action": action, "code": code, "side": self.player_side, **extra})
            return code, text

        if not is_game_frame(frame.bgr):
            self._clear_suggestions()
            record(action, "menu", frame.bgr, "no six pocket holes")
            return emit("menu", "Menu · no table")

        image_rect = self._table_image_rect(frame)
        height, width = frame.bgr.shape[:2]
        left, top, right, bottom = image_rect
        size = f"image={width}x{height}"
        if right - left < 40 or bottom - top < 40 or right < 0 or bottom < 0 or left > width or top > height:
            self._clear_suggestions()
            record(action, "need_center", frame.bgr, size)
            return emit("need_center", "Press T and click 4 corners")
        balls = detect_balls(frame.bgr, image_rect)
        hud = read_hud(frame.bgr, image_rect, self.player_side)
        balls = fit_to_hud(balls, hud.expected_solids, hud.expected_stripes, frame.bgr)
        group = hud.group
        frame_scale = frame.scale if frame.scale else 1.0
        mapped = [
            Ball(*self._image_to_local(frame, b.x, b.y), b.r / frame_scale, b.kind, b.number) for b in balls
        ]
        kinds = ",".join(sorted(ball.kind for ball in mapped)) or "none"
        cue = next((b for b in mapped if b.kind == "cue"), None)
        log_balls = [
            {"n": b.number, "k": b.kind, "x": round(b.x), "y": round(b.y)} for b in mapped
        ]
        hud_extra = {
            "group": group,
            "rem": hud.remaining,
            "L": {"sol": hud.left.solids, "str": hud.left.stripes},
            "R": {"sol": hud.right.solids, "str": hud.right.stripes},
            "balls": log_balls,
        }
        if cue is None:
            self._clear_suggestions()
            record(action, "no_cue", frame.bgr, f"{size} group={group} balls={len(mapped)} [{kinds}]")
            return emit("no_cue", f"No cue ball · {group}", **hud_extra)
        self.p1 = QtCore.QPointF(cue.x, cue.y)
        self.suggestions = top_shots(
            (cue.x, cue.y),
            mapped,
            self._rect_tuple(),
            self.ball_radius,
            group,
            3,
            remaining=hud.remaining,
        )
        self.suggestion_index = 0
        shots_log = [
            {"p": s.pocket_index, "m": s.mode, "l": round(s.length, 1), "s": round(s.score, 2)}
            for s in self.suggestions
        ]
        if not self.suggestions:
            self._clear_suggestions()
            record(
                action,
                "no_shot",
                frame.bgr,
                f"{size} group={group} cue=({cue.x:.0f},{cue.y:.0f}) balls={len(mapped)}",
            )
            return emit("no_shot", f"{group} · no clear shot", **hud_extra, shots=shots_log)
        self._apply_suggestion(0, announce=False)
        self._keep_points_inside()
        record(
            action,
            "shots",
            frame.bgr,
            f"{size} group={group} cue=({cue.x:.0f},{cue.y:.0f}) n={len(self.suggestions)}",
        )
        left = f"{hud.remaining} {group}" if group in {"solids", "stripes"} else group
        return emit("shots", f"{left} · {len(self.suggestions)} shots", **hud_extra, shots=shots_log)

    def _table_image_rect(self, frame) -> tuple[float, float, float, float]:
        rect = self.table_rect.normalized()
        x0, y0 = self._local_to_image(frame, rect.left(), rect.top())
        x1, y1 = self._local_to_image(frame, rect.right(), rect.bottom())
        return (min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1))

    # ------------- Persist -------------
    def save_config(self):
        r = self.table_rect
        cfg = {
            "table_rect": [r.left(), r.top(), r.width(), r.height()],
            "p1": [self.p1.x(), self.p1.y()],
            "p2": [self.p2.x(), self.p2.y()],
            "marker": [self.marker.x(), self.marker.y()],
            "last_target": self.last_target,
            "toggles": dict(self.flags),
            "visuals": {"thickness": self.line_thickness, "opacity": self.window_opacity},
            "color": [
                self.color_universal.red(),
                self.color_universal.green(),
                self.color_universal.blue(),
                self.color_universal.alpha(),
            ],
            "player_side": self.player_side,
            "vision_enabled": self.vision_enabled,
            "window_title_hint": self.window_title_hint,
            "corners": self._corners_for_config(),
        }
        try:
            log.info("Config saved to %s", config.save(cfg))
            self.toast("Settings saved ✔")
        except OSError as ex:
            log.error("Save failed: %s", ex)
            self.toast("Could not save settings")

    def load_config(self):
        cfg = config.load()
        if not cfg:
            return
        if "table_rect" in cfg:
            self.table_rect = QtCore.QRectF(*cfg["table_rect"])
        for name in ("p1", "p2", "marker"):
            if name in cfg:
                setattr(self, name, QtCore.QPointF(*cfg[name]))
        self.last_target = cfg.get("last_target", self.last_target)
        for k, v in cfg.get("toggles", {}).items():
            self.flags[k] = v
        vis = cfg.get("visuals", {})
        self.line_thickness = vis.get("thickness", self.line_thickness)
        self.window_opacity = vis.get("opacity", self.window_opacity)
        self.setWindowOpacity(self.window_opacity)
        if "color" in cfg:
            self.color_universal = QtGui.QColor(*cfg["color"])
        if "player_side" in cfg:
            self.player_side = cfg["player_side"]
        if "vision_enabled" in cfg:
            self.vision_enabled = cfg["vision_enabled"]
        if "window_title_hint" in cfg:
            self.window_title_hint = cfg["window_title_hint"]
            if hasattr(self, "_title_hint"):
                self._title_hint.setText(self.window_title_hint)
        if cfg.get("corners"):
            self._restore_corners(cfg["corners"])
        self.set_vision_enabled(self.vision_enabled)
        self._style_side_buttons()
        self._keep_points_inside()
        if hasattr(self, "_switches"):
            self._sync_panel()
            self._sync_timer()
            self.toast("Settings loaded ✔")
        log.info("Config loaded corners=%s", list((cfg.get("corners") or {}).keys()))
        self.update()

    def _corners_for_config(self) -> dict:
        out: dict = {}
        for name in CORNER_KEYS:
            lock = self.track_locks.get(name)
            if not lock:
                continue
            item: dict = {}
            loc = lock.get("local")
            if loc is not None:
                item["local"] = [round(loc.x(), 2), round(loc.y(), 2)]
            img = lock.get("image_xy")
            if img is not None:
                item["image"] = [round(float(img[0]), 2), round(float(img[1]), 2)]
            if item:
                out[name] = item
        return out

    def _restore_corners(self, corners: dict) -> None:
        for name, item in corners.items():
            if name not in CORNER_KEYS or not isinstance(item, dict):
                continue
            lock: dict = {"kind": name, "patch": None}
            if item.get("local") is not None:
                lock["local"] = QtCore.QPointF(*item["local"])
            if item.get("image") is not None:
                lock["image_xy"] = (float(item["image"][0]), float(item["image"][1]))
            self.track_locks[name] = lock
        self._apply_tracked_corners()
        self._refresh_track_status()
        log.info("Restored corners %s", list(self.track_locks.keys()))

    def save_corners(self) -> bool:
        """Persist TR/BL (and any other locked corners) for the next launch."""
        if self._rect_from_locks() is None:
            log.warning("save_corners skipped: need TR and BL")
            self.toast("Pick TR and BL first")
            return False
        log.info("Saving corners %s", self._corners_for_config())
        self.save_config()
        self.toast("Corners saved for next time")
        return True


def parse_args(argv=None):
    ap = argparse.ArgumentParser(prog="pool-aim", description="Passive on-screen aiming overlay for pool/billiards.")
    ap.add_argument("--version", action="version", version=f"pool-aim {__version__}")
    ap.add_argument("--no-animation", action="store_true", help="start with animations disabled")
    ap.add_argument("--fullscreen", action="store_true", help="start with the overlay covering the whole screen")
    ap.add_argument("--reset-config", action="store_true", help="ignore the saved settings file for this run")
    ap.add_argument("--no-mirror", action="store_true", help="do not start scrcpy")
    ap.add_argument(
        "--recording",
        action="store_true",
        help="save 2 mirror frames per second under recordings/",
    )
    ap.add_argument(
        "--debug",
        action="store_true",
        help="open the movable vision debug inspector",
    )
    return ap.parse_args(argv)


def _snap_overlay_to_mirror(overlay: Overlay) -> None:
    from pool_aim.vision.capture import CaptureError, grab_hwnd

    scale = float(overlay.devicePixelRatioF()) if hasattr(overlay, "devicePixelRatioF") else 1.0
    for _ in range(24):
        QtWidgets.QApplication.processEvents()
        try:
            frame = grab_hwnd(overlay.window_title_hint, scale)
        except CaptureError:
            time.sleep(0.25)
            continue
        overlay._snap_overlay_to_frame(frame)
        return


def main(argv=None) -> None:
    args = parse_args(argv)
    from pool_aim.vision.applog import setup as setup_log

    setup_log()
    if args.reset_config:
        import os
        import tempfile

        os.environ["POOL_AIM_CONFIG"] = os.path.join(tempfile.mkdtemp(prefix="pool-aim-"), "config.json")
    mirror_note = None
    if not args.no_mirror:
        from pool_aim.vision.capture import start_mirror

        mirror_note = start_mirror()
    QtWidgets.QApplication.setAttribute(QtCore.Qt.AA_EnableHighDpiScaling, True)
    app = QtWidgets.QApplication(sys.argv[:1])
    app.setQuitOnLastWindowClosed(False)
    w = Overlay(
        animate=False if args.no_animation else None,
        recording=args.recording,
        debug=args.debug,
    )
    w.show()
    if args.fullscreen:
        w.toggle_fullscreen()
    if mirror_note == "started":
        _snap_overlay_to_mirror(w)
        w.toast("Mirror is fullscreen and view-only · play on the phone")
    elif mirror_note:
        w.toast(mirror_note)
    sys.exit(app.exec_())


if __name__ == "__main__":
    main()
