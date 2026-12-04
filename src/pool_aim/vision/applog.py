"""File log plus a crash hook so Qt slot errors do not vanish."""

from __future__ import annotations

import logging
import sys
import traceback
from pathlib import Path

LOG_DIR = Path(__file__).resolve().parents[3] / "logs"
LOG_FILE = LOG_DIR / "pool-aim.log"

log = logging.getLogger("pool_aim")
_configured = False


def setup() -> Path:
    """Append to ``logs/pool-aim.log`` and install the unhandled-exception hook."""
    global _configured
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    if not _configured:
        fmt = logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s")
        fh = logging.FileHandler(LOG_FILE, encoding="utf-8")
        fh.setFormatter(fmt)
        fh.setLevel(logging.DEBUG)
        sh = logging.StreamHandler(sys.stderr)
        sh.setFormatter(logging.Formatter("%(levelname)s: %(message)s"))
        sh.setLevel(logging.INFO)
        root = logging.getLogger()
        root.setLevel(logging.DEBUG)
        root.addHandler(fh)
        root.addHandler(sh)
        _configured = True
    sys.excepthook = _excepthook
    log.info("Log file %s", LOG_FILE)
    return LOG_FILE


def _excepthook(exc_type, exc, tb) -> None:
    log.critical("Unhandled exception\n%s", "".join(traceback.format_exception(exc_type, exc, tb)))


def log_exc(where: str, exc: BaseException) -> None:
    log.exception("%s: %s", where, exc)
