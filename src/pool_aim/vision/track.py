"""Follow a clicked patch on later frames with local template matching."""

from __future__ import annotations

MIN_SCORE = 0.55
DEFAULT_PATCH = 48


def pick_labelled_cue(balls, last_xy: tuple[float, float] | None = None):
    """Exactly one labelled cue, else the one nearest last C, else None."""
    import math

    cues = [b for b in balls if getattr(b, "kind", "") == "cue"]
    if not cues:
        return None
    if len(cues) == 1 or last_xy is None:
        return cues[0]
    lx, ly = last_xy
    return min(cues, key=lambda b: math.hypot(b.x - lx, b.y - ly))


def follow_cue_ball(
    balls,
    last_xy: tuple[float, float],
    max_dist: float,
    want_kind: str = "cue",
):
    """Nearest ball to ``last_xy`` that can still be the clicked cue.

    Solids, stripes and the 8 are ignored when the sample was the cue: a green 6
    must not steal the lock, even if it is closer than a missed white ball.
    """
    import math

    lx, ly = last_xy
    forbidden = frozenset({"solid", "stripe", "eight"}) if want_kind in {"cue", "unknown"} else frozenset()
    best = None
    best_d = float(max_dist)
    for ball in balls:
        if getattr(ball, "kind", "") in forbidden:
            continue
        d = math.hypot(ball.x - lx, ball.y - ly)
        if d <= best_d:
            best_d = d
            best = ball
    return best


def nearest_index(points: list[tuple[float, float]], x: float, y: float, max_dist: float) -> int | None:
    """Index of the closest point, or ``None`` if all are farther than ``max_dist``."""
    import math

    best_i: int | None = None
    best_d = float(max_dist)
    for i, (px, py) in enumerate(points):
        d = math.hypot(px - x, py - y)
        if d <= best_d:
            best_d = d
            best_i = i
    return best_i


def match_tracks(
    previous: list[tuple[int, float, float]],
    observed: list[tuple[float, float]],
    max_dist: float,
) -> dict[int, int]:
    """Greedy id → observed-index links for balls that did not jump farther than ``max_dist``."""
    import math

    pairs: list[tuple[float, int, int]] = []
    for pi, (_tid, px, py) in enumerate(previous):
        for oi, (ox, oy) in enumerate(observed):
            d = math.hypot(ox - px, oy - py)
            if d <= max_dist:
                pairs.append((d, pi, oi))
    pairs.sort()
    used_prev: set[int] = set()
    used_obs: set[int] = set()
    linked: dict[int, int] = {}
    for _d, pi, oi in pairs:
        if pi in used_prev or oi in used_obs:
            continue
        used_prev.add(pi)
        used_obs.add(oi)
        linked[previous[pi][0]] = oi
    return linked


def crop_patch(bgr, x: float, y: float, size: int = DEFAULT_PATCH):
    """Return a square BGR crop centred on ``(x, y)``, clamped to the image."""
    _cv2, np = _cv()
    if bgr is None or getattr(bgr, "size", 0) == 0:
        return None
    height, width = bgr.shape[:2]
    size = max(16, int(size))
    half = size // 2
    cx, cy = int(round(x)), int(round(y))
    x0 = min(max(cx - half, 0), max(0, width - size))
    y0 = min(max(cy - half, 0), max(0, height - size))
    x1 = min(width, x0 + size)
    y1 = min(height, y0 + size)
    if x1 - x0 < 12 or y1 - y0 < 12:
        return None
    patch = np.ascontiguousarray(bgr[y0:y1, x0:x1].copy())
    return patch


def find_patch(bgr, patch, last_xy: tuple[float, float], search: float | None = None) -> tuple[float, float, float] | None:
    """Locate ``patch`` near ``last_xy``. Returns centre ``(x, y, score)`` or ``None``."""
    cv2, _np = _cv()
    if bgr is None or patch is None or getattr(bgr, "size", 0) == 0 or getattr(patch, "size", 0) == 0:
        return None
    height, width = bgr.shape[:2]
    ph, pw = patch.shape[:2]
    if ph < 8 or pw < 8 or ph >= height or pw >= width:
        return None
    if search is None:
        search = max(80.0, 0.08 * max(width, height))
    search = max(float(search), float(max(pw, ph)) + 8.0)
    lx, ly = last_xy
    x0 = int(max(0, round(lx) - search))
    y0 = int(max(0, round(ly) - search))
    x1 = int(min(width, round(lx) + search))
    y1 = int(min(height, round(ly) + search))
    if x1 - x0 <= pw or y1 - y0 <= ph:
        roi = bgr
        x0, y0 = 0, 0
    else:
        roi = bgr[y0:y1, x0:x1]
    if roi.shape[0] <= ph or roi.shape[1] <= pw:
        return None
    gray_roi = cv2.cvtColor(roi, cv2.COLOR_BGR2GRAY) if roi.ndim == 3 else roi
    gray_patch = cv2.cvtColor(patch, cv2.COLOR_BGR2GRAY) if patch.ndim == 3 else patch
    if float(gray_patch.std()) < 4.0:
        return None
    result = cv2.matchTemplate(gray_roi, gray_patch, cv2.TM_CCOEFF_NORMED)
    _min_val, max_val, _min_loc, max_loc = cv2.minMaxLoc(result)
    if float(max_val) < MIN_SCORE:
        return None
    cx = x0 + max_loc[0] + pw / 2.0
    cy = y0 + max_loc[1] + ph / 2.0
    return (float(cx), float(cy), float(max_val))


def _cv():
    import cv2
    import numpy as np

    return cv2, np
