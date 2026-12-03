import math

import pytest

from pool_aim import geometry as g
from pool_aim.vision.balls import Ball, classify_fracs
from pool_aim.vision.capture import Frame, is_scrcpy_host, window_score
from pool_aim.vision.hud import group_from_kinds
from pool_aim.vision.shots import legal_balls, top_shots
from pool_aim.vision.table import rect_from_pockets, select_pockets
from pool_aim.vision.track import crop_patch, find_patch

RECT = (0.0, 0.0, 400.0, 200.0)


def _pockets(left, top, right, bottom, radius=12.0):
    mid_x = (left + right) / 2
    centres = [
        (left, top),
        (mid_x, top),
        (right, top),
        (left, bottom),
        (mid_x, bottom),
        (right, bottom),
    ]
    return [(x, y, radius) for x, y in centres]


def test_rect_from_labelled_pockets():
    ordered = {
        "tl": (10.0, 20.0),
        "tm": (110.0, 22.0),
        "tr": (210.0, 20.0),
        "bl": (12.0, 120.0),
        "bm": (110.0, 118.0),
        "br": (208.0, 120.0),
    }
    left, top, right, bottom = rect_from_pockets(ordered)
    assert math.isclose(left, 11.0)
    assert math.isclose(right, 209.0)
    assert math.isclose(top, 20.666666, abs_tol=1e-3)
    assert math.isclose(bottom, 119.333333, abs_tol=1e-3)


def test_select_pockets_ignores_extra_dots_and_colourless_layout():
    blobs = _pockets(40, 30, 440, 230) + [(80, 8, 4), (100, 8, 4), (120, 8, 5), (300, 300, 40)]
    ordered = select_pockets(blobs)
    assert ordered is not None
    rect = rect_from_pockets(ordered)
    assert math.isclose(rect[0], 40, abs_tol=1)
    assert math.isclose(rect[1], 30, abs_tol=1)
    assert math.isclose(rect[2], 440, abs_tol=1)
    assert math.isclose(rect[3], 230, abs_tol=1)


def test_select_pockets_rejects_a_line_of_dots():
    blobs = [(i * 20.0, 10.0, 8.0) for i in range(8)]
    assert select_pockets(blobs) is None


def test_window_score_skips_scrcpy_console():
    assert window_score("scrcpy 4.0", "CASCADIA_HOSTING_WINDOW_CLASS") == 0
    assert window_score("C:\\Users\\MarcLarin\\AppData\\ — scrcpy", "ConsoleWindowClass") == 0
    assert window_score("Windows PowerShell", "ConsoleWindowClass") == 0


def test_window_score_skips_cursor_even_if_title_says_scrcpy():
    title = "view-only_scrcpy_269d9640.plan.md - 8-Ball-Pool-Aim-tool - Cursor"
    assert window_score(title, "Chrome_WidgetWin_1") == 0
    assert window_score(title, "Chrome_WidgetWin_1", "scrcpy") == 0
    assert not is_scrcpy_host(title, "Chrome_WidgetWin_1")
    assert is_scrcpy_host("SM-S711W", "SDL_app")


def test_window_score_prefers_sdl_mirror_over_scrcpy_title():
    sdl = window_score("SM-S711W", "SDL_app")
    device = window_score("SM-S711W", "SomeClass")
    named = window_score("scrcpy SM-S711W", "Qt5QWindowIcon")
    assert sdl > device >= 80
    assert sdl > named
    assert window_score("SM-S711W", "SDL_app", "sm-s711") == 100


def test_find_patch_follows_a_shifted_blob():
    import numpy as np

    canvas = np.zeros((200, 240, 3), dtype=np.uint8)
    canvas[:] = (20, 90, 30)
    canvas[40:70, 50:80] = (240, 240, 240)
    patch = crop_patch(canvas, 65, 55, 32)
    assert patch is not None
    moved = np.zeros_like(canvas)
    moved[:] = (20, 90, 30)
    moved[88:118, 110:140] = (240, 240, 240)
    found = find_patch(moved, patch, (65, 55), search=90)
    assert found is not None
    cx, cy, score = found
    assert score >= 0.55
    assert math.hypot(cx - 125, cy - 103) < 12


def test_find_patch_rejects_unrelated_frame():
    import numpy as np

    canvas = np.zeros((120, 120, 3), dtype=np.uint8)
    canvas[40:70, 40:70] = (200, 40, 40)
    canvas[48:62, 48:62] = (240, 240, 240)
    patch = crop_patch(canvas, 55, 55, 24)
    other = np.random.RandomState(0).randint(0, 40, canvas.shape, dtype=np.uint8)
    assert find_patch(other, patch, (55, 55), search=40) is None


def test_frame_maps_physical_pixels_with_scale():
    frame = Frame(bgr=None, origin_x=10, origin_y=20, scale=2)
    assert frame.to_screen(8, 4) == (14.0, 22.0)


def test_group_from_hud_icons():
    assert group_from_kinds(["solid"] * 5) == "solids"
    assert group_from_kinds(["stripe", "stripe", "empty"]) == "stripes"
    assert group_from_kinds(["empty"] * 7) == "open"
    assert group_from_kinds(["solid", "stripe", "solid", "stripe"]) == "open"
    assert group_from_kinds(["eight"] * 6 + ["solid", "solid"]) == "open"


def test_ball_frac_labels():
    assert classify_fracs(0.1, 0.7, 0.05) == "eight"
    assert classify_fracs(0.8, 0.0, 0.05) == "cue"
    assert classify_fracs(0.5, 0.05, 0.3) == "stripe"
    assert classify_fracs(0.12, 0.05, 0.6) == "solid"


def test_open_table_does_not_suggest_the_eight():
    balls = [
        Ball(40, 100, 8, "cue"),
        Ball(180, 100, 8, "solid"),
        Ball(300, 80, 8, "eight"),
    ]
    assert [b.kind for b in legal_balls(balls, "open")] == ["solid"]
    assert [b.kind for b in legal_balls(balls, "solids")] == ["solid"]


def test_eight_is_legal_only_after_the_group_is_gone():
    balls = [Ball(40, 100, 8, "cue"), Ball(300, 80, 8, "eight")]
    assert [b.kind for b in legal_balls(balls, "stripes")] == ["eight"]


def test_top_shots_prefers_an_open_direct_over_a_blocked_one():
    cue = (200.0, 160.0)
    easy = Ball(200, 50, 8, "solid")
    blocked = Ball(330, 30, 8, "solid")
    blocker = Ball(365, 15, 8, "stripe")
    cue_ball = Ball(cue[0], cue[1], 8, "cue")
    shots = top_shots(cue, [cue_ball, easy, blocked, blocker], RECT, 8, "solids", limit=3)
    assert shots
    assert shots[0].ball == (easy.x, easy.y)
    assert shots[0].mode == "direct"
    assert all(s.ball != (blocked.x, blocked.y) or s.mode == "bank" for s in shots)


def test_direct_beats_a_similar_bank():
    cost_direct = g.shot_cost(10, 100, 400, "direct")
    cost_bank = g.shot_cost(10, 100, 400, "bank")
    assert cost_direct is not None and cost_bank is not None
    assert cost_direct < cost_bank
    # A much straighter bank can still win after the penalty.
    assert g.shot_cost(0, 80, 400, "bank") < g.shot_cost(40, 200, 400, "direct")


def test_one_rail_bounce_lands_on_a_cushion():
    obj = (100.0, 40.0)
    pocket = (400.0, 0.0)
    hits = g.one_rail_targets(obj, pocket, RECT)
    assert hits
    for bounce, length in hits:
        on_rail = bounce[0] in (RECT[0], RECT[2]) or bounce[1] in (RECT[1], RECT[3])
        assert on_rail
        assert length > 1


def test_segment_blocked_by_a_ball_on_the_line():
    assert g.segment_blocked((0, 0), (100, 0), [(50, 0)], 10)
    assert not g.segment_blocked((0, 0), (100, 0), [(50, 0)], 10, ignore=((50, 0),))


def test_break_screenshot_fits_pockets_and_stays_open():
    cv2 = pytest.importorskip("cv2")
    from pathlib import Path

    from pool_aim.vision.scan import analyze

    path = Path(__file__).parent / "fixtures" / "vision" / "break.jpg"
    if not path.is_file():
        pytest.skip("break fixture missing")
    img = cv2.imread(str(path))
    scan = analyze(img, "left")
    assert scan.table is not None and scan.cue is not None
    left, top, right, bottom = scan.table
    assert 150 < left < 230
    assert 90 < top < 170
    assert 790 < right < 900
    assert 430 < bottom < 510
    assert scan.group == "open"
    assert scan.cue[0] < (left + right) / 2


def test_live_mirror_fits_pocket_holes_not_the_window():
    cv2 = pytest.importorskip("cv2")
    from pathlib import Path

    from pool_aim.vision.table import detect_table

    path = Path(__file__).parent / "fixtures" / "vision" / "live-table.jpg"
    if not path.is_file():
        pytest.skip("live table fixture missing")
    img = cv2.imread(str(path))
    rect = detect_table(img)
    assert rect is not None
    left, top, right, bottom = rect
    height, width = img.shape[:2]
    assert 150 < left < 210
    assert 120 < top < 170
    assert 820 < right < 880
    assert 460 < bottom < 510
    assert right - left < width * 0.8
    assert bottom - top < height * 0.85


def test_synthetic_table_image_fits_pockets():
    cv2 = pytest.importorskip("cv2")
    import numpy as np

    from pool_aim.vision.table import detect_table

    img = np.full((500, 900, 3), (40, 30, 90), dtype=np.uint8)
    cv2.rectangle(img, (80, 90), (820, 420), (180, 90, 40), -1)  # odd felt, not blue
    centres = _pockets(120, 130, 780, 380, radius=16)
    for x, y, radius in centres:
        cv2.circle(img, (int(x), int(y)), int(radius), (8, 8, 8), -1)
    rect = detect_table(img)
    assert rect is not None
    assert math.isclose(rect[0], 120, abs_tol=20)
    assert math.isclose(rect[2], 780, abs_tol=20)
    assert math.isclose(rect[1], 130, abs_tol=20)
    assert math.isclose(rect[3], 380, abs_tol=20)


def test_scan_log_writes_code_and_screenshot(tmp_path, monkeypatch):
    pytest.importorskip("cv2")
    import numpy as np

    from pool_aim.vision import scanlog

    monkeypatch.setattr(scanlog, "LOG_DIR", tmp_path)
    image = np.zeros((20, 30, 3), dtype=np.uint8)
    shot = scanlog.record("T", "no_pockets", image, "image=30x20")
    text = (tmp_path / "scan.log").read_text(encoding="utf-8")
    assert "T ERR no_pockets" in text
    assert shot is not None and shot.is_file()
    scanlog.record("Space", "shots", image, "n=3")
    text = (tmp_path / "scan.log").read_text(encoding="utf-8")
    assert "Space OK shots" in text
