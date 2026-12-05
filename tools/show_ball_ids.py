"""Build a contact sheet: 5 crops per id in a row (cue, 1, …, 15)."""

from __future__ import annotations

import json
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

CELL = 56
COLS = 16  # cue, 1–15
ROWS = 5
HEADER = 22


def main() -> int:
    import cv2
    import numpy as np

    from pool_aim.vision.catalog import load_bank

    load_bank(force=True)
    crops = {i: [] for i in range(16)}
    _collect_from_recordings(crops)
    _fill_synthetic(crops)
    sheet = _sheet(crops, np, cv2)
    out = ROOT / "dataset" / "review"
    out.mkdir(parents=True, exist_ok=True)
    path = out / "id_grid.jpg"
    cv2.imwrite(str(path), sheet)
    print(path)
    for i in range(16):
        name = "cue" if i == 0 else str(i)
        print(f"  {name}: {len(crops[i])}")
    return 0


def _collect_from_recordings(crops: dict[int, list]) -> None:
    import cv2
    import numpy as np

    from pool_aim.vision.balls import crop_ball, detect_balls
    from pool_aim.vision.table import detect_table, is_game_frame

    _collect_labeled_yes(crops, cv2)
    rec = ROOT / "recordings"
    if not rec.is_dir():
        return
    sessions = sorted(p for p in rec.iterdir() if p.is_dir())
    if not sessions:
        return
    session = sessions[-1]
    meta_path = session / "session.json"
    if not meta_path.is_file():
        return
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    rect = tuple(float(v) for v in meta["table_rect_image"])
    frames = sorted((session / "frames").glob("*.jpg"))
    seen: set[tuple] = set()
    for path in frames[::8]:
        if all(len(crops[i]) >= ROWS for i in range(16)):
            break
        bgr = cv2.imread(str(path))
        if bgr is None or not is_game_frame(bgr):
            continue
        table = detect_table(bgr) or rect
        for ball in detect_balls(bgr, table):
            n = ball.number
            if n is None or n not in crops or len(crops[n]) >= ROWS:
                continue
            if not _felt_around(bgr, ball.x, ball.y, ball.r, cv2, np):
                continue
            key = (n, int(ball.x / 12), int(ball.y / 12))
            if key in seen:
                continue
            crop = crop_ball(bgr, ball.x, ball.y, ball.r, size=CELL)
            if crop is None:
                continue
            seen.add(key)
            crops[n].append(crop)


def _collect_labeled_yes(crops: dict[int, list], cv2) -> None:
    from pool_aim.vision.numbers import ball_number

    yes = ROOT / "dataset" / "labeled" / "yes"
    if not yes.is_dir():
        return
    for path in sorted(yes.rglob("*_ball.png")):
        kind = path.parent.name
        if kind not in {"cue", "eight", "solid", "stripe"}:
            continue
        image = cv2.imread(str(path))
        if image is None:
            continue
        h, w = image.shape[:2]
        n = ball_number(kind, image, w // 2, h // 2, min(w, h) // 2)
        if n is None or n not in crops or len(crops[n]) >= ROWS:
            continue
        crops[n].append(cv2.resize(image, (CELL, CELL)))


def _felt_around(bgr, cx, cy, radius, cv2, np) -> bool:
    """True when the ring just outside the disk is still table cloth, not HUD."""
    r = max(6, int(radius) + 6)
    h, w = bgr.shape[:2]
    samples = []
    for deg in range(0, 360, 45):
        rad = deg * 3.14159 / 180.0
        x = int(cx + r * np.cos(rad))
        y = int(cy + r * np.sin(rad))
        if 0 <= x < w and 0 <= y < h:
            samples.append(bgr[y, x])
    if len(samples) < 6:
        return False
    hsv = cv2.cvtColor(np.uint8([samples]), cv2.COLOR_BGR2HSV)[0]
    hue, sat, val = hsv[:, 0], hsv[:, 1], hsv[:, 2]
    felt = ((hue > 70) & (hue < 115) & (sat > 40) & (val > 35) & (val < 200)).mean()
    return float(felt) >= 0.5


def _fill_synthetic(crops: dict[int, list]) -> None:
    import numpy as np

    from pool_aim.vision.numbers import paint_id_ball

    for n in range(16):
        while len(crops[n]) < ROWS:
            canvas = np.full((CELL, CELL, 3), (36, 110, 42), dtype=np.uint8)
            paint_id_ball(canvas, CELL // 2, CELL // 2, CELL // 2 - 4, n)
            crops[n].append(canvas)


def _sheet(crops, np, cv2):
    w, h = CELL * COLS, HEADER + CELL * ROWS
    img = np.full((h, w, 3), (18, 18, 18), dtype=np.uint8)
    labels = ["cue"] + [str(i) for i in range(1, 16)]
    for col, text in enumerate(labels):
        cv2.putText(
            img,
            text,
            (col * CELL + 4, 16),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.45,
            (230, 230, 230),
            1,
            cv2.LINE_AA,
        )
        for row, crop in enumerate(crops[col][:ROWS]):
            y0 = HEADER + row * CELL
            x0 = col * CELL
            img[y0 : y0 + CELL, x0 : x0 + CELL] = cv2.resize(crop, (CELL, CELL))
    return img


if __name__ == "__main__":
    raise SystemExit(main())
