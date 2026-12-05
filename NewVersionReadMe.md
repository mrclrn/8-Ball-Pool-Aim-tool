# Pool Aim — vision scan

A transparent aiming overlay for pool, plus an optional local scan for **8 Ball Pool** mirrored with scrcpy.

Press **T** and click the four corner pockets. **Space** then reads the mirror on this PC, finds the cue ball, reads solids or stripes from the ball icons under your name, and draws up to **three** shots.

It does not click, inject into, or talk to the game. Nothing is sent off this computer.

> Many online games forbid aiming aids and may ban accounts that use them. Use this for practice, offline play, or where it is allowed.

## What changed

| Before | Now |
|---|---|
| You drag the table and both ball markers by hand | **T** then four corner clicks set the table; **Space** puts **C** on the cue ball |
| `1`–`6` send a ball to a pocket | `1` `2` `3` switch the three suggested shots. Pocket drop is **Shift+1**–**Shift+6** |
| No screen reading | Scan reads the scrcpy window only, and only when you ask |
| One object ball (`8`) | Suggestions use **your** balls: solids, stripes, or any numbered ball while the table is open. The 8 is suggested only after your group is gone |

Shots are direct when the path is clear. A one-rail bank is used only when it is clearly easier. Double banks, spin, and a continuous scan loop are not in this version.

## Install

Python 3.9+ on Windows. scrcpy and a phone in USB debugging.

```powershell
cd c:\github\8-Ball-Pool-Aim-tool
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

`requirements.txt` includes PyQt5, numpy, and opencv. Window capture itself is Windows-only.

## Play

Two windows: the phone mirror, and this overlay on top of it.

```powershell
.\.venv\Scripts\python.exe aim.py
```

That one command starts fullscreen view-only scrcpy, then snaps the overlay onto it. `.\Start-PoolAim.ps1` does the same thing.

1. Put the game in landscape. The mirror opens fullscreen; play on the phone.
2. Press **T**, then click the four corner pockets (top-left, top-right, bottom-right, bottom-left). Press **Space** for a shot: a line from the cue ball through a crosshair, and pocket lines meeting just inside the target pocket.
3. Press **1**, **2**, or **3** to switch shots. Press **Space** again after the balls move. Press **T** again if the table outline drifts.

Record two games for the ball catalog with `.\.venv\Scripts\python.exe aim.py --recording`, then `python tools\presort_balls.py recordings\<session>`. Review `dataset/review/`, rename it to `dataset/reviewed`, and restart.

The overlay flashes away during the scan so its own white pocket rings are not mistaken for the holes.

### If the scan misses

- The mirror window must be visible. A covered window captures whatever is drawn on top of it.
- Settings (**O** or the ☰ button): **Your HUD side** defaults to **Left**. Switch to **Right** if your name is on the other side.
- **Window title contains…** if more than one window is open. A fragment of the scrcpy title is enough (for example `SM-S711W`).
- Turn **Vision scan** off to go back to dragging the table and markers by hand.

## Controls

| Action | Key |
|---|---|
| Cover the mirror, then click 4 corner pockets | `T` |
| Suggest 3 shots | `Space` |
| Suggested shot 1 / 2 / 3 | `1` `2` `3` |
| Send the last-moved ball to a pocket | `Shift+1` … `Shift+6` |
| Lock / unlock the table | `Enter` |
| Move the table (unlocked) | Drag inside it |
| Resize the table (unlocked) | Drag the white grips |
| Pick up / drop **C** or **8** | Click, move, click |
| Swap cue and object | `X` |
| Ghost ball / HUD / animations | `G` / `H` / `A` |
| Colour theme | `C` |
| Reset | `R` |
| Settings | `O` |
| Cover the screen | `F11` |
| Save / load | `Ctrl+S` / `Ctrl+L` |
| Help | `F1` |
| Cancel, then quit | `Esc` |

## What the scan uses

- **Table.** Six dark pocket holes in two rows of three. Cloth colour is ignored, so a different table skin still fits.
- **Balls.** Circles on the cloth. The cue is the white ball. Stripes show a white centre; solids are mostly colour; the 8 is black.
- **Your group.** The row of ball icons under the name on the left (or the right, if you toggle it). Empty sockets mean the table is still open.
- **Shots.** For each of your balls and each pocket: cut angle, travel, and whether another ball blocks the path. The easiest three are kept.

Settings are saved in `%APPDATA%\pool-aim\config.json`, including `player_side`, `vision_enabled`, and `window_title_hint`.

## Manual aiming

Space is optional. Drag the outline onto the cloth, put **C** on the cue ball and **8** on the object ball, and read the ghost ball and bank lines as before. Without a scan, `1` `2` `3` do not move a ball; use **Shift+1**–**Shift+6**.
