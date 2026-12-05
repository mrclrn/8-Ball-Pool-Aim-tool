"""Grab the scrcpy (or other mirrored) window from the Windows desktop.

The frame is what is actually on screen, so a covered window captures whatever
is drawn on top of it. Coordinates returned by :meth:`Frame.to_screen` are in
Qt-style logical pixels when ``scale`` is the overlay's device pixel ratio.
"""

from __future__ import annotations

import shutil
import subprocess  # nosec B404
import sys
import time
from dataclasses import dataclass
from typing import Any

import numpy as np

_SRCCOPY = 0x00CC0020
_BI_RGB = 0
_DIB_RGB_COLORS = 0
_PW_CLIENTONLY = 1
_PW_RENDERFULLCONTENT = 2
_WM_CLOSE = 0x0010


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


def close_mirror(title_hint: str = "") -> None:
    """Ask the scrcpy mirror window to close. Does not touch consoles or Pool Aim."""
    if not sys.platform.startswith("win"):
        return
    ctypes, _wintypes = _win32()
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    seen: set[int] = set()
    deadline = time.monotonic() + 2.5
    while time.monotonic() < deadline:
        try:
            hwnd = find_hwnd(title_hint)
        except CaptureError:
            return
        klass = _class_name(user32, ctypes, hwnd)
        title = _window_text(user32, ctypes, hwnd)
        if not is_scrcpy_host(title, klass):
            return
        if hwnd not in seen:
            user32.PostMessageW(hwnd, _WM_CLOSE, 0, 0)
            seen.add(hwnd)
        time.sleep(0.15)


def start_mirror() -> str | None:
    """Restart scrcpy in view-only mode so the PC mouse never reaches the phone.

    Returns ``"started"``, or an error message.
    """
    if not sys.platform.startswith("win"):
        return "The mirror can only be started on Windows"
    close_mirror()
    _stop_scrcpy_processes()
    time.sleep(0.6)
    scrcpy = shutil.which("scrcpy")
    if not scrcpy:
        return "scrcpy was not found on PATH"
    # --stay-awake needs control; it cannot be combined with --no-control.
    command = [scrcpy, "--no-control", "--pause-on-exit=false", "--fullscreen"]
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    log_path = _scrcpy_log_path()
    try:
        log_path.parent.mkdir(parents=True, exist_ok=True)
        handle = log_path.open("wb")
    except OSError:
        handle = subprocess.DEVNULL
    else:
        _SCRCPY_LOG_HANDLES.append(handle)
    try:
        proc = subprocess.Popen(  # nosec B603  # noqa: S603
            command,
            creationflags=flags,
            stdin=subprocess.DEVNULL,
            stdout=handle,
            stderr=subprocess.STDOUT,
        )
    except OSError as ex:
        return f"Could not start scrcpy ({ex})"
    time.sleep(1.2)
    if proc.poll() is not None:
        detail = _last_scrcpy_error(log_path)
        return detail or "scrcpy exited immediately"
    return "started"


_SCRCPY_LOG_HANDLES: list = []


def _scrcpy_log_path():
    from pathlib import Path

    return Path(__file__).resolve().parents[3] / "logs" / "scrcpy.log"


def _last_scrcpy_error(path) -> str:
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return ""
    errors = [line.strip() for line in lines if "ERROR" in line]
    if errors:
        return errors[-1]
    return (lines[-1].strip() if lines else "")[:160]


def _stop_scrcpy_processes() -> None:
    """End leftover scrcpy.exe processes, including a console waiting for a key."""
    try:
        subprocess.run(  # nosec B603 B607  # noqa: S603 S607
            ["taskkill", "/IM", "scrcpy.exe", "/F"],
            check=False,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=5,
        )
    except (OSError, subprocess.TimeoutExpired):
        pass


def grab(title_hint: str = "", scale: float = 1.0) -> Frame:
    """Copy the best matching visible window client area from the screen."""
    if not sys.platform.startswith("win"):
        raise CaptureError("Window capture is only available on Windows")
    hwnd = find_hwnd(title_hint)
    return _blit_client(hwnd, scale if scale and scale > 0 else 1.0, from_screen=True)


def grab_hwnd(title_hint: str = "", scale: float = 1.0) -> Frame:
    """Copy the scrcpy window itself so an overlay on top is not in the pixels."""
    if not sys.platform.startswith("win"):
        raise CaptureError("Window capture is only available on Windows")
    hwnd = find_hwnd(title_hint)
    logical = scale if scale and scale > 0 else 1.0
    try:
        return _blit_client(hwnd, logical, from_screen=False)
    except CaptureError:
        return _blit_client(hwnd, logical, from_screen=True)


_CONSOLE_CLASSES = frozenset({"ConsoleWindowClass", "CASCADIA_HOSTING_WINDOW_CLASS"})
_CONSOLE_TITLE_MARKERS = ("powershell", "cmd.exe", "windows terminal", "command prompt")
_EDITOR_CLASSES = frozenset({"Chrome_WidgetWin_1", "Chrome_WidgetWin_0"})
_EDITOR_TITLE_MARKERS = ("cursor", "visual studio code", "code - insiders")


def is_console_window(title: str, klass: str) -> bool:
    """True for a shell or Terminal host, including the scrcpy console."""
    if klass in _CONSOLE_CLASSES:
        return True
    low = title.lower()
    return any(marker in low for marker in _CONSOLE_TITLE_MARKERS)


def is_editor_window(title: str, klass: str) -> bool:
    """True for Cursor / VS Code / other Electron editor frames."""
    if klass in _EDITOR_CLASSES:
        return True
    low = title.lower()
    return any(marker in low for marker in _EDITOR_TITLE_MARKERS)


def is_scrcpy_host(title: str, klass: str) -> bool:
    """True only for the phone mirror window, never an editor that mentions scrcpy."""
    if is_editor_window(title, klass) or is_console_window(title, klass):
        return False
    return klass == "SDL_app"


def window_score(title: str, klass: str, title_hint: str = "") -> int:
    """Rank a candidate mirror window. ``0`` means skip it.

    SDL / device titles beat a window whose caption merely contains ``scrcpy``,
    so the console started with the mirror is not captured instead of the game.
    Cursor titles often include the word scrcpy (open plan files); those must score 0.
    """
    if not title or title.strip() in {"Pool Aim", "Program Manager"}:
        return 0
    if is_editor_window(title, klass) or is_console_window(title, klass):
        return 0
    hint = (title_hint or "").strip().lower()
    low = title.lower()
    if hint and hint in low:
        return 100
    if klass == "SDL_app":
        return 90
    if "sm-" in low or "sm_" in low:
        return 80
    if "scrcpy" in low:
        return 50
    return 0


def find_hwnd(title_hint: str = "") -> int:
    """Return an HWND for scrcpy / the hinted title, or raise :class:`CaptureError`."""
    ctypes, wintypes = _win32()
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    found: list[tuple[int, int, int]] = []

    enum_proc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def _visit(hwnd, _lparam):
        if not user32.IsWindowVisible(hwnd):
            return True
        title = _window_text(user32, ctypes, hwnd)
        rect = wintypes.RECT()
        user32.GetClientRect(hwnd, ctypes.byref(rect))
        area = max(0, int(rect.right)) * max(0, int(rect.bottom))
        if area < 200 * 200:
            return True
        klass = _class_name(user32, ctypes, hwnd)
        score = window_score(title, klass, title_hint)
        if score:
            found.append((score, area, int(hwnd)))
        return True

    callback = enum_proc(_visit)
    user32.EnumWindows(callback, 0)
    if not found:
        raise CaptureError("No scrcpy window found. Start the mirror, or set a window title hint.")
    found.sort(key=lambda item: (item[0], item[1]), reverse=True)
    return found[0][2]


def _blit_client(hwnd: int, scale: float, from_screen: bool = True) -> Frame:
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

    src_dc = user32.GetDC(0 if from_screen else hwnd)
    if not src_dc:
        raise CaptureError("Could not read the desktop" if from_screen else "Could not read the mirror window")
    mem_dc = gdi32.CreateCompatibleDC(src_dc)
    bitmap = gdi32.CreateCompatibleBitmap(src_dc, width, height)
    if not mem_dc or not bitmap:
        if bitmap:
            gdi32.DeleteObject(bitmap)
        if mem_dc:
            gdi32.DeleteDC(mem_dc)
        user32.ReleaseDC(0 if from_screen else hwnd, src_dc)
        raise CaptureError("Could not allocate a capture bitmap")

    old = gdi32.SelectObject(mem_dc, bitmap)
    copied = False
    try:
        if not from_screen:
            copied = bool(
                user32.PrintWindow(hwnd, mem_dc, _PW_RENDERFULLCONTENT | _PW_CLIENTONLY)
                or user32.PrintWindow(hwnd, mem_dc, _PW_RENDERFULLCONTENT)
            )
        if not copied:
            src_x = origin.x if from_screen else 0
            src_y = origin.y if from_screen else 0
            if not gdi32.BitBlt(mem_dc, 0, 0, width, height, src_dc, src_x, src_y, _SRCCOPY):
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
        user32.ReleaseDC(0 if from_screen else hwnd, src_dc)

    bgr = np.ascontiguousarray(np.flipud(pixels)[:, :, :3])
    if not from_screen and int(bgr.max()) < 8:
        raise CaptureError("The mirror window copy was empty")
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
