---
name: Menu track corners cue
overview: Add settings-menu buttons to pick each corner pocket and the cue ball once, then follow those five points at 1 Hz from scrcpy window captures (no overlay flash) using local template matching.
todos:
  - id: grab-hwnd
    content: Add PrintWindow/window-DC grab so tracking does not hide the overlay
    status: completed
  - id: track-module
    content: Add patch crop + matchTemplate helper with synthetic tests
    status: completed
  - id: menu-pick-timer
    content: Menu TL/TR/BR/BL/Cue pick buttons; 1 Hz timer updates table + cue
    status: completed
isProject: false
---

# Menu pick + 1 Hz track

## Goal

In the settings panel, pick **each corner** and the **cue ball** by clicking the overlay once. After all five are set, grab the scrcpy window **every second** and move the table + cue marker to follow them. Do **not** auto-run Space (shot ranking) every tick — only track geometry; Space stays a user action.

## Why not hide-and-scan

Today [`_capture`](src/pool_aim/app.py) hides the overlay and BitBlts the **screen**, so a 1 Hz loop would flash. Tracking grabs must copy the **scrcpy HWND** itself (`PrintWindow`, fall back to `GetDC(hwnd)` + `BitBlt`) so the overlay can stay up.

## Capture

In [`src/pool_aim/vision/capture.py`](src/pool_aim/vision/capture.py):

- Add `grab_hwnd(title_hint, scale)` that uses `PrintWindow` (`PW_RENDERFULLCONTENT` when available) of the same `find_hwnd` target.
- Keep existing `grab()` for Space (hide overlay, screen blit) so pocket/ball CV is unchanged.
- Tracking and template crops use `grab_hwnd` only.

## Track patches

New [`src/pool_aim/vision/track.py`](src/pool_aim/vision/track.py):

- `crop_patch(bgr, x, y, size)` — square around a click, clamped to the image.
- `find_patch(bgr, patch, last_xy, search)` — `matchTemplate` (`TM_CCOEFF_NORMED`) in a window around the last position (about 8% of the frame, min ~80 px). Return `(x, y, score)` or `None` if score &lt; 0.55.

Unit tests on a synthetic image: draw a blob, crop it, shift it, assert the match lands nearby.

## Overlay + menu

In [`src/pool_aim/app.py`](src/pool_aim/app.py) settings panel (below Vision), replace the single “Center (T)” row with:

- **TL / TR / BR / BL / Cue** buttons
- Status line, e.g. `TL TR BR BL Cue` with a check once each has a patch
- Keep **T** as sequential four-corner pick (same as today), then it still does not start tracking until Cue is picked too

Pick flow:

1. Button (or T) sets `pick_target` to `tl|tr|br|bl|cue`.
2. Next left-click on the overlay: `grab_hwnd`, map click → image pixels, store point + patch.
3. If four corners exist, `table_rect = rect_from_corners(...)` (existing helper) and `fitted = True`.
4. If cue exists, set `p1` from that point.

When all five patches exist, start a `QTimer` at **1000 ms**. Each tick:

1. `grab_hwnd` (overlay stays visible).
2. Relocate each of the five patches.
3. Update `table_rect` and `p1`; `_keep_points_inside()`.
4. If a match fails, keep the last pose (no toast spam). If the window is gone, stop the timer and toast once.

Stop the timer on Reset, Vision off, or failed window. Re-picking a corner/cue replaces that patch and continues.

Esc still cancels an in-progress pick (same as calibrate cancel).

## Out of scope

- Perspective warp (table stays axis-aligned).
- Auto shot suggestions every second.
- Tracking object balls besides the cue.
