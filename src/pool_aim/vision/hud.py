"""Read solids / stripes / open from the ball icons under a player name."""

from __future__ import annotations

from pool_aim.geometry import Rect
from pool_aim.vision.balls import classify_fracs


def group_from_kinds(kinds: list[str]) -> str:
    """Majority of ball icons. A strip that is still mostly empty sockets stays ``open``."""
    solids = kinds.count("solid")
    stripes = kinds.count("stripe")
    sockets = kinds.count("empty") + kinds.count("eight")
    colored = solids + stripes
    if colored < 2 or sockets >= colored:
        return "open"
    if solids >= 2 and solids >= stripes * 2:
        return "solids"
    if stripes >= 2 and stripes >= solids * 2:
        return "stripes"
    return "open"


def read_group(bgr, rect: Rect, side: str = "left") -> str:
    """Classify the ball strip above the table on ``side`` (``left`` or ``right``)."""
    return group_from_kinds(icon_kinds(bgr, rect, side))


def icon_kinds(bgr, rect: Rect, side: str = "left") -> list[str]:
    cv2, _ = _cv()
    left, top, right, bottom = rect
    width = right - left
    height = bottom - top
    if width < 40 or height < 40:
        return []
    band_h = height * 0.28
    y1 = int(max(0, top - height * 0.02))
    y0 = int(max(0, top - band_h))
    if side == "right":
        x0, x1 = int(right - width * 0.48), int(min(bgr.shape[1], right + width * 0.05))
    else:
        x0, x1 = int(max(0, left - width * 0.05)), int(left + width * 0.48)
    if y1 - y0 < 8 or x1 - x0 < 8:
        return []
    roi = bgr[y0:y1, x0:x1]
    if roi.size == 0:
        return []
    gray = cv2.cvtColor(roi, cv2.COLOR_BGR2GRAY)
    gray = cv2.medianBlur(gray, 3)
    min_r = max(4, int(width * 0.008))
    max_r = max(min_r + 1, int(width * 0.028))
    circles = cv2.HoughCircles(
        gray,
        cv2.HOUGH_GRADIENT,
        dp=1.2,
        minDist=max(min_r * 2, 6),
        param1=80,
        param2=12,
        minRadius=min_r,
        maxRadius=max_r,
    )
    if circles is None:
        return []
    icons: list[tuple[float, float, float]] = []
    for cx, cy, radius in circles[0]:
        if radius > width * 0.02:
            continue
        if any((cx - px) ** 2 + (cy - py) ** 2 < (min_r * 1.2) ** 2 for px, py, _pr in icons):
            continue
        icons.append((float(cx), float(cy), float(radius)))
    if len(icons) < 2:
        return []
    # The ball strip is one horizontal row. Keep the row with the most icons.
    ys = [p[1] for p in icons]
    tol = max(4.0, (max(ys) - min(ys) + 1) * 0.18)
    best_row: list[tuple[float, float, float]] = []
    for _x, y, _r in icons:
        row = [p for p in icons if abs(p[1] - y) <= tol]
        if len(row) > len(best_row):
            best_row = row
    kinds: list[str] = []
    for cx, cy, radius in best_row:
        kind = _icon_kind(roi, int(cx), int(cy), int(radius), cv2)
        if kind not in {"empty", "unknown"}:
            kinds.append(kind)
    return kinds


def _icon_kind(roi, cx: int, cy: int, radius: int, cv2) -> str:
    r = max(3, radius)
    y0, y1 = max(0, cy - r), min(roi.shape[0], cy + r)
    x0, x1 = max(0, cx - r), min(roi.shape[1], cx + r)
    patch = roi[y0:y1, x0:x1]
    if patch.size == 0:
        return "unknown"
    hsv = cv2.cvtColor(patch, cv2.COLOR_BGR2HSV)
    sat = hsv[:, :, 1].astype("float32")
    val = hsv[:, :, 2].astype("float32")
    if float(sat.mean()) < 40 and float(val.std()) < 30 and float(((sat > 70) & (val > 60)).mean()) < 0.08:
        return "empty"
    white = float(((sat < 45) & (val > 170)).mean())
    black = float((val < 55).mean())
    saturated = float(((sat > 70) & (val > 60)).mean())
    return classify_fracs(white, black, saturated)


def _cv():
    import cv2
    import numpy as np

    return cv2, np
