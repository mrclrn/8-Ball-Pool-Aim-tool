---
name: Manual T corner fit
overview: T failed because capture grabbed the scrcpy console (not the game). Change T into a 4-corner click calibrate after snapping the overlay onto the real mirror, and fix window selection so Space can still scan the table.
todos:
  - id: fix-hwnd
    content: Prefer SDL/device mirror over scrcpy console in find_hwnd
    status: completed
  - id: corner-mode
    content: "T: snap overlay to mirror, then collect TL/TR/BR/BL clicks and set table_rect"
    status: completed
  - id: tests-docs
    content: Add rect_from_corners test; update T shortcut/help copy
    status: completed
isProject: false
---

# Manual 4-corner T calibrate

## What the screenshots show

All five T presses logged `no_pockets` and saved frames that are **Windows Terminal / scrcpy console text**, not the phone mirror:

- [logs/scan.log](logs/scan.log): `T ERR no_pockets image=1481x761` × 5
- Example: [logs/20261203-122156-T.jpg](logs/20261203-122156-T.jpg) — console output, zero pockets

So auto pocket vision never had a chance. In [src/pool_aim/vision/capture.py](src/pool_aim/vision/capture.py), `find_hwnd` scores any title containing `"scrcpy"` at **90**, above `SDL_app` (**80**). `start_mirror` launches with `CREATE_NEW_CONSOLE`, so the console often beats the real SDL mirror.

```mermaid
flowchart LR
  TPress[Press T] --> FindHwnd[find_hwnd]
  FindHwnd -->|bug today| Console[Terminal title has scrcpy]
  FindHwnd -->|desired| Mirror[SDL_app SM-S711W]
  Console --> NoPockets[detect_table fails]
  Mirror --> Corners[4-corner calibrate]
```

## Approach

**T becomes guided corner fit** (your idea). Mid pockets stay derived from geometry via existing `pocket_centers` (midpoints of the long rails). Keep the overlay axis-aligned `QRectF` model — no perspective warp.

Concrete T flow:

1. Resolve the real mirror HWND (after the capture fix) and snap the overlay geometry onto that client area (same window move as today’s `center_on_mirror`, without pocket CV).
2. Enter calibrate mode: toast **“Click top-left pocket”**, then TR → BR → BL.
3. Each left-click records a local overlay point; draw numbered crosshair markers while picking; **Esc** cancels.
4. After 4 clicks, build the table rect (same averaging idea as `rect_from_pockets`):

```python
left = (tl.x + bl.x) / 2
right = (tr.x + br.x) / 2
top = (tl.y + tr.y) / 2
bottom = (bl.y + br.y) / 2
```

5. Set `table_rect`, `_normalize_rect()`, `fitted = True`, clear suggestions, toast that the table is set. **Space** still runs vision shots (needs the capture fix).

Do **not** call `detect_table` on T anymore. Leave [src/pool_aim/vision/table.py](src/pool_aim/vision/table.py) in place for tests / possible later use.

## Capture fix (required for Space)

In [src/pool_aim/vision/capture.py](src/pool_aim/vision/capture.py) `find_hwnd`:

- Prefer `SDL_app` and device-like titles (`sm-` / `sm_`).
- Demote or skip console hosts: class names like `ConsoleWindowClass`, `CASCADIA_HOSTING_WINDOW_CLASS`, and titles that look like a shell (`powershell`, `cmd.exe`, `windows terminal`) even if they contain `"scrcpy"`.
- Keep optional `window_title_hint` as the highest priority when set.

## UI / wiring

Primary edits in [src/pool_aim/app.py](src/pool_aim/app.py):

- Replace `center_on_mirror` body with: snap-to-mirror + start corner mode (state: list of up to 4 points + prompt index).
- Hook `mousePressEvent` / Esc / paint to collect and show the four corners.
- Update shortcut string for T (help + toast): e.g. “Click 4 corner pockets”.
- Settings “Center (T)” button uses the same path.

Small pure helper (either in [src/pool_aim/geometry.py](src/pool_aim/geometry.py) or next to table helpers): `rect_from_corners(tl, tr, br, bl) -> Rect` with a unit test in [tests/test_geometry.py](tests/test_geometry.py) / vision tests.

## Out of scope

- Re-tuning dark-blob auto pocket CV for real game frames (not exercised by these logs).
- Perspective / rotated table quads (current maths assume axis-aligned rails).
