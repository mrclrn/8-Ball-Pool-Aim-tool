"""Turn detected balls plus a group into the three easiest legal shots."""

from __future__ import annotations

from pool_aim import geometry
from pool_aim.geometry import Candidate, Point, Rect
from pool_aim.vision.balls import Ball


def legal_balls(balls: list[Ball], group: str, remaining: int | None = None) -> list[Ball]:
    """Balls the player may hit. The 8 is legal only after their group is gone."""
    solids = [b for b in balls if b.kind == "solid"]
    stripes = [b for b in balls if b.kind == "stripe"]
    eights = [b for b in balls if b.kind == "eight"]
    if group in {"solids", "stripes"} and remaining == 0:
        return eights
    if group == "solids":
        return solids if remaining is not None else (solids or eights)
    if group == "stripes":
        return stripes if remaining is not None else (stripes or eights)
    return solids + stripes


def top_shots(
    cue: Point,
    balls: list[Ball],
    rect: Rect,
    ball_radius: float,
    group: str,
    limit: int = 3,
    remaining: int | None = None,
) -> list[Candidate]:
    targets = legal_balls(balls, group, remaining)
    obstacles = [(b.x, b.y) for b in balls]
    return geometry.rank_candidates(
        cue,
        [(b.x, b.y) for b in targets],
        obstacles,
        rect,
        ball_radius,
        limit,
    )
