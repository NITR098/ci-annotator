#!/usr/bin/env python3
"""
CI Phase Annotator - a simple desktop tool to label cochlear-implant surgery
phases on video and export per-frame CSV labels.

Layout (matches the design sketch):
  - top:    video picker (videos)  + prev/next video + folder button
  - left:   current frame view  +  play / prev / next  +  frame slider
  - right:  grid of phase-label buttons (labeling)  +  start/end + stats
  - bottom: colored timeline track (labeled = colored, unlabeled = gray)
  - export: per-frame CSV

Run (see README for the conda env):
    conda activate ci-annot
    python app.py
"""
from __future__ import annotations

import csv
import sys
from datetime import datetime
from pathlib import Path

import cv2
from PySide6 import QtCore, QtGui, QtWidgets
from PySide6.QtCore import Qt

# ------------------------------------------------------------------ config
from core import (LABELS, LABEL_NAMES, LABEL_COLOR, UNLABELED, VIDEO_EXTS,
                  ANNOT_DIRNAME, LOG_DIRNAME, append_log, expand_segments,
                  load_segments, save_segments, export_frames_csv, list_videos)

# folder the app opens on by default (or use the Folder… button)
VIDEO_DIR = Path.home()

# Assets (logo + any images) live next to this script, so they are found no
# matter where the app is launched from. When frozen by PyInstaller they are
# unpacked under sys._MEIPASS instead.
if getattr(sys, "frozen", False):
    APP_DIR = Path(sys._MEIPASS)
else:
    APP_DIR = Path(__file__).resolve().parent
ASSETS_DIR = APP_DIR / "assets"

def asset(name: str) -> Path:
    return ASSETS_DIR / name

# corner logos shown in the top bar (swap the two values to switch sides)
LEFT_LOGO = "vandy_logo.png"
RIGHT_LOGO = "BAGL_lab_logo.png"


# ----------------------------------------------------------- timeline widget
class Timeline(QtWidgets.QWidget):
    """Horizontal track: colored segments over a gray (unlabeled) background."""
    seeked = QtCore.Signal(int)

    def __init__(self):
        super().__init__()
        self.setMinimumHeight(54)
        self.setSizePolicy(QtWidgets.QSizePolicy.Expanding, QtWidgets.QSizePolicy.Fixed)
        self.nframes = 1
        self.segments: list[list] = []   # [start, end, label]
        self.cur = 0
        self.pending = None              # pending segment start frame

    def set_state(self, nframes, segments, cur, pending):
        self.nframes = max(1, nframes)
        self.segments = segments
        self.cur = cur
        self.pending = pending
        self.update()

    def _x(self, frame, w):
        return int(frame / self.nframes * w)

    def paintEvent(self, _):
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.Antialiasing, False)
        w, h = self.width(), self.height()
        # background (unlabeled)
        p.fillRect(0, 0, w, h, QtGui.QColor(UNLABELED))
        # segments
        for s, e, lab, *_ in self.segments:
            x0, x1 = self._x(s, w), self._x(e + 1, w)
            p.fillRect(x0, 4, max(1, x1 - x0), h - 8, QtGui.QColor(LABEL_COLOR.get(lab, "#888888")))
        # pending start marker
        if self.pending is not None:
            x = self._x(self.pending, w)
            p.setPen(QtGui.QPen(QtGui.QColor("#111111"), 1, Qt.DashLine))
            p.drawLine(x, 0, x, h)
        # playhead
        x = self._x(self.cur, w)
        p.setPen(QtGui.QPen(QtGui.QColor("#d62728"), 2))
        p.drawLine(x, 0, x, h)
        # border
        p.setPen(QtGui.QPen(QtGui.QColor("#b8c4ca"), 1))
        p.drawRect(0, 0, w - 1, h - 1)
        p.end()

    def mousePressEvent(self, ev):
        f = int(ev.position().x() / max(1, self.width()) * self.nframes)
        self.seeked.emit(max(0, min(self.nframes - 1, f)))


# --------------------------------------------------------------- main window
class Annotator(QtWidgets.QMainWindow):
    def __init__(self, video_dir: Path = VIDEO_DIR):
        super().__init__()
        self.setWindowTitle("CI Phase Annotator")
        if asset("logo.png").exists():
            self.setWindowIcon(QtGui.QIcon(str(asset("logo.png"))))
        self.resize(1180, 760)

        self.video_dir = Path(video_dir)
        self.videos: list[Path] = []
        self.cap = None
        self.nframes = 0
        self.fps = 30.0
        self.cur = 0
        self.segments: list[list] = []
        self.active_idx = 0
        self.pending = None
        self._loaded = False
        self._build_ui()
        self._shortcuts()
        self.timer = QtCore.QTimer(self)
        self.timer.timeout.connect(self._tick)
        self.load_folder(self.video_dir)

    # ---------- UI ----------
    def _build_ui(self):
        central = QtWidgets.QWidget()
        self.setCentralWidget(central)
        root = QtWidgets.QVBoxLayout(central)

        # top bar: folder + video picker
        top = QtWidgets.QHBoxLayout()
        # top-left logo (Vanderbilt) — loaded from assets/
        self.logo_left = QtWidgets.QLabel()
        if asset(LEFT_LOGO).exists():
            self.logo_left.setPixmap(QtGui.QPixmap(str(asset(LEFT_LOGO))).scaledToHeight(40, Qt.SmoothTransformation))
        top.addWidget(self.logo_left)
        self.folder_btn = QtWidgets.QPushButton("Folder…")
        self.folder_btn.clicked.connect(self._choose_folder)
        self.video_box = QtWidgets.QComboBox()
        self.video_box.setMinimumWidth(420)
        self.video_box.currentIndexChanged.connect(self.open_video)
        self.prev_vid = QtWidgets.QPushButton("◀ vid")
        self.next_vid = QtWidgets.QPushButton("vid ▶")
        self.prev_vid.clicked.connect(lambda: self._step_video(-1))
        self.next_vid.clicked.connect(lambda: self._step_video(+1))
        self.done_lbl = QtWidgets.QLabel("")
        top.addWidget(self.folder_btn)
        top.addWidget(QtWidgets.QLabel("videos:"))
        top.addWidget(self.video_box, 1)
        top.addWidget(self.prev_vid)
        top.addWidget(self.next_vid)
        top.addWidget(self.done_lbl)
        # top-right logo (BAGL lab) — loaded from assets/
        self.logo_right = QtWidgets.QLabel()
        if asset(RIGHT_LOGO).exists():
            self.logo_right.setPixmap(QtGui.QPixmap(str(asset(RIGHT_LOGO))).scaledToHeight(40, Qt.SmoothTransformation))
        top.addWidget(self.logo_right)
        root.addLayout(top)

        # middle: video (left) + labels (right)
        mid = QtWidgets.QHBoxLayout()

        left = QtWidgets.QVBoxLayout()
        self.name_lbl = QtWidgets.QLabel("—")
        self.name_lbl.setStyleSheet("font-weight:bold;")
        self.view = QtWidgets.QLabel("Open a folder of videos to begin.")
        self.view.setAlignment(Qt.AlignCenter)
        self.view.setMinimumSize(640, 380)
        self.view.setStyleSheet("background:#10242b;color:#ccd;border:1px solid #b8c4ca;")
        self.view.setSizePolicy(QtWidgets.QSizePolicy.Expanding, QtWidgets.QSizePolicy.Expanding)
        # playback controls
        ctr = QtWidgets.QHBoxLayout()
        self.b_prev = QtWidgets.QPushButton("◀ frame")
        self.b_play = QtWidgets.QPushButton("▶ Play")
        self.b_next = QtWidgets.QPushButton("frame ▶")
        self.b_prev.clicked.connect(lambda: self.seek(self.cur - 1))
        self.b_next.clicked.connect(lambda: self.seek(self.cur + 1))
        self.b_play.clicked.connect(self.toggle_play)
        self.step_box = QtWidgets.QSpinBox(); self.step_box.setRange(1, 60); self.step_box.setValue(5)
        self.step_box.setPrefix("step ")
        ctr.addWidget(self.b_prev); ctr.addWidget(self.b_play); ctr.addWidget(self.b_next)
        ctr.addWidget(self.step_box); ctr.addStretch(1)
        self.frame_lbl = QtWidgets.QLabel("0 / 0")
        ctr.addWidget(self.frame_lbl)
        # frame slider
        self.slider = QtWidgets.QSlider(Qt.Horizontal)
        self.slider.sliderMoved.connect(self.seek)
        self.slider.valueChanged.connect(self.seek)
        left.addWidget(self.name_lbl)
        left.addWidget(self.view, 1)
        left.addLayout(ctr)
        left.addWidget(self.slider)
        mid.addLayout(left, 3)

        # right: labeling
        right = QtWidgets.QVBoxLayout()
        right.addWidget(QtWidgets.QLabel("labeling"))
        grid = QtWidgets.QGridLayout()
        self.label_btns = []
        self.btn_group = QtWidgets.QButtonGroup(self); self.btn_group.setExclusive(True)
        for i, (name, color) in enumerate(LABELS):
            b = QtWidgets.QPushButton(f"{i+1}. {name}")
            b.setCheckable(True)
            b.setStyleSheet(self._btn_css(color, False))
            b.clicked.connect(lambda _=False, idx=i: self.set_active_label(idx))
            self.btn_group.addButton(b, i)
            self.label_btns.append(b)
            grid.addWidget(b, i // 2, i % 2)
        right.addLayout(grid)
        # segment controls
        seg = QtWidgets.QHBoxLayout()
        self.b_start = QtWidgets.QPushButton("Mark start (S)")
        self.b_end = QtWidgets.QPushButton("Mark end (E)")
        self.b_del = QtWidgets.QPushButton("Delete (Del)")
        self.b_start.clicked.connect(self.mark_start)
        self.b_end.clicked.connect(self.mark_end)
        self.b_del.clicked.connect(self.delete_at_playhead)
        seg.addWidget(self.b_start); seg.addWidget(self.b_end); seg.addWidget(self.b_del)
        right.addLayout(seg)
        # provenance written into the phase CSV (annotator = whole file; note = next segment)
        meta = QtWidgets.QFormLayout()
        self.annotator_edit = QtWidgets.QLineEdit()
        self.annotator_edit.setPlaceholderText("initials, e.g. EK")
        self.note_edit = QtWidgets.QLineEdit()
        self.note_edit.setPlaceholderText("note attached to the next Mark end")
        meta.addRow("annotator:", self.annotator_edit)
        meta.addRow("note:", self.note_edit)
        right.addLayout(meta)
        self.stats = QtWidgets.QLabel("")
        self.stats.setStyleSheet("font-family:monospace;font-size:11px;")
        self.stats.setAlignment(Qt.AlignTop)
        self.stats.setWordWrap(True)
        right.addWidget(self.stats)
        # action log (this video) — saved to logs/<video>.log
        right.addWidget(QtWidgets.QLabel("log (this video):"))
        self.log_view = QtWidgets.QPlainTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.setStyleSheet("font-family:monospace;font-size:10px;")
        self.log_view.setMaximumBlockCount(2000)
        right.addWidget(self.log_view, 1)
        self.export_btn = QtWidgets.QPushButton("Export CSV (this video)")
        self.export_all_btn = QtWidgets.QPushButton("Export CSV (all videos)")
        self.export_btn.clicked.connect(lambda: self.export_current())
        self.export_all_btn.clicked.connect(self.export_all)
        right.addWidget(self.export_btn)
        right.addWidget(self.export_all_btn)
        mid.addLayout(right, 1)
        root.addLayout(mid, 1)

        # bottom: timeline
        root.addWidget(QtWidgets.QLabel("phase annotations (colored = labeled, gray = remaining):"))
        self.timeline = Timeline()
        self.timeline.seeked.connect(self.seek)
        root.addWidget(self.timeline)
        self.status = self.statusBar()
        self.set_active_label(0)

    def _btn_css(self, color, on):
        border = "3px solid #111" if on else "1px solid #aaa"
        return (f"QPushButton{{background:{color};color:white;font-weight:bold;"
                f"border:{border};border-radius:6px;padding:8px;text-align:left;}}")

    def _shortcuts(self):
        def sc(key, fn):
            s = QtGui.QShortcut(QtGui.QKeySequence(key), self)
            s.activated.connect(fn)
            return s
        sc(Qt.Key_Space, self.toggle_play)
        sc(Qt.Key_Left, lambda: self.seek(self.cur - 1))
        sc(Qt.Key_Right, lambda: self.seek(self.cur + 1))
        sc("Shift+Left", lambda: self.seek(self.cur - 10))
        sc("Shift+Right", lambda: self.seek(self.cur + 10))
        sc("S", self.mark_start)
        sc("E", self.mark_end)
        sc(Qt.Key_Delete, self.delete_at_playhead)
        sc(Qt.Key_Backspace, self.delete_at_playhead)
        for i in range(len(LABELS)):
            sc(str(i + 1), lambda idx=i: self.set_active_label(idx))

    # ---------- folder / video ----------
    def _choose_folder(self):
        d = QtWidgets.QFileDialog.getExistingDirectory(self, "Choose video folder", str(self.video_dir))
        if d:
            self.load_folder(Path(d))

    def load_folder(self, folder: Path):
        self.video_dir = Path(folder)
        self.videos = list_videos(self.video_dir)
        self.annot_dir = self.video_dir / ANNOT_DIRNAME
        self.annot_dir.mkdir(exist_ok=True) if self.videos else None
        self.log_dir = self.video_dir / LOG_DIRNAME
        self.log_dir.mkdir(exist_ok=True) if self.videos else None
        self.video_box.blockSignals(True)
        self.video_box.clear()
        for p in self.videos:
            self.video_box.addItem(("● " if self._has_annot(p) else "○ ") + p.name)
        self.video_box.blockSignals(False)
        if self.videos:
            self.open_video(0)
        else:
            self.status.showMessage(f"No videos found in {self.video_dir}")

    def _has_annot(self, p: Path) -> bool:
        return (self.video_dir / ANNOT_DIRNAME / f"{p.stem}.csv").exists()

    def _step_video(self, d):
        if self.videos:
            self.video_box.setCurrentIndex((self.video_box.currentIndex() + d) % len(self.videos))

    def open_video(self, idx):
        if not self.videos or idx < 0 or idx >= len(self.videos):
            return
        if self._loaded:
            self._save_segments()                   # save the one we're leaving
        if self.cap is not None:
            self.cap.release()
        path = self.videos[idx]
        self.cap = cv2.VideoCapture(str(path))
        self.nframes = int(self.cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        self.fps = self.cap.get(cv2.CAP_PROP_FPS) or 30.0
        self.cur = 0
        self.pending = None
        self.segments = self._load_segments(path)
        self.name_lbl.setText(f"{path.name}   ·   {self.nframes} frames   ·   {self.fps:.2f} fps")
        self.slider.setRange(0, max(0, self.nframes - 1))
        self.show_frame(0)
        self.refresh()
        self._load_log_view(path)
        self._log(f"open video: {path.name}  ({self.nframes} frames, {self.fps:.2f} fps)")
        self._loaded = True

    # ---------- frame display / playback ----------
    def show_frame(self, i):
        if self.cap is None or self.nframes == 0:
            return
        i = max(0, min(self.nframes - 1, int(i)))
        self.cap.set(cv2.CAP_PROP_POS_FRAMES, i)
        ok, fr = self.cap.read()
        if ok:
            rgb = cv2.cvtColor(fr, cv2.COLOR_BGR2RGB)
            h, w, _ = rgb.shape
            img = QtGui.QImage(rgb.data, w, h, 3 * w, QtGui.QImage.Format_RGB888)
            pix = QtGui.QPixmap.fromImage(img).scaled(
                self.view.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation)
            self.view.setPixmap(pix)
        self.cur = i
        t = i / self.fps if self.fps else 0
        self.frame_lbl.setText(f"{i} / {max(0, self.nframes-1)}   ({t:5.1f}s)")
        self.slider.blockSignals(True); self.slider.setValue(i); self.slider.blockSignals(False)
        self.timeline.set_state(self.nframes, self.segments, self.cur, self.pending)

    def seek(self, i):
        self.show_frame(i)

    def toggle_play(self):
        if self.cap is None:
            return
        if self.timer.isActive():
            self.timer.stop(); self.b_play.setText("▶ Play")
        else:
            self.timer.start(max(15, int(1000 / max(1, self.fps)))); self.b_play.setText("⏸ Pause")

    def _tick(self):
        nxt = self.cur + self.step_box.value()
        if nxt >= self.nframes:
            self.toggle_play(); return
        self.show_frame(nxt)

    def resizeEvent(self, ev):
        super().resizeEvent(ev)
        if self.cap is not None:
            self.show_frame(self.cur)

    # ---------- labeling ----------
    def set_active_label(self, idx):
        changed = idx != self.active_idx
        self.active_idx = idx
        for i, b in enumerate(self.label_btns):
            b.setChecked(i == idx)
            b.setStyleSheet(self._btn_css(LABELS[i][1], i == idx))
        self.status.showMessage(f"Active label: {LABEL_NAMES[idx]}   (Mark start = S, Mark end = E)")
        if changed:
            self._log(f"active label -> {LABEL_NAMES[idx]}")

    def mark_start(self):
        if self.cap is None:
            return
        self.pending = self.cur
        self.status.showMessage(f"Recording '{LABEL_NAMES[self.active_idx]}' from frame {self.cur} … press E at the end")
        self.timeline.set_state(self.nframes, self.segments, self.cur, self.pending)
        self._log(f"mark start @ frame {self.cur} ({self.cur / self.fps:.1f}s)  label={LABEL_NAMES[self.active_idx]}")

    def mark_end(self):
        if self.cap is None or self.pending is None:
            self.status.showMessage("Press 'Mark start (S)' first."); return
        s, e = sorted((self.pending, self.cur))
        note = self.note_edit.text().strip()
        self.segments.append([s, e, LABEL_NAMES[self.active_idx], note])
        self.segments.sort(key=lambda x: x[0])
        self.pending = None
        self.note_edit.clear()
        self._save_segments()
        self.refresh()
        self.status.showMessage(f"Added {LABEL_NAMES[self.active_idx]}: {s}-{e}")
        self._log(f"mark end -> {LABEL_NAMES[self.active_idx]}  {s}-{e}  "
                  f"({s / self.fps:.1f}s-{e / self.fps:.1f}s)" + (f"  note={note}" if note else ""))

    def delete_at_playhead(self):
        hit = [seg for seg in self.segments if seg[0] <= self.cur <= seg[1]]
        if hit:
            seg = hit[-1]
            self.segments.remove(seg)
            self._save_segments(); self.refresh()
            self.status.showMessage("Deleted segment under playhead.")
            self._log(f"delete segment -> {seg[2]}  {seg[0]}-{seg[1]}")

    # ---------- derived data / stats ----------
    def frame_labels(self) -> list[str]:
        return expand_segments(self.segments, self.nframes)

    def refresh(self):
        self.timeline.set_state(self.nframes, self.segments, self.cur, self.pending)
        # stats
        counts = {n: 0 for n in LABEL_NAMES}
        for _s, _e, lab, *_ in self.segments:
            counts[lab] = counts.get(lab, 0) + (_e - _s + 1)
        labeled = sum(counts.values())
        pct = 100 * labeled / self.nframes if self.nframes else 0
        lines = [f"labeled: {labeled}/{self.nframes}  ({pct:4.1f}%)", ""]
        for n in LABEL_NAMES:
            c = counts[n]
            if c:
                lines.append(f"{n:<18} {c:>6}  {100*c/self.nframes:4.1f}%")
        self.stats.setText("\n".join(lines))
        # done indicator on the current combo entry
        idx = self.video_box.currentIndex()
        if 0 <= idx < len(self.videos):
            mark = "● " if self.segments else "○ "
            self.video_box.blockSignals(True)
            self.video_box.setItemText(idx, mark + self.videos[idx].name)
            self.video_box.blockSignals(False)
        done = sum(1 for p in self.videos if self._has_annot(p))
        self.done_lbl.setText(f"{done}/{len(self.videos)} videos started")

    # ---------- persistence ----------
    def current_path(self):
        i = self.video_box.currentIndex()
        return self.videos[i] if 0 <= i < len(self.videos) else None

    def _segments_path(self, path: Path) -> Path:
        return self.video_dir / ANNOT_DIRNAME / f"{path.stem}.csv"

    def _load_segments(self, path: Path):
        return load_segments(self._segments_path(path))

    @staticmethod
    def _parse_name(stem: str):
        """video_id, subject, side from a standardized '{subject}_{side}_{idx}' name."""
        parts = stem.split("_")
        subject = parts[0] if parts else stem
        side = parts[1] if len(parts) >= 2 and parts[1] in ("L", "R") else ""
        return stem, subject, side

    def _save_segments(self):
        path = self.current_path()
        if path is None:
            return
        video_id, subject, side = self._parse_name(path.stem)
        save_segments(self._segments_path(path), self.segments, self.fps,
                      video_id=video_id, subject=subject, side=side,
                      annotator=self.annotator_edit.text().strip())

    # ---------- action log ----------
    def _log_path(self, path: Path) -> Path:
        return self.video_dir / LOG_DIRNAME / f"{path.stem}.log"

    def _load_log_view(self, path: Path):
        """Show the saved log for this video (so past sessions are visible too)."""
        self.log_view.clear()
        lp = self._log_path(path)
        if lp.exists():
            self.log_view.setPlainText(lp.read_text(encoding="utf-8").rstrip("\n"))
            sb = self.log_view.verticalScrollBar()
            sb.setValue(sb.maximum())

    def _log(self, msg: str):
        """Append a timestamped line to logs/<video>.log and the GUI panel."""
        path = self.current_path()
        if path is None:
            return
        line = f"[{datetime.now():%Y-%m-%d %H:%M:%S}] {msg}"
        append_log(self._log_path(path), line)
        self.log_view.appendPlainText(line)

    # ---------- export ----------
    def export_current(self, out_path: Path | None = None):
        path = self.current_path()
        if path is None:
            return None
        out_path = Path(out_path) if out_path else self._segments_path(path).with_name(f"{path.stem}_frames.csv")
        export_frames_csv(out_path, self.segments, self.nframes, self.fps)
        self.status.showMessage(f"Exported per-frame CSV -> {out_path}")
        self._log(f"export per-frame CSV -> {out_path.name}")
        return out_path

    def export_all(self):
        if not self.videos:
            return
        self._save_segments()
        out = self.video_dir / "all_frames_labels.csv"
        with out.open("w", newline="") as fh:
            w = csv.writer(fh)
            w.writerow(["video", "frame", "time_s", "label"])
            for p in self.videos:
                segs = self._load_segments(p)
                cap = cv2.VideoCapture(str(p))
                n = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
                fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
                cap.release()
                arr = expand_segments(segs, n)
                for f, lab in enumerate(arr):
                    w.writerow([p.name, f, round(f / fps, 3), lab])
        QtWidgets.QMessageBox.information(self, "Export", f"Wrote {out}")
        self.status.showMessage(f"Exported all videos -> {out}")
        self._log(f"export all-videos CSV -> {out.name}")

    def closeEvent(self, ev):
        self._save_segments()
        if self.cap is not None:
            self.cap.release()
        super().closeEvent(ev)


def main():
    app = QtWidgets.QApplication(sys.argv)
    w = Annotator()
    w.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
