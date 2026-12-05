"""Crop balls from a --recording session and drop them into review folders."""

from __future__ import annotations

import argparse
import json
import math
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from pool_aim.vision.balls import classify_ring, crop_ball, detect_balls  # noqa: E402
from pool_aim.vision.table import detect_table  # noqa: E402


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Pre-sort ball crops from a recording session.")
    ap.add_argument("session", type=Path, help="recordings/<YYYYMMDD-HHMMSS> directory")
    ap.add_argument("--out", type=Path, default=ROOT / "dataset" / "review")
    args = ap.parse_args(argv)
    session = args.session.resolve()
    frames_dir = session / "frames"
    if not frames_dir.is_dir():
        print(f"no frames in {frames_dir}", file=sys.stderr)
        return 1
    table = _session_table(session)
    out = args.out
    for child in list(out.glob("*")):
        if child.is_file() and child.name.startswith("contact_sheet_"):
            child.unlink()
    cv2, np = _cv()
    seen: list[tuple[str, object]] = []
    counts: dict[str, int] = defaultdict(int)
    n_frames = 0
    n_skip_table = 0
    for path in sorted(frames_dir.glob("*.jpg")):
        bgr = cv2.imread(str(path))
        if bgr is None:
            continue
        n_frames += 1
        rect = table
        if rect is None:
            found = detect_table(bgr)
            if found is None:
                n_skip_table += 1
                continue
            rect = found
        balls = detect_balls(bgr, rect, keep_unknown=True)
        for i, ball in enumerate(balls):
            crop = crop_ball(bgr, ball.x, ball.y, ball.r)
            if crop is None:
                continue
            label = ball.kind if ball.kind != "unknown" else classify_ring(bgr, int(ball.x), int(ball.y), int(ball.r))
            pose = pose_bucket(crop, label)
            key = _dedupe_key(crop, np)
            if _is_dup(seen, label, key, np):
                continue
            seen.append((label, key))
            dest = out / label / pose
            dest.mkdir(parents=True, exist_ok=True)
            name = f"{path.stem}_{i}.png"
            cv2.imwrite(str(dest / name), crop)
            counts[label] += 1
    for label in ("cue", "eight", "solid", "stripe", "unknown"):
        folder = out / label
        if folder.is_dir():
            _contact_sheet(folder, out / f"contact_sheet_{label}.jpg", cv2, np)
    print(f"frames={n_frames} skipped_no_table={n_skip_table} crops={dict(counts)} -> {out}")
    return 0


def pose_bucket(crop, label: str) -> str:
    cv2, np = _cv()
    h, w = crop.shape[:2]
    cx, cy = w / 2.0, h / 2.0
    r = min(w, h) / 2.0
    hsv = cv2.cvtColor(crop, cv2.COLOR_BGR2HSV)
    yy, xx = np.ogrid[:h, :w]
    dy = yy - cy
    dx = xx - cx
    dist2 = dy * dy + dx * dx
    inner = (0.22 * r) ** 2
    core = dist2 <= inner
    sat = hsv[:, :, 1].astype("float32")
    val = hsv[:, :, 2].astype("float32")
    number = "num"
    if int(core.sum()) >= 6:
        white = float(((sat[core] < 50) & (val[core] > 165)).mean())
        number = "num" if white > 0.22 else "blank"
    if label in {"cue", "eight"}:
        return "default"
    if label != "stripe":
        return number
    ring = (dist2 >= (0.45 * r) ** 2) & (dist2 <= (0.95 * r) ** 2)
    colour = ring & (sat > 70) & (val > 60)
    if int(colour.sum()) < 12:
        return f"band0_{number}"
    ys, xs = np.nonzero(colour)
    pts = np.column_stack((xs.astype("float32") - cx, ys.astype("float32") - cy))
    cov = np.cov(pts.T)
    evals, evecs = np.linalg.eigh(cov)
    axis = evecs[:, int(np.argmax(evals))]
    ang = (math.degrees(math.atan2(float(axis[1]), float(axis[0]))) + 180.0) % 180.0
    bucket = int(ang // 22.5) % 8
    return f"band{bucket}_{number}"


def _session_table(session: Path):
    meta = session / "session.json"
    if not meta.is_file():
        return None
    data = json.loads(meta.read_text(encoding="utf-8"))
    rect = data.get("table_rect_image") or data.get("table_rect")
    if not rect or len(rect) != 4:
        return None
    return tuple(float(v) for v in rect)


def _dedupe_key(crop, np):
    small = crop[::3, ::3].astype("float32")
    return small.reshape(-1)


def _is_dup(seen, label, key, np, thresh: float = 18.0) -> bool:
    for other_label, other in seen[-40:]:
        if other_label != label:
            continue
        if float(np.mean(np.abs(key - other))) < thresh:
            return True
    return False


def _contact_sheet(folder: Path, dest: Path, cv2, np, cell: int = 48, cols: int = 16):
    paths = sorted(folder.rglob("*.png"))[: cols * 12]
    if not paths:
        return
    rows = max(1, math.ceil(len(paths) / cols))
    sheet = np.zeros((rows * cell, cols * cell, 3), dtype=np.uint8)
    for i, path in enumerate(paths):
        img = cv2.imread(str(path))
        if img is None:
            continue
        img = cv2.resize(img, (cell, cell))
        r, c = divmod(i, cols)
        sheet[r * cell : (r + 1) * cell, c * cell : (c + 1) * cell] = img
    cv2.imwrite(str(dest), sheet)


def _cv():
    import cv2
    import numpy as np

    return cv2, np


if __name__ == "__main__":
    raise SystemExit(main())
