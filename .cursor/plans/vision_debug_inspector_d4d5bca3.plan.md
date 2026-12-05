---
name: Vision debug inspector
overview: Add a second Qt window (`--debug`) on the overlay process that shows live 1 Hz vision values, ball crops, shots, corners, live scrcpy cursor coordinates, and a notes box so you can flag what looks wrong for later analysis.
todos:
  - id: debugsnap
    content: Add DebugSnapshot builder (InGame, PlayerKind full/stripe, balls+crops, shots, corners, issues)
    status: completed
  - id: debug-window
    content: Independent movable Qt inspector (title bar, any monitor); chips, ball grid, shots, corners, issues, notes
    status: completed
  - id: notes-jsonl
    content: Save notes with tags + snapshot (+ optional jpg) to logs/debug-notes.jsonl
    status: completed
  - id: cursor-xy
    content: Live cursor coords over scrcpy (image + overlay + table) in the inspector; click/copy into notes
    status: completed
  - id: wire-1hz
    content: python -m pool_aim --debug and F12; refresh from existing 1 Hz track timer
    status: completed
  - id: tests
    content: Tests for PlayerKind mapping, InGame, notes roundtrip
    status: completed
isProject: false
---

# Vision debug inspector

Second **opaque Qt window** on the same process as the overlay (`python -m pool_aim --debug`). Same-process is required for 1 Hz ball crops from the last capture without dumping a photo album every tick. The transparent overlay stays click-through; this window is a normal inspector you can type into.

F12 also toggles the window if you launched without the flag.

## Movable across the desktop (required)

The overlay is `FramelessWindowHint | WindowStaysOnTopHint | Tool` and can cover the whole screen. The debug inspector must **not** inherit those flags.

- Independent top-level window: **parent `None`**, not a child of `Overlay` (a child cannot be dragged off the overlay / scrcpy fullscreen)
- Normal chrome: title bar, min/max/close (`Qt.Window`, not `FramelessWindowHint`, not `Tool`)
- Drag by the title bar to **any monitor**; do not snap or lock to the scrcpy/overlay geometry
- Optional `WindowStaysOnTopHint` so it stays visible over fullscreen scrcpy, but it must remain movable and resizable
- Closing or F12 hides it; does not quit the overlay

## Cursor coordinates over scrcpy (required)

The overlay already sits on the mirror and has `setMouseTracking(True)` / `mouseMoveEvent`. While the pointer is over that surface (the game you see in scrcpy), stream coords to the inspector **on mouse move**, not at 1 Hz.

Show a live **Cursor** chip/line:

- **image** `ix, iy` — same pixel space as `detect_balls` / `CornerPos` (via existing `_local_to_image` + last capture). This is the number you write in notes (“corner should be 412, 301”).
- **overlay** `ox, oy` — overlay-local point
- **table** `tx, ty` — overlay point minus table origin, or normalized 0–1 in the locked rectangle when corners exist

If the pointer is over the debug window (or off the overlay), keep **last** scrcpy hover and mark it stale (`last` vs `live`). Click the coord line (or a **Copy xy** button) to insert `image=(ix, iy)` into the notes box.

Saving a note stores `cursor: {image, overlay, table}` from that last hover so later analysis can compare to a ball/corner.

Do not send mouse into the phone (`--no-control` stays). Overlay mouse events are local only.

## Snapshot at 1 Hz

Reuse the existing `_track_timer` (already 1000 ms in [src/pool_aim/app.py](src/pool_aim/app.py)). Each tick: grab frame (already happens for cue tracking) → build a frozen `DebugSnapshot` → push to the inspector.

New module [src/pool_aim/vision/debugsnap.py](src/pool_aim/vision/debugsnap.py) (no Qt) so tests can assert fields without the UI:

- `InGame: bool` — `is_game_frame` (six pocket holes), plus `scene` string (`game` / `menu`)
- `PlayerKind` — `"stripe"` | `"full"` | `"open"` (`full` = solids; map from HUD `group`)
- `PlayerSide` — `left` / `right`
- `Remaining` — count on your strip
- `HudLeft` / `HudRight` — solids/stripes counts
- `Balls` — list of `{number, kind, x, y, r, crop_bgr}` from `detect_balls` + `fit_to_hud` on the last capture
- `NextShotBallToAim` — up to 3 legal targets from `top_shots` (number, kind, xy)
- `NextShotTrajectory` — up to 3 `Candidate`s: pocket index, mode, length, score, bounce
- `CornerPos` — tl/tr/br/bl from `track_locks` (local + image xy); missing corners marked
- `CuePos` — tracked C (`p1`) vs detected cue
- `LastScan` — last Space/T `code` + message (`menu`, `no_cue`, `shots`, …)
- `Capture` — frame size, age_ms, scale
- `Issues` — auto heuristics (see below)

Ball pictures: 48×48 `crop_ball` thumbnails labeled `0–15` / kind. Missing detections show an empty slot so you can see “vision dropped the 10”.

```mermaid
flowchart LR
  scrcpy[scrcpy_frame]
  overlay[Overlay_1Hz]
  snap[DebugSnapshot]
  ui[DebugWindow]
  notes[debug-notes.jsonl]
  scrcpy --> overlay --> snap --> ui
  ui --> notes
```

## Extra values worth watching

These catch the bugs we already hit more often than the core list:

- **LastScan code** — why Space did nothing (`menu` vs `no_cue` vs `no_shot`)
- **Cue: tracked vs detected** — C jumping onto 6/7
- **Pocket grid** — 6 fitted hole centres vs `CornerPos` (table rectangle drift)
- **HUD vs table counts** — remaining icons vs balls of that kind on the cloth (mismatch = wrong group or bad IDs)
- **Twin / number confidence** — `classify_number` conf per ball (low conf highlighted)
- **Legal vs ignored balls** — which detections `legal_balls` dropped
- **Capture age** — if grab stalls, values are stale
- **Suggestion index** — which of the 3 the overlay is currently drawing
- **Cursor image xy** — hover over the mirror to annotate where a ball or corner should be

Auto `Issues` strings (no ML): e.g. `InGame true but HUD remaining 0`, `PlayerKind stripe but 0 stripes on table`, `only 3 corners locked`, `two cues`, `capture age > 2s`.

## Notes section (for later analysis)

Bottom of the window: **Notes**.

- Text box + **Save note** (and Ctrl+Enter)
- Optional checkboxes: tag the note to `InGame`, `PlayerKind`, `Balls`, `Shots`, `Corners`, or `Other`
- Snapshot of **current values** (JSON, no full-res frame by default) is stored with the note
- Optional **attach last capture** checkbox writes a jpg next to the note
- Append-only [logs/debug-notes.jsonl](logs/debug-notes.jsonl) (gitignored via existing `logs/`)

Each line: `{t, tags, note, issues, snapshot, cursor, shot?}`. That is the later-analysis log (alongside `agent-latest.json`).

## UI layout ([src/pool_aim/debug_window.py](src/pool_aim/debug_window.py))

Opaque `QMainWindow` / `QWidget` with a **standard title bar**, ~900×700, created with `parent=None`. Always-on-top optional; never frameless.

- Header chips: `InGame`, `PlayerKind`, `Remaining`, `LastScan`, capture age, **live Cursor image xy**
- Grid of ball crops (cue + 1–15)
- Table of 3 shots (ball, pocket, mode, length, score) + polyline sketch of `NextShotTrajectory` on a mini table using `CornerPos`
- Corner list with xy
- Auto **Issues** list (red)
- Notes box

Wire: `parse_args` `--debug`; `Overlay` holds `DebugWindow`; 1 Hz refresh only if the window is visible.

## Tests

- `test_debugsnap_maps_full_and_stripe` — HUD `solids` → `PlayerKind full`
- `test_debugsnap_ingame_false_on_menu` — existing menu fixture / `is_game_frame`
- `test_debug_notes_roundtrip` — tmp jsonl write (includes cursor xy when present)
- Existing vision tests stay green (`--basetemp` as today)

## Out of scope

No second process, no injecting into Cursor, no changing shot ranking in this pass (inspector only).
