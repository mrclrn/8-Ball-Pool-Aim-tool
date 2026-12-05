"""Pure geometry helpers (no Qt) so the maths can be unit-tested."""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass

Point = tuple[float, float]
# (left, top, right, bottom)
Rect = tuple[float, float, float, float]

_EPS = 1e-3


def dist(a: Point, b: Point) -> float:
    return math.hypot(a[0] - b[0], a[1] - b[1])


def rect_from_corners(tl: Point, tr: Point, br: Point, bl: Point) -> Rect:
    """Axis-aligned playable rectangle from four corner pocket centres."""
    left = (tl[0] + bl[0]) / 2.0
    right = (tr[0] + br[0]) / 2.0
    top = (tl[1] + tr[1]) / 2.0
    bottom = (bl[1] + br[1]) / 2.0
    if right < left:
        left, right = right, left
    if bottom < top:
        top, bottom = bottom, top
    return (left, top, right, bottom)


def rect_from_diagonal(a: Point, b: Point) -> Rect:
    """Axis-aligned rectangle from two opposite corners (TR+BL or TL+BR)."""
    left, right = (a[0], b[0]) if a[0] <= b[0] else (b[0], a[0])
    top, bottom = (a[1], b[1]) if a[1] <= b[1] else (b[1], a[1])
    return (left, top, right, bottom)


def pocket_centers(rect: Rect) -> list[Point]:
    left, top, right, bottom = rect
    mid = (left + right) / 2
    return [(left, top), (mid, top), (right, top), (left, bottom), (mid, bottom), (right, bottom)]


def nearest_pocket(pt: Point, rect: Rect) -> tuple[Point, float]:
    """Return the closest pocket centre and its distance from ``pt``."""
    best = min(pocket_centers(rect), key=lambda c: dist(pt, c))
    return best, dist(pt, best)


def clamp_to_rect(pt: Point, rect: Rect) -> Point:
    left, top, right, bottom = rect
    return (min(max(pt[0], left), right), min(max(pt[1], top), bottom))


def bank_segments(start: Point, direction: Point, rect: Rect, max_banks: int = 2) -> list[tuple[Point, Point]]:
    """Trace a ray from ``start`` bouncing off the rails of ``rect``.

    ``direction`` need not be normalised but must be finite and non-zero.
    Returns one ``(from, to)`` segment per rail hit.
    """
    vx, vy = direction
    if not (math.isfinite(vx) and math.isfinite(vy)) or (vx == 0 and vy == 0):
        return []
    left, top, right, bottom = rect
    cx, cy = start
    segments: list[tuple[Point, Point]] = []
    for _ in range(max(0, max_banks)):
        candidates: list[tuple[float, str]] = []
        if vx > 0:
            candidates.append(((right - cx) / vx, "x"))
        elif vx < 0:
            candidates.append(((left - cx) / vx, "x"))
        if vy > 0:
            candidates.append(((bottom - cy) / vy, "y"))
        elif vy < 0:
            candidates.append(((top - cy) / vy, "y"))
        valid = [c for c in candidates if c[0] > _EPS]
        if not valid:
            break
        t, axis = min(valid, key=lambda c: c[0])
        hit = (cx + vx * t, cy + vy * t)
        segments.append(((cx, cy), hit))
        if axis == "x":
            vx = -vx
        else:
            vy = -vy
        cx, cy = hit
    return segments


def points_finite(points: Sequence[Sequence[float]]) -> bool:
    return all(math.isfinite(v) for p in points for v in p)


def unit(a: Point, b: Point) -> Point:
    """Unit vector pointing from ``a`` to ``b`` (``(0, 0)`` if they coincide)."""
    d = dist(a, b)
    return (0.0, 0.0) if d < 1e-9 else ((b[0] - a[0]) / d, (b[1] - a[1]) / d)


def ghost_ball(obj: Point, pocket: Point, ball_radius: float) -> Point:
    """Where the cue ball must be at impact to send ``obj`` towards ``pocket``.

    It sits exactly two ball radii behind the object ball, on the line from the pocket through the object ball.
    """
    ux, uy = unit(obj, pocket)
    return (obj[0] - ux * 2 * ball_radius, obj[1] - uy * 2 * ball_radius)


def angle_between(a: Point, b: Point) -> float:
    """Unsigned angle in degrees (0-180) between two vectors."""
    na, nb = math.hypot(*a), math.hypot(*b)
    if na < 1e-9 or nb < 1e-9:
        return 0.0
    cos = max(-1.0, min(1.0, (a[0] * b[0] + a[1] * b[1]) / (na * nb)))
    return math.degrees(math.acos(cos))


def cut_angle(cue: Point, obj: Point, pocket: Point) -> float:
    """Cut angle in degrees: 0 is a straight-in shot, 90 is an (impossible) full-thickness miss."""
    return angle_between((obj[0] - cue[0], obj[1] - cue[1]), (pocket[0] - obj[0], pocket[1] - obj[1]))


def best_pocket(
    cue: Point, obj: Point, rect: Rect, ball_radius: float, max_cut: float = 80.0
) -> tuple[int, float] | None:
    """Pick the pocket with the easiest (smallest) cut angle for the object ball.

    Returns ``(pocket_index, cut_angle_degrees)`` or ``None`` when no pocket is makeable. Pockets the object ball is
    already sitting in, and pockets that would need the cue ball behind the ghost position, are skipped.
    """
    best: tuple[int, float] | None = None
    for i, pocket in enumerate(pocket_centers(rect)):
        if dist(obj, pocket) <= 2 * ball_radius:
            continue
        angle = cut_angle(cue, obj, pocket)
        if angle > max_cut:
            continue
        if best is None or angle < best[1]:
            best = (i, angle)
    return best


def path_length(segments: Sequence[tuple[Point, Point]]) -> float:
    return sum(dist(a, b) for a, b in segments)


def difficulty(angle: float, length: float, table_width: float) -> str:
    """Rough shot difficulty label from cut angle and travel distance (relative to table width)."""
    score = angle / 90 * 0.7 + min(length / max(table_width, 1.0), 1.5) / 1.5 * 0.3
    if score < 0.22:
        return "Easy"
    if score < 0.45:
        return "Medium"
    if score < 0.7:
        return "Hard"
    return "Very hard"


# Banks cost this much extra so a direct shot wins unless the bank is clearly easier.
BANK_PENALTY = 0.12
MAX_CUT = 80.0


@dataclass(frozen=True)
class Candidate:
    """One ranked shot in table coordinates."""

    ball: Point
    pocket_index: int
    mode: str
    angle: float
    length: float
    score: float
    bounce: Point | None = None


def segment_distance(p: Point, a: Point, b: Point) -> float:
    """Shortest distance from ``p`` to the segment ``a``–``b``."""
    ax, ay = a
    bx, by = b
    px, py = p
    dx, dy = bx - ax, by - ay
    len2 = dx * dx + dy * dy
    if len2 < 1e-12:
        return dist(p, a)
    t = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / len2))
    return dist(p, (ax + t * dx, ay + t * dy))


def segment_blocked(
    a: Point,
    b: Point,
    balls: Sequence[Point],
    clearance: float,
    ignore: Sequence[Point] = (),
) -> bool:
    """True when some ball centre (other than ``ignore``) comes within ``clearance`` of the segment."""
    for ball in balls:
        if any(dist(ball, ig) <= clearance * 0.55 for ig in ignore):
            continue
        if segment_distance(ball, a, b) < clearance:
            return True
    return False


def shot_cost(angle: float, length: float, table_width: float, mode: str) -> float | None:
    """Lower is easier. ``None`` when the cut is not makeable. Banks pay ``BANK_PENALTY``."""
    if not math.isfinite(angle) or angle > MAX_CUT or not math.isfinite(length):
        return None
    width = max(table_width, 1.0)
    raw = angle / 90.0 * 0.7 + min(length / width, 1.5) / 1.5 * 0.3
    if mode == "bank":
        raw += BANK_PENALTY
    return raw


def _on_side(pt: Point, rect: Rect, side: str, tol: float = 1.5) -> bool:
    left, top, right, bottom = rect
    x, y = pt
    if side == "left":
        return abs(x - left) <= tol and top - tol <= y <= bottom + tol
    if side == "right":
        return abs(x - right) <= tol and top - tol <= y <= bottom + tol
    if side == "top":
        return abs(y - top) <= tol and left - tol <= x <= right + tol
    return abs(y - bottom) <= tol and left - tol <= x <= right + tol


def _mirror(pt: Point, rect: Rect, side: str) -> Point:
    left, top, right, bottom = rect
    x, y = pt
    if side == "left":
        return (2 * left - x, y)
    if side == "right":
        return (2 * right - x, y)
    if side == "top":
        return (x, 2 * top - y)
    return (x, 2 * bottom - y)


def _edge_hit(start: Point, end: Point, rect: Rect, side: str) -> Point | None:
    """Where segment ``start``→``end`` crosses the named edge, or ``None``."""
    left, top, right, bottom = rect
    x1, y1 = start
    x2, y2 = end
    dx, dy = x2 - x1, y2 - y1
    if side in ("left", "right"):
        edge = left if side == "left" else right
        if abs(dx) < 1e-9:
            return None
        t = (edge - x1) / dx
        if t <= 1e-3 or t >= 1.0 - 1e-3:
            return None
        y = y1 + t * dy
        if top <= y <= bottom:
            return (edge, y)
        return None
    edge = top if side == "top" else bottom
    if abs(dy) < 1e-9:
        return None
    t = (edge - y1) / dy
    if t <= 1e-3 or t >= 1.0 - 1e-3:
        return None
    x = x1 + t * dx
    if left <= x <= right:
        return (x, edge)
    return None


def one_rail_targets(obj: Point, pocket: Point, rect: Rect) -> list[tuple[Point, float]]:
    """One-cushion paths from ``obj`` into ``pocket``.

    Each item is ``(bounce_point, path_length)``. Rails the pocket already sits on are skipped.
    """
    found: list[tuple[Point, float]] = []
    for side in ("left", "right", "top", "bottom"):
        if _on_side(pocket, rect, side):
            continue
        hit = _edge_hit(obj, _mirror(pocket, rect, side), rect, side)
        if hit is None:
            continue
        if dist(hit, obj) < 1.0 or dist(hit, pocket) < 1.0:
            continue
        found.append((hit, dist(obj, hit) + dist(hit, pocket)))
    return found


def _cue_can_reach(cue: Point, ball: Point, aim: Point, radius: float) -> bool:
    """Cue must approach from the ghost-ball side of the object, not through it."""
    ghost = ghost_ball(ball, aim, radius)
    return (cue[0] - ball[0]) * (ghost[0] - ball[0]) + (cue[1] - ball[1]) * (ghost[1] - ball[1]) > 0


def _direct_candidate(
    cue: Point,
    ball: Point,
    pocket: Point,
    pocket_index: int,
    obstacles: Sequence[Point],
    table_width: float,
    radius: float,
) -> Candidate | None:
    if dist(ball, pocket) <= 2 * radius:
        return None
    if not _cue_can_reach(cue, ball, pocket, radius):
        return None
    angle = cut_angle(cue, ball, pocket)
    ghost = ghost_ball(ball, pocket, radius)
    clearance = 2 * radius * 0.9
    if segment_blocked(cue, ghost, obstacles, clearance, ignore=(cue, ball)):
        return None
    if segment_blocked(ball, pocket, obstacles, clearance, ignore=(ball,)):
        return None
    length = dist(cue, ball) + dist(ball, pocket)
    cost = shot_cost(angle, length, table_width, "direct")
    if cost is None:
        return None
    return Candidate(ball, pocket_index, "direct", angle, length, cost, None)


def _bank_candidate(
    cue: Point,
    ball: Point,
    pocket: Point,
    pocket_index: int,
    obstacles: Sequence[Point],
    rect: Rect,
    table_width: float,
    radius: float,
) -> Candidate | None:
    clearance = 2 * radius * 0.9
    best: Candidate | None = None
    for bounce, rail_len in one_rail_targets(ball, pocket, rect):
        if dist(bounce, ball) < 3 * radius or dist(bounce, pocket) < 3 * radius:
            continue
        if not _cue_can_reach(cue, ball, bounce, radius):
            continue
        angle = cut_angle(cue, ball, bounce)
        ghost = ghost_ball(ball, bounce, radius)
        if segment_blocked(cue, ghost, obstacles, clearance, ignore=(cue, ball)):
            continue
        if segment_blocked(ball, bounce, obstacles, clearance, ignore=(ball,)):
            continue
        if segment_blocked(bounce, pocket, obstacles, clearance, ignore=(ball,)):
            continue
        length = dist(cue, ball) + rail_len
        cost = shot_cost(angle, length, table_width, "bank")
        if cost is None:
            continue
        cand = Candidate(ball, pocket_index, "bank", angle, length, cost, bounce)
        if best is None or cand.score < best.score:
            best = cand
    return best


def rank_candidates(
    cue: Point,
    targets: Sequence[Point],
    obstacles: Sequence[Point],
    rect: Rect,
    ball_radius: float,
    limit: int = 3,
) -> list[Candidate]:
    """Best direct-or-one-bank shot for each target/pocket, then the easiest ``limit`` overall.

    A direct shot is kept over a bank on the same pocket unless the bank's penalised score is lower.
    """
    if ball_radius <= 0 or limit <= 0:
        return []
    pockets = pocket_centers(rect)
    width = abs(rect[2] - rect[0])
    ranked: list[Candidate] = []
    for ball in targets:
        if not (math.isfinite(ball[0]) and math.isfinite(ball[1])):
            continue
        for index, pocket in enumerate(pockets):
            options = [
                _direct_candidate(cue, ball, pocket, index, obstacles, width, ball_radius),
                _bank_candidate(cue, ball, pocket, index, obstacles, rect, width, ball_radius),
            ]
            live = [c for c in options if c is not None]
            if live:
                ranked.append(min(live, key=lambda c: c.score))
    ranked.sort(key=lambda c: c.score)
    return ranked[:limit]
