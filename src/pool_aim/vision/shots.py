"""Turn detected balls plus a group into the three easiest legal shots."""

from __future__ import annotations

from pool_aim import geometry
from pool_aim.geometry import Candidate, Point, Rect
from pool_aim.vision.balls import Ball


def legal_balls(balls: list[Ball], group: str) -> list[Ball]:
    """Balls the player may hit. The 8 is legal only after their group is gone."""
    solids = [b for b in balls if b.kind == "solid"]
    stripes = [b for b in balls if b.kind == "stripe"]
    eights = [b for b in balls if b.kind == "eight"]
    if group == "solids":
        return solids or eights
    if group == "stripes":
        return stripes or eights
    return solids + stripes


def top_shots(
    cue: Point,
    balls: list[Ball],
    rect: Rect,
    ball_radius: float,
    group: str,
    limit: int = 3,
) -> list[Candidate]:
    targets = legal_balls(balls, group)
    obstacles = [(b.x, b.y) for b in balls]
    return geometry.rank_candidates(
        cue,
        [(b.x, b.y) for b in targets],
        obstacles,
        rect,
        ball_radius,
        limit,
    )
