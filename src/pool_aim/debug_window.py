"""Movable desktop inspector for live vision values."""

from __future__ import annotations

import logging

from PyQt5 import QtCore, QtGui, QtWidgets

log = logging.getLogger("pool_aim")

from pool_aim.vision.debugnotes import save_note
from pool_aim.vision.debugsnap import DebugSnapshot, empty_snapshot

_NUMBERS = (0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15)
_TAGS = ("InGame", "PlayerKind", "Balls", "Shots", "Corners", "Other")


class MiniTable(QtWidgets.QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumHeight(140)
        self._snap: DebugSnapshot | None = None

    def set_snapshot(self, snap: DebugSnapshot):
        self._snap = snap
        self.update()

    def paintEvent(self, _e):
        painter = QtGui.QPainter(self)
        painter.fillRect(self.rect(), QtGui.QColor(24, 26, 33))
        snap = self._snap
        if snap is None:
            return
        xs, ys = [], []
        for c in snap.corners:
            if c.image:
                xs.append(c.image[0])
                ys.append(c.image[1])
        for p in snap.pockets:
            xs.append(p[0])
            ys.append(p[1])
        for t in snap.next_shot_trajectories:
            xs.append(t["ball"][0])
            ys.append(t["ball"][1])
        if snap.cue_detected:
            xs.append(snap.cue_detected[0])
            ys.append(snap.cue_detected[1])
        if not xs:
            return
        pad = 12
        min_x, max_x = min(xs), max(xs)
        min_y, max_y = min(ys), max(ys)
        w, h = max(1.0, max_x - min_x), max(1.0, max_y - min_y)
        sx = (self.width() - 2 * pad) / w
        sy = (self.height() - 2 * pad) / h
        scale = min(sx, sy)

        def map_pt(pt):
            return QtCore.QPointF(pad + (pt[0] - min_x) * scale, pad + (pt[1] - min_y) * scale)

        painter.setPen(QtGui.QPen(QtGui.QColor(80, 90, 110), 1))
        painter.setBrush(QtGui.QColor(18, 70, 48))
        painter.drawRect(QtCore.QRectF(map_pt((min_x, min_y)), map_pt((max_x, max_y))))
        painter.setBrush(QtGui.QColor(20, 20, 20))
        for p in snap.pockets:
            painter.drawEllipse(map_pt(p), 4, 4)
        colors = (QtGui.QColor(255, 210, 70), QtGui.QColor(120, 200, 255), QtGui.QColor(255, 120, 160))
        cue = snap.cue_detected
        for i, t in enumerate(snap.next_shot_trajectories[:3]):
            painter.setPen(QtGui.QPen(colors[i], 2))
            start = map_pt(cue) if cue else map_pt(t["ball"])
            mid = map_pt(t["ball"])
            painter.drawLine(start, mid)
            if t.get("bounce"):
                painter.drawLine(mid, map_pt(t["bounce"]))


class DebugWindow(QtWidgets.QMainWindow):
    """Independent top-level inspector. Drag it to any monitor."""

    note_saved = QtCore.pyqtSignal()

    def __init__(self, overlay=None):
        super().__init__(None)
        self.setWindowTitle("Pool Aim debug")
        self.setWindowFlags(
            QtCore.Qt.Window
            | QtCore.Qt.WindowTitleHint
            | QtCore.Qt.WindowMinMaxButtonsHint
            | QtCore.Qt.WindowCloseButtonHint
            | QtCore.Qt.WindowStaysOnTopHint
        )
        self.resize(920, 740)
        self._overlay = overlay
        self._snap = empty_snapshot()
        self._cursor = {"image": None, "overlay": None, "table": None, "live": False}
        self._build()
        close = QtWidgets.QShortcut(QtGui.QKeySequence("F12"), self)
        close.setContext(QtCore.Qt.WindowShortcut)
        close.activated.connect(self.hide)
        save = QtWidgets.QShortcut(QtGui.QKeySequence("Ctrl+Return"), self)
        save.setContext(QtCore.Qt.WindowShortcut)
        save.activated.connect(self._save_note)

    def closeEvent(self, e: QtGui.QCloseEvent):
        e.ignore()
        self.hide()

    def set_snapshot(self, snap: DebugSnapshot):
        self._snap = snap
        self._chips.setText(self._chip_text())
        self._issues.setPlainText("\n".join(snap.issues) or "(none)")
        self._shots.setPlainText(self._shot_text())
        self._corners.setPlainText(self._corner_text())
        self._mini.set_snapshot(snap)
        self._fill_balls()
        if snap.manual_balls:
            lines = [
                f"manual {b.get('n')} image={b.get('image')} overlay={b.get('overlay')}"
                for b in snap.manual_balls
            ]
            self._corners.setPlainText(self._corner_text() + "\n" + "\n".join(lines))

    def set_cursor(self, payload: dict):
        self._cursor = dict(payload)
        self._cursor_label.setText(self._cursor_text())

    def _start_ball_pick(self):
        try:
            if self._overlay is None or not hasattr(self._overlay, "start_debug_ball_pick"):
                log.warning("Ball pick: overlay missing")
                return
            data = self._ball_pick.currentData()
            number = self._ball_pick.currentIndex() if data is None else int(data)
            log.info("Ball pick button number=%s", number)
            self._overlay.start_debug_ball_pick(number)
            self.raise_()
            self.statusBar().showMessage(f"Click ball {number} on the overlay (not this window)", 5000)
        except Exception as ex:
            from pool_aim.vision.applog import log_exc

            log_exc("_start_ball_pick", ex)
            self.statusBar().showMessage("Ball pick failed · see logs/pool-aim.log", 5000)

    def _save_corners(self):
        try:
            if self._overlay is None or not hasattr(self._overlay, "save_corners"):
                log.warning("Save corners: overlay missing")
                return
            ok = self._overlay.save_corners()
            self.statusBar().showMessage("Corners saved for next launch" if ok else "Pick TR and BL first", 4000)
        except Exception as ex:
            from pool_aim.vision.applog import log_exc

            log_exc("_save_corners", ex)
            self.statusBar().showMessage("Save corners failed · see logs/pool-aim.log", 5000)

    def record_manual_ball(self, entry: dict):
        image = entry.get("image")
        number = entry.get("n")
        if image is not None:
            self._notes.appendPlainText(f"manual ball {number} image=({image[0]:.0f}, {image[1]:.0f})")
        self.statusBar().showMessage(f"Recorded ball {number}", 2500)

    def insert_cursor_xy(self):
        image = self._cursor.get("image")
        if not image:
            return
        line = f"image=({image[0]:.0f}, {image[1]:.0f})"
        cursor = self._notes.textCursor()
        if not cursor.atBlockStart() and cursor.position() > 0:
            cursor.insertText(" ")
        cursor.insertText(line + " ")
        self._notes.setTextCursor(cursor)

    def _build(self):
        root = QtWidgets.QWidget()
        self.setCentralWidget(root)
        layout = QtWidgets.QVBoxLayout(root)
        self._chips = QtWidgets.QLabel()
        self._chips.setWordWrap(True)
        self._chips.setStyleSheet("font: 12px Consolas, 'Courier New'; color: #e8eaf0;")
        layout.addWidget(self._chips)

        cursor_row = QtWidgets.QHBoxLayout()
        self._cursor_label = QtWidgets.QLabel("Cursor: —")
        self._cursor_label.setStyleSheet("font: 12px Consolas, 'Courier New'; color: #ffd24a;")
        self._cursor_label.setTextInteractionFlags(QtCore.Qt.TextSelectableByMouse)
        copy_btn = QtWidgets.QPushButton("Copy xy")
        copy_btn.setFixedWidth(90)
        copy_btn.clicked.connect(self.insert_cursor_xy)
        cursor_row.addWidget(self._cursor_label, 1)
        cursor_row.addWidget(copy_btn)
        layout.addLayout(cursor_row)

        pick_row = QtWidgets.QHBoxLayout()
        pick_row.addWidget(QtWidgets.QLabel("Select ball xy"))
        self._ball_pick = QtWidgets.QComboBox()
        for number in _NUMBERS:
            self._ball_pick.addItem(str(number), number)
        pick_btn = QtWidgets.QPushButton("Click on table")
        pick_btn.clicked.connect(self._start_ball_pick)
        pick_row.addWidget(self._ball_pick)
        pick_row.addWidget(pick_btn)
        corners_btn = QtWidgets.QPushButton("Save corners")
        corners_btn.setToolTip("Remember TR/BL for the next launch")
        corners_btn.clicked.connect(self._save_corners)
        pick_row.addWidget(corners_btn)
        pick_row.addStretch(1)
        layout.addLayout(pick_row)

        self._balls = QtWidgets.QWidget()
        self._ball_grid = QtWidgets.QGridLayout(self._balls)
        self._ball_grid.setContentsMargins(0, 0, 0, 0)
        self._ball_labels: list[QtWidgets.QLabel] = []
        for i, number in enumerate(_NUMBERS):
            lab = QtWidgets.QLabel(f"{number}\n—")
            lab.setFixedSize(56, 72)
            lab.setAlignment(QtCore.Qt.AlignCenter)
            lab.setStyleSheet("background:#1c1e26;color:#c8cad2;border:1px solid #333;font:10px Consolas;")
            self._ball_grid.addWidget(lab, i // 8, i % 8)
            self._ball_labels.append(lab)
        layout.addWidget(self._balls)

        mid = QtWidgets.QHBoxLayout()
        self._shots = QtWidgets.QPlainTextEdit()
        self._shots.setReadOnly(True)
        self._shots.setMaximumHeight(120)
        self._corners = QtWidgets.QPlainTextEdit()
        self._corners.setReadOnly(True)
        self._corners.setMaximumHeight(120)
        mid.addWidget(self._shots, 2)
        mid.addWidget(self._corners, 1)
        layout.addLayout(mid)
        self._mini = MiniTable()
        layout.addWidget(self._mini)

        self._issues = QtWidgets.QPlainTextEdit()
        self._issues.setReadOnly(True)
        self._issues.setMaximumHeight(80)
        self._issues.setStyleSheet("color:#ff8a80; background:#2a1818;")
        layout.addWidget(QtWidgets.QLabel("Issues"))
        layout.addWidget(self._issues)

        layout.addWidget(QtWidgets.QLabel("Notes"))
        tags = QtWidgets.QHBoxLayout()
        self._tag_boxes = []
        for name in _TAGS:
            box = QtWidgets.QCheckBox(name)
            self._tag_boxes.append(box)
            tags.addWidget(box)
        tags.addStretch(1)
        self._attach = QtWidgets.QCheckBox("attach last capture")
        tags.addWidget(self._attach)
        layout.addLayout(tags)
        self._notes = QtWidgets.QPlainTextEdit()
        self._notes.setPlaceholderText("What is wrong with the current values? Ctrl+Enter to save.")
        self._notes.setMaximumHeight(90)
        layout.addWidget(self._notes)
        save_btn = QtWidgets.QPushButton("Save note")
        save_btn.clicked.connect(self._save_note)
        layout.addWidget(save_btn)
        self.set_snapshot(self._snap)

    def _chip_text(self) -> str:
        s = self._snap
        scan = s.last_scan.get("code") or "—"
        age = s.capture.get("age_ms")
        age_s = "—" if age is None else f"{int(age)}ms"
        return (
            f"InGame={s.in_game}  scene={s.scene}  PlayerKind={s.player_kind}  "
            f"side={s.player_side}  remaining={s.remaining}  "
            f"HUD L {s.hud_left}  R {s.hud_right}  LastScan={scan}  capture={age_s}  "
            f"shot={s.suggestion_index + 1 if s.next_shot_trajectories else 0}"
        )

    def _cursor_text(self) -> str:
        live = "live" if self._cursor.get("live") else "last"
        image = self._cursor.get("image")
        overlay = self._cursor.get("overlay")
        table = self._cursor.get("table")
        if not image:
            return "Cursor: —  (hover the scrcpy / overlay)"
        ox = overlay or (0, 0)
        tb = table or (0, 0)
        return (
            f"Cursor [{live}]  image=({image[0]:.0f}, {image[1]:.0f})  "
            f"overlay=({ox[0]:.0f}, {ox[1]:.0f})  table=({tb[0]:.3f}, {tb[1]:.3f})"
        )

    def _shot_text(self) -> str:
        lines = ["NextShotBallToAim / NextShotTrajectory"]
        if not self._snap.next_shot_trajectories:
            lines.append("(none)")
        for i, t in enumerate(self._snap.next_shot_trajectories, 1):
            lines.append(
                f"{i}. n={t.get('n')} {t.get('k')}  pocket={t['p']}  {t['m']}  "
                f"len={t['l']}  score={t['s']}  xy={t['ball']}"
            )
        cue_t, cue_d = self._snap.cue_tracked, self._snap.cue_detected
        lines.append(f"cue tracked={cue_t}  detected={cue_d}")
        return "\n".join(lines)

    def _corner_text(self) -> str:
        lines = ["CornerPos"]
        for c in self._snap.corners:
            lines.append(f"{c.name}: local={c.local}  image={c.image}")
        return "\n".join(lines)

    def _fill_balls(self):
        by_n = {}
        extras = []
        manual = {int(b["n"]): b for b in self._snap.manual_balls if b.get("n") is not None}
        for ball in self._snap.balls:
            if ball.number is not None and ball.number in _NUMBERS and ball.number not in by_n:
                by_n[ball.number] = ball
            else:
                extras.append(ball)
        for i, number in enumerate(_NUMBERS):
            ball = by_n.get(number)
            lab = self._ball_labels[i]
            picked = manual.get(number)
            if ball is None and picked is None:
                lab.setPixmap(QtGui.QPixmap())
                lab.setText(f"{number}\nmiss")
                lab.setStyleSheet("background:#1c1e26;color:#666;border:1px dashed #444;font:10px Consolas;")
                continue
            if ball is None and picked is not None:
                pix = _bgr_pixmap(picked.get("crop_bgr"))
                if pix is not None:
                    lab.setPixmap(pix.scaled(48, 48, QtCore.Qt.KeepAspectRatio, QtCore.Qt.SmoothTransformation))
                    lab.setText("")
                else:
                    lab.setText(f"{number}\npick")
                lab.setStyleSheet("background:#14161c;color:#ffd24a;border:2px solid #ffd24a;font:10px Consolas;")
                lab.setToolTip(f"manual image={picked.get('image')}")
                continue
            pix = _bgr_pixmap(ball.crop_bgr)
            if pix is not None:
                lab.setPixmap(pix.scaled(48, 48, QtCore.Qt.KeepAspectRatio, QtCore.Qt.SmoothTransformation))
                conf = "" if ball.conf is None else f" {ball.conf:.2f}"
                lab.setToolTip(f"{ball.kind} n={ball.number}{conf} legal={ball.legal}")
                lab.setText("")
            else:
                lab.setText(f"{number}\n{ball.kind[:3]}")
            color = "#7dcea0" if ball.legal else "#c8cad2"
            border = "2px solid #ffd24a" if picked else "1px solid #555"
            lab.setStyleSheet(f"background:#14161c;color:{color};border:{border};font:10px Consolas;")

    def _save_note(self):
        text = self._notes.toPlainText().strip()
        if not text:
            return
        tags = [box.text() for box in self._tag_boxes if box.isChecked()]
        image = None
        if self._attach.isChecked() and self._overlay is not None:
            frame = getattr(self._overlay, "_last_frame", None)
            if frame is not None:
                image = frame.bgr
        save_note(
            text,
            tags=tags,
            snapshot=self._snap.to_dict(),
            cursor=dict(self._cursor),
            issues=list(self._snap.issues),
            image=image,
        )
        self._notes.clear()
        self.statusBar().showMessage("Note saved to logs/debug-notes.jsonl", 2500)
        self.note_saved.emit()


def _bgr_pixmap(bgr):
    if bgr is None:
        return None
    try:
        import cv2
    except ImportError:
        return None
    rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
    h, w, _ch = rgb.shape
    image = QtGui.QImage(rgb.data, w, h, 3 * w, QtGui.QImage.Format_RGB888).copy()
    return QtGui.QPixmap.fromImage(image)
