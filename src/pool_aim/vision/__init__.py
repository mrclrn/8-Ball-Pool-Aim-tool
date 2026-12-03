"""Optional screen vision for placing the table and suggesting shots.

Capture is local and Windows-only. Nothing is sent off the machine.
"""

from .scan import Scan, analyze

__all__ = ["Scan", "analyze"]
