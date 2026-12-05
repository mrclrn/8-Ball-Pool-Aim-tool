"""Append-only notes from the debug inspector."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

LOG_DIR = Path(__file__).resolve().parents[3] / "logs"
NOTES = LOG_DIR / "debug-notes.jsonl"
SHOT_DIR = LOG_DIR / "debug-notes"


def save_note(
    text: str,
    *,
    tags: list[str] | None = None,
    snapshot: dict | None = None,
    cursor: dict | None = None,
    issues: list[str] | None = None,
    image=None,
) -> Path:
    """Write one JSONL row; optional jpg next to it. Returns the notes path."""
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    shot_name = None
    if image is not None:
        SHOT_DIR.mkdir(parents=True, exist_ok=True)
        shot_path = SHOT_DIR / f"{stamp}.jpg"
        _write_image(shot_path, image)
        shot_name = shot_path.name
    payload = {
        "t": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "tags": list(tags or []),
        "note": text,
        "issues": list(issues or []),
        "snapshot": snapshot or {},
        "cursor": cursor,
        "shot": shot_name,
    }
    with NOTES.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(payload, separators=(",", ":")) + "\n")
    return NOTES


def _write_image(path: Path, image) -> None:
    import cv2

    if not cv2.imwrite(str(path), image):
        raise OSError(f"could not write {path}")
