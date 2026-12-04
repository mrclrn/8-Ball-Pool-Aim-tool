"""Read remaining solids / stripes from the sockets under each player name."""

from __future__ import annotations

from dataclasses import dataclass

from pool_aim.geometry import Rect
from pool_aim.vision.balls import classify_fracs


@dataclass(frozen=True)
class HudStrip:
    kinds: list[str]
    solids: int
    stripes: int
    remaining: int


@dataclass(frozen=True)
class Hud:
    left: HudStrip
    right: HudStrip
    group: str
    remaining: int
    expected_solids: int
    expected_stripes: int


def group_from_kinds(kinds: list[str]) -> str:
    """Majority of *filled* remaining-ball icons. All-empty is still ``open``."""
    solids = kinds.count("solid")
    stripes = kinds.count("stripe")
    if solids + stripes == 0:
        return "open"
    if solids >= stripes * 2 and solids >= 1:
        return "solids"
    if stripes >= solids * 2 and stripes >= 1:
        return "stripes"
    if solids > stripes:
        return "solids"
    if stripes > solids:
        return "stripes"
    return "open"


def read_group(bgr, rect: Rect, side: str = "left") -> str:
    """Player group from the remaining-ball strip on ``side``."""
    return read_hud(bgr, rect, side).group


def read_hud(bgr, rect: Rect, side: str = "left") -> Hud:
    """Both remaining-ball strips, plus the player's group and how many they have left."""
    letterbox = _is_letterboxed(bgr, rect)
    y = None if letterbox else _hud_icon_row(bgr, rect)
    left = _read_strip(bgr, rect, "left", y, letterbox)
    right = _read_strip(bgr, rect, "right", y, letterbox)
    player = right if side == "right" else left
    opponent = left if side == "right" else right
    group, remaining = _player_group(player, opponent)
    return Hud(
        left=left,
        right=right,
        group=group,
        remaining=remaining,
        expected_solids=left.solids + right.solids,
        expected_stripes=left.stripes + right.stripes,
    )


def icon_kinds(bgr, rect: Rect, side: str = "left") -> list[str]:
    return _read_strip(bgr, rect, side).kinds


def _player_group(player: HudStrip, opponent: HudStrip) -> tuple[str, int]:
    if player.remaining + opponent.remaining == 0:
        return "open", 0
    if player.remaining == 0:
        other = group_from_kinds(opponent.kinds)
        if other == "solids":
            return "stripes", 0
        if other == "stripes":
            return "solids", 0
        return "open", 0
    return group_from_kinds(player.kinds), player.remaining


def _read_strip(bgr, rect: Rect, side: str, y: int | None = None, letterbox: bool | None = None) -> HudStrip:
    cv2, np = _cv()
    if letterbox is None:
        letterbox = _is_letterboxed(bgr, rect)
    icons = _filled_icons(bgr, rect, side, np, y, letterbox)
    kind_fn = _hud_kind_equator if letterbox else _hud_kind
    kinds = [kind_fn(bgr, int(cx), int(cy), int(r), cv2) for cx, cy, r in icons]
    kinds = [k for k in kinds if k in {"solid", "stripe"}]
    solids = kinds.count("solid")
    stripes = kinds.count("stripe")
    return HudStrip(kinds, solids, stripes, solids + stripes)


def _strip_x_range(rect: Rect, side: str, img_w: int) -> tuple[int, int] | None:
    left, top, right, bottom = rect
    width, height = right - left, bottom - top
    if width < 80 or height < 40:
        return None
    if side == "right":
        x0, x1 = int(right - width * 0.28), int(min(img_w - 1, right + width * 0.02))
    else:
        x0, x1 = int(max(0, left - width * 0.06)), int(left + width * 0.26)
    x0, x1 = max(16, x0), min(img_w - 16, x1)
    if x1 - x0 < 40:
        return None
    return x0, x1


def _is_letterboxed(bgr, rect: Rect) -> bool:
    """True when the usual 0.31h HUD row sits in the black bar above the nameplates."""
    cv2, np = _cv()
    left, top, right, bottom = rect
    height = bottom - top
    if height < 40:
        return False
    prefer = int(round(top - 0.31 * height))
    if not (16 <= prefer < bgr.shape[0] - 16):
        return True
    sat = cv2.cvtColor(bgr, cv2.COLOR_BGR2HSV)[:, :, 1]
    band = sat[prefer, int(left) : int(right)]
    return not (band.size and float(band.mean()) > 12)


def _hud_icon_row(bgr, rect: Rect) -> int | None:
    """Y of the remaining-icon row. Search a band so letterboxed tables still match."""
    cv2, np = _cv()
    left, top, right, bottom = rect
    width, height = right - left, bottom - top
    if width < 80 or height < 40:
        return None
    prefer = int(round(top - 0.31 * height))
    in_frame = 16 <= prefer < bgr.shape[0] - 16
    y_lo = max(16, int(round(top - 0.34 * height)))
    y_hi = min(bgr.shape[0] - 16, int(round(top - 0.20 * height)))
    xs_left = _strip_x_range(rect, "left", bgr.shape[1])
    xs_right = _strip_x_range(rect, "right", bgr.shape[1])
    if xs_left is None or xs_right is None:
        return prefer if in_frame else None
    radius = max(8, int(width * 0.011))
    blur = cv2.blur(cv2.cvtColor(bgr, cv2.COLOR_BGR2HSV)[:, :, 1], (2 * radius + 1, 2 * radius + 1))
    min_dist = max(24, int(width * 0.024))

    def counts(y: int) -> tuple[int, int, float, float]:
        n_left = len(_sat_peaks(blur[y], xs_left[0], xs_left[1], min_dist, np))
        n_right = len(_sat_peaks(blur[y], xs_right[0], xs_right[1], min_dist, np))
        frac_left = float((blur[y, xs_left[0] : xs_left[1]] > 120).mean())
        frac_right = float((blur[y, xs_right[0] : xs_right[1]] > 120).mean())
        return n_left, n_right, frac_left, frac_right

    if in_frame:
        band = blur[prefer, int(left) : int(right)]
        # Letterbox sits in black; a real HUD row is already at 0.31h on unpadded captures.
        if band.size and float(band.mean()) > 12:
            return prefer
    if y_hi < y_lo:
        return prefer if in_frame else None
    best_y = None
    best_key = None
    for y in range(y_lo, y_hi + 1, 3):
        n_left, n_right, frac_left, frac_right = counts(y)
        if n_left > 7 or n_right > 7 or n_left + n_right == 0:
            continue
        if frac_left > 0.55 and frac_right > 0.55:
            continue
        # Sparse coloured icons beat a saturated nameplate; then prefer the usual HUD offset.
        key = (frac_left + frac_right, abs(y - prefer))
        if best_key is None or key < best_key:
            best_y, best_key = y, key
    if best_y is not None:
        return best_y
    return prefer if in_frame else None


def _sat_peaks(sat_row, x0: int, x1: int, min_dist: int, np) -> list[int]:
    slice_ = sat_row[x0:x1].astype("float32")
    if slice_.size < 8:
        return []
    smooth = np.convolve(slice_, np.ones(7) / 7.0, mode="same")
    found: list[int] = []
    for i, x in enumerate(range(x0, x1)):
        if smooth[i] < 120.0:
            continue
        lo, hi = max(0, i - min_dist), min(len(smooth), i + min_dist + 1)
        if smooth[i] < float(smooth[lo:hi].max()):
            continue
        if any(abs(x - px) < min_dist for px in found):
            continue
        found.append(x)
        if len(found) > 7:
            break
    return found


def _filled_icons(bgr, rect: Rect, side: str, np, y: int | None = None, letterbox: bool = False):
    if letterbox:
        return _hough_hud_icons(bgr, rect, side)
    left, top, right, bottom = rect
    width, height = right - left, bottom - top
    if y is None:
        y = _hud_icon_row(bgr, rect)
    if y is None or not (16 <= y < bgr.shape[0] - 16):
        return []
    xs = _strip_x_range(rect, side, bgr.shape[1])
    if xs is None:
        return []
    x0, x1 = xs
    radius = max(8, int(width * 0.011))
    import cv2

    blur = cv2.blur(cv2.cvtColor(bgr, cv2.COLOR_BGR2HSV)[:, :, 1], (2 * radius + 1, 2 * radius + 1))
    peaks = _sat_peaks(blur[y], x0, x1, max(24, int(width * 0.024)), np)
    return [(float(x), float(y), float(radius)) for x in peaks[:7]]


def _hough_hud_icons(bgr, rect: Rect, side: str) -> list[tuple[float, float, float]]:
    cv2, np = _cv()
    left, top, right, bottom = rect
    width, height = right - left, bottom - top
    xs = _strip_x_range(rect, side, bgr.shape[1])
    if xs is None:
        return []
    x0, x1 = xs
    y0 = max(0, int(top - 0.34 * height))
    y1 = min(bgr.shape[0], int(top - 0.08 * height))
    if y1 - y0 < 24 or x1 - x0 < 40:
        return []
    crop = bgr[y0:y1, x0:x1]
    gray = cv2.medianBlur(cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY), 5)
    min_r = max(8, int(width * 0.012))
    max_r = max(min_r + 4, int(width * 0.022))
    min_dist = max(20, int(width * 0.022))
    circles = cv2.HoughCircles(
        gray,
        cv2.HOUGH_GRADIENT,
        1.1,
        min_dist,
        param1=60,
        param2=14,
        minRadius=min_r,
        maxRadius=max_r,
    )
    if circles is None:
        return []
    found = [(float(c[0] + x0), float(c[1] + y0), float(c[2])) for c in circles[0]]
    found = _hud_icon_row_cluster(found)
    return found[:7]


def _hud_icon_row_cluster(found: list[tuple[float, float, float]]) -> list[tuple[float, float, float]]:
    if len(found) < 2:
        return found
    ys = sorted(y for _x, y, _r in found)
    best_y = None
    best_n = 0
    for y in ys:
        n = sum(1 for _x, yy, _r in found if abs(yy - y) <= 12)
        if n > best_n or (n == best_n and (best_y is None or y > best_y)):
            best_y, best_n = y, n
    if best_y is None:
        return found
    row = [(x, y, r) for x, y, r in found if abs(y - best_y) <= 12]
    row.sort(key=lambda c: c[0])
    return row


def _hud_kind_equator(bgr, cx: int, cy: int, radius: int, cv2) -> str:
    """Stripe remaining-icons have a paler top/bottom ring than the sides."""
    np = _np()
    r = max(8, int(radius))
    y0, y1 = max(0, cy - r), min(bgr.shape[0], cy + r)
    x0, x1 = max(0, cx - r), min(bgr.shape[1], cx + r)
    patch = bgr[y0:y1, x0:x1]
    if patch.size == 0:
        return "empty"
    hsv = cv2.cvtColor(patch, cv2.COLOR_BGR2HSV)
    yy, xx = np.ogrid[: patch.shape[0], : patch.shape[1]]
    dy = yy - (cy - y0)
    dx = xx - (cx - x0)
    dist2 = dy * dy + dx * dx
    ring = (dist2 >= (0.48 * r) ** 2) & (dist2 <= (0.85 * r) ** 2)
    if int(ring.sum()) < 8:
        return "empty"
    sat = hsv[:, :, 1][ring].astype("float32")
    val = hsv[:, :, 2][ring].astype("float32")
    if float(val.mean()) < 42:
        return "empty"
    side = ring & (np.abs(dx) >= np.abs(dy) * 0.7)
    top_bottom = ring & (np.abs(dy) >= np.abs(dx) * 0.7)
    if int(side.sum()) < 6 or int(top_bottom.sum()) < 6:
        return "solid"
    side_sat = float(hsv[:, :, 1][side].mean())
    tb_sat = float(hsv[:, :, 1][top_bottom].mean())
    if tb_sat + 40 < side_sat:
        return "stripe"
    return "solid"


def _np():
    import numpy as np

    return np


def _hud_kind(bgr, cx: int, cy: int, radius: int, cv2) -> str:
    r = max(6, radius)
    y0, y1 = max(0, cy - r), min(bgr.shape[0], cy + r)
    x0, x1 = max(0, cx - r), min(bgr.shape[1], cx + r)
    patch = bgr[y0:y1, x0:x1]
    if patch.size == 0:
        return "empty"
    hsv = cv2.cvtColor(patch, cv2.COLOR_BGR2HSV)
    sat = hsv[:, :, 1].astype("float32")
    val = hsv[:, :, 2].astype("float32")
    white = float(((sat < 50) & (val > 140)).mean())
    black = float((val < 55).mean())
    saturated = float(((sat > 70) & (val > 50)).mean())
    mean_sat = float(sat.mean())
    mean_val = float(val.mean())
    if mean_sat < 90:
        return "empty"
    # HUD stripes are brighter (white band + number) than solids of the same colour.
    if mean_val > 80:
        return "stripe"
    label = classify_fracs(white, black, saturated, mean_sat)
    if label == "stripe":
        return "stripe"
    if saturated > 0.25 or mean_sat > 100:
        return "solid"
    return "empty"


def _cv():
    import cv2
    import numpy as np

    return cv2, np
