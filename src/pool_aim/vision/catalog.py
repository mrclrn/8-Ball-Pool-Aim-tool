"""Nearest-neighbour ball labels from reviewed 48×48 crops."""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

_BANK: list[tuple[object, str]] | None = None
_NEG: list[tuple[object, str]] | None = None
_NUM_YES: list[tuple[object, int]] | None = None
_NUM_NO: list[tuple[object, int]] | None = None
_SIZE = 24
_K = 5
_CONF = 0.4
_NUM_K = 3
_NUM_CONF = 0.5
def reviewed_dir() -> Path:
    return Path(__file__).resolve().parents[3] / "dataset" / "reviewed"


def labeled_yes_dir() -> Path:
    return Path(__file__).resolve().parents[3] / "dataset" / "labeled" / "yes"


def labeled_no_dir() -> Path:
    return Path(__file__).resolve().parents[3] / "dataset" / "labeled" / "no"


def answers_path() -> Path:
    return Path(__file__).resolve().parents[3] / "dataset" / "labeled" / "answers.jsonl"


def has_catalog() -> bool:
    """Need more than one class or every ball looks like the only labelled kind (cue)."""
    bank = load_bank()
    labels = {label for _vec, label in bank}
    return len(labels) >= 2


def has_number_catalog() -> bool:
    load_bank()
    labels = {n for _vec, n in (_NUM_YES or [])}
    return len(labels) >= 2


def load_bank(*, force: bool = False):
    global _BANK, _NEG, _NUM_YES, _NUM_NO
    if _BANK is not None and not force:
        return _BANK
    cv2, np = _cv()
    rows = _read_answers()
    skip_kind_no = _all_mode_no_paths(rows)
    bank: list[tuple[object, str]] = []
    bank.extend(_load_tree(reviewed_dir(), cv2, np))
    bank.extend(_load_labeled(labeled_yes_dir(), cv2, np, skip=set()))
    _NEG = _load_labeled(labeled_no_dir(), cv2, np, skip=skip_kind_no)
    _NUM_YES, _NUM_NO = _load_numbers(rows, cv2, np)
    _BANK = bank
    return _BANK


def _read_answers() -> list[dict]:
    path = answers_path()
    if not path.is_file():
        return []
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            rows.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return rows


def _all_mode_no_paths(rows: list[dict]) -> set[Path]:
    skip: set[Path] = set()
    for row in rows:
        if row.get("want") != "all" or row.get("ok"):
            continue
        ball = row.get("ball")
        if not ball:
            continue
        path = Path(ball)
        skip.add(path)
        try:
            skip.add(path.resolve())
        except OSError:
            pass
    return skip


def _load_numbers(rows: list[dict], cv2, np) -> tuple[list, list]:
    yes, no = [], []
    for row in rows:
        number = row.get("number")
        if not isinstance(number, int) or number < 0 or number > 15:
            if row.get("want") == "cue" and row.get("ok"):
                number = 0
            else:
                continue
        ball = row.get("ball")
        if not ball:
            continue
        image = cv2.imread(str(ball))
        if image is None:
            continue
        vec = feature_vector(image, cv2, np)
        correct = row.get("correct_number")
        if row.get("ok"):
            yes.append((vec, number))
        elif isinstance(correct, int) and 0 <= correct <= 15:
            yes.extend((vec, correct) for _ in range(3))
            if correct != number:
                no.append((vec, number))
        elif row.get("want") == "all":
            no.append((vec, number))
    return yes, no


def _load_labeled(root: Path, cv2, np, skip: set) -> list:
    out = []
    if not root.is_dir():
        return out
    resolved = set()
    for path in skip:
        try:
            resolved.add(path.resolve())
        except OSError:
            resolved.add(path)
    for path in sorted(root.rglob("*_ball.png")):
        try:
            if path.resolve() in resolved:
                continue
        except OSError:
            if path in skip:
                continue
        label = path.parent.name
        if label not in {"cue", "eight", "solid", "stripe"}:
            continue
        image = cv2.imread(str(path))
        if image is None:
            continue
        out.append((feature_vector(image, cv2, np), label))
    return out


def _load_tree(root: Path, cv2, np) -> list:
    out = []
    if not root.is_dir():
        return out
    for path in sorted(root.rglob("*.png")):
        if "reject" in path.parts:
            continue
        label = _label_from_path(path, root)
        if label is None:
            continue
        image = cv2.imread(str(path))
        if image is None:
            continue
        out.append((feature_vector(image, cv2, np), label))
    return out


def classify_crop(crop) -> tuple[str, float]:
    """k-NN vote over reviewed crops; below confidence, use the ring classifier."""
    cv2, np = _cv()
    bank = load_bank()
    if not bank:
        return _ring_on_crop(crop), 0.0
    vec = feature_vector(crop, cv2, np)
    dists = sorted((float(np.linalg.norm(vec - other)), label) for other, label in bank)
    top = dists[: min(_K, len(dists))]
    votes = Counter(label for _d, label in top)
    label, n = votes.most_common(1)[0]
    conf = n / len(top)
    if conf < _CONF:
        return _ring_on_crop(crop), conf
    if _NEG:
        yes_d = min((d for d, lab in dists if lab == label), default=1e9)
        no_d = min(
            (float(np.linalg.norm(vec - other)) for other, lab in _NEG if lab == label),
            default=1e9,
        )
        if no_d <= yes_d:
            return _ring_on_crop(crop), conf
    return label, conf


def classify_number(crop, kind: str | None = None) -> tuple[int | None, float]:
    """Distance-weighted k-NN over numbered yes crops.

    Solid/stripe is not locked: reviews were almost all colour twins (2↔10, 6↔14).
    """
    cv2, np = _cv()
    load_bank()
    bank = list(_NUM_YES or [])
    if kind == "cue":
        bank = [(v, n) for v, n in bank if n == 0] or bank
    elif kind == "eight":
        bank = [(v, n) for v, n in bank if n == 8] or bank
    if not bank:
        return None, 0.0
    vec = feature_vector(crop, cv2, np)
    dists = sorted((float(np.linalg.norm(vec - other)), n) for other, n in bank)
    k = min(5, len(dists))
    weights: dict[int, float] = {}
    for dist, number in dists[:k]:
        weights[number] = weights.get(number, 0.0) + 1.0 / (dist + 1e-4)
    if not weights:
        return None, 0.0
    total = sum(weights.values())
    while weights:
        number = max(weights, key=weights.get)
        conf = weights[number] / total
        if conf < 0.28:
            return None, conf
        if _NUM_NO:
            yes_d = min((d for d, lab in dists if lab == number), default=1e9)
            no_d = min(
                (float(np.linalg.norm(vec - other)) for other, lab in _NUM_NO if lab == number),
                default=1e9,
            )
            if no_d <= yes_d:
                del weights[number]
                continue
        return number, conf
    return None, 0.0


def feature_vector(crop, cv2, np):
    small = cv2.resize(crop, (_SIZE, _SIZE), interpolation=cv2.INTER_AREA)
    hsv = cv2.cvtColor(small, cv2.COLOR_BGR2HSV).astype("float32") / 255.0
    yy, xx = np.ogrid[:_SIZE, :_SIZE]
    cx = cy = (_SIZE - 1) / 2.0
    mask = (yy - cy) ** 2 + (xx - cx) ** 2 <= (cx * 0.98) ** 2
    return hsv[mask].reshape(-1)


def _label_from_path(path: Path, root: Path) -> str | None:
    try:
        rel = path.relative_to(root)
    except ValueError:
        return None
    parts = rel.parts
    if not parts:
        return None
    label = parts[0]
    if label in {"cue", "eight", "solid", "stripe", "unknown"}:
        return label
    return None


def _ring_on_crop(crop) -> str:
    from pool_aim.vision.balls import classify_ring

    h, w = crop.shape[:2]
    return classify_ring(crop, w // 2, h // 2, min(w, h) // 2)


def _cv():
    import cv2
    import numpy as np

    return cv2, np
