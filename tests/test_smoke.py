import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
QtWidgets = pytest.importorskip("PyQt5.QtWidgets")


def test_overlay_starts_with_saved_corners(qapp, monkeypatch, tmp_path):
    monkeypatch.setenv("POOL_AIM_CONFIG", str(tmp_path / "c.json"))
    from pool_aim import config
    from pool_aim.app import Overlay

    config.save(
        {
            "table_rect": [40, 80, 900, 500],
            "corners": {
                "tr": {"local": [900.0, 80.0], "image": [900.0, 80.0]},
                "bl": {"local": [40.0, 580.0], "image": [40.0, 580.0]},
            },
        },
        tmp_path / "c.json",
    )
    w = Overlay(animate=False, debug=False)
    assert "tr" in w.track_locks and "bl" in w.track_locks
    assert w.fitted is True


def test_overlay_starts_and_paints(qapp, monkeypatch, tmp_path):
    monkeypatch.setenv("POOL_AIM_CONFIG", str(tmp_path / "c.json"))
    from pool_aim.app import Overlay

    w = Overlay()
    w.resize(1200, 800)
    w.show()
    w.grab()
    w.save_config()
    w.load_config()
    assert qapp is not None


def test_hotkey_actions_and_flags(qapp, monkeypatch, tmp_path):
    monkeypatch.setenv("POOL_AIM_CONFIG", str(tmp_path / "c.json"))
    from pool_aim.app import Overlay

    w = Overlay(animate=False)
    w.resize(1200, 800)
    a, b = w.p1.x(), w.p2.x()
    w.swap_balls()
    assert (w.p1.x(), w.p2.x()) == (b, a)
    w.set_flag("ghost", False)
    w.cycle_theme()
    w.toggle_help()
    w.toggle_lock()
    w.grab()
    w.save_config()
    w.set_flag("ghost", True)
    w.load_config()
    assert w.flags["ghost"] is False
    w.reset_all()
    assert w.locked is True


def test_number_key_waits_for_a_scan(qapp, monkeypatch, tmp_path):
    monkeypatch.setenv("POOL_AIM_CONFIG", str(tmp_path / "c.json"))
    from PyQt5 import QtCore, QtGui

    from pool_aim.app import Overlay
    from pool_aim.geometry import Candidate

    w = Overlay(animate=False)
    before = (w.p2.x(), w.p2.y())
    w.keyPressEvent(QtGui.QKeyEvent(QtCore.QEvent.KeyPress, QtCore.Qt.Key_1, QtCore.Qt.NoModifier))
    assert (w.p2.x(), w.p2.y()) == before
    w.suggestions = [Candidate((80.0, 80.0), 0, "direct", 4.0, 30.0, 0.2)]
    w.keyPressEvent(QtGui.QKeyEvent(QtCore.QEvent.KeyPress, QtCore.Qt.Key_1, QtCore.Qt.NoModifier))
    assert w.suggestion_index == 0
    assert (w.p2.x(), w.p2.y()) == (80.0, 80.0)


def test_debug_window_is_movable(qapp, monkeypatch, tmp_path):
    monkeypatch.setenv("POOL_AIM_CONFIG", str(tmp_path / "c.json"))
    from PyQt5 import QtCore

    from pool_aim.app import Overlay
    from pool_aim.debug_window import DebugWindow

    overlay = Overlay(animate=False)
    win = DebugWindow(overlay)
    assert win.parent() is None
    flags = int(win.windowFlags())
    assert flags & int(QtCore.Qt.FramelessWindowHint) == 0
    assert flags & int(QtCore.Qt.WindowTitleHint)
    win.set_cursor({"image": (412.2, 301.4), "overlay": (10, 20), "table": (0.1, 0.2), "live": True})
    win.insert_cursor_xy()
    assert "image=(412, 301)" in win._notes.toPlainText()
    assert win._ball_pick.count() == 16
    overlay.start_debug_ball_pick(7)
    assert overlay.pick_target == "ball"
    assert overlay._debug_pick_number == 7
    assert overlay.save_corners() is False
    overlay.track_locks["tr"] = {"local": QtCore.QPointF(800, 100), "image_xy": (800.0, 100.0), "patch": None}
    overlay.track_locks["bl"] = {"local": QtCore.QPointF(80, 500), "image_xy": (80.0, 500.0), "patch": None}
    assert overlay.save_corners() is True
    loaded = overlay._corners_for_config()
    assert "tr" in loaded and "bl" in loaded
    win.hide()


def test_debug_ball_pick_saves_crop(qapp, monkeypatch, tmp_path):
    monkeypatch.setenv("POOL_AIM_CONFIG", str(tmp_path / "c.json"))
    import numpy as np
    from PyQt5 import QtCore

    from pool_aim.app import Overlay
    from pool_aim.vision.capture import Frame

    w = Overlay(animate=False)
    w._last_frame = Frame(bgr=np.full((400, 800, 3), 30, dtype=np.uint8), origin_x=0, origin_y=0, scale=1.0)
    w.start_debug_ball_pick(1)
    w._commit_debug_ball(QtCore.QPointF(100, 100))
    assert w.pick_target is None
    assert w._manual_balls[0]["n"] == 1
    assert w._manual_balls[0]["crop_bgr"] is not None
    assert w._manual_balls[0]["image"] is not None


def test_cli_args():
    from pool_aim.app import parse_args

    assert parse_args(["--no-animation"]).no_animation is True
    assert parse_args([]).fullscreen is False
    assert parse_args([]).no_mirror is False
    assert parse_args(["--no-mirror"]).no_mirror is True
    assert parse_args([]).recording is False
    assert parse_args(["--recording"]).recording is True
    assert parse_args([]).debug is False
    assert parse_args(["--debug"]).debug is True
