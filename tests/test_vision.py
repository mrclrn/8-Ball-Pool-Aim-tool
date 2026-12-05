import json
import logging
import math

import pytest

from pool_aim import geometry as g
from pool_aim.vision.balls import Ball, classify_fracs, classify_ring, detect_cue, is_break_rack, _overlaps
from pool_aim.vision.capture import Frame, is_scrcpy_host, window_score
from pool_aim.vision.hud import group_from_kinds, read_hud
from pool_aim.vision.shots import legal_balls, top_shots
from pool_aim.vision.table import is_game_frame, rect_from_pockets, scene, select_pockets
from pool_aim.vision.track import crop_patch, find_patch, follow_cue_ball, match_tracks, nearest_index, pick_labelled_cue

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


def test_green_solid_with_white_number_is_solid():
    import cv2
    import numpy as np

    canvas = np.zeros((120, 120, 3), dtype=np.uint8)
    canvas[:] = (40, 110, 30)
    cv2.circle(canvas, (60, 60), 22, (30, 160, 40), -1)
    cv2.circle(canvas, (60, 60), 8, (240, 240, 240), -1)
    assert classify_ring(canvas, 60, 60, 22) == "solid"


def test_stripe_twin_flips_solid_when_equator_is_white():
    import cv2
    import numpy as np

    from pool_aim.vision.balls import _apply_stripe_twin
    from pool_aim.vision.numbers import paint_id_ball

    canvas = np.full((90, 90, 3), (36, 110, 42), dtype=np.uint8)
    paint_id_ball(canvas, 45, 45, 22, 14)
    assert _apply_stripe_twin(canvas, 45, 45, 22, 6) == 14
    solid = np.full((90, 90, 3), (36, 110, 42), dtype=np.uint8)
    paint_id_ball(solid, 45, 45, 22, 6)
    assert _apply_stripe_twin(solid, 45, 45, 22, 6) == 6


def test_stripe_has_white_equator_not_just_a_number():
    import cv2
    import numpy as np

    canvas = np.zeros((120, 120, 3), dtype=np.uint8)
    canvas[:] = (40, 110, 30)
    cv2.circle(canvas, (60, 60), 22, (30, 160, 40), -1)
    cv2.ellipse(canvas, (60, 60), (22, 8), 0, 0, 360, (240, 240, 240), -1)
    assert classify_ring(canvas, 60, 60, 22) == "stripe"


def test_one_cue_and_eight_keeps_the_largest():
    from pool_aim.vision.balls import Ball, _one_cue_and_eight

    balls = [
        Ball(10, 10, 8, "cue", 0),
        Ball(40, 10, 12, "cue", 0),
        Ball(80, 10, 7, "eight", 8),
        Ball(90, 10, 11, "eight", 8),
        Ball(20, 40, 9, "solid", 3),
    ]
    kept = _one_cue_and_eight(balls, bgr=None)
    assert [b.kind for b in kept].count("cue") == 1
    assert [b.kind for b in kept].count("eight") == 1
    assert next(b for b in kept if b.kind == "cue").r == 12
    assert next(b for b in kept if b.kind == "eight").r == 11


def test_overlapping_circles_count_as_one_ball():
    kept = [Ball(100, 100, 20, "solid")]
    assert _overlaps(kept, 100, 122, 18)
    assert not _overlaps(kept, 180, 100, 18)


def test_white_ring_is_cue():
    import cv2
    import numpy as np

    canvas = np.zeros((120, 120, 3), dtype=np.uint8)
    canvas[:] = (40, 110, 30)
    cv2.circle(canvas, (60, 60), 22, (235, 235, 230), -1)
    assert classify_ring(canvas, 60, 60, 22) == "cue"


def test_pick_labelled_cue_one_nearest_or_none():
    balls = [
        Ball(10, 10, 8, "solid"),
        Ball(80, 80, 8, "cue"),
        Ball(200, 80, 8, "stripe"),
    ]
    one = pick_labelled_cue(balls, (0, 0))
    assert one is not None and one.x == 80
    balls = balls + [Ball(12, 12, 8, "cue")]
    near = pick_labelled_cue(balls, (10, 10))
    assert near is not None and near.x == 12
    assert pick_labelled_cue([Ball(1, 1, 8, "solid")]) is None


def test_follow_cue_ignores_a_nearby_solid():
    cue = Ball(40.0, 50.0, 12.0, "unknown")
    six = Ball(70.0, 55.0, 12.0, "solid")
    found = follow_cue_ball([six, cue], (42.0, 51.0), max_dist=80.0, want_kind="cue")
    assert found is cue


def test_nearest_index_stays_on_the_clicked_ball_not_a_far_stripe():
    cue = (40.0, 50.0)
    stripe = (300.0, 80.0)
    assert nearest_index([cue, stripe], 42.0, 51.0, 40.0) == 0
    assert nearest_index([stripe], 42.0, 51.0, 40.0) is None


def test_match_tracks_follows_each_ball():
    prev = [(1, 10.0, 10.0), (2, 200.0, 40.0)]
    observed = [(18.0, 12.0), (205.0, 38.0)]
    linked = match_tracks(prev, observed, max_dist=30.0)
    assert linked == {1: 0, 2: 1}


def test_detect_cue_finds_white_disk_across_the_table():
    import cv2
    import numpy as np

    canvas = np.zeros((220, 440, 3), dtype=np.uint8)
    canvas[:] = (36, 130, 42)
    cv2.circle(canvas, (320, 150), 16, (236, 236, 232), -1)
    found = detect_cue(canvas, (20.0, 20.0, 420.0, 200.0))
    assert found is not None
    assert found.kind == "cue"
    assert math.hypot(found.x - 320, found.y - 150) < 10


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
    assert group_from_kinds(["solid"] * 2) == "solids"


def test_legal_balls_uses_remaining_count():
    balls = [
        Ball(40, 100, 8, "cue"),
        Ball(180, 100, 8, "stripe"),
        Ball(300, 80, 8, "eight"),
    ]
    assert [b.kind for b in legal_balls(balls, "stripes", remaining=1)] == ["stripe"]
    assert [b.kind for b in legal_balls(balls, "stripes", remaining=0)] == ["eight"]


def test_hud_remaining_count_on_recorded_frame():
    cv2 = pytest.importorskip("cv2")
    from pathlib import Path

    path = Path(__file__).resolve().parents[1] / "recordings" / "20261203-171944" / "frames" / "000400.jpg"
    if not path.is_file():
        pytest.skip("recording frame missing")
    img = cv2.imread(str(path))
    hud = read_hud(img, (425.5, 368.0, 1549.5, 884.5), "left")
    assert hud.left.remaining == 2
    assert hud.group == "stripes"
    assert hud.right.solids == 5
    assert hud.remaining == 2


def test_hud_remaining_on_letterboxed_black_table():
    cv2 = pytest.importorskip("cv2")
    from pathlib import Path

    path = Path(__file__).resolve().parents[1] / "recordings" / "20261203-181605" / "frames" / "000260.jpg"
    if not path.is_file():
        pytest.skip("recording frame missing")
    img = cv2.imread(str(path))
    from pool_aim.vision.table import detect_table

    table = detect_table(img)
    assert table is not None
    hud = read_hud(img, table, "left")
    assert hud.left.stripes >= 4
    assert hud.group == "stripes"
    assert hud.remaining == hud.left.remaining


def test_agentlog_writes_latest(tmp_path, monkeypatch):
    from pool_aim.vision import agentlog

    monkeypatch.setattr(agentlog, "LOG_DIR", tmp_path)
    monkeypatch.setattr(agentlog, "LATEST", tmp_path / "agent-latest.json")
    monkeypatch.setattr(agentlog, "JSONL", tmp_path / "agent.jsonl")
    path = agentlog.write_event({"code": "shots", "group": "stripes", "rem": 3})
    assert path is not None and path.is_file()
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["code"] == "shots"
    assert data["group"] == "stripes"
    assert "t" in data
    lines = (tmp_path / "agent.jsonl").read_text(encoding="utf-8").strip().splitlines()
    assert len(lines) == 1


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


def test_six_pocket_holes_mean_game_not_menu():
    cv2 = pytest.importorskip("cv2")
    import numpy as np

    from pool_aim.vision.table import detect_table

    menu = np.full((500, 900, 3), (50, 40, 30), dtype=np.uint8)
    cv2.rectangle(menu, (80, 60), (820, 420), (200, 80, 40), -1)
    cv2.putText(menu, "PLAY", (360, 250), cv2.FONT_HERSHEY_SIMPLEX, 2, (240, 240, 240), 4)
    assert not is_game_frame(menu)
    assert scene(menu) == "menu"

    game = np.full((500, 900, 3), (40, 30, 90), dtype=np.uint8)
    cv2.rectangle(game, (80, 90), (820, 420), (180, 90, 40), -1)
    for x, y, radius in _pockets(120, 130, 780, 380, radius=16):
        cv2.circle(game, (int(x), int(y)), int(radius), (8, 8, 8), -1)
    assert is_game_frame(game)
    assert scene(game) == "game"
    assert detect_table(game) is not None


def test_last_recording_black_table_is_game_shop_is_menu():
    cv2 = pytest.importorskip("cv2")
    from pathlib import Path

    from pool_aim.vision.table import is_game_frame, scene

    root = Path(__file__).resolve().parents[1] / "recordings" / "20261203-181605" / "frames"
    game = root / "000100.jpg"
    called = root / "000260.jpg"
    shop = root / "000520.jpg"
    if not game.is_file():
        pytest.skip("last recording missing")
    assert is_game_frame(cv2.imread(str(game)))
    assert scene(cv2.imread(str(game))) == "game"
    if called.is_file():
        assert is_game_frame(cv2.imread(str(called)))
    if shop.is_file():
        assert not is_game_frame(cv2.imread(str(shop)))
        assert scene(cv2.imread(str(shop))) == "menu"


def test_break_rack_is_the_starting_triangle_not_open_play():
    cv2 = pytest.importorskip("cv2")
    from pathlib import Path

    from pool_aim.vision.table import detect_table

    blue = Path(__file__).resolve().parents[1] / "recordings" / "20261203-171944" / "frames"
    black = Path(__file__).resolve().parents[1] / "recordings" / "20261203-181605" / "frames"
    rack = blue / "000102.jpg"
    after = blue / "000173.jpg"
    stripes = black / "000146.jpg"
    if not rack.is_file():
        pytest.skip("rack recording missing")
    rack_img = cv2.imread(str(rack))
    assert is_break_rack(rack_img, detect_table(rack_img))
    if after.is_file():
        after_img = cv2.imread(str(after))
        assert not is_break_rack(after_img, detect_table(after_img))
    if stripes.is_file():
        stripes_img = cv2.imread(str(stripes))
        assert not is_break_rack(stripes_img, detect_table(stripes_img))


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


def test_catalog_votes_cue_over_solid(tmp_path, monkeypatch):
    pytest.importorskip("cv2")
    import cv2
    import numpy as np

    from pool_aim.vision import catalog

    cue_dir = tmp_path / "cue" / "default"
    solid_dir = tmp_path / "solid" / "num"
    cue_dir.mkdir(parents=True)
    solid_dir.mkdir(parents=True)
    cue = np.full((48, 48, 3), 235, dtype=np.uint8)
    solid = np.zeros((48, 48, 3), dtype=np.uint8)
    solid[:] = (25, 170, 35)
    for i in range(5):
        cv2.imwrite(str(cue_dir / f"{i}.png"), cue)
        cv2.imwrite(str(solid_dir / f"{i}.png"), solid)
    empty = tmp_path / "empty"
    empty.mkdir()
    monkeypatch.setattr(catalog, "reviewed_dir", lambda: tmp_path)
    monkeypatch.setattr(catalog, "labeled_yes_dir", lambda: empty)
    monkeypatch.setattr(catalog, "labeled_no_dir", lambda: empty)
    monkeypatch.setattr(catalog, "answers_path", lambda: tmp_path / "answers.jsonl")
    catalog.load_bank(force=True)
    try:
        label, conf = catalog.classify_crop(cue)
        assert label == "cue"
        assert conf >= 0.4
        label, conf = catalog.classify_crop(solid)
        assert label == "solid"
    finally:
        catalog._BANK = None
        catalog._NEG = None
        catalog._NUM_YES = None
        catalog._NUM_NO = None


def test_number_knn_uses_yes_and_skips_all_mode_kind_no(tmp_path, monkeypatch):
    pytest.importorskip("cv2")
    import cv2
    import json
    import numpy as np

    from pool_aim.vision import catalog
    from pool_aim.vision.numbers import paint_id_ball

    yes = tmp_path / "yes" / "stripe"
    no_all = tmp_path / "no" / "stripe"
    yes.mkdir(parents=True)
    no_all.mkdir(parents=True)
    five = np.full((48, 48, 3), (36, 110, 42), dtype=np.uint8)
    nine = five.copy()
    paint_id_ball(five, 24, 24, 18, 5)
    paint_id_ball(nine, 24, 24, 18, 9)
    five_path = yes / "five_ball.png"
    nine_yes = yes / "nine_ball.png"
    nine_no = no_all / "wrong_ball.png"
    cv2.imwrite(str(five_path), five)
    cv2.imwrite(str(nine_yes), nine)
    cv2.imwrite(str(nine_no), nine)
    answers = tmp_path / "answers.jsonl"
    rows = [
        {"ok": True, "want": "all", "number": 5, "kind": "solid", "ball": str(five_path)},
        {"ok": True, "want": "all", "number": 9, "kind": "stripe", "ball": str(nine_yes)},
        {"ok": False, "want": "all", "number": 12, "kind": "stripe", "ball": str(nine_no)},
        {
            "ok": False,
            "want": "all",
            "number": 2,
            "kind": "solid",
            "correct_number": 9,
            "ball": str(nine_yes),
        },
    ]
    answers.write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")
    monkeypatch.setattr(catalog, "reviewed_dir", lambda: tmp_path / "reviewed")
    monkeypatch.setattr(catalog, "labeled_yes_dir", lambda: tmp_path / "yes")
    monkeypatch.setattr(catalog, "labeled_no_dir", lambda: tmp_path / "no")
    monkeypatch.setattr(catalog, "answers_path", lambda: answers)
    catalog.load_bank(force=True)
    try:
        number, conf = catalog.classify_number(five, kind="solid")
        assert number == 5
        assert conf >= 0.28
        number, conf = catalog.classify_number(nine, kind="solid")
        assert number == 9
        # Wrong-id N must not be a stripe kind-negative of the yes-9 crop.
        kind, kconf = catalog.classify_crop(nine)
        assert kind == "stripe"
        assert kconf >= 0.4
    finally:
        catalog._BANK = None
        catalog._NEG = None
        catalog._NUM_YES = None
        catalog._NUM_NO = None


def test_describe_ball_says_number_and_color():
    from pool_aim.vision.numbers import ball_choices, describe_ball, kind_from_number

    assert describe_ball(0) == "cue  white"
    assert describe_ball(5) == "5  orange solid"
    assert describe_ball(9) == "9  yellow stripe"
    assert describe_ball(8) == "8  black"
    assert kind_from_number(0) == "cue"
    assert kind_from_number(11) == "stripe"
    labels = [text for _n, text in ball_choices()]
    assert labels[0] == "cue  white"
    assert labels[11] == "11  red stripe"
    assert labels[-1].startswith("not a ball")


def test_palette_maps_cue_and_1_to_15():
    import cv2
    import numpy as np

    from pool_aim.vision.numbers import ball_number, paint_id_ball

    for number in range(16):
        canvas = np.full((90, 90, 3), (36, 110, 42), dtype=np.uint8)
        paint_id_ball(canvas, 45, 45, 22, number)
        if number == 0:
            kind = "cue"
        elif number == 8:
            kind = "eight"
        elif number >= 9:
            kind = "stripe"
        else:
            kind = "solid"
        assert ball_number(kind, canvas, 45, 45, 22) == number


def test_five_images_of_each_ball_in_a_row(tmp_path):
    import cv2
    import numpy as np

    from pool_aim.vision.numbers import ball_number, paint_id_ball

    cell, rows, cols, header = 48, 5, 16, 18
    sheet = np.full((header + cell * rows, cell * cols, 3), 20, dtype=np.uint8)
    for number in range(cols):
        kind = "cue" if number == 0 else "eight" if number == 8 else "stripe" if number >= 9 else "solid"
        for row in range(rows):
            y0 = header + row * cell
            x0 = number * cell
            patch = np.full((cell, cell, 3), (36, 110, 42), dtype=np.uint8)
            paint_id_ball(patch, cell // 2, cell // 2, cell // 2 - 4, number)
            sheet[y0 : y0 + cell, x0 : x0 + cell] = patch
            assert ball_number(kind, patch, cell // 2, cell // 2, cell // 2 - 4) == number
    out = tmp_path / "id_grid.jpg"
    cv2.imwrite(str(out), sheet)
    assert out.stat().st_size > 0
    assert sheet.shape[1] == cell * 16
    assert sheet.shape[0] == header + cell * 5


def test_debugsnap_maps_full_and_stripe():
    from pool_aim.vision.debugsnap import collect_issues, player_kind_from_group

    assert player_kind_from_group("solids") == "full"
    assert player_kind_from_group("stripes") == "stripe"
    assert player_kind_from_group("open") == "open"
    issues = collect_issues(
        in_game=True,
        player_kind="stripe",
        remaining=3,
        balls=[],
        corners=[],
        capture={"age_ms": 2500},
        cue_count=2,
    )
    assert "PlayerKind stripe but 0 stripes on table" in issues
    assert "two cues" in issues
    assert "capture age > 2s" in issues
    assert "need TR and BL (0/2)" in issues


def test_debugsnap_ingame_false_on_menu():
    cv2 = pytest.importorskip("cv2")
    import numpy as np

    from pool_aim.vision.debugsnap import build_snapshot

    menu = np.full((500, 900, 3), (50, 40, 30), dtype=np.uint8)
    cv2.rectangle(menu, (80, 60), (820, 420), (200, 80, 40), -1)
    snap = build_snapshot(menu, (80.0, 90.0, 820.0, 420.0), player_side="left")
    assert snap.in_game is False
    assert snap.scene == "menu"
    assert snap.player_kind == "open"
    assert snap.balls == []
    assert snap.next_shot_trajectories == []


def test_applog_setup_writes_file(tmp_path, monkeypatch):
    from pool_aim.vision import applog

    monkeypatch.setattr(applog, "LOG_DIR", tmp_path)
    monkeypatch.setattr(applog, "LOG_FILE", tmp_path / "pool-aim.log")
    applog._configured = False
    path = applog.setup()
    assert path == tmp_path / "pool-aim.log"
    applog.log.info("hello-log")
    for handler in logging.getLogger().handlers:
        handler.flush()
    assert "hello-log" in path.read_text(encoding="utf-8")


def test_debug_notes_roundtrip(tmp_path, monkeypatch):
    from pool_aim.vision import debugnotes

    monkeypatch.setattr(debugnotes, "LOG_DIR", tmp_path)
    monkeypatch.setattr(debugnotes, "NOTES", tmp_path / "debug-notes.jsonl")
    monkeypatch.setattr(debugnotes, "SHOT_DIR", tmp_path / "debug-notes")
    path = debugnotes.save_note(
        "corner should be here",
        tags=["Corners"],
        snapshot={"player_kind": "stripe"},
        cursor={"image": [412, 301], "live": False},
        issues=["only 3 corners locked"],
    )
    assert path.is_file()
    row = json.loads(path.read_text(encoding="utf-8").strip())
    assert row["note"] == "corner should be here"
    assert row["tags"] == ["Corners"]
    assert row["cursor"]["image"] == [412, 301]
    assert row["snapshot"]["player_kind"] == "stripe"
    assert "t" in row
