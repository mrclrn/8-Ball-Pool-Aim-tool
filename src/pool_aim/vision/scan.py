"""One-shot analysis of a captured frame: table, balls, and group."""

from __future__ import annotations

from dataclasses import dataclass

from pool_aim.geometry import Point, Rect
from pool_aim.vision.balls import Ball, detect_balls, fit_to_hud
from pool_aim.vision.hud import read_hud
from pool_aim.vision.table import detect_table


@dataclass(frozen=True)
class Scan:
    table: Rect | None
    balls: list[Ball]
    group: str
    cue: Point | None


def analyze(bgr, player_side: str = "left") -> Scan:
    """Detect the table from its pockets, then balls and the player's group."""
    table = detect_table(bgr)
    if table is None:
        return Scan(None, [], "open", None)
    balls = detect_balls(bgr, table)
    hud = read_hud(bgr, table, "right" if player_side == "right" else "left")
    balls = fit_to_hud(balls, hud.expected_solids, hud.expected_stripes, bgr)
    group = hud.group
    cues = [b for b in balls if b.kind == "cue"]
    cue_ball = max(cues, key=lambda b: b.r) if cues else None
    cue = None if cue_ball is None else (cue_ball.x, cue_ball.y)
    return Scan(table, balls, group, cue)
