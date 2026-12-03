"""Save the frame from each T or Space press, plus a success or error code."""

from __future__ import annotations

import logging
from datetime import datetime
from pathlib import Path

log = logging.getLogger("pool_aim")

LOG_DIR = Path(__file__).resolve().parents[3] / "logs"

OK_CODES = frozenset({"shots"})


def record(action: str, code: str, image=None, detail: str = "") -> Path | None:
    """Append one line to ``logs/scan.log`` and, when given, write the captured frame.

    ``action`` is ``T`` or ``Space``. ``code`` is a short result such as ``no_pockets``
    or ``shots``. Returns the screenshot path when one was written.
    """
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    shot: Path | None = None
    try:
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        if image is not None:
            shot = LOG_DIR / f"{stamp}-{action}.jpg"
            _write_image(shot, image)
        status = "OK" if code in OK_CODES else "ERR"
        line = f"{stamp} {action} {status} {code}"
        if detail:
            line = f"{line} {detail}"
        if shot is not None:
            line = f"{line} shot={shot.name}"
        with (LOG_DIR / "scan.log").open("a", encoding="utf-8") as handle:
            handle.write(line + "\n")
        log.info("Scan log: %s", line)
    except OSError as ex:
        log.error("Could not write the scan log: %s", ex)
        return None
    return shot


def _write_image(path: Path, image) -> None:
    import cv2

    if not cv2.imwrite(str(path), image):
        raise OSError(f"could not write {path}")
