"""Map a labelled ball to cue / 1–15 from its colour (8 Ball Pool palette)."""

from __future__ import annotations

# OpenCV hue 0–179. Solids 1–7, stripes 9–15 share these colours.
_COLORS = (
    (1, 22.0),   # yellow
    (5, 14.0),   # orange
    (3, 2.0),    # red
    (7, 7.0),    # maroon
    (6, 58.0),   # green
    (2, 108.0),  # blue
    (4, 140.0),  # purple
)


def ball_number(kind: str, bgr, cx: int, cy: int, radius: int) -> int | None:
    """cue=0, solids 1–7, eight=8, stripes 9–15, or None."""
    if kind == "cue":
        return 0
    if kind == "eight":
        return 8
    if kind not in {"solid", "stripe"}:
        return None
    hue, val = _ring_hue(bgr, cx, cy, radius)
    if hue is None:
        return None
    color = _nearest_color(hue, val)
    return color if kind == "solid" else color + 8


def _ring_hue(bgr, cx, cy, radius):
    import cv2
    import numpy as np

    r = max(4, int(radius))
    y0, y1 = max(0, cy - r), min(bgr.shape[0], cy + r)
    x0, x1 = max(0, cx - r), min(bgr.shape[1], cx + r)
    patch = bgr[y0:y1, x0:x1]
    if patch.size == 0:
        return None, None
    hsv = cv2.cvtColor(patch, cv2.COLOR_BGR2HSV)
    yy, xx = np.ogrid[: patch.shape[0], : patch.shape[1]]
    dy = yy - (cy - y0)
    dx = xx - (cx - x0)
    dist2 = dy * dy + dx * dx
    ring = (dist2 >= (0.48 * r) ** 2) & (dist2 <= (0.82 * r) ** 2)
    sat = hsv[:, :, 1].astype("float32")
    val = hsv[:, :, 2].astype("float32")
    hue = hsv[:, :, 0].astype("float32")
    color = ring & (sat > 55) & (val > 45)
    if int(color.sum()) < 8:
        return None, None
    # Circular mean of hue.
    ang = hue[color] * (np.pi / 90.0)
    mean = (np.arctan2(np.sin(ang).mean(), np.cos(ang).mean()) * 90.0 / np.pi) % 180.0
    return float(mean), float(val[color].mean())


def _nearest_color(hue: float, val: float) -> int:
    if val < 85 and min(_hue_dist(hue, 3.0), _hue_dist(hue, 8.0)) < 12:
        return 7
    best, best_d = 1, 1e9
    for number, proto in _COLORS:
        d = _hue_dist(hue, proto)
        if d < best_d:
            best, best_d = number, d
    return best


def _hue_dist(a: float, b: float) -> float:
    d = abs(a - b) % 180.0
    return min(d, 180.0 - d)


# Number, colour, and solid vs stripe — 8 Ball Pool set.
BALL_LEGEND = {
    0: ("cue", "white", "cue"),
    1: ("1", "yellow", "solid"),
    2: ("2", "blue", "solid"),
    3: ("3", "red", "solid"),
    4: ("4", "purple", "solid"),
    5: ("5", "orange", "solid"),
    6: ("6", "green", "solid"),
    7: ("7", "maroon", "solid"),
    8: ("8", "black", "eight"),
    9: ("9", "yellow", "stripe"),
    10: ("10", "blue", "stripe"),
    11: ("11", "red", "stripe"),
    12: ("12", "purple", "stripe"),
    13: ("13", "orange", "stripe"),
    14: ("14", "green", "stripe"),
    15: ("15", "maroon", "stripe"),
}


def describe_ball(number: int | None, kind: str | None = None) -> str:
    """Human label, e.g. '5 orange solid' or 'cue white'."""
    if number in BALL_LEGEND:
        ident, color, style = BALL_LEGEND[number]
        if style in {"cue", "eight"}:
            return f"{ident}  {color}"
        return f"{ident}  {color} {style}"
    if kind:
        return kind
    return "unknown"


def kind_from_number(number: int) -> str:
    if number == 0:
        return "cue"
    if number == 8:
        return "eight"
    if number >= 9:
        return "stripe"
    return "solid"


def ball_choices() -> list[tuple[int | None, str]]:
    """Dropdown entries: cue, 1–15, then not-a-ball."""
    return [(n, describe_ball(n)) for n in range(16)] + [(None, "not a ball / extra in circle")]


# Prototype hues for drawing / tests (OpenCV 0–179).
ID_HUE = {
    1: 22,
    2: 108,
    3: 2,
    4: 140,
    5: 14,
    6: 58,
    7: 7,
    9: 22,
    10: 108,
    11: 2,
    12: 140,
    13: 14,
    14: 58,
    15: 7,
}


def swatch_bgr(number: int | None) -> tuple[int, int, int]:
    """BGR chip for the legend bar."""
    if number == 0:
        return (228, 228, 232)
    if number == 8:
        return (18, 18, 18)
    if number not in ID_HUE:
        return (180, 180, 180)
    import cv2
    import numpy as np

    val = 110 if number in {7, 15} else 200
    hsv = np.uint8([[[ID_HUE[number], 210, val]]])
    b, g, r = (int(v) for v in cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR)[0, 0])
    return (b, g, r)


def paint_id_ball(bgr, cx: int, cy: int, radius: int, number: int) -> None:
    """Draw a cue / 1–15 disk for tests and contact-sheet fillers."""
    import cv2
    import numpy as np

    if number == 0:
        color = (232, 232, 228)
        cv2.circle(bgr, (cx, cy), radius, color, -1)
        return
    if number == 8:
        cv2.circle(bgr, (cx, cy), radius, (18, 18, 18), -1)
        cv2.circle(bgr, (cx, cy), max(3, radius // 3), (230, 230, 230), -1)
        return
    hue = ID_HUE.get(number, 22)
    hsv = np.uint8([[[hue, 210, 200 if number != 7 else 110]]])
    bgr_color = tuple(int(v) for v in cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR)[0, 0])
    cv2.circle(bgr, (cx, cy), radius, bgr_color, -1)
    cv2.circle(bgr, (cx, cy), max(3, radius // 3), (240, 240, 240), -1)
    if number >= 9:
        cv2.ellipse(bgr, (cx, cy), (radius, max(4, radius // 3)), 0, 0, 360, (240, 240, 240), -1)
