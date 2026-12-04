"""Compact JSON the overlay writes on each Space / T so a small Cursor agent can @ it."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

LOG_DIR = Path(__file__).resolve().parents[3] / "logs"
LATEST = LOG_DIR / "agent-latest.json"
JSONL = LOG_DIR / "agent.jsonl"


def write_event(event: dict) -> Path | None:
    """Overwrite ``logs/agent-latest.json`` and append one line to ``logs/agent.jsonl``."""
    payload = {"t": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), **event}
    try:
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        text = json.dumps(payload, separators=(",", ":"))
        LATEST.write_text(text + "\n", encoding="utf-8")
        with JSONL.open("a", encoding="utf-8") as handle:
            handle.write(text + "\n")
    except OSError:
        return None
    return LATEST
