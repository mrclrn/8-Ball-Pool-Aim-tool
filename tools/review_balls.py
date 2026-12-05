"""Keyboard review of dataset/review crops.

Keys:  c cue   e eight   s solid   t stripe   r reject   k keep   q quit
"""

from __future__ import annotations

import argparse
import random
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REVIEW = ROOT / "dataset" / "review"
LABELS = ("cue", "eight", "solid", "stripe")
KEYS = {"c": "cue", "e": "eight", "s": "solid", "t": "stripe"}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Review pre-sorted ball crops with the keyboard.")
    ap.add_argument("--label", choices=(*LABELS, "unknown", "all"), default="all")
    ap.add_argument("--shuffle", action="store_true", default=True)
    args = ap.parse_args(argv)
    cv2, np = _cv()
    reject = REVIEW / "reject"
    reject.mkdir(parents=True, exist_ok=True)
    paths = _gather(args.label)
    if args.shuffle:
        random.Random(0).shuffle(paths)
    if not paths:
        print(f"no pngs in {REVIEW}")
        return 1
    i = 0
    while 0 <= i < len(paths):
        path = paths[i]
        image = cv2.imread(str(path))
        if image is None:
            i += 1
            continue
        view = cv2.resize(image, (384, 384), interpolation=cv2.INTER_NEAREST)
        canvas = np.zeros((440, 384, 3), dtype=np.uint8)
        canvas[:384] = view
        label = path.parent.parent.name if path.parent.name not in LABELS else path.parent.name
        caption = f"{i+1}/{len(paths)}  [{label}]  {path.name}"
        cv2.putText(canvas, caption[:48], (8, 414), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (220, 220, 220), 1, cv2.LINE_AA)
        cv2.imshow("review balls  (c/e/s/t/r/k/q)", canvas)
        key = cv2.waitKey(0) & 0xFF
        if key in (ord("q"), 27):
            break
        if key == ord("k"):
            i += 1
            continue
        if key == ord("r"):
            _move(path, reject)
            i += 1
            continue
        char = chr(key) if 32 <= key < 127 else ""
        dest_label = KEYS.get(char)
        if dest_label:
            dest = REVIEW / dest_label / "reviewed"
            dest.mkdir(parents=True, exist_ok=True)
            _move(path, dest)
            i += 1
            continue
        if key in (81, ord("a")):  # left
            i = max(0, i - 1)
    cv2.destroyAllWindows()
    print("paused. remaining pngs:", sum(1 for _ in REVIEW.rglob("*.png") if "reject" not in _.parts))
    return 0


def _gather(label: str) -> list[Path]:
    if label == "all":
        labels = (*LABELS, "unknown")
    else:
        labels = (label,)
    paths: list[Path] = []
    for name in labels:
        folder = REVIEW / name
        if folder.is_dir():
            paths.extend(p for p in folder.rglob("*.png") if "reject" not in p.parts)
    return paths


def _move(path: Path, dest_dir: Path) -> None:
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / path.name
    if dest.exists():
        dest = dest_dir / f"{path.stem}_{path.parent.name}{path.suffix}"
    shutil.move(str(path), str(dest))


def _cv():
    import cv2
    import numpy as np

    return cv2, np


if __name__ == "__main__":
    raise SystemExit(main())
