---
name: Fullscreen + cue fix
overview: Launch scrcpy fullscreen, fix the ball classifier, then record two real games (--recording, 2 frames/s), pre-sort every ball crop into label + pose folders for you to review, and use the reviewed crops as a template bank for ball recognition.
todos:
  - id: fullscreen
    content: Launch scrcpy with --fullscreen and snap overlay to it on start
    status: completed
  - id: ring-classifier
    content: Replace inner-disk classifier with ring sampling; tests for solid-with-white-number
    status: completed
  - id: recording-flag
    content: Add --recording flag that saves 2 mirror frames per second to recordings/<session>/frames
    status: completed
  - id: presort-tool
    content: "tools/presort_balls.py: crop every detected ball, pre-label (cue/eight/solid/stripe) + pose bucket, write review folders"
    status: completed
  - id: template-bank
    content: Build template bank from reviewed folders; nearest-neighbour classifier used by detect_balls and cue tracking
    status: completed
  - id: simplify-cue
    content: Single cue rule from labels; remove stick heuristics and white-cue injection in tracking
    status: completed
isProject: false
---

# Fullscreen mirror + ball sprite catalog

## Root cause

The public version had no vision at all, so there is no better original to go back to. All the cue code comes from our own commits.

The likely bug: [`_classify_disk`](src/pool_aim/vision/balls.py) samples only `radius * 0.55` around the centre. Every numbered ball has a **white number circle** there, and stripes are white in the middle, so the 6, the 7 and stripes read as "white".

## Idea (Mario Kart sprites)

8 Ball Pool draws each ball from a limited set of looks: the stripe band at some angle, the number circle visible or rolled away, and so on. Instead of guessing from colour fractions, we collect those looks from real play, you confirm them, and recognition matches new crops against that catalog.

```mermaid
flowchart LR
  Play["You play 2 games"] --> Rec["--recording: 2 frames/s"]
  Rec --> Presort["presort: crop balls, label + pose"]
  Presort --> Review["You move wrong crops between folders"]
  Review --> Bank["Template bank"]
  Bank --> Vision["detect_balls + cue tracking"]
```

## 1. scrcpy fullscreen

In [`src/pool_aim/vision/capture.py`](src/pool_aim/vision/capture.py) `start_mirror()`, add `--fullscreen`. On start, snap the overlay onto the mirror with `_snap_overlay_to_frame` from the first `grab_hwnd`.

## 2. Ring classifier (needed for pre-sorting)

Replace `_classify_disk` with ring sampling at `0.6r` to `0.95r`, which skips the number circle:

- **cue**: the ring is mostly white
- **stripe**: coloured band plus white sides
- **solid**: the ring is mostly saturated
- **eight**: the ring is mostly dark

Test: a green disk with a white centre dot must come out as `solid`.

## 3. `--recording`

In [`src/pool_aim/app.py`](src/pool_aim/app.py) `parse_args`, add `--recording`. When it is set, a `QTimer` at 500 ms calls `grab_hwnd` and writes `recordings/<YYYYMMDD-HHMMSS>/frames/000123.jpg`, plus `session.json` (mirror size and the table rect if corners were picked). The overlay stays usable. A toast shows the frame count every 30 s. `recordings/` goes in `.gitignore`.

Two games of about 10 minutes each come to roughly 2,400 frames, or about 250 MB as JPEG.

## 4. Pre-sort tool

New [`tools/presort_balls.py`](tools/presort_balls.py) `<session dir>`:

1. Find the table from the picked corners in `session.json`. If there are none, use the pocket detector, and skip any frame without a table.
2. Run `detect_balls`, then crop each ball to 48x48 centred on it, with a circular mask.
3. Pre-label each crop with the ring classifier: `cue`, `eight`, `solid`, `stripe`, or `unknown`.
4. Assign a pose bucket:
   - **stripe**: band angle in 8 buckets of 22.5 degrees, from the principal axis of the saturated pixels.
   - **solid / stripe**: number circle visible or hidden.
   - **cue / eight**: a single pose.
5. Drop near-duplicates (the same ball not moving between frames).
6. Write `dataset/review/<label>/<pose>/<frame>_<i>.png`, plus `dataset/review/contact_sheet_<label>.jpg` so you can scan each class quickly.

## 5. Your review

Move any wrong PNG into the right folder, or into `dataset/review/reject/`. When you are done, rename `review` to `reviewed`. No extra UI; this is plain File Explorer.

## 6. Template bank

New [`src/pool_aim/vision/catalog.py`](src/pool_aim/vision/catalog.py):

- On first use, load `dataset/reviewed/**.png`. Normalise each crop (resize to 24x24, masked, HSV) and keep one feature vector per crop, tagged with its label.
- `classify_crop(crop)` returns the k=5 nearest-neighbour vote with a confidence. Below the confidence threshold it falls back to the ring classifier.
- `detect_balls` uses `classify_crop` when the catalog exists.

Test on a held-out 10% of the reviewed crops, and print per-class accuracy with `tools/eval_catalog.py`.

## 7. Simple cue rule

Each tick, take the balls labelled `cue`:

- exactly one: use it
- several: use the one nearest the last C position
- none: keep C where it is

Remove [`src/pool_aim/vision/stick.py`](src/pool_aim/vision/stick.py) and its tests.

## Order

Fullscreen and the ring classifier come first, so recording and pre-sorting give usable folders. After that you play the two games and review. The template bank and the simplified cue rule come last.

## Out of scope

- Neural networks (nearest neighbour over the reviewed crops is enough to start).
- Identifying ball numbers (only label and pose for now).
