---
name: View-only scrcpy
overview: Restart scrcpy in view-only mode (`--no-control`) so PC mouse never reaches the phone, and make the overlay eat all clicks (including transparent pixels) so they stay on the aim tool.
todos:
  - id: restart-nocontrol
    content: Close existing scrcpy window and start with --no-control --stay-awake
    status: completed
  - id: overlay-hits
    content: Near-invisible fill so overlay receives clicks on empty pixels; view-only toast/note
    status: completed
isProject: false
---

# View-only mirror (phone plays, PC aims)

Clicks on the PC currently reach the game because (1) scrcpy injects mouse as phone touches and (2) fully transparent overlay pixels click through to scrcpy. You play on the phone; the PC only drives the overlay.

No scrcpy fork. Use the official **`--no-control`** flag (view-only: no mouse/keyboard injected).

## Restart scrcpy view-only

In [`src/pool_aim/vision/capture.py`](src/pool_aim/vision/capture.py) `start_mirror()`:

1. If a mirror HWND exists (`find_hwnd`), `PostMessage(WM_CLOSE)` it (not the console, not Pool Aim).
2. Wait briefly until that window is gone (or a short timeout).
3. Launch `[scrcpy, "--stay-awake", "--no-control"]` the same way as today (`CREATE_NEW_CONSOLE`).

Always do this on overlay start (you chose restart even if scrcpy was already open with control). `--no-mirror` still skips this.

Toast something like “Mirror is view-only · play on the phone”.

## Overlay captures every click

In [`src/pool_aim/app.py`](src/pool_aim/app.py) `paint_scene`, fill the widget with `QColor(0, 0, 0, 1)` before drawing guides so Windows hit-tests the overlay instead of punching through 0-alpha pixels. Visual change should be invisible; table lines stay as they are.

Do not set `WA_TransparentForMouseEvents`.

## Copy

One line in the settings muted note and the T/start toast: play on the phone; mouse on the PC is for the overlay only.

## Out of scope

- Forking or rebuilding scrcpy.
- A toggle to turn phone control back on.
- Blocking the physical phone (that remains the way you play).
