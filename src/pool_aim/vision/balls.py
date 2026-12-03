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


def classify_fracs(white: float, black: float, sat: float) -> str:
    """Label a ball from the fraction of white, black, and saturated pixels."""
    if black > 0.42 and sat < 0.22 and white < 0.35:
        return "eight"
    if white > 0.55 and sat < 0.18:
        return "cue"
    if white > 0.30 and sat > 0.12:
        return "stripe"
    if sat > 0.22:
        return "solid"
    if white > 0.45:
        return "cue"
    return "unknown"


def detect_balls(bgr, rect: Rect) -> list[Ball]:
    """Circles on the cloth inside ``rect`` (image pixels). Pockets are inset out."""
    cv2, np = _cv()
    left, top, right, bottom = rect
    width = right - left
    height = bottom - top
    if width < 40 or height < 40:
        return []
    pad_x = width * 0.045
    pad_y = height * 0.07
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
        minDist=max(min_r * 2, 8),
        param1=120,
        param2=16,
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
        if any(math.hypot(gx - b.x, gy - b.y) < min_r for b in found):
            continue
        if _cloth_fraction(bgr, gx, gy, int(radius), felt, np) < 0.55:
            continue
        kind = _classify_disk(bgr, gx, gy, int(radius), cv2)
        if kind == "unknown":
            continue
        found.append(Ball(float(gx), float(gy), float(radius), kind))
    cue = _white_cue(bgr, rect, cv2, np)
    if cue is not None:
        # A red "no shot" badge breaks the circle fit. Keep the white disk, drop false cues.
        found = [
            ball
            for ball in found
            if ball.kind != "cue" or math.hypot(ball.x - cue.x, ball.y - cue.y) < max(cue.r, ball.r) * 1.4
        ]
        if not any(ball.kind == "cue" for ball in found):
            found.append(cue)
    return _one_cue(found)


def _white_cue(bgr, rect: Rect, cv2, np) -> Ball | None:
    """The cue is the round white disk. A red badge on it still leaves that disk."""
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
        if _classify_disk(bgr, int(x), int(y), int(radius), cv2) != "cue":
            continue
        if area > best_area:
            best_area = area
            best = Ball(float(x), float(y), float(radius), "cue")
    return best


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


def _one_cue(balls: list[Ball]) -> list[Ball]:
    cues = [b for b in balls if b.kind == "cue"]
    if len(cues) <= 1:
        return balls
    keep = max(cues, key=lambda b: b.r)
    return [b for b in balls if b.kind != "cue" or b is keep]


def _classify_disk(bgr, cx: int, cy: int, radius: int, cv2) -> str:
    np = _np()
    r = max(3, int(radius * 0.55))
    y0, y1 = max(0, cy - r), min(bgr.shape[0], cy + r)
    x0, x1 = max(0, cx - r), min(bgr.shape[1], cx + r)
    patch = bgr[y0:y1, x0:x1]
    if patch.size == 0:
        return "unknown"
    hsv = cv2.cvtColor(patch, cv2.COLOR_BGR2HSV)
    yy, xx = np.ogrid[: patch.shape[0], : patch.shape[1]]
    mask = (yy - (cy - y0)) ** 2 + (xx - (cx - x0)) ** 2 <= r * r
    if int(mask.sum()) < 8:
        return "unknown"
    sat = hsv[:, :, 1][mask].astype("float32")
    val = hsv[:, :, 2][mask].astype("float32")
    white = float(((sat < 45) & (val > 170)).mean())
    black = float((val < 55).mean())
    saturated = float(((sat > 70) & (val > 60)).mean())
    return classify_fracs(white, black, saturated)


def _cv():
    import cv2
    import numpy as np

    return cv2, np


def _np():
    import numpy as np

    return np
