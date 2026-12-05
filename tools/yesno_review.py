"""Random frames: a wide crop with a red circle on a guessed ball. Press Y or N."""

from __future__ import annotations

import argparse
import json
import random
import sys
from pathlib import Path

from PyQt5 import QtCore, QtGui, QtWidgets

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
RECORDINGS = ROOT / "recordings"

from pool_aim.vision.balls import (  # noqa: E402
    Ball,
    classify_ring,
    crop_ball,
    detect_balls,
    is_break_rack,
    stripe_score,
)
from pool_aim.vision.numbers import ball_choices, describe_ball, kind_from_number, swatch_bgr  # noqa: E402
from pool_aim.vision.table import detect_table  # noqa: E402
from pool_aim.vision.track import pick_labelled_cue  # noqa: E402

LOG = ROOT / "dataset" / "labeled" / "answers.jsonl"
LABELED = ROOT / "dataset" / "labeled"

PAD = 280
VIEW = 820
KINDS = {"cue": "cue", "stripe": "stripe", "full": "solid", "solid": "solid", "all": "all"}


class ReviewWindow(QtWidgets.QWidget):
    def __init__(self, sample: list, want: str):
        super().__init__()
        self.sample = sample
        self.want = want
        self.i = 0
        self.yes = 0
        self.no = 0
        self.history: list[dict] = []
        title = (
            "Y = guess is right   or pick the real ball in the list   Back / B = undo"
            if want == "all"
            else f"Y = only one {want} in the red circle   N = not / extra balls   Back / B = undo"
        )
        self.setWindowTitle(title)
        self.image = QtWidgets.QLabel(self)
        self.image.setAlignment(QtCore.Qt.AlignCenter)
        self.caption = QtWidgets.QLabel(self)
        self.caption.setAlignment(QtCore.Qt.AlignCenter)
        self.caption.setWordWrap(True)
        self.caption.setStyleSheet("font-size:22px;font-weight:600;color:#111;")
        self.swatch = QtWidgets.QLabel(self)
        self.swatch.setFixedSize(48, 48)
        self.swatch.setStyleSheet("border:1px solid #333;border-radius:24px;")
        info = QtWidgets.QHBoxLayout()
        info.addStretch(1)
        info.addWidget(self.swatch, 0, QtCore.Qt.AlignVCenter)
        info.addWidget(self.caption, 0, QtCore.Qt.AlignVCenter)
        info.addStretch(1)
        self.setFocusPolicy(QtCore.Qt.StrongFocus)
        self.choice = QtWidgets.QComboBox(self)
        self.choice.setMinimumHeight(36)
        self.choice.setStyleSheet("font-size:16px;")
        self.choice.setFocusPolicy(QtCore.Qt.NoFocus)
        self.choice.setEditable(False)
        self.choice.addItem("Wrong guess? pick the real ball…", -1)
        for number, label in ball_choices():
            self.choice.addItem(label, -2 if number is None else number)
        self.choice.activated.connect(self._picked)
        for key, slot in (
            (QtCore.Qt.Key_Y, lambda: self._answer(True)),
            (QtCore.Qt.Key_Return, lambda: self._answer(True)),
            (QtCore.Qt.Key_N, lambda: self._answer(False)),
            (QtCore.Qt.Key_B, self._back),
            (QtCore.Qt.Key_Left, self._back),
            (QtCore.Qt.Key_Q, self._finish),
            (QtCore.Qt.Key_Escape, self._finish),
        ):
            shortcut = QtWidgets.QShortcut(QtGui.QKeySequence(key), self)
            shortcut.setContext(QtCore.Qt.WindowShortcut)
            shortcut.activated.connect(slot)
        row = QtWidgets.QHBoxLayout()
        self.back_btn = QtWidgets.QPushButton("Back")
        yes_btn = QtWidgets.QPushButton("Y  yes")
        no_btn = QtWidgets.QPushButton("N  not a ball")
        self.back_btn.clicked.connect(self._back)
        yes_btn.clicked.connect(lambda: self._answer(True))
        no_btn.clicked.connect(lambda: self._answer(False))
        for btn in (self.back_btn, yes_btn, no_btn):
            btn.setFocusPolicy(QtCore.Qt.NoFocus)
            btn.setMinimumHeight(36)
            row.addWidget(btn)
        row.addWidget(self.choice, 1)
        layout = QtWidgets.QVBoxLayout(self)
        layout.addWidget(self.image)
        layout.addLayout(info)
        layout.addLayout(row)
        self.resize(VIEW + 40, VIEW + 140)
        self._show_current()

    def keyPressEvent(self, event: QtGui.QKeyEvent) -> None:
        key = event.key()
        if key in (QtCore.Qt.Key_Q, QtCore.Qt.Key_Escape):
            self._finish()
            return
        if key in (QtCore.Qt.Key_B, QtCore.Qt.Key_Left):
            self._back()
            return
        if key in (QtCore.Qt.Key_Y, QtCore.Qt.Key_Return):
            self._answer(True)
            return
        if key in (QtCore.Qt.Key_N,):
            self._answer(False)

    def _picked(self, index: int) -> None:
        if index <= 0 or self.i >= len(self.sample):
            return
        value = self.choice.itemData(index)
        guessed = self.sample[self.i][2].get("number")
        if value == -2:
            self._answer(False)
            return
        if not isinstance(value, int):
            return
        if value == guessed:
            self._answer(True)
            return
        self._answer(False, correct=value)

    def _answer(self, ok: bool, correct: int | None = None) -> None:
        if self.i >= len(self.sample):
            return
        if ok or isinstance(correct, int):
            self.yes += 1
        else:
            self.no += 1
        saved = self._log(ok, correct=correct)
        self.history.append({"i": self.i, "ok": ok, "correct": correct, **saved})
        self._next()

    def _show_current(self) -> None:
        if self.i >= len(self.sample):
            self._finish()
            return
        pix, kind, meta, _vis, _crop = self.sample[self.i]
        self.image.setPixmap(pix)
        self.back_btn.setEnabled(bool(self.history))
        number = meta.get("number")
        guessed = describe_ball(number, kind)
        b, g, r = swatch_bgr(number if isinstance(number, int) else None)
        self.swatch.setStyleSheet(
            f"background-color: rgb({r},{g},{b}); border:1px solid #333; border-radius:24px;"
        )
        if self.want == "all":
            rule = "Y = this guess is right    list = the real ball    N = not a ball"
        else:
            rule = f"Y = exactly one {self.want} inside the red circle   N = extra balls / wrong"
        self.caption.setText(
            f"{self.i + 1}/{len(self.sample)}\nGuess: {guessed}\n{rule}"
        )
        self.choice.blockSignals(True)
        self.choice.setCurrentIndex(0)
        self.choice.blockSignals(False)
        self.setFocus()

    def _log(self, ok: bool, correct: int | None = None) -> dict:
        _pix, _kind, meta, vis, ball_crop = self.sample[self.i]
        if isinstance(correct, int):
            folder = kind_from_number(correct)
            tag = "yes"
        else:
            tag = "yes" if ok else "no"
            folder = _kind if self.want == "all" else KINDS.get(self.want, self.want)
        dest = LABELED / tag / folder
        dest.mkdir(parents=True, exist_ok=True)
        stem = Path(meta["file"]).stem
        name = f"{stem}_{int(meta['x'])}_{int(meta['y'])}"
        cv2, _np = _cv()
        view_path = dest / f"{name}_view.jpg"
        ball_path = dest / f"{name}_ball.png"
        cv2.imwrite(str(view_path), vis, [int(cv2.IMWRITE_JPEG_QUALITY), 90])
        if ball_crop is not None:
            cv2.imwrite(str(ball_path), ball_crop)
        row = {
            **meta,
            "ok": ok,
            "want": self.want,
            "view": str(view_path),
            "ball": str(ball_path),
        }
        if isinstance(correct, int):
            row["correct_number"] = correct
            row["correct_kind"] = folder
        LOG.parent.mkdir(parents=True, exist_ok=True)
        LOG.open("a", encoding="utf-8").write(json.dumps(row) + "\n")
        return {"view": view_path, "ball": ball_path}

    def _back(self) -> None:
        if not self.history:
            return
        last = self.history.pop()
        if last["ok"] or last.get("correct") is not None:
            self.yes = max(0, self.yes - 1)
        else:
            self.no = max(0, self.no - 1)
        for key in ("view", "ball"):
            path = Path(last[key])
            if path.is_file():
                path.unlink()
        if LOG.is_file():
            lines = LOG.read_text(encoding="utf-8").splitlines()
            if lines:
                LOG.write_text("\n".join(lines[:-1]) + ("\n" if len(lines) > 1 else ""), encoding="utf-8")
        self.i = last["i"]
        self._show_current()

    def _next(self) -> None:
        self.i += 1
        self._show_current()

    def _finish(self) -> None:
        QtWidgets.QMessageBox.information(self, "Done", f"yes={self.yes}   no={self.no}")
        QtWidgets.QApplication.quit()


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("-n", type=int, default=30, help="how many pictures (default 30)")
    ap.add_argument(
        "--kind",
        choices=sorted(KINDS),
        default="cue",
        help="cue, stripe, full (solid), or all (any numbered ball)",
    )
    ap.add_argument(
        "--purge-racks",
        action="store_true",
        help="drop labeled yes/no crops from frames still in the break triangle",
    )
    args = ap.parse_args(argv)
    if args.purge_racks:
        return _purge_racks()
    want = KINDS[args.kind]
    app = QtWidgets.QApplication(sys.argv)
    cv2, _np = _cv()

    frames = _frame_paths()
    random.shuffle(frames)
    print(f"Looking for {args.n} {args.kind} pictures…", flush=True)
    if want == "all":
        items = _collect_ordered(frames, max(1, args.n), cv2)
    else:
        items = _collect_kind(frames, want, max(1, args.n), cv2)

    if not items:
        print(f"no {args.kind} detections in recordings/")
        return 1

    win = ReviewWindow(items, args.kind)
    win.show()
    win.raise_()
    win.activateWindow()
    return app.exec_()


def _frame_paths() -> list[tuple[Path, tuple | None]]:
    out = []
    if not RECORDINGS.is_dir():
        return out
    for session in RECORDINGS.iterdir():
        frames = session / "frames"
        if not frames.is_dir():
            continue
        rect = _session_table(session)
        for path in frames.glob("*.jpg"):
            out.append((path, rect))
    return out


def _session_table(session: Path):
    meta = session / "session.json"
    if not meta.is_file():
        return None
    data = json.loads(meta.read_text(encoding="utf-8"))
    rect = data.get("table_rect_image") or data.get("table_rect")
    if not rect or len(rect) != 4:
        return None
    return tuple(float(v) for v in rect)


def _collect_kind(frames, want: str, n: int, cv2) -> list:
    items = []
    for path, rect in frames:
        if len(items) >= n:
            break
        bgr, balls = _load_balls(path, rect, cv2)
        if bgr is None:
            continue
        ball = _pick(balls, want, bgr)
        item = _make_item(path, bgr, ball, cv2)
        if item is None:
            continue
        items.append(item)
        print(f"  {len(items)}/{n}  {describe_ball(ball.number, ball.kind)}", flush=True)
        QtWidgets.QApplication.processEvents()
    return items


def _collect_ordered(frames, n: int, cv2) -> list:
    """One cue, then 1, 2, … 15, then repeat until n."""
    buckets: dict[int, list] = {i: [] for i in range(16)}
    per = max(1, (n + 15) // 16)
    seen: set[tuple] = set()
    for path, rect in frames:
        if all(len(buckets[i]) >= per for i in range(16)):
            break
        bgr, balls = _load_balls(path, rect, cv2)
        if bgr is None:
            continue
        for ball in _label_balls(balls, bgr):
            number = ball.number
            if number is None or number not in buckets or len(buckets[number]) >= per:
                continue
            key = (number, int(ball.x / 10), int(ball.y / 10), path.name)
            if key in seen:
                continue
            item = _make_item(path, bgr, ball, cv2)
            if item is None:
                continue
            seen.add(key)
            buckets[number].append(item)
        QtWidgets.QApplication.processEvents()
    items = []
    while len(items) < n:
        added = False
        for number in range(16):
            if not buckets[number]:
                continue
            items.append(buckets[number].pop(0))
            added = True
            if len(items) >= n:
                break
        if not added:
            break
    for i, item in enumerate(items, 1):
        meta = item[2]
        print(f"  {i}/{len(items)}  {describe_ball(meta.get('number'), meta.get('kind'))}", flush=True)
    return items


def _load_balls(path, rect, cv2):
    bgr = cv2.imread(str(path))
    if bgr is None:
        return None, []
    table = detect_table(bgr)
    if table is None:
        return None, []
    _ = rect
    if is_break_rack(bgr, table):
        return None, []
    return bgr, detect_balls(bgr, table, keep_unknown=True)


def _purge_racks() -> int:
    cv2, _np = _cv()
    if not LOG.is_file():
        print("no answers.jsonl")
        return 0
    rows = [json.loads(line) for line in LOG.read_text(encoding="utf-8").splitlines() if line.strip()]
    cache: dict[str, bool] = {}
    keep: list[dict] = []
    removed = 0
    for row in rows:
        source = row.get("file")
        if not source:
            keep.append(row)
            continue
        if source not in cache:
            cache[source] = _source_is_rack(Path(source), cv2)
        if not cache[source]:
            keep.append(row)
            continue
        removed += 1
        for key in ("view", "ball"):
            path = Path(row[key]) if row.get(key) else None
            if path is not None and path.is_file():
                path.unlink()
    LOG.write_text("".join(json.dumps(row) + "\n" for row in keep), encoding="utf-8")
    print(f"removed {removed} rack labels; kept {len(keep)}; frames checked {len(cache)}")
    return 0


def _source_is_rack(path: Path, cv2) -> bool:
    if not path.is_file():
        return False
    bgr = cv2.imread(str(path))
    if bgr is None:
        return False
    table = detect_table(bgr)
    if table is None:
        return False
    return is_break_rack(bgr, table)


def _make_item(path, bgr, ball, cv2):
    if ball is None:
        return None
    vis = _annotate(bgr, ball, cv2)
    pix = _to_pixmap(vis, cv2)
    if pix is None or pix.isNull():
        return None
    return (
        pix,
        ball.kind,
        {
            "file": str(path),
            "x": ball.x,
            "y": ball.y,
            "r": ball.r,
            "kind": ball.kind,
            "number": ball.number,
        },
        vis,
        crop_ball(bgr, ball.x, ball.y, ball.r),
    )


def _label_balls(balls, bgr):
    from pool_aim.vision.numbers import ball_number

    labeled = []
    for b in balls:
        kind = classify_ring(bgr, int(b.x), int(b.y), max(4, int(b.r)))
        number = ball_number(kind, bgr, int(b.x), int(b.y), max(4, int(b.r)))
        labeled.append(Ball(b.x, b.y, b.r, kind, number))
    return labeled


def _pick(balls, want: str, bgr):
    labeled = _label_balls(balls, bgr)
    if want == "all":
        pool = [b for b in labeled if b.kind in {"cue", "eight", "solid", "stripe"}]
        return random.choice(pool) if pool else None
    if want == "cue":
        return pick_labelled_cue(labeled)
    matches = [b for b in labeled if b.kind == want]
    if not matches and want == "stripe":
        matches = [
            b
            for b in labeled
            if stripe_score(bgr, int(b.x), int(b.y), int(b.r)) >= 0.12
        ]
    if not matches:
        return None
    key = lambda b: stripe_score(bgr, int(b.x), int(b.y), int(b.r))
    return max(matches, key=key) if want == "stripe" else min(matches, key=key)


def _annotate(bgr, ball, cv2):
    h, w = bgr.shape[:2]
    cx, cy, radius = int(round(ball.x)), int(round(ball.y)), max(8, int(round(ball.r)))
    x0, y0 = max(0, cx - PAD), max(0, cy - PAD)
    x1, y1 = min(w, cx + PAD), min(h, cy + PAD)
    crop = bgr[y0:y1, x0:x1].copy()
    ring = min(radius + 3, 22)
    cv2.circle(crop, (cx - x0, cy - y0), ring, (0, 0, 255), 3)
    cv2.circle(crop, (cx - x0, cy - y0), 2, (0, 0, 255), -1)
    vis = cv2.resize(crop, (VIEW, VIEW), interpolation=cv2.INTER_AREA)
    label = describe_ball(ball.number, ball.kind)
    cv2.rectangle(vis, (0, VIEW - 78), (VIEW, VIEW), (20, 20, 20), -1)
    chip = swatch_bgr(ball.number)
    cv2.rectangle(vis, (18, VIEW - 62), (70, VIEW - 16), chip, -1)
    cv2.rectangle(vis, (18, VIEW - 62), (70, VIEW - 16), (240, 240, 240), 2)
    cv2.putText(
        vis,
        label,
        (88, VIEW - 28),
        cv2.FONT_HERSHEY_SIMPLEX,
        1.15,
        (245, 245, 245),
        2,
        cv2.LINE_AA,
    )
    return vis


def _to_pixmap(bgr, cv2) -> QtGui.QPixmap | None:
    ok, buf = cv2.imencode(".png", bgr)
    if not ok:
        return None
    pix = QtGui.QPixmap()
    pix.loadFromData(bytes(buf))
    return pix


def _cv():
    import cv2
    import numpy as np

    return cv2, np


if __name__ == "__main__":
    raise SystemExit(main())
