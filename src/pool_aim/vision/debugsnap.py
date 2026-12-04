"""Frozen 1 Hz vision snapshot for the debug inspector (no Qt)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from pool_aim.geometry import Candidate, Point, Rect
from pool_aim.vision.balls import Ball

CORNER_KEYS = ("tl", "tr", "br", "bl")


def player_kind_from_group(group: str) -> str:
    """HUD ``solids`` is shown as ``full``; stripes stay ``stripe``."""
    if group == "solids":
        return "full"
    if group == "stripes":
        return "stripe"
    return "open"


def group_from_player_kind(kind: str) -> str:
    if kind == "full":
        return "solids"
    if kind == "stripe":
        return "stripes"
    return "open"


@dataclass
class DebugBall:
    number: int | None
    kind: str
    x: float
    y: float
    r: float
    conf: float | None = None
    legal: bool = False
    crop_bgr: Any = None


@dataclass
class DebugCorner:
    name: str
    local: Point | None
    image: Point | None


@dataclass
class DebugSnapshot:
    in_game: bool
    scene: str
    player_kind: str
    player_side: str
    remaining: int
    hud_left: dict
    hud_right: dict
    balls: list[DebugBall] = field(default_factory=list)
    next_shot_balls: list[dict] = field(default_factory=list)
    next_shot_trajectories: list[dict] = field(default_factory=list)
    corners: list[DebugCorner] = field(default_factory=list)
    pockets: list[Point] = field(default_factory=list)
    cue_tracked: Point | None = None
    cue_detected: Point | None = None
    last_scan: dict = field(default_factory=dict)
    capture: dict = field(default_factory=dict)
    suggestion_index: int = 0
    issues: list[str] = field(default_factory=list)
    manual_balls: list[dict] = field(default_factory=list)

    def to_dict(self) -> dict:
        """JSON-safe values; ball crops are omitted."""
        return {
            "in_game": self.in_game,
            "scene": self.scene,
            "player_kind": self.player_kind,
            "player_side": self.player_side,
            "remaining": self.remaining,
            "hud_left": self.hud_left,
            "hud_right": self.hud_right,
            "balls": [
                {
                    "n": b.number,
                    "k": b.kind,
                    "x": round(b.x, 1),
                    "y": round(b.y, 1),
                    "r": round(b.r, 1),
                    "conf": None if b.conf is None else round(b.conf, 3),
                    "legal": b.legal,
                }
                for b in self.balls
            ],
            "next_shot_balls": self.next_shot_balls,
            "next_shot_trajectories": self.next_shot_trajectories,
            "corners": [
                {
                    "name": c.name,
                    "local": None if c.local is None else [round(c.local[0], 1), round(c.local[1], 1)],
                    "image": None if c.image is None else [round(c.image[0], 1), round(c.image[1], 1)],
                }
                for c in self.corners
            ],
            "pockets": [[round(p[0], 1), round(p[1], 1)] for p in self.pockets],
            "cue_tracked": None if self.cue_tracked is None else [round(self.cue_tracked[0], 1), round(self.cue_tracked[1], 1)],
            "cue_detected": None
            if self.cue_detected is None
            else [round(self.cue_detected[0], 1), round(self.cue_detected[1], 1)],
            "last_scan": self.last_scan,
            "capture": self.capture,
            "suggestion_index": self.suggestion_index,
            "issues": list(self.issues),
            "manual_balls": [
                {k: v for k, v in item.items() if k != "crop_bgr"} for item in self.manual_balls
            ],
        }


def empty_snapshot(**kwargs) -> DebugSnapshot:
    corners = kwargs.pop("corners", None)
    if not isinstance(corners, list):
        corners = _corners(corners if isinstance(corners, dict) else None)
    base = dict(
        in_game=False,
        scene="menu",
        player_kind="open",
        player_side="left",
        remaining=0,
        hud_left={"sol": 0, "str": 0},
        hud_right={"sol": 0, "str": 0},
        corners=corners,
        issues=["no capture"],
    )
    base.update(kwargs)
    return DebugSnapshot(**base)


def build_snapshot(
    bgr,
    table_rect: Rect,
    *,
    player_side: str = "left",
    corners: dict | None = None,
    cue_tracked: Point | None = None,
    last_scan: dict | None = None,
    capture: dict | None = None,
    suggestion_index: int = 0,
    ball_radius: float | None = None,
) -> DebugSnapshot:
    """Run table / HUD / balls / shots on ``bgr`` inside ``table_rect`` (image pixels)."""
    from pool_aim.geometry import pocket_centers
    from pool_aim.vision.balls import crop_ball, detect_balls, fit_to_hud
    from pool_aim.vision.hud import read_hud
    from pool_aim.vision.shots import legal_balls, top_shots
    from pool_aim.vision.table import is_game_frame, scene

    capture = dict(capture or {})
    last_scan = dict(last_scan or {})
    in_game = bool(is_game_frame(bgr)) if bgr is not None else False
    scene_name = scene(bgr) if bgr is not None else "menu"
    hud_left = {"sol": 0, "str": 0}
    hud_right = {"sol": 0, "str": 0}
    remaining = 0
    kind = "open"
    debug_balls: list[DebugBall] = []
    shots_log: list[dict] = []
    shot_balls: list[dict] = []
    pockets: list[Point] = []
    cue_detected: Point | None = None
    group = "open"

    if in_game and bgr is not None and table_rect[2] - table_rect[0] >= 40 and table_rect[3] - table_rect[1] >= 40:
        hud = read_hud(bgr, table_rect, player_side)
        group = hud.group
        kind = player_kind_from_group(group)
        remaining = hud.remaining
        hud_left = {"sol": hud.left.solids, "str": hud.left.stripes}
        hud_right = {"sol": hud.right.solids, "str": hud.right.stripes}
        balls = fit_to_hud(detect_balls(bgr, table_rect), hud.expected_solids, hud.expected_stripes, bgr)
        legal = legal_balls(balls, group, remaining)
        legal_ids = {id(b) for b in legal}
        radius = ball_radius if ball_radius is not None else max(6.0, (table_rect[2] - table_rect[0]) * 0.0125)
        cues = [b for b in balls if b.kind == "cue"]
        if cues:
            cue = max(cues, key=lambda b: b.r)
            cue_detected = (cue.x, cue.y)
            candidates = top_shots((cue.x, cue.y), balls, table_rect, radius, group, 3, remaining=remaining)
            shots_log, shot_balls = _format_shots(candidates, balls)
        debug_balls = [_debug_ball(bgr, b, id(b) in legal_ids) for b in balls]
        pockets = pocket_centers(table_rect)

    corner_list = _corners(corners)
    issues = collect_issues(
        in_game=in_game,
        player_kind=kind,
        remaining=remaining,
        balls=debug_balls,
        corners=corner_list,
        capture=capture,
        cue_count=sum(1 for b in debug_balls if b.kind == "cue"),
    )
    return DebugSnapshot(
        in_game=in_game,
        scene=scene_name,
        player_kind=kind,
        player_side="right" if player_side == "right" else "left",
        remaining=remaining,
        hud_left=hud_left,
        hud_right=hud_right,
        balls=debug_balls,
        next_shot_balls=shot_balls,
        next_shot_trajectories=shots_log,
        corners=corner_list,
        pockets=pockets,
        cue_tracked=cue_tracked,
        cue_detected=cue_detected,
        last_scan=last_scan,
        capture=capture,
        suggestion_index=suggestion_index,
        issues=issues,
    )


def collect_issues(
    *,
    in_game: bool,
    player_kind: str,
    remaining: int,
    balls: list[DebugBall],
    corners: list[DebugCorner],
    capture: dict,
    cue_count: int,
) -> list[str]:
    issues: list[str] = []
    diagonal = sum(
        1
        for c in corners
        if c.name in {"tr", "bl"} and (c.image is not None or c.local is not None)
    )
    if diagonal < 2:
        issues.append(f"need TR and BL ({diagonal}/2)")
    if not in_game:
        return issues
    if cue_count > 1:
        issues.append("two cues")
    age = capture.get("age_ms")
    if isinstance(age, (int, float)) and age > 2000:
        issues.append("capture age > 2s")
    stripes = sum(1 for b in balls if b.kind == "stripe")
    solids = sum(1 for b in balls if b.kind == "solid")
    if player_kind == "stripe" and stripes == 0:
        issues.append("PlayerKind stripe but 0 stripes on table")
    if player_kind == "full" and solids == 0:
        issues.append("PlayerKind full but 0 solids on table")
    if remaining == 0 and player_kind == "open":
        issues.append("InGame true but HUD remaining 0")
    return issues


def _debug_ball(bgr, ball: Ball, legal: bool) -> DebugBall:
    from pool_aim.vision.balls import crop_ball

    crop = crop_ball(bgr, ball.x, ball.y, ball.r)
    conf = None
    if crop is not None:
        try:
            from pool_aim.vision.catalog import classify_number

            _n, conf = classify_number(crop)
        except Exception:
            conf = None
    return DebugBall(ball.number, ball.kind, ball.x, ball.y, ball.r, conf, legal, crop)


def _format_shots(candidates: list[Candidate], balls: list[Ball]) -> tuple[list[dict], list[dict]]:
    trajectories = []
    shot_balls = []
    for cand in candidates[:3]:
        nearest = min(balls, key=lambda b: (b.x - cand.ball[0]) ** 2 + (b.y - cand.ball[1]) ** 2, default=None)
        trajectories.append(
            {
                "p": cand.pocket_index,
                "m": cand.mode,
                "l": round(cand.length, 1),
                "s": round(cand.score, 2),
                "ball": [round(cand.ball[0], 1), round(cand.ball[1], 1)],
                "bounce": None if cand.bounce is None else [round(cand.bounce[0], 1), round(cand.bounce[1], 1)],
                "n": None if nearest is None else nearest.number,
                "k": None if nearest is None else nearest.kind,
            }
        )
        shot_balls.append(
            {
                "n": None if nearest is None else nearest.number,
                "k": None if nearest is None else nearest.kind,
                "x": round(cand.ball[0], 1),
                "y": round(cand.ball[1], 1),
            }
        )
    return trajectories, shot_balls


def _corners(corners: dict | None) -> list[DebugCorner]:
    out: list[DebugCorner] = []
    src = corners or {}
    for name in CORNER_KEYS:
        item = src.get(name) or {}
        local = item.get("local")
        image = item.get("image")
        out.append(DebugCorner(name, _as_point(local), _as_point(image)))
    return out


def _as_point(value) -> Point | None:
    if value is None:
        return None
    if hasattr(value, "x"):
        return (float(value.x()), float(value.y()))
    if isinstance(value, (tuple, list)) and len(value) >= 2:
        return (float(value[0]), float(value[1]))
    return None
