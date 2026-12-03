"""Fit the playable rectangle from the six pocket holes.

Felt colour is ignored. Pockets are local dark holes arranged as two rows of
three (or two columns, if the table is portrait) at about a 2:1 aspect.
"""

from __future__ import annotations

import math
from collections.abc import Sequence

from pool_aim.geometry import Point, Rect

# (x, y, radius) in image pixels
Blob = tuple[float, float, float]


def rect_from_pockets(ordered: dict[str, Point]) -> Rect:
    """Inner playable rectangle implied by labelled pocket centres.

    Keys: ``tl tm tr bl bm br``. Returns ``(left, top, right, bottom)``.
    """
    left = (ordered["tl"][0] + ordered["bl"][0]) / 2.0
    right = (ordered["tr"][0] + ordered["br"][0]) / 2.0
    top = (ordered["tl"][1] + ordered["tm"][1] + ordered["tr"][1]) / 3.0
    bottom = (ordered["bl"][1] + ordered["bm"][1] + ordered["br"][1]) / 3.0
    if right < left:
        left, right = right, left
    if bottom < top:
        top, bottom = bottom, top
    return (left, top, right, bottom)


def merge_blobs(blobs: Sequence[Blob], factor: float = 0.75) -> list[Blob]:
    """Drop blobs that sit on top of a larger neighbour."""
    ordered = sorted(blobs, key=lambda b: b[2], reverse=True)
    kept: list[Blob] = []
    for x, y, radius in ordered:
        if any(math.hypot(x - kx, y - ky) < max(radius, kr) * factor for kx, ky, kr in kept):
            continue
        kept.append((x, y, radius))
    return kept


def select_pockets(blobs: Sequence[Blob]) -> dict[str, Point] | None:
    """Choose the six blobs that best match a pool table, or ``None``.

    Looks for the longest pair of parallel rails (three holes each) at about 2:1,
    so avatar circles and HUD dots do not beat the real pockets.
    """
    merged = merge_blobs(blobs)
    if len(merged) < 6:
        return None
    return _pair_rails([(b[0], b[1]) for b in merged])


def detect_table(bgr) -> Rect | None:
    """Return the playable rectangle in image pixels, or ``None`` if the six holes are not clear."""
    cv2, np = _cv()
    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
    blobs = dark_blobs(gray, cv2, np)
    ordered = select_pockets(blobs)
    if ordered is None:
        return None
    rect = rect_from_pockets(ordered)
    left, top, right, bottom = rect
    height, width = gray.shape[:2]
    if right - left < width * 0.25 or bottom - top < height * 0.15:
        return None
    if left < -5 or top < -5 or right > width + 5 or bottom > height + 5:
        return None
    return rect


def dark_blobs(gray, cv2, np) -> list[Blob]:
    """Near-black round holes. Pocket mouths stay dark on every cloth colour."""
    height, width = gray.shape[:2]
    _ok, mask = cv2.threshold(gray, 22, 255, cv2.THRESH_BINARY_INV)
    kernel = np.ones((3, 3), np.uint8)
    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, kernel)
    found, _hier = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    min_r = max(5.0, width * 0.006)
    max_r = width * 0.045
    blobs: list[Blob] = []
    for contour in found:
        area = float(cv2.contourArea(contour))
        if area < 40:
            continue
        peri = float(cv2.arcLength(contour, True))
        if peri <= 1.0:
            continue
        circularity = 4.0 * math.pi * area / (peri * peri)
        if circularity < 0.45:
            continue
        (x, y), radius = cv2.minEnclosingCircle(contour)
        if radius < min_r or radius > max_r:
            continue
        ix, iy = int(round(float(x))), int(round(float(y)))
        if not (0 <= ix < width and 0 <= iy < height):
            continue
        if float(gray[iy, ix]) > 22:
            continue
        blobs.append((float(x), float(y), float(radius)))
    return merge_blobs(blobs, factor=1.35)


def _pair_rails(pts: list[Point]) -> dict[str, Point] | None:
    """Longest convincing pair of 3-hole rails. ``axis`` 1 groups horizontal rails."""
    best: tuple[float, float, tuple[Point, Point, Point], tuple[Point, Point, Point], int] | None = None
    for axis in (1, 0):
        rails = _rails(pts, axis)
        for index, (err, span, rail) in enumerate(rails):
            for err2, span2, rail2 in rails[index + 1 :]:
                long = (span + span2) / 2.0
                if min(span, span2) < 0.8 * max(span, span2):
                    continue
                mean_a = sum(p[axis] for p in rail) / 3.0
                mean_b = sum(p[axis] for p in rail2) / 3.0
                gap = abs(mean_a - mean_b)
                if gap < 1 or not 1.45 <= (long / gap) <= 2.7:
                    continue
                other = 1 - axis
                align = abs(rail[0][other] - rail2[0][other]) / long
                align += abs(rail[2][other] - rail2[2][other]) / long
                if align > 0.12:
                    continue
                score = err + err2 + align
                if best is None or long > best[0] + 8 or (abs(long - best[0]) <= 8 and score < best[1]):
                    best = (long, score, rail, rail2, axis)
    if best is None:
        return None
    _long, _score, rail, rail2, axis = best
    if sum(p[axis] for p in rail) > sum(p[axis] for p in rail2):
        rail, rail2 = rail2, rail
    if axis == 1:
        return {"tl": rail[0], "tm": rail[1], "tr": rail[2], "bl": rail2[0], "bm": rail2[1], "br": rail2[2]}
    # Vertical rails: each triple is top, middle, bottom.
    left, right = rail, rail2
    if left[0][axis] > right[0][axis]:
        left, right = right, left
    top_mid = ((left[0][0] + right[0][0]) / 2.0, (left[0][1] + right[0][1]) / 2.0)
    bot_mid = ((left[2][0] + right[2][0]) / 2.0, (left[2][1] + right[2][1]) / 2.0)
    return {"tl": left[0], "tm": top_mid, "tr": right[0], "bl": left[2], "bm": bot_mid, "br": right[2]}


def _rails(pts: list[Point], axis: int) -> list[tuple[float, float, tuple[Point, Point, Point]]]:
    other = 1 - axis
    if len(pts) < 3:
        return []
    spread = max(p[other] for p in pts) - min(p[other] for p in pts)
    tol = max(6.0, spread * 0.035)
    found: list[tuple[float, float, tuple[Point, Point, Point]]] = []
    seen: list[float] = []
    for seed in pts:
        if any(abs(seed[axis] - prev) <= tol for prev in seen):
            continue
        band = [p for p in pts if abs(p[axis] - seed[axis]) <= tol]
        if len(band) < 3:
            continue
        band.sort(key=lambda p: p[other])
        if len(band) > 16:
            band = [p for p in band if abs(p[axis] - seed[axis]) <= tol * 0.6] or band[:16]
        best_line: tuple[float, float, tuple[Point, Point, Point]] | None = None
        for i in range(len(band)):
            for j in range(i + 1, len(band)):
                for k in range(j + 1, len(band)):
                    tri = (band[i], band[j], band[k])
                    span = tri[2][other] - tri[0][other]
                    if span < 50:
                        continue
                    mid_at = (tri[0][other] + tri[2][other]) / 2.0
                    mid_err = abs(tri[1][other] - mid_at) / span
                    line_px = max(p[axis] for p in tri) - min(p[axis] for p in tri)
                    if mid_err > 0.1 or line_px > max(14.0, span * 0.03):
                        continue
                    err = mid_err + line_px / span
                    if (
                        best_line is None
                        or span > best_line[1] + 4
                        or (abs(span - best_line[1]) <= 4 and err < best_line[0])
                    ):
                        best_line = (err, span, tri)
        if best_line is None:
            continue
        found.append(best_line)
        seen.append(seed[axis])
    return found


def _cv():
    import cv2
    import numpy as np

    return cv2, np
