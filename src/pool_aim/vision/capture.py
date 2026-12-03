"""Grab the scrcpy (or other mirrored) window from the Windows desktop.

The frame is what is actually on screen, so a covered window captures whatever
is drawn on top of it. Coordinates returned by :meth:`Frame.to_screen` are in
Qt-style logical pixels when ``scale`` is the overlay's device pixel ratio.
"""

from __future__ import annotations

import shutil
import subprocess  # nosec B404
import sys
from dataclasses import dataclass
from typing import Any

import numpy as np

_SRCCOPY = 0x00CC0020
_BI_RGB = 0
_DIB_RGB_COLORS = 0


class CaptureError(RuntimeError):
    """The mirrored window could not be found or copied."""


@dataclass
class Frame:
    """BGR image of a window client area, plus how to map pixels onto the desktop."""

    bgr: Any
    origin_x: float
    origin_y: float
    scale: float = 1.0

    def to_screen(self, x: float, y: float) -> tuple[float, float]:
        scale = self.scale if self.scale and self.scale > 0 else 1.0
        return (self.origin_x + x / scale, self.origin_y + y / scale)


def start_mirror() -> str | None:
    """Start scrcpy unless a mirror window is already open.

    Returns ``"started"``, ``None`` when a mirror is already there, or an error message.
    """
    if not sys.platform.startswith("win"):
        return "The mirror can only be started on Windows"
    try:
        find_hwnd("")
        return None
    except CaptureError:
        pass
    scrcpy = shutil.which("scrcpy")
    if not scrcpy:
        return "scrcpy was not found on PATH"
    command = [scrcpy, "--stay-awake"]
    try:
        subprocess.Popen(  # nosec B603  # noqa: S603
            command,
            creationflags=subprocess.CREATE_NEW_CONSOLE,
            close_fds=True,
        )
    except OSError as ex:
        return f"Could not start scrcpy ({ex})"
    return "started"


def grab(title_hint: str = "", scale: float = 1.0) -> Frame:
    """Copy the best matching visible window client area."""
    if not sys.platform.startswith("win"):
        raise CaptureError("Window capture is only available on Windows")
    hwnd = find_hwnd(title_hint)
    return _blit_client(hwnd, scale if scale and scale > 0 else 1.0)


def find_hwnd(title_hint: str = "") -> int:
    """Return an HWND for scrcpy / the hinted title, or raise :class:`CaptureError`."""
    ctypes, wintypes = _win32()
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    hint = (title_hint or "").strip().lower()
    found: list[tuple[int, int, int]] = []

    enum_proc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def _visit(hwnd, _lparam):
        if not user32.IsWindowVisible(hwnd):
            return True
        title = _window_text(user32, ctypes, hwnd)
        if not title or title.strip() in {"Pool Aim", "Program Manager"}:
            return True
        rect = wintypes.RECT()
        user32.GetClientRect(hwnd, ctypes.byref(rect))
        area = max(0, int(rect.right)) * max(0, int(rect.bottom))
        if area < 200 * 200:
            return True
        klass = _class_name(user32, ctypes, hwnd)
        low = title.lower()
        score = 0
        if hint and hint in low:
            score = 100
        elif "scrcpy" in low:
            score = 90
        elif klass == "SDL_app":
            score = 80
        elif "sm-" in low or "sm_" in low:
            score = 70
        if score:
            found.append((score, area, int(hwnd)))
        return True

    callback = enum_proc(_visit)
    user32.EnumWindows(callback, 0)
    if not found:
        raise CaptureError("No scrcpy window found. Start the mirror, or set a window title hint.")
    found.sort(key=lambda item: (item[0], item[1]), reverse=True)
    return found[0][2]


def _blit_client(hwnd: int, scale: float) -> Frame:
    ctypes, wintypes = _win32()
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)

    rect = wintypes.RECT()
    if not user32.GetClientRect(hwnd, ctypes.byref(rect)):
        raise CaptureError("Could not read the mirror window size")
    width, height = int(rect.right - rect.left), int(rect.bottom - rect.top)
    if width < 80 or height < 80:
        raise CaptureError("The mirror window is too small to scan")

    origin = wintypes.POINT(0, 0)
    if not user32.ClientToScreen(hwnd, ctypes.byref(origin)):
        raise CaptureError("Could not place the mirror window on screen")

    screen_dc = user32.GetDC(0)
    if not screen_dc:
        raise CaptureError("Could not read the desktop")
    mem_dc = gdi32.CreateCompatibleDC(screen_dc)
    bitmap = gdi32.CreateCompatibleBitmap(screen_dc, width, height)
    if not mem_dc or not bitmap:
        if bitmap:
            gdi32.DeleteObject(bitmap)
        if mem_dc:
            gdi32.DeleteDC(mem_dc)
        user32.ReleaseDC(0, screen_dc)
        raise CaptureError("Could not allocate a capture bitmap")

    old = gdi32.SelectObject(mem_dc, bitmap)
    try:
        if not gdi32.BitBlt(mem_dc, 0, 0, width, height, screen_dc, origin.x, origin.y, _SRCCOPY):
            raise CaptureError("Could not copy the mirror window")
        header = _bitmap_header(ctypes)
        header.biSize = ctypes.sizeof(header)
        header.biWidth = width
        header.biHeight = height
        header.biPlanes = 1
        header.biBitCount = 32
        header.biCompression = _BI_RGB
        pixels = np.empty((height, width, 4), dtype=np.uint8)
        _set_dib_argtypes(gdi32, ctypes, wintypes)
        try:
            wrote = gdi32.GetDIBits(
                mem_dc,
                bitmap,
                0,
                height,
                ctypes.c_void_p(pixels.ctypes.data),
                ctypes.byref(header),
                _DIB_RGB_COLORS,
            )
        except (OverflowError, ctypes.ArgumentError) as ex:
            raise CaptureError("Could not read pixels from the mirror window") from ex
        if not wrote:
            raise CaptureError("Could not read pixels from the mirror window")
    finally:
        gdi32.SelectObject(mem_dc, old)
        gdi32.DeleteObject(bitmap)
        gdi32.DeleteDC(mem_dc)
        user32.ReleaseDC(0, screen_dc)

    bgr = np.ascontiguousarray(np.flipud(pixels)[:, :, :3])
    logical = scale if scale > 0 else 1.0
    return Frame(bgr=bgr, origin_x=origin.x / logical, origin_y=origin.y / logical, scale=logical)


def _set_dib_argtypes(gdi32, ctypes, wintypes):
    """64-bit addresses do not fit the default 32-bit prototype for the pixel buffer."""
    gdi32.GetDIBits.argtypes = [
        wintypes.HDC,
        wintypes.HBITMAP,
        wintypes.UINT,
        wintypes.UINT,
        ctypes.c_void_p,
        ctypes.c_void_p,
        wintypes.UINT,
    ]
    gdi32.GetDIBits.restype = ctypes.c_int


def _bitmap_header(ctypes):
    class BITMAPINFOHEADER(ctypes.Structure):
        _fields_ = [
            ("biSize", ctypes.c_uint32),
            ("biWidth", ctypes.c_int32),
            ("biHeight", ctypes.c_int32),
            ("biPlanes", ctypes.c_uint16),
            ("biBitCount", ctypes.c_uint16),
            ("biCompression", ctypes.c_uint32),
            ("biSizeImage", ctypes.c_uint32),
            ("biXPelsPerMeter", ctypes.c_int32),
            ("biYPelsPerMeter", ctypes.c_int32),
            ("biClrUsed", ctypes.c_uint32),
            ("biClrImportant", ctypes.c_uint32),
        ]

    return BITMAPINFOHEADER()


def _window_text(user32, ctypes, hwnd) -> str:
    length = int(user32.GetWindowTextLengthW(hwnd))
    if length <= 0:
        return ""
    buf = ctypes.create_unicode_buffer(length + 1)
    user32.GetWindowTextW(hwnd, buf, length + 1)
    return buf.value


def _class_name(user32, ctypes, hwnd) -> str:
    buf = ctypes.create_unicode_buffer(256)
    user32.GetClassNameW(hwnd, buf, 256)
    return buf.value


def _win32():
    import ctypes
    from ctypes import wintypes

    return ctypes, wintypes
