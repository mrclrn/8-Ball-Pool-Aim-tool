"""Find balls on the cloth and label cue / eight / solid / stripe."""

from __future__ import annotations

import math
from dataclasses import dataclass

from pool_aim.geometry import Rect


@dataclass(frozen=True)
class Ball:
    x: float
    y: float
    r: float
    kind: str
    number: int | None = None


def classify_fracs(white: float, black: float, sat: float, mean_sat: float | None = None) -> str:
    """Label a ball from ring white / black / saturated fractions (not the number circle)."""
    if black > 0.42 and sat < 0.22 and white < 0.35:
        return "eight"
    if white > 0.70 and sat < 0.10:
        return "cue"
    # JPEG cue balls pick up felt tint on the rim; mean saturation stays low.
    if mean_sat is not None and mean_sat < 62 and white > 0.40 and black < 0.2:
        return "cue"
    if white > 0.22 and sat > 0.12:
        return "stripe"
    if sat > 0.22:
        return "solid"
    if white > 0.55 and sat < 0.18:
        return "cue"
    return "unknown"


def detect_cue(bgr, rect: Rect) -> Ball | None:
    """The white cue ball inside ``rect`` (image pixels), or ``None``."""
    cues = [b for b in detect_balls(bgr, rect) if b.kind == "cue"]
    if cues:
        return max(cues, key=lambda b: b.r)
    cv2, np = _cv()
    return _white_cue(bgr, rect, cv2, np)


def detect_balls(
    bgr,
    rect: Rect,
    *,
    inject_white_cue: bool = False,
    keep_unknown: bool = False,
) -> list[Ball]:
    """Circles on the cloth inside ``rect`` (image pixels). Pockets are inset out."""
    cv2, np = _cv()
    left, top, right, bottom = rect
    width = right - left
    height = bottom - top
    if width < 40 or height < 40:
        return []
    pad_x = width * 0.012
    pad_y = height * 0.02
    x0, y0 = int(left + pad_x), int(top + pad_y)
    x1, y1 = int(right - pad_x), int(bottom - pad_y)
    if x1 - x0 < 20 or y1 - y0 < 20:
        return []
    roi = bgr[max(0, y0) : max(0, y1), max(0, x0) : max(0, x1)]
    if roi.size == 0:
        return []
    gray = cv2.cvtColor(roi, cv2.COLOR_BGR2GRAY)
    gray = cv2.GaussianBlur(gray, (5, 5), 0)
    felt = np.median(roi.reshape(-1, 3), axis=0).astype("float32")
    min_r = max(6, int(width * 0.011))
    max_r = max(min_r + 2, int(width * 0.028))
    circles = cv2.HoughCircles(
        gray,
        cv2.HOUGH_GRADIENT,
        dp=1.2,
        minDist=max(min_r * 3.1, 16),
        param1=120,
        param2=20,
        minRadius=min_r,
        maxRadius=max_r,
    )
    found: list[Ball] = []
    if circles is None:
        return found
    for cx, cy, radius in np.round(circles[0]).astype(int):
        gx, gy = x0 + int(cx), y0 + int(cy)
        if not (left + pad_x <= gx <= right - pad_x and top + pad_y <= gy <= bottom - pad_y):
            continue
        if _overlaps(found, gx, gy, float(radius)):
            continue
        if _cloth_fraction(bgr, gx, gy, int(radius), felt, np) < 0.62:
            continue
        kind, number = identify_ball(bgr, gx, gy, int(radius))
        if kind == "unknown" and not keep_unknown:
            continue
        if kind == "eight" and not _eight_has_number(bgr, gx, gy, int(radius), cv2, np):
            continue
        if kind not in {"cue", "eight", "unknown"}:
            _white, _black, _sat, _side, mean_sat = _ring_stats(bgr, gx, gy, int(radius), cv2, np)
            if mean_sat is not None and mean_sat < 38:
                continue
        found.append(Ball(float(gx), float(gy), float(radius), kind, number))
    _ = inject_white_cue
    return _one_cue_and_eight(found, bgr, cv2, np)


def is_break_rack(bgr, rect: Rect) -> bool:
    """True when object balls are still packed in the starting triangle."""
    circles = _packed_circles(bgr, rect)
    if len(circles) < 12:
        return False
    radii = sorted(c[2] for c in circles)
    radius = radii[len(radii) // 2]
    diam = max(8.0, 2.0 * radius)
    best = 0
    pack: list[tuple[float, float, float]] = []
    for cx, cy, cr in circles:
        nearby = [
            other
            for other in circles
            if math.hypot(cx - other[0], cy - other[1]) <= 3.2 * diam
        ]
        if len(nearby) > best:
            best = len(nearby)
            pack = nearby
    if best < 12:
        return False
    xs = [p[0] for p in pack]
    ys = [p[1] for p in pack]
    width_d = (max(xs) - min(xs)) / diam
    height_d = (max(ys) - min(ys)) / diam
    return 2.0 <= height_d <= 4.5 and width_d <= 6.5


def _packed_circles(bgr, rect: Rect) -> list[tuple[float, float, float]]:
    """Hough centres allowed to sit a diameter apart (the break triangle)."""
    cv2, np = _cv()
    left, top, right, bottom = rect
    width = right - left
    height = bottom - top
    if width < 40 or height < 40:
        return []
    pad_x = width * 0.012
    pad_y = height * 0.02
    x0, y0 = int(left + pad_x), int(top + pad_y)
    x1, y1 = int(right - pad_x), int(bottom - pad_y)
    if x1 - x0 < 20 or y1 - y0 < 20:
        return []
    roi = bgr[max(0, y0) : max(0, y1), max(0, x0) : max(0, x1)]
    if roi.size == 0:
        return []
    gray = cv2.cvtColor(roi, cv2.COLOR_BGR2GRAY)
    gray = cv2.GaussianBlur(gray, (5, 5), 0)
    felt = np.median(roi.reshape(-1, 3), axis=0).astype("float32")
    min_r = max(6, int(width * 0.011))
    max_r = max(min_r + 2, int(width * 0.028))
    circles = cv2.HoughCircles(
        gray,
        cv2.HOUGH_GRADIENT,
        dp=1.2,
        minDist=max(min_r * 1.55, 10),
        param1=120,
        param2=18,
        minRadius=min_r,
        maxRadius=max_r,
    )
    if circles is None:
        return []
    found: list[tuple[float, float, float]] = []
    for cx, cy, radius in np.round(circles[0]).astype(int):
        gx, gy = x0 + int(cx), y0 + int(cy)
        if not (left + pad_x <= gx <= right - pad_x and top + pad_y <= gy <= bottom - pad_y):
            continue
        if _cloth_fraction(bgr, gx, gy, int(radius), felt, np) < 0.62:
            continue
        found.append((float(gx), float(gy), float(radius)))
    return found


def _overlaps(found: list[Ball], gx: float, gy: float, radius: float) -> bool:
    """True if this circle sits on top of a ball we already kept (stripe band vs body)."""
    for ball in found:
        limit = max(radius, ball.r) * 1.35
        if math.hypot(gx - ball.x, gy - ball.y) < limit:
            return True
    return False


def fit_to_hud(balls: list[Ball], expected_solids: int, expected_stripes: int, bgr=None) -> list[Ball]:
    """Keep cue/8, then keep the best-scoring stripes/solids to match the HUD counts."""
    if expected_solids + expected_stripes <= 0:
        return balls
    cues = [b for b in balls if b.kind == "cue"]
    eights = [b for b in balls if b.kind == "eight"]
    others = [b for b in balls if b.kind not in {"cue", "eight"}]
    if not others:
        return balls
    scored = []
    for ball in others:
        score = 0.0
        if bgr is not None:
            score = stripe_score(bgr, int(ball.x), int(ball.y), int(ball.r))
        elif ball.kind == "stripe":
            score = 1.0
        scored.append((score, ball))
    scored.sort(key=lambda item: item[0], reverse=True)
    n_stripe = min(expected_stripes, len(scored))
    relabeled: list[Ball] = []
    for i, (_score, ball) in enumerate(scored):
        kind = "stripe" if i < n_stripe else "solid"
        number = ball.number
        if bgr is not None:
            number = _number_for_kind(bgr, int(ball.x), int(ball.y), int(ball.r), kind)
        elif number is not None and kind != ball.kind and 1 <= number <= 15:
            number = number + 8 if kind == "stripe" and number <= 7 else (
                number - 8 if kind == "solid" and number >= 9 else number
            )
        relabeled.append(Ball(ball.x, ball.y, ball.r, kind, number))
    return cues + eights + relabeled


def stripe_score(bgr, cx: int, cy: int, radius: int) -> float:
    """How much the ring looks like a coloured band with white sides."""
    cv2, np = _cv()
    white, _black, sat, side_white, _mean = _ring_stats(bgr, cx, cy, radius, cv2, np)
    if white is None:
        return 0.0
    return float(white) * float(sat) + 0.6 * float(side_white)


def _white_cue(bgr, rect: Rect, cv2, np) -> Ball | None:
    """Largest round white disk whose outer ring still looks like the cue."""
    hsv = cv2.cvtColor(bgr, cv2.COLOR_BGR2HSV)
    left, top, right, bottom = rect
    width, height = right - left, bottom - top
    if width < 40 or height < 40:
        return None
    white = ((hsv[:, :, 1] < 80) & (hsv[:, :, 2] > 165)).astype(np.uint8) * 255
    keep = np.zeros_like(white)
    pad_x, pad_y = int(width * 0.02), int(height * 0.04)
    y0, y1 = int(top + pad_y), int(bottom - pad_y)
    x0, x1 = int(left + pad_x), int(right - pad_x)
    if y1 <= y0 or x1 <= x0:
        return None
    keep[y0:y1, x0:x1] = 255
    white = cv2.bitwise_and(white, keep)
    white = cv2.morphologyEx(white, cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8))
    contours, _hier = cv2.findContours(white, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    best: Ball | None = None
    best_area = 0.0
    for contour in contours:
        area = float(cv2.contourArea(contour))
        if area < 80:
            continue
        (x, y), radius = cv2.minEnclosingCircle(contour)
        if radius < 7.0 or radius > width * 0.045:
            continue
        peri = float(cv2.arcLength(contour, True)) or 1.0
        circularity = 4.0 * math.pi * area / (peri * peri)
        fill = area / (math.pi * radius * radius)
        if circularity < 0.55 or fill < 0.55:
            continue
        if classify_ring(bgr, int(x), int(y), int(radius)) != "cue":
            continue
        if area > best_area:
            best_area = area
            best = Ball(float(x), float(y), float(radius), "cue", 0)
    return best


def _eight_has_number(bgr, cx: int, cy: int, radius: int, cv2, np) -> bool:
    """Real 8-balls have a pale number patch; black felt holes do not."""
    r = max(4, int(radius * 0.45))
    y0, y1 = max(0, cy - r), min(bgr.shape[0], cy + r)
    x0, x1 = max(0, cx - r), min(bgr.shape[1], cx + r)
    patch = bgr[y0:y1, x0:x1]
    if patch.size == 0:
        return False
    hsv = cv2.cvtColor(patch, cv2.COLOR_BGR2HSV)
    yy, xx = np.ogrid[: patch.shape[0], : patch.shape[1]]
    mask = (yy - (cy - y0)) ** 2 + (xx - (cx - x0)) ** 2 <= r * r
    if int(mask.sum()) < 6:
        return False
    sat = hsv[:, :, 1][mask].astype("float32")
    val = hsv[:, :, 2][mask].astype("float32")
    return float(((sat < 70) & (val > 130)).mean()) >= 0.10


def _cloth_fraction(bgr, cx: int, cy: int, radius: int, felt, np) -> float:
    """How much of the disk is not the cloth. Aim-lines and empty felt score low."""
    r = max(3, int(radius * 0.75))
    y0, y1 = max(0, cy - r), min(bgr.shape[0], cy + r)
    x0, x1 = max(0, cx - r), min(bgr.shape[1], cx + r)
    patch = bgr[y0:y1, x0:x1]
    if patch.size == 0:
        return 0.0
    yy, xx = np.ogrid[: patch.shape[0], : patch.shape[1]]
    mask = (yy - (cy - y0)) ** 2 + (xx - (cx - x0)) ** 2 <= r * r
    if int(mask.sum()) < 8:
        return 0.0
    dist = np.linalg.norm(patch.astype("float32") - felt, axis=2)
    return float((dist[mask] > 28).mean())


def identify_ball(bgr, cx: int, cy: int, radius: int) -> tuple[str, int | None]:
    """Kind plus cue/1–15 from review k-NN, then ring + hue."""
    from pool_aim.vision.numbers import ball_number

    ring = classify_ring(bgr, cx, cy, radius)
    crop = crop_ball(bgr, cx, cy, radius)
    kind = ring
    try:
        from pool_aim.vision.catalog import (
            classify_crop,
            classify_number,
            has_catalog,
            has_number_catalog,
        )

        if has_catalog() and crop is not None:
            label, conf = classify_crop(crop)
            if conf >= 0.4:
                if not (label == "cue" and ring not in {"cue", "unknown"}):
                    kind = label
        if has_number_catalog() and crop is not None:
            family = ring if ring in {"cue", "eight"} else None
            number, conf = classify_number(crop, kind=family)
            if number is not None and conf >= 0.5:
                if ring == "cue" and number != 0:
                    return "cue", 0
                number = _apply_stripe_twin(bgr, cx, cy, radius, number)
                return _kind_from_number(number), number
    except ImportError:
        pass
    number = ball_number(kind, bgr, cx, cy, radius)
    if number is not None:
        number = _apply_stripe_twin(bgr, cx, cy, radius, number)
        kind = _kind_from_number(number)
    return kind, number


def classify_disk(bgr, cx: int, cy: int, radius: int) -> str:
    """Label a ball from the outer ring, skipping the white number circle."""
    kind, _number = identify_ball(bgr, cx, cy, radius)
    return kind


def _number_for_kind(bgr, cx: int, cy: int, radius: int, kind: str) -> int | None:
    from pool_aim.vision.numbers import ball_number

    crop = crop_ball(bgr, cx, cy, radius)
    try:
        from pool_aim.vision.catalog import classify_number, has_number_catalog

        if has_number_catalog() and crop is not None:
            family = kind if kind in {"cue", "eight"} else None
            number, conf = classify_number(crop, kind=family)
            if number is not None and conf >= 0.5:
                return _apply_stripe_twin(bgr, cx, cy, radius, number)
    except ImportError:
        pass
    return ball_number(kind, bgr, cx, cy, radius)


def _one_cue_and_eight(found: list[Ball], bgr=None, cv2=None, np=None) -> list[Ball]:
    """Shot logic needs one cue and at most one 8; extra hits are felt holes."""
    cues = [b for b in found if b.kind == "cue"]
    eights = [b for b in found if b.kind == "eight"]
    others = [b for b in found if b.kind not in {"cue", "eight"}]
    if len(cues) > 1:
        if bgr is not None and cv2 is not None and np is not None:
            cues = [max(cues, key=lambda b: _cue_whiteness(bgr, b, cv2, np))]
        else:
            cues = [max(cues, key=lambda b: b.r)]
    if len(eights) > 1:
        eights = [max(eights, key=lambda b: b.r)]
    return others + cues + eights


def _cue_whiteness(bgr, ball: Ball, cv2, np) -> float:
    white, _black, _sat, _side, mean_sat = _ring_stats(
        bgr, int(ball.x), int(ball.y), int(ball.r), cv2, np
    )
    if white is None:
        return 0.0
    return float(white) - 0.01 * float(mean_sat or 0.0)


def _apply_stripe_twin(bgr, cx: int, cy: int, radius: int, number: int) -> int:
    """Flip only when the white band is clearly stripe or clearly solid.

    Labeled crops: solids p75≈0.04 (orange 5 a bit higher), stripes p25≈0.24.
    """
    if number in {0, 8} or not (1 <= number <= 15):
        return number
    score = stripe_score(bgr, cx, cy, radius)
    if 1 <= number <= 7 and score >= 0.24:
        return number + 8
    if 9 <= number <= 15 and score < 0.05:
        return number - 8
    return number


def _kind_from_number(number: int) -> str:
    if number == 0:
        return "cue"
    if number == 8:
        return "eight"
    if number >= 9:
        return "stripe"
    return "solid"


def classify_ring(bgr, cx: int, cy: int, radius: int) -> str:
    """Ring outside the number circle: cue is white, solids are colour, stripes mix both."""
    cv2, np = _cv()
    white, black, sat, side_white, mean_sat = _ring_stats(bgr, cx, cy, radius, cv2, np)
    if white is None:
        return "unknown"
    label = classify_fracs(white, black, sat, mean_sat)
    # A real stripe has a white band on the equator, not just a white number.
    if label == "solid" and side_white > 0.32 and white > 0.16:
        return "stripe"
    if label == "stripe" and side_white < 0.18 and white < 0.28:
        return "solid"
    return label


def crop_ball(bgr, cx: float, cy: float, radius: float, size: int = 48):
    """Square crop centred on a ball, circular-masked onto black."""
    cv2, np = _cv()
    r = max(4, int(round(radius * 1.15)))
    x0, y0 = int(round(cx)) - r, int(round(cy)) - r
    x1, y1 = int(round(cx)) + r, int(round(cy)) + r
    h, w = bgr.shape[:2]
    crop = np.zeros((y1 - y0, x1 - x0, 3), dtype=np.uint8)
    iy0, iy1 = max(0, y0), min(h, y1)
    ix0, ix1 = max(0, x0), min(w, x1)
    if iy1 <= iy0 or ix1 <= ix0:
        return None
    crop[iy0 - y0 : iy1 - y0, ix0 - x0 : ix1 - x0] = bgr[iy0:iy1, ix0:ix1]
    yy, xx = np.ogrid[: crop.shape[0], : crop.shape[1]]
    mask = (yy - (cy - y0)) ** 2 + (xx - (cx - x0)) ** 2 <= r * r
    crop = crop.copy()
    crop[~mask] = 0
    return cv2.resize(crop, (size, size), interpolation=cv2.INTER_AREA)


def _ring_stats(bgr, cx, cy, radius, cv2, np):
    r = max(4, int(radius))
    y0, y1 = max(0, cy - r), min(bgr.shape[0], cy + r)
    x0, x1 = max(0, cx - r), min(bgr.shape[1], cx + r)
    patch = bgr[y0:y1, x0:x1]
    if patch.size == 0:
        return None, None, None, None, None
    hsv = cv2.cvtColor(patch, cv2.COLOR_BGR2HSV)
    yy, xx = np.ogrid[: patch.shape[0], : patch.shape[1]]
    dy = yy - (cy - y0)
    dx = xx - (cx - x0)
    dist2 = dy * dy + dx * dx
    inner, outer = (0.48 * r) ** 2, (0.82 * r) ** 2
    ring = (dist2 >= inner) & (dist2 <= outer)
    if int(ring.sum()) < 8:
        return None, None, None, None, None
    sat = hsv[:, :, 1][ring].astype("float32")
    val = hsv[:, :, 2][ring].astype("float32")
    white = float(((sat < 45) & (val > 170)).mean())
    black = float((val < 55).mean())
    saturated = float(((sat > 70) & (val > 60)).mean())
    mean_sat = float(sat.mean())
    # White on the left/right of the ring (stripe equator) vs top/bottom.
    side = ring & (np.abs(dx) >= np.abs(dy))
    side_white = 0.0
    if int(side.sum()) >= 6:
        side_sat = hsv[:, :, 1][side].astype("float32")
        side_val = hsv[:, :, 2][side].astype("float32")
        side_white = float(((side_sat < 45) & (side_val > 170)).mean())
    return white, black, saturated, side_white, mean_sat


def _cv():
    import cv2
    import numpy as np

    return cv2, np


def _np():
    import numpy as np

    return np
