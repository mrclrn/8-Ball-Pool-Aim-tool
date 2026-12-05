"""Hold out 10% of reviewed crops and print per-class k-NN accuracy."""

from __future__ import annotations

import random
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from pool_aim.vision.catalog import classify_crop, load_bank, reviewed_dir  # noqa: E402


def main() -> int:
    cv2, _np = _cv()
    root = reviewed_dir()
    by_label: dict[str, list] = defaultdict(list)
    for path in sorted(root.rglob("*.png")):
        if "reject" in path.parts:
            continue
        parts = path.relative_to(root).parts
        if not parts:
            continue
        label = parts[0]
        img = cv2.imread(str(path))
        if img is None:
            continue
        by_label[label].append(img)
    if not by_label:
        print(f"no reviewed crops in {root}")
        return 0
    rng = random.Random(0)
    holdout = []
    keep = []
    for label, images in by_label.items():
        rng.shuffle(images)
        n_test = max(1, int(round(len(images) * 0.1))) if len(images) >= 10 else max(0, len(images) // 10)
        holdout.extend((im, label) for im in images[:n_test])
        keep.extend((im, label) for im in images[n_test:])
    import pool_aim.vision.catalog as catalog

    catalog._BANK = [(catalog.feature_vector(im, *_cv()), lab) for im, lab in keep]
    if not holdout:
        print("not enough crops for a 10% hold-out; bank size", len(keep))
        load_bank(force=True)
        return 0
    hits: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    for im, lab in holdout:
        pred, _conf = classify_crop(im)
        hits[lab][1] += 1
        if pred == lab:
            hits[lab][0] += 1
    total_h = total_n = 0
    for lab in sorted(hits):
        h, n = hits[lab]
        total_h += h
        total_n += n
        pct = 100.0 * h / n if n else 0.0
        print(f"{lab:8} {h}/{n}  {pct:.1f}%")
    pct = 100.0 * total_h / total_n if total_n else 0.0
    print(f"{'all':8} {total_h}/{total_n}  {pct:.1f}%")
    load_bank(force=True)
    return 0


def _cv():
    import cv2
    import numpy as np

    return cv2, np


if __name__ == "__main__":
    raise SystemExit(main())
