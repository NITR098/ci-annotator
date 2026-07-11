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
import math
import sys
from datetime import datetime
from pathlib import Path

import cv2
from PySide6 import QtCore, QtGui, QtWidgets
from PySide6.QtCore import Qt

# ------------------------------------------------------------------ config
from core import (LABELS, LABEL_NAMES, LABEL_COLOR, UNLABELED, VIDEO_EXTS,
                  ANNOT_DIRNAME, LOG_DIRNAME, append_log, expand_segments,
                  load_segments, save_segments, export_frames_csv, list_videos,
                  detect_overlaps, load_labels_csv, merge_adjacent, load_provenance)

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


def _safe_fps(fps) -> float:
    """Fall back to 30 fps when the container reports a missing (0) or non-finite (NaN) rate."""
    return float(fps) if (fps and math.isfinite(fps) and fps > 0) else 30.0


# ----------------------------------------------------------- timeline widget
class Timeline(QtWidgets.QWidget):
    """Horizontal track: colored segments over a gray (unlabeled) background.

    Segments can be edited by dragging: grab a segment's left/right edge to resize it,
    or its body to move it. Clicking empty track seeks.
    """
    seeked = QtCore.Signal(int)
    edited = QtCore.Signal(str, int, int, int, int)   # label, old_s, old_e, new_s, new_e
    relabelRequested = QtCore.Signal(int, QtCore.QPoint)   # segment index, global menu pos

    EDGE_PX = 6                          # grab zone (px) around a segment's start/end
    SNAP_PX = 6                          # px within which a dragged edge snaps to a neighbour (clean touch)
    DRAG_THRESH = 3                      # min px of motion before a press becomes a drag (vs a click)

    def __init__(self):
        super().__init__()
        self.setMinimumHeight(54)
        self.setSizePolicy(QtWidgets.QSizePolicy.Expanding, QtWidgets.QSizePolicy.Fixed)
        self.setMouseTracking(True)      # so hover can show resize / move cursors
        self.nframes = 1
        self.segments: list[list] = []   # [start, end, label]
        self.cur = 0
        self.pending = None              # pending segment start frame
        self.editable = True             # False in review mode -> a press only seeks
        self._press = None               # press/drag state; see mousePressEvent
        self._contacts = []              # seam x-positions flagging a clean touch during a drag

    def set_state(self, nframes, segments, cur, pending):
        self.nframes = max(1, nframes)
        self.segments = segments
        self.cur = cur
        self.pending = pending
        self.update()

    def _x(self, frame, w):
        return int(frame / self.nframes * w)

    def _frame_at(self, x):
        return max(0, min(self.nframes - 1, int(x / max(1, self.width()) * self.nframes)))

    def _hit(self, x):
        """(index, mode) for the segment under x, or None. mode in {'L','R','move'};
        the topmost (last-painted = largest start) segment wins."""
        w = self.width()
        for idx in reversed(range(len(self.segments))):
            s, e = int(self.segments[idx][0]), int(self.segments[idx][1])
            x0, x1 = self._x(s, w), self._x(e + 1, w)
            if x0 - self.EDGE_PX <= x <= x1 + self.EDGE_PX:
                if abs(x - x0) <= self.EDGE_PX:
                    return idx, 'L'
                if abs(x - x1) <= self.EDGE_PX:
                    return idx, 'R'
                if x0 <= x <= x1:
                    return idx, 'move'
        return None

    def _apply_snap(self, idx, mode):
        """Snap the dragged edge to exact adjacency with a neighbour boundary when within
        SNAP_PX, so a clean touch (no gap, no overlap) is reachable even when many frames
        map to one pixel. Adjacency = dragged.end+1 == other.start, or dragged.start ==
        other.end+1."""
        w = self.width()
        others = [self.segments[k] for k in range(len(self.segments)) if k != idx]
        if not others:
            return
        seg = self.segments[idx]
        starts = [int(o[0]) for o in others]            # neighbour left seams (frame)
        ends1 = [int(o[1]) + 1 for o in others]         # neighbour right seams (frame)

        def nearest(seam, targets):
            sx = self._x(seam, w)
            best = None
            for t in targets:
                d = abs(self._x(t, w) - sx)
                if d <= self.SNAP_PX and (best is None or d < best[0]):
                    best = (d, t)
            return best

        if mode == "L":
            hit = nearest(int(seg[0]), ends1)           # left seam -> neighbour right seam
            if hit and hit[1] <= seg[1]:
                seg[0] = hit[1]
        elif mode == "R":
            hit = nearest(int(seg[1]) + 1, starts)      # right seam -> neighbour left seam
            if hit and hit[1] - 1 >= seg[0]:
                seg[1] = hit[1] - 1
        else:                                           # move: snap whichever edge is nearer, keep length
            ds, de = int(seg[0]), int(seg[1])
            length = de - ds
            cands = []
            left = nearest(ds, ends1)
            if left:
                cands.append((left[0], left[1], left[1] + length))
            right = nearest(de + 1, starts)
            if right:
                cands.append((right[0], right[1] - 1 - length, right[1] - 1))
            cands = [c for c in cands if 0 <= c[1] and c[2] <= self.nframes - 1]
            if cands:
                cands.sort(key=lambda c: c[0])
                seg[0], seg[1] = cands[0][1], cands[0][2]

    def _find_contacts(self, idx):
        """Seam x-positions where the dragged segment now exactly touches a neighbour
        (no gap, no overlap) -- painted as the clean-contact cue. Suppressed entirely
        while the span overlaps a DIFFERENT phase, so the cue never affirms a clean
        touch when a real cross-phase overwrite exists elsewhere in the span."""
        w = self.width()
        ds, de, lab = int(self.segments[idx][0]), int(self.segments[idx][1]), self.segments[idx][2]
        xs = []
        for k in range(len(self.segments)):
            if k == idx:
                continue
            ns, ne = int(self.segments[k][0]), int(self.segments[k][1])
            if self.segments[k][2] != lab and max(ds, ns) <= min(de, ne):
                return []                            # a different phase overlaps -> not a clean touch
            if de + 1 == ns:
                xs.append(self._x(ns, w))
            if ds == ne + 1:
                xs.append(self._x(ds, w))
        return xs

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
        # clean-contact cue: the dragged span is exactly touching a neighbour (no overlap)
        for cx in self._contacts:
            p.setPen(QtGui.QPen(QtGui.QColor(0, 230, 118, 90), 6))     # soft glow
            p.drawLine(cx, 0, cx, h)
            p.setPen(QtGui.QPen(QtGui.QColor("#00e676"), 2))           # bright green seam
            p.drawLine(cx, 0, cx, h)
        # playhead
        x = self._x(self.cur, w)
        p.setPen(QtGui.QPen(QtGui.QColor("#d62728"), 2))
        p.drawLine(x, 0, x, h)
        # border
        p.setPen(QtGui.QPen(QtGui.QColor("#b8c4ca"), 1))
        p.drawRect(0, 0, w - 1, h - 1)
        p.end()

    def mousePressEvent(self, ev):
        # Record the press; whether it becomes a drag (edit) or a click (seek) is
        # decided by how far the mouse moves before release.
        if ev.button() != Qt.LeftButton:             # a stray right/middle click must not clobber a drag
            return
        x = ev.position().x()
        hit = self._hit(x) if self.editable else None
        self._press = {"x": x, "hit": hit, "moved": False}
        self._contacts = []
        if hit is not None:
            idx, mode = hit
            seg = self.segments[idx]
            self._press.update({"idx": idx, "mode": mode, "seg": seg,
                                "orig_s": int(seg[0]), "orig_e": int(seg[1]),
                                "press_f": self._frame_at(x)})

    def mouseMoveEvent(self, ev):
        x = ev.position().x()
        p = self._press
        if p is None:                                # hover: hint the available action
            hit = self._hit(x) if self.editable else None
            if hit is None:
                self.unsetCursor()
            else:
                self.setCursor(Qt.SizeHorCursor if hit[1] in ("L", "R") else Qt.OpenHandCursor)
            return
        if not p["moved"] and abs(x - p["x"]) <= self.DRAG_THRESH:
            return                                   # still within click tolerance, not a drag
        p["moved"] = True
        if p["hit"] is None:
            return                                   # dragging bare track -> resolve as a seek on release
        if p["idx"] >= len(self.segments) or self.segments[p["idx"]] is not p["seg"]:
            self._press = None                       # list changed under us mid-drag -> abandon safely
            self._contacts = []
            self.update()
            return
        seg = self.segments[p["idx"]]
        f = self._frame_at(x)
        if p["mode"] == "L":
            seg[0] = min(f, seg[1])
        elif p["mode"] == "R":
            seg[1] = max(f, seg[0])
        else:                                        # move, preserving length (capped to the video)
            length = min(p["orig_e"] - p["orig_s"], self.nframes - 1)
            new_s = max(0, min(self.nframes - 1 - length, p["orig_s"] + (f - p["press_f"])))
            seg[0], seg[1] = new_s, new_s + length
        self._apply_snap(p["idx"], p["mode"])        # magnetise to a clean touch with a neighbour
        self._contacts = self._find_contacts(p["idx"])
        self.update()

    def mouseReleaseEvent(self, ev):
        if ev.button() != Qt.LeftButton:             # ignore right/middle releases entirely
            return
        p, self._press = self._press, None
        self._contacts = []
        self.update()                                # repaint so the cue clears even on a no-op release
        if p is None:
            return
        if not p["moved"] or p["hit"] is None:       # a plain click (or bare-track drag) -> seek
            self.seeked.emit(self._frame_at(ev.position().x()))
            return
        if p["idx"] >= len(self.segments) or self.segments[p["idx"]] is not p["seg"]:
            return                                   # list changed under us mid-drag -> nothing to commit
        seg = self.segments[p["idx"]]
        new_s, new_e = int(seg[0]), int(seg[1])
        if (new_s, new_e) != (p["orig_s"], p["orig_e"]):
            self.edited.emit(seg[2], p["orig_s"], p["orig_e"], new_s, new_e)

    def contextMenuEvent(self, ev):
        if self._press is not None:                  # not while a drag is live
            return
        x, w = ev.pos().x(), self.width()
        for idx in reversed(range(len(self.segments))):     # strict hit (no edge tolerance)
            x0 = self._x(int(self.segments[idx][0]), w)
            x1 = self._x(int(self.segments[idx][1]) + 1, w)
            if x0 <= x < max(x1, x0 + 1):
                self.relabelRequested.emit(idx, ev.globalPos())
                return


# ------------------------------------------------- per-phase track timeline
class TrackTimeline(QtWidgets.QWidget):
    """The 'Tracks' page: one row per phase in use (taxonomy order), each drawing
    only that phase's segments, so coverage, progress, and cross-phase overlaps are
    visible at a glance. Lives inside a QScrollArea and grows a row whenever a new
    phase is first marked. Same semantics as the Overview bar: click seeks, dragging
    a bar's edge/body edits it (scoped to the row's phase), `editable` gates editing.
    """
    seeked = QtCore.Signal(int)
    edited = QtCore.Signal(str, int, int, int, int)   # label, old_s, old_e, new_s, new_e
    relabelRequested = QtCore.Signal(int, QtCore.QPoint)   # segment index, global menu pos

    ROW_H = 26                           # height of one phase row
    GUTTER = 110                         # left gutter for the colour chip + phase name
    EDGE_PX = 6                          # grab zone (px) around a segment's start/end
    SNAP_PX = 6                          # px within which a dragged edge snaps to a neighbour (clean touch)
    DRAG_THRESH = 3                      # min px of motion before a press becomes a drag

    def __init__(self):
        super().__init__()
        self.setMouseTracking(True)      # so hover can show resize / move cursors
        self.nframes = 1
        self.segments: list[list] = []
        self.cur = 0
        self.pending = None
        self.editable = True             # gated by the lock checkbox / review mode
        self._press = None               # press/drag state; see mousePressEvent
        self._contacts = []              # seam x-positions flagging a clean touch during a drag
        self.rows: list[str] = []        # labels in use, taxonomy order

    def set_state(self, nframes, segments, cur, pending):
        self.nframes = max(1, nframes)
        self.segments = segments
        self.cur = cur
        self.pending = pending
        used = {s[2] for s in segments}
        rows = [n for n in LABEL_NAMES if n in used]
        # legacy labels from old CSVs that aren't in the current taxonomy: append
        rows += [l for l in dict.fromkeys(s[2] for s in segments) if l not in LABEL_NAMES]
        if rows != self.rows:
            self.rows = rows
            self.setMinimumHeight(max(1, len(rows)) * self.ROW_H)  # drives the scrollbar
        self.update()

    def row_y(self, label):
        """Top y of a label's row (for auto-scroll), or None if it has no row."""
        try:
            return self.rows.index(label) * self.ROW_H
        except ValueError:
            return None

    # ---- geometry ----
    def _track_w(self):
        return max(1, self.width() - self.GUTTER)

    def _x(self, frame):
        return self.GUTTER + int(frame / self.nframes * self._track_w())

    def _frame_at(self, x):
        f = int((x - self.GUTTER) / self._track_w() * self.nframes)
        return max(0, min(self.nframes - 1, f))

    def _hit(self, x, y):
        """(segment index, mode) under the cursor, or None. Row-scoped: only the
        row's own phase is considered, so overlapping phases stay individually
        grabbable (each on its own row)."""
        row = int(y // self.ROW_H)
        if not (0 <= row < len(self.rows)):
            return None
        lab = self.rows[row]
        for idx in reversed(range(len(self.segments))):
            seg = self.segments[idx]
            if seg[2] != lab:
                continue
            x0, x1 = self._x(int(seg[0])), self._x(int(seg[1]) + 1)
            if x0 - self.EDGE_PX <= x <= x1 + self.EDGE_PX:
                if abs(x - x0) <= self.EDGE_PX:
                    return idx, 'L'
                if abs(x - x1) <= self.EDGE_PX:
                    return idx, 'R'
                if x0 <= x <= x1:
                    return idx, 'move'
        return None

    def _apply_snap(self, idx, mode):
        """Snap the dragged edge to exact adjacency with a neighbour boundary when within
        SNAP_PX (row-agnostic: temporal adjacency across rows counts), so a clean touch is
        reachable even when many frames map to one pixel."""
        others = [self.segments[k] for k in range(len(self.segments)) if k != idx]
        if not others:
            return
        seg = self.segments[idx]
        starts = [int(o[0]) for o in others]            # neighbour left seams (frame)
        ends1 = [int(o[1]) + 1 for o in others]         # neighbour right seams (frame)

        def nearest(seam, targets):
            sx = self._x(seam)
            best = None
            for t in targets:
                d = abs(self._x(t) - sx)
                if d <= self.SNAP_PX and (best is None or d < best[0]):
                    best = (d, t)
            return best

        if mode == "L":
            hit = nearest(int(seg[0]), ends1)           # left seam -> neighbour right seam
            if hit and hit[1] <= seg[1]:
                seg[0] = hit[1]
        elif mode == "R":
            hit = nearest(int(seg[1]) + 1, starts)      # right seam -> neighbour left seam
            if hit and hit[1] - 1 >= seg[0]:
                seg[1] = hit[1] - 1
        else:                                           # move: snap whichever edge is nearer, keep length
            ds, de = int(seg[0]), int(seg[1])
            length = de - ds
            cands = []
            left = nearest(ds, ends1)
            if left:
                cands.append((left[0], left[1], left[1] + length))
            right = nearest(de + 1, starts)
            if right:
                cands.append((right[0], right[1] - 1 - length, right[1] - 1))
            cands = [c for c in cands if 0 <= c[1] and c[2] <= self.nframes - 1]
            if cands:
                cands.sort(key=lambda c: c[0])
                seg[0], seg[1] = cands[0][1], cands[0][2]

    def _find_contacts(self, idx):
        """Seam x-positions where the dragged segment now exactly touches a neighbour
        (no gap, no overlap) -- painted as the clean-contact cue. Suppressed entirely
        while the span overlaps a DIFFERENT phase, so the cue never affirms a clean
        touch when a real cross-phase overwrite exists elsewhere in the span."""
        ds, de, lab = int(self.segments[idx][0]), int(self.segments[idx][1]), self.segments[idx][2]
        xs = []
        for k in range(len(self.segments)):
            if k == idx:
                continue
            ns, ne = int(self.segments[k][0]), int(self.segments[k][1])
            if self.segments[k][2] != lab and max(ds, ns) <= min(de, ne):
                return []                            # a different phase overlaps -> not a clean touch
            if de + 1 == ns:
                xs.append(self._x(ns))
            if ds == ne + 1:
                xs.append(self._x(ds))
        return xs

    def paintEvent(self, _):
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.Antialiasing, False)
        w, h = self.width(), self.height()
        p.fillRect(0, 0, w, h, QtGui.QColor(UNLABELED))
        p.fillRect(0, 0, self.GUTTER, h, QtGui.QColor("#f2f5f6"))
        font = p.font(); font.setPointSize(8); p.setFont(font)
        if not self.rows:
            p.setPen(QtGui.QPen(QtGui.QColor("#7a8a91")))
            p.drawText(self.GUTTER + 8, 0, w - self.GUTTER - 8, self.ROW_H,
                       Qt.AlignVCenter | Qt.AlignLeft, "no phases marked yet")
        for i, lab in enumerate(self.rows):
            y = i * self.ROW_H
            p.setPen(QtGui.QPen(QtGui.QColor("#d0d8dc"), 1))               # row separator
            p.drawLine(0, y + self.ROW_H - 1, w, y + self.ROW_H - 1)
            p.fillRect(6, y + (self.ROW_H - 10) // 2, 10, 10,              # colour chip
                       QtGui.QColor(LABEL_COLOR.get(lab, "#888888")))
            p.setPen(QtGui.QPen(QtGui.QColor("#22333a")))
            p.drawText(20, y, self.GUTTER - 24, self.ROW_H, Qt.AlignVCenter | Qt.AlignLeft, lab)
            for s, e, l, *_ in self.segments:                              # this row's segments
                if l != lab:
                    continue
                x0, x1 = self._x(int(s)), self._x(int(e) + 1)
                p.fillRect(x0, y + 3, max(1, x1 - x0), self.ROW_H - 7,
                           QtGui.QColor(LABEL_COLOR.get(lab, "#888888")))
        if self.pending is not None:                                       # pending start marker
            x = self._x(self.pending)
            p.setPen(QtGui.QPen(QtGui.QColor("#111111"), 1, Qt.DashLine))
            p.drawLine(x, 0, x, h)
        for cx in self._contacts:                                          # clean-contact cue (no overlap)
            p.setPen(QtGui.QPen(QtGui.QColor(0, 230, 118, 90), 6))         # soft glow
            p.drawLine(cx, 0, cx, h)
            p.setPen(QtGui.QPen(QtGui.QColor("#00e676"), 2))               # bright green seam
            p.drawLine(cx, 0, cx, h)
        x = self._x(self.cur)                                              # playhead
        p.setPen(QtGui.QPen(QtGui.QColor("#d62728"), 2))
        p.drawLine(x, 0, x, h)
        p.setPen(QtGui.QPen(QtGui.QColor("#b8c4ca"), 1))                   # divider + border
        p.drawLine(self.GUTTER, 0, self.GUTTER, h)
        p.drawRect(0, 0, w - 1, h - 1)
        p.end()

    def mousePressEvent(self, ev):
        if ev.button() != Qt.LeftButton:             # a stray right/middle click must not clobber a drag
            return
        x, y = ev.position().x(), ev.position().y()
        if x < self.GUTTER:                          # presses in the name gutter do nothing
            self._press = None
            return
        hit = self._hit(x, y) if self.editable else None
        self._press = {"x": x, "hit": hit, "moved": False}
        self._contacts = []
        if hit is not None:
            idx, mode = hit
            seg = self.segments[idx]
            self._press.update({"idx": idx, "mode": mode, "seg": seg,
                                "orig_s": int(seg[0]), "orig_e": int(seg[1]),
                                "press_f": self._frame_at(x)})

    def mouseMoveEvent(self, ev):
        x, y = ev.position().x(), ev.position().y()
        p = self._press
        if p is None:                                # hover: hint the available action
            hit = self._hit(x, y) if (self.editable and x >= self.GUTTER) else None
            if hit is None:
                self.unsetCursor()
            else:
                self.setCursor(Qt.SizeHorCursor if hit[1] in ("L", "R") else Qt.OpenHandCursor)
            return
        if not p["moved"] and abs(x - p["x"]) <= self.DRAG_THRESH:
            return                                   # still within click tolerance, not a drag
        p["moved"] = True
        if p["hit"] is None:
            return                                   # dragging bare track -> resolve as a seek on release
        if p["idx"] >= len(self.segments) or self.segments[p["idx"]] is not p["seg"]:
            self._press = None                       # list changed under us mid-drag -> abandon safely
            self._contacts = []
            self.update()
            return
        seg = self.segments[p["idx"]]
        f = self._frame_at(x)
        if p["mode"] == "L":
            seg[0] = min(f, seg[1])
        elif p["mode"] == "R":
            seg[1] = max(f, seg[0])
        else:                                        # move, preserving length (capped to the video)
            length = min(p["orig_e"] - p["orig_s"], self.nframes - 1)
            new_s = max(0, min(self.nframes - 1 - length, p["orig_s"] + (f - p["press_f"])))
            seg[0], seg[1] = new_s, new_s + length
        self._apply_snap(p["idx"], p["mode"])        # magnetise to a clean touch with a neighbour
        self._contacts = self._find_contacts(p["idx"])
        self.update()

    def mouseReleaseEvent(self, ev):
        if ev.button() != Qt.LeftButton:             # ignore right/middle releases entirely
            return
        p, self._press = self._press, None
        self._contacts = []
        self.update()                                # repaint so the cue clears even on a no-op release
        if p is None:
            return
        if not p["moved"] or p["hit"] is None:       # a plain click (or bare-track drag) -> seek
            self.seeked.emit(self._frame_at(ev.position().x()))
            return
        if p["idx"] >= len(self.segments) or self.segments[p["idx"]] is not p["seg"]:
            return                                   # list changed under us mid-drag -> nothing to commit
        seg = self.segments[p["idx"]]
        new_s, new_e = int(seg[0]), int(seg[1])
        if (new_s, new_e) != (p["orig_s"], p["orig_e"]):
            self.edited.emit(seg[2], p["orig_s"], p["orig_e"], new_s, new_e)

    def contextMenuEvent(self, ev):
        if self._press is not None:                  # not while a drag is live
            return
        x, y = ev.pos().x(), ev.pos().y()
        if x < self.GUTTER:                          # not from the name gutter
            return
        row = int(y // self.ROW_H)
        if not (0 <= row < len(self.rows)):
            return
        lab = self.rows[row]
        for idx in reversed(range(len(self.segments))):     # strict hit (no edge tolerance)
            seg = self.segments[idx]
            if seg[2] != lab:
                continue
            x0, x1 = self._x(int(seg[0])), self._x(int(seg[1]) + 1)
            if x0 <= x < max(x1, x0 + 1):
                self.relabelRequested.emit(idx, ev.globalPos())
                return


# ------------------------------------------------- numeric span table editor
class SegmentEditor(QtWidgets.QDialog):
    """Modal table for editing phase spans by number: one row per segment with a
    phase dropdown and typed start/end frames — precise fixes when dragging on the
    timeline is too fiddly (e.g. trimming a few-frame overlap). Edits a COPY; the
    caller reads `result_segments()` only after the dialog is accepted."""

    def __init__(self, segments, nframes, fps, parent=None, default_start=0):
        super().__init__(parent)
        self.setWindowTitle("Edit phase spans")
        self.nframes = max(1, int(nframes))
        self.fps = fps
        self._default_start = max(0, min(self.nframes - 1, int(default_start)))
        self.setMinimumSize(580, 420)

        v = QtWidgets.QVBoxLayout(self)
        info = QtWidgets.QLabel(
            f"Type exact start/end frames per phase (frames clamp to 0–{self.nframes - 1}). "
            "On Save, rows are sorted and same-label touching spans are merged.")
        info.setWordWrap(True)
        info.setStyleSheet("color:#55666d;")
        v.addWidget(info)

        self.table = QtWidgets.QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(
            ["Phase", "Start frame", "End frame", "Start–End (s)", "Note"])
        self.table.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QtWidgets.QAbstractItemView.ExtendedSelection)
        self.table.verticalHeader().setVisible(False)
        hdr = self.table.horizontalHeader()
        for c in (0, 1, 2, 3):
            hdr.setSectionResizeMode(c, QtWidgets.QHeaderView.ResizeToContents)
        hdr.setSectionResizeMode(4, QtWidgets.QHeaderView.Stretch)
        v.addWidget(self.table, 1)

        for seg in sorted(segments, key=lambda x: int(x[0])):
            self._add_row(int(seg[0]), int(seg[1]), seg[2], seg[3] if len(seg) > 3 else "")

        row_btns = QtWidgets.QHBoxLayout()
        add_btn = QtWidgets.QPushButton("Add row")
        del_btn = QtWidgets.QPushButton("Delete row")
        add_btn.setToolTip("Add a new span at the current playhead frame")
        del_btn.setToolTip("Delete the selected row(s)")
        add_btn.clicked.connect(self._add_blank_row)
        del_btn.clicked.connect(self._delete_selected)
        self.status_lbl = QtWidgets.QLabel("")
        row_btns.addWidget(add_btn)
        row_btns.addWidget(del_btn)
        row_btns.addStretch(1)
        row_btns.addWidget(self.status_lbl)
        v.addLayout(row_btns)

        bb = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.Save | QtWidgets.QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        v.addWidget(bb)
        self._refresh_status()

    def _add_row(self, s, e, label, note):
        r = self.table.rowCount()
        self.table.insertRow(r)
        combo = QtWidgets.QComboBox()
        combo.addItems(LABEL_NAMES)
        if label not in LABEL_NAMES:
            combo.insertItem(0, label)      # keep a legacy/unknown label rather than silently rebrand it
        combo.setCurrentText(label)
        self.table.setCellWidget(r, 0, combo)
        s_spin = QtWidgets.QSpinBox(); s_spin.setRange(0, self.nframes - 1)
        s_spin.setValue(max(0, min(self.nframes - 1, s)))
        e_spin = QtWidgets.QSpinBox(); e_spin.setRange(0, self.nframes - 1)
        e_spin.setValue(max(0, min(self.nframes - 1, e)))
        self.table.setCellWidget(r, 1, s_spin)
        self.table.setCellWidget(r, 2, e_spin)
        sec_item = QtWidgets.QTableWidgetItem("")
        sec_item.setFlags(Qt.ItemIsEnabled)          # read-only, computed from the frames
        self.table.setItem(r, 3, sec_item)
        self.table.setItem(r, 4, QtWidgets.QTableWidgetItem(note or ""))

        def upd_sec():
            lo, hi = sorted((s_spin.value(), e_spin.value()))
            sec_item.setText(f"{lo / self.fps:.1f}–{hi / self.fps:.1f}s" if self.fps else "")
        s_spin.valueChanged.connect(lambda _=0: (upd_sec(), self._refresh_status()))
        e_spin.valueChanged.connect(lambda _=0: (upd_sec(), self._refresh_status()))
        combo.currentIndexChanged.connect(lambda _=0: self._refresh_status())
        upd_sec()

    def _add_blank_row(self):
        self._add_row(self._default_start, self._default_start, LABEL_NAMES[0], "")
        self.table.scrollToBottom()
        self._refresh_status()

    def _widget_row(self, w):
        """Row whose Phase/Start/End cell widget is `w` (or an ancestor of it), else -1.
        Lets Delete target the row the user is editing even though the combo/spin cell
        widgets swallow the click and never set a table selection."""
        while w is not None:
            for r in range(self.table.rowCount()):
                if w in (self.table.cellWidget(r, 0), self.table.cellWidget(r, 1),
                         self.table.cellWidget(r, 2)):
                    return r
            w = w.parentWidget()
        return -1

    def _delete_selected(self):
        rows = sorted({ix.row() for ix in self.table.selectedIndexes()}, reverse=True)
        if not rows:
            r = self._widget_row(QtWidgets.QApplication.focusWidget())
            if r < 0:
                r = self.table.currentRow()
            if r >= 0:
                rows = [r]
        for r in rows:
            self.table.removeRow(r)
        self._refresh_status()

    def _current_segments(self):
        """Read the table into [[start, end, label, note], ...] (start<=end enforced)."""
        out = []
        for r in range(self.table.rowCount()):
            combo = self.table.cellWidget(r, 0)
            s_spin = self.table.cellWidget(r, 1)
            e_spin = self.table.cellWidget(r, 2)
            if combo is None or s_spin is None or e_spin is None:
                continue
            note_item = self.table.item(r, 4)
            note = note_item.text().strip() if note_item else ""
            s, e = sorted((s_spin.value(), e_spin.value()))
            out.append([s, e, combo.currentText(), note])
        return out

    def _refresh_status(self):
        segs = self._current_segments()
        n_ov = len(detect_overlaps(segs))
        if n_ov:
            self.status_lbl.setText(f"{len(segs)} span(s) · {n_ov} cross-phase overlap(s)")
            self.status_lbl.setStyleSheet("color:#b23b3b;font-weight:bold;")
        else:
            self.status_lbl.setText(f"{len(segs)} span(s) · no overlaps")
            self.status_lbl.setStyleSheet("color:#2c7a2c;")

    def result_segments(self):
        """The edited spans, sorted with same-label touching/overlapping spans merged."""
        return merge_adjacent(self._current_segments())


# --------------------------------------------------------------- main window
class Annotator(QtWidgets.QMainWindow):
    def __init__(self, video_dir: Path = VIDEO_DIR):
        super().__init__()
        self.setWindowTitle("CI Phase Annotator")
        if asset("logo.png").exists():
            self.setWindowIcon(QtGui.QIcon(str(asset("logo.png"))))
        # open sized to fit the screen (macOS laptops are shorter than the default 760)
        scr = QtGui.QGuiApplication.primaryScreen()
        avail = scr.availableGeometry() if scr else QtCore.QRect(0, 0, 1180, 760)
        self.resize(min(1180, avail.width()), min(760, avail.height()))
        self.move(avail.topLeft())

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
        self.exported = False        # has the current video's CSV been exported since its last change?
        self.loaded_idx = -1         # index of the currently loaded video
        self.review_mode = False     # read-only QC playback (video + arbitrary CSV)
        self.review_editable = False # in review: has the user unlocked editing of the loaded labels?
        self.review_csv_path = None  # the labels file opened for review (Save target)
        self.review_video_path = None
        self.review_schema = None    # 'segments' | 'frames' | 'frames_multi' | 'unknown'
        self.review_frames_canonical = False  # frames file has the exact frame,time_s,label header?
        self.review_dirty = False    # unsaved edits made in editable review
        self._review_return_idx = -1 # combo index to restore if the user cancels leaving review
        self._review_prov = {}       # the reviewed CSV's original video_id/subject/side/annotator
        self._annot_before_review = None  # session annotator initials to restore after review
        self._play_dir = 1           # playback direction: +1 forward, -1 reverse
        self._note_seg = None        # segment the Note field is bound to (edits it); None = staging next mark
        self._build_ui()
        self._shortcuts()
        self.timer = QtCore.QTimer(self)
        self.timer.timeout.connect(self._tick)
        self._note_timer = QtCore.QTimer(self)   # debounced autosave while typing a phase's note
        self._note_timer.setSingleShot(True)
        self._note_timer.timeout.connect(self._save_segments)
        self.load_folder(self.video_dir)

    # ---------- UI ----------
    def _build_ui(self):
        central = QtWidgets.QWidget()
        self.setCentralWidget(central)
        root = QtWidgets.QVBoxLayout(central)
        root.setContentsMargins(8, 6, 8, 6)   # tighter than macOS defaults, so it fits on a laptop
        root.setSpacing(5)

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
        self.video_box.activated.connect(self._on_video_activated)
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
        left.setSpacing(4)
        self.name_lbl = QtWidgets.QLabel("—")
        self.name_lbl.setStyleSheet("font-weight:bold;")
        self.view = QtWidgets.QLabel("Open a folder of videos to begin.")
        self.view.setAlignment(Qt.AlignCenter)
        self.view.setMinimumSize(440, 240)   # can shrink so the window fits a laptop; it still expands
        self.view.setStyleSheet("background:#10242b;color:#ccd;border:1px solid #b8c4ca;")
        self.view.setSizePolicy(QtWidgets.QSizePolicy.Expanding, QtWidgets.QSizePolicy.Expanding)
        # QC phase banner overlaid on the top of the video (shows the phase at the playhead)
        self.banner = QtWidgets.QLabel(self.view)
        self.banner.setAlignment(Qt.AlignCenter)
        self.banner.hide()
        # playback controls: a 2x2 pad — Play row on top, single-frame steps below.
        # Frame steps use a triangle-against-bar glyph so they read differently
        # from the plain solid triangles on the continuous Play buttons.
        ctr = QtWidgets.QHBoxLayout()
        self.b_prev = QtWidgets.QPushButton("|◀ frame")
        self.b_rev = QtWidgets.QPushButton("◀ Play")
        self.b_play = QtWidgets.QPushButton("Play ▶")
        self.b_next = QtWidgets.QPushButton("frame ▶|")
        self.b_prev.setToolTip("Step one frame back")
        self.b_next.setToolTip("Step one frame forward")
        self.b_rev.setToolTip("Play in reverse (step size at video fps)")
        self.b_play.setToolTip("Play forward (step size at video fps)")
        self.b_prev.clicked.connect(lambda: self.seek(self.cur - 1))
        self.b_next.clicked.connect(lambda: self.seek(self.cur + 1))
        self.b_play.clicked.connect(self.toggle_play)
        self.b_rev.clicked.connect(self.toggle_play_reverse)
        self.step_box = QtWidgets.QSpinBox(); self.step_box.setRange(1, 60); self.step_box.setValue(5)
        self.step_box.setPrefix("step ")
        self.banner_chk = QtWidgets.QCheckBox("phase banner"); self.banner_chk.setChecked(True)
        self.banner_chk.toggled.connect(self._toggle_banner)
        pad = QtWidgets.QGridLayout()
        pad.setContentsMargins(0, 0, 0, 0)
        pad.setHorizontalSpacing(4); pad.setVerticalSpacing(3)
        pad.addWidget(self.b_rev, 0, 0); pad.addWidget(self.b_play, 0, 1)
        pad.addWidget(self.b_prev, 1, 0); pad.addWidget(self.b_next, 1, 1)
        ctr.addLayout(pad)
        ctr.addWidget(self.step_box); ctr.addWidget(self.banner_chk); ctr.addStretch(1)
        self.frame_lbl = QtWidgets.QLabel("0 / 0")
        ctr.addWidget(self.frame_lbl)
        # frame slider
        self.slider = QtWidgets.QSlider(Qt.Horizontal)
        self.slider.valueChanged.connect(self.seek)   # covers drag + keyboard + wheel (no double-decode)
        left.addWidget(self.name_lbl)
        left.addWidget(self.view, 1)
        left.addLayout(ctr)
        left.addWidget(self.slider)
        mid.addLayout(left, 3)

        # right: labeling
        right = QtWidgets.QVBoxLayout()
        right.setSpacing(5)
        right.addWidget(QtWidgets.QLabel("labeling"))
        grid = QtWidgets.QGridLayout()
        grid.setContentsMargins(0, 0, 0, 0); grid.setHorizontalSpacing(6); grid.setVerticalSpacing(5)
        self.label_btns = []
        self.btn_group = QtWidgets.QButtonGroup(self); self.btn_group.setExclusive(True)
        for i, (name, color) in enumerate(LABELS):
            b = QtWidgets.QPushButton(f"{i+1}. {name}")
            b.setCheckable(True)
            b.setMinimumHeight(30)     # keep text from clipping when the column is crowded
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
        self.annotator_edit.setText("EKA")     # default annotator (editable per session)
        self.annotator_edit.setPlaceholderText("initials, e.g. EKA")
        # in editable review a re-stamped annotator must count as a savable change
        self.annotator_edit.textChanged.connect(lambda _="": self._mark_review_dirty())
        self.note_edit = QtWidgets.QPlainTextEdit()
        self.note_edit.setPlaceholderText("note for the phase at the playhead (empty space stages the next mark)")
        self.note_edit.setFixedHeight(58)      # a few lines tall; scrolls when longer, like the log box
        self.note_edit.setStyleSheet("font-size:11px;")
        self.note_edit.textChanged.connect(self._on_note_changed)
        meta.addRow("annotator:", self.annotator_edit)
        meta.addRow("note:", self.note_edit)
        right.addLayout(meta)
        self.stats = QtWidgets.QPlainTextEdit()     # scrollable, so a long per-label list fits
        self.stats.setReadOnly(True)
        self.stats.setStyleSheet("font-family:monospace;font-size:11px;")
        self.stats.setFixedHeight(84)
        right.addWidget(self.stats)
        # action log (this video) — saved to logs/<video>.log
        right.addWidget(QtWidgets.QLabel("log (this video):"))
        self.log_view = QtWidgets.QPlainTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.setStyleSheet("font-family:monospace;font-size:10px;")
        self.log_view.setMaximumBlockCount(2000)
        right.addWidget(self.log_view, 1)
        # export / review controls — side by side (short labels; tooltips give the detail)
        self.export_btn = QtWidgets.QPushButton("Export (this)")
        self.export_btn.setToolTip("Export per-frame CSV for this video")
        self.export_all_btn = QtWidgets.QPushButton("Export (all)")
        self.export_all_btn.setToolTip("Export per-frame CSV for every video in the folder")
        self.review_btn = QtWidgets.QPushButton("Review…")
        self.review_btn.setToolTip("Open any video + labels CSV read-only for quality checking")
        self.export_btn.clicked.connect(lambda: self.export_current())
        self.export_all_btn.clicked.connect(self.export_all)
        self.review_btn.clicked.connect(self._choose_review)
        # In-review editing controls share the SAME row as Export (shown in their place during
        # review) so unlocking review editing adds no vertical height (keeps the window laptop-fit).
        self.review_edit_chk = QtWidgets.QCheckBox("Edit labels")
        self.review_edit_chk.setToolTip("Unlock editing of the reviewed labels (Review is read-only by default)")
        self.review_edit_chk.toggled.connect(self._toggle_review_edit)
        self.review_save_btn = QtWidgets.QPushButton("Save to CSV")
        self.review_save_btn.clicked.connect(self._save_review)
        self.review_saveas_btn = QtWidgets.QPushButton("Save as…")
        self.review_saveas_btn.clicked.connect(self._save_review_as)
        for wdg in (self.review_edit_chk, self.review_save_btn, self.review_saveas_btn):
            wdg.hide()                   # shown only in review mode (see _update_review_ui)
        exp = QtWidgets.QHBoxLayout()
        exp.addWidget(self.export_btn); exp.addWidget(self.export_all_btn)
        exp.addWidget(self.review_edit_chk); exp.addWidget(self.review_save_btn)
        exp.addWidget(self.review_saveas_btn); exp.addWidget(self.review_btn)
        right.addLayout(exp)
        mid.addLayout(right, 1)
        root.addLayout(mid, 1)

        # bottom: timeline (with a lock to prevent accidental drag-edits)
        tl_head = QtWidgets.QHBoxLayout()
        tl_head.addWidget(QtWidgets.QLabel("phase annotations (colored = labeled, gray = remaining):"))
        # view switch: Overview (single combined bar) | Tracks (one row per phase in use)
        self.view_overview_btn = QtWidgets.QPushButton("Overview")
        self.view_tracks_btn = QtWidgets.QPushButton("Tracks")
        # custom style (not the native platform button): keeps the pair compact
        # without macOS clipping the text at small fixed heights
        # constant font metrics in both states (bold throughout) so the text never
        # reflows/clips when the checked state switches — only the colours change
        seg_css = ("QPushButton{border:1px solid #9fb0b8;background:#f2f5f6;color:#22333a;"
                   "padding:3px 12px;border-radius:4px;font-weight:bold;}"
                   "QPushButton:checked{background:#1c7293;color:white;border-color:#0e4a57;}")
        for b in (self.view_overview_btn, self.view_tracks_btn):
            b.setCheckable(True)
            b.setStyleSheet(seg_css)
        self.view_overview_btn.setChecked(True)      # default page: Overview
        self._tl_group = QtWidgets.QButtonGroup(self)
        self._tl_group.setExclusive(True)
        self._tl_group.addButton(self.view_overview_btn, 0)
        self._tl_group.addButton(self.view_tracks_btn, 1)
        self._tl_group.idClicked.connect(self._switch_timeline_page)
        tl_head.addSpacing(10)
        tl_head.addWidget(self.view_overview_btn)
        tl_head.addWidget(self.view_tracks_btn)
        tl_head.addStretch(1)
        self.edit_spans_btn = QtWidgets.QPushButton("Edit spans…")
        self.edit_spans_btn.setToolTip("Edit phase spans in a table — type exact start/end frames")
        self.edit_spans_btn.clicked.connect(self._edit_spans)
        tl_head.addWidget(self.edit_spans_btn)
        self.lock_chk = QtWidgets.QCheckBox("lock annotations")
        self.lock_chk.setToolTip("Prevent dragging phases on the timeline (clicking still seeks)")
        self.lock_chk.setChecked(True)     # default: locked, so phases can't be nudged by accident
        self.lock_chk.toggled.connect(self._toggle_lock)   # connect after setChecked -> no startup toggle
        tl_head.addWidget(self.lock_chk)
        root.addLayout(tl_head)
        self.timeline = Timeline()
        self.timeline.seeked.connect(self.seek)
        self.timeline.edited.connect(self._on_segment_edited)
        self.timeline.relabelRequested.connect(self._relabel_segment)
        self.timeline.setFixedHeight(self.OVERVIEW_VIEW_H)
        self.tracks = TrackTimeline()
        self.tracks.seeked.connect(self.seek)
        self.tracks.edited.connect(self._on_segment_edited)
        self.tracks.relabelRequested.connect(self._relabel_segment)
        self._tracks_scroll = QtWidgets.QScrollArea()
        self._tracks_scroll.setWidget(self.tracks)
        self._tracks_scroll.setWidgetResizable(True)   # width follows; height scrolls past the viewport
        self._tracks_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self._tracks_scroll.setFrameShape(QtWidgets.QFrame.NoFrame)
        self.tl_stack = QtWidgets.QStackedWidget()
        self.tl_stack.addWidget(self.timeline)         # page 0: Overview
        self.tl_stack.addWidget(self._tracks_scroll)   # page 1: Tracks
        self.tl_stack.setFixedHeight(self.OVERVIEW_VIEW_H)   # grows on the Tracks page
        self._apply_timeline_editable()    # sync both views to the default lock state
        root.addWidget(self.tl_stack)
        self.status = self.statusBar()
        self.set_active_label(0)

    OVERVIEW_VIEW_H = 46               # Overview bar height
    TRACKS_VIEW_H = 110                # Tracks page viewport (~4 rows); scrolls beyond that

    def _switch_timeline_page(self, idx):
        self.tl_stack.setCurrentIndex(idx)
        self.tl_stack.setFixedHeight(self.OVERVIEW_VIEW_H if idx == 0 else self.TRACKS_VIEW_H)
        self._set_tl_state()           # repaint the newly shown page with the current state

    def _set_tl_state(self):
        self.timeline.set_state(self.nframes, self.segments, self.cur, self.pending)
        self.tracks.set_state(self.nframes, self.segments, self.cur, self.pending)

    def _scroll_to_label(self, label):
        """Bring a phase's row into view on the Tracks page (no-op if it has no row)."""
        y = self.tracks.row_y(label)
        if y is not None:
            self._tracks_scroll.ensureVisible(0, y + TrackTimeline.ROW_H // 2,
                                              0, TrackTimeline.ROW_H)

    def _btn_css(self, color, on):
        # constant border WIDTH (colour changes on select) so the text never reflows/clips
        border = "2px solid #111" if on else "2px solid #cccccc"
        return (f"QPushButton{{background:{color};color:white;font-weight:bold;"
                f"border:{border};border-radius:6px;padding:5px 8px;text-align:left;}}")

    def _shortcuts(self):
        def sc(key, fn):
            s = QtGui.QShortcut(QtGui.QKeySequence(key), self)
            s.activated.connect(lambda fn=fn: self._fire_shortcut(fn))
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
        for i in range(min(9, len(LABELS))):   # only the first 9 labels get a 1..9 hotkey
            sc(str(i + 1), lambda idx=i: self.set_active_label(idx))

    def _fire_shortcut(self, fn):
        # Don't let single-key shortcuts (S/E/digits/space/arrows) steal keystrokes
        # while the user is typing in the annotator (QLineEdit) or note (QPlainTextEdit) fields.
        w = self.focusWidget()
        if isinstance(w, QtWidgets.QLineEdit):
            return
        if isinstance(w, QtWidgets.QPlainTextEdit) and not w.isReadOnly():
            return
        # ...and don't let them mutate the segments list while a timeline drag is live
        if self.timeline._press is not None or self.tracks._press is not None:
            return
        fn()

    # ---------- folder / video ----------
    def _choose_folder(self):
        if not self._confirm_leave_review():        # don't lose unsaved review edits
            return
        d = QtWidgets.QFileDialog.getExistingDirectory(self, "Choose video folder", str(self.video_dir))
        if d:
            self.load_folder(Path(d))

    def load_folder(self, folder: Path):
        if self._loaded and not self.review_mode:
            self._save_segments()          # flush the current video to ITS own path first
        # hard-reset switch state so open_video(0) below does not run the export guard
        # against the previous folder's stale loaded_idx / segments / exported flag
        self._loaded = False
        self.loaded_idx = -1
        self.segments = []
        self.pending = None
        self.exported = False
        self._reset_note_field()
        if self.review_mode:               # returning from review to annotation
            self.review_mode = False
            self.review_editable = False
            self._restore_annotator()
            self._set_editing_enabled(True)
            self._apply_timeline_editable()   # respects the lock checkbox
            self._update_review_ui()          # hide the review-editing bar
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

    def _on_video_activated(self, idx):
        # Re-selecting the SAME folder video doesn't change currentIndex (so
        # currentIndexChanged never fires); use activated to leave review mode back to it.
        # On a real index change, currentIndexChanged runs first and clears review_mode,
        # so this becomes a no-op. If that change was CANCELLED (unsaved review edits),
        # the combo was reverted, so idx no longer matches currentIndex — the match test
        # keeps this from re-prompting the discard dialog (review finding).
        if self.review_mode and idx == self.video_box.currentIndex():
            self.open_video(idx)

    def open_video(self, idx):
        if not self.videos or idx < 0 or idx >= len(self.videos):
            return
        if self.review_mode:                        # leaving review for annotation
            if not self._confirm_leave_review():
                ridx = self._review_return_idx if 0 <= self._review_return_idx < len(self.videos) else idx
                self.video_box.blockSignals(True)
                self.video_box.setCurrentIndex(ridx)
                self.video_box.blockSignals(False)
                return
            self.review_mode = False
            self.review_editable = False
            self.exported = True          # review data isn't a folder video -> don't trip the export guard
            self._restore_annotator()
            self._set_editing_enabled(True)
            self._apply_timeline_editable()   # respects the lock checkbox
            self._update_review_ui()          # hide the review-editing bar
        # Require an export before switching away from a video with unexported labels.
        if self._loaded and idx != self.loaded_idx and self.segments and not self.exported:
            self.video_box.blockSignals(True)
            self.video_box.setCurrentIndex(self.loaded_idx)
            self.video_box.blockSignals(False)
            QtWidgets.QMessageBox.information(self, "Export required",
                "Export this video's CSV (Export CSV — this video) before switching videos.")
            self.status.showMessage("Export this video's CSV before switching videos.")
            return
        if self._loaded:
            self._save_segments()                   # save the one we're leaving
        if self.cap is not None:
            self.cap.release()
        path = self.videos[idx]
        self.cap = cv2.VideoCapture(str(path))
        self.nframes = int(self.cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        self.fps = _safe_fps(self.cap.get(cv2.CAP_PROP_FPS))
        self.cur = 0
        self.pending = None
        self._reset_note_field()     # drop the old video's note; show_frame(0) rebinds/clears the field
        self.segments = self._load_segments(path)
        self.name_lbl.setText(f"{path.name}   ·   {self.nframes} frames   ·   {self.fps:.2f} fps")
        self.slider.setRange(0, max(0, self.nframes - 1))
        self.show_frame(0)
        self.refresh()
        self._load_log_view(path)
        self._log(f"open video: {path.name}  ({self.nframes} frames, {self.fps:.2f} fps)")
        self.loaded_idx = idx
        self.exported = self._export_path(path).exists()   # already exported -> no need to re-export
        self._loaded = True

    # ---------- frame display / playback ----------
    def show_frame(self, i) -> bool:
        if self.cap is None or self.nframes == 0:
            return False
        i = max(0, min(self.nframes - 1, int(i)))
        self.cap.set(cv2.CAP_PROP_POS_FRAMES, i)
        ok, fr = self.cap.read()
        if not ok:
            # Don't move the position indicators onto a frame we couldn't decode
            # (end-of-stream / corrupt GOP) — that would mislabel any mark taken here.
            self.status.showMessage(f"frame {i} unavailable (end of stream or corrupt)")
            return False
        rgb = cv2.cvtColor(fr, cv2.COLOR_BGR2RGB)
        h, w, _ = rgb.shape
        img = QtGui.QImage(rgb.data, w, h, 3 * w, QtGui.QImage.Format_RGB888)
        pix = QtGui.QPixmap.fromImage(img).scaled(
            self.view.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation)
        self.view.setPixmap(pix)
        self.cur = i
        t = i / self.fps if self.fps else 0
        self.frame_lbl.setText(f"{i} / {self.nframes}   ({t:5.1f}s)")   # index / total (matches stats)
        self.slider.blockSignals(True); self.slider.setValue(i); self.slider.blockSignals(False)
        self._set_tl_state()
        self._update_banner()
        self._sync_note_field()
        return True

    def seek(self, i):
        self.show_frame(i)

    def toggle_play(self):
        self._toggle_play(+1)          # forward (Play button / Space)

    def toggle_play_reverse(self):
        self._toggle_play(-1)          # reverse (◀ Play button)

    def _toggle_play(self, direction):
        if self.cap is None:
            return
        if self.timer.isActive() and self._play_dir == direction:
            self._stop_play()          # pressing the button of the active direction pauses
            return
        self._play_dir = direction     # start, or flip direction while already playing
        if not self.timer.isActive():
            self.timer.start(max(15, int(1000 / max(1, self.fps))))
        self._update_play_buttons(playing=True)

    def _stop_play(self):
        self.timer.stop()
        self._update_play_buttons(playing=False)

    def _update_play_buttons(self, playing):
        pause = "⏸︎ Pause"   # VS15 keeps the pause glyph text-style (not emoji) on macOS
        self.b_play.setText(pause if (playing and self._play_dir > 0) else "Play ▶")
        self.b_rev.setText(pause if (playing and self._play_dir < 0) else "◀ Play")

    def _tick(self):
        nxt = self.cur + self._play_dir * self.step_box.value()
        if nxt < 0 or nxt >= self.nframes or not self.show_frame(nxt):
            self._stop_play()          # reached start/end of stream, or a decode failure

    def resizeEvent(self, ev):
        super().resizeEvent(ev)
        if self.cap is not None:
            self.show_frame(self.cur)
        self._update_banner()

    # ---------- phase banner (QC) ----------
    def _toggle_banner(self, _on):
        self._update_banner()

    def _toggle_lock(self, locked):
        self._apply_timeline_editable()
        self.status.showMessage("Annotations locked — drag-edit off (clicking still seeks)"
                                if locked else "Annotations unlocked — drag a segment edge/body to edit")

    def _apply_timeline_editable(self):
        # editable only when editing is allowed (annotation, or unlocked review) and NOT locked
        editable = self._can_edit() and (not self.lock_chk.isChecked())
        self.timeline.editable = editable
        self.tracks.editable = editable

    def _phase_at(self, i) -> str:
        """Phase covering frame i; last match in start-sorted order wins (== expand_segments)."""
        lab = ""
        for s, e, l, *_ in self.segments:
            if s <= i <= e:
                lab = l
        return lab

    def _update_banner(self):
        if self.cap is None or not self.banner_chk.isChecked():
            self.banner.hide()
            return
        lab = self._phase_at(self.cur)
        if lab:
            color = LABEL_COLOR.get(lab, "#333333")
            self.banner.setText(f"▶  {lab}")
            self.banner.setStyleSheet(f"background:{color};color:white;font-weight:bold;"
                                      f"font-size:15px;padding:5px;border-radius:5px;")
        else:
            self.banner.setText("—  unlabeled  —")
            self.banner.setStyleSheet("background:rgba(16,36,43,210);color:#dfe7ea;font-weight:bold;"
                                      "font-size:15px;padding:5px;border-radius:5px;")
        self.banner.setGeometry(8, 8, max(0, self.view.width() - 16), 32)
        self.banner.show()
        self.banner.raise_()

    # ---------- drag-edit commit ----------
    # ---------- relabel (right-click a segment) ----------
    def _relabel_segment(self, idx, global_pos):
        """Right-click on a segment: choose a new phase for it from the taxonomy.
        Deliberate two-step action, so it works even while annotations are locked;
        read-only review blocks it (allowed once review editing is unlocked)."""
        if not self._can_edit() or not (0 <= idx < len(self.segments)):
            return
        seg = self.segments[idx]
        menu = QtWidgets.QMenu(self)
        for name, color in LABELS:
            pm = QtGui.QPixmap(12, 12)
            pm.fill(QtGui.QColor(color))
            act = menu.addAction(QtGui.QIcon(pm), name)
            act.setCheckable(True)
            act.setChecked(name == seg[2])
            act.setData(name)
        chosen = menu.exec(global_pos)
        menu.deleteLater()               # don't leak the menu (parented to the window)
        # the menu is modal (timers keep running): re-validate before applying
        if chosen is None or idx >= len(self.segments) or self.segments[idx] is not seg:
            return
        self._apply_relabel(idx, chosen.data())

    def _apply_relabel(self, idx, new_label):
        seg = self.segments[idx]
        old = seg[2]
        if new_label == old or new_label not in LABEL_NAMES:
            return
        s, e = int(seg[0]), int(seg[1])
        seg[2] = new_label
        pre = len(self.segments)
        self.segments = merge_adjacent(self.segments)   # may fold into same-label neighbours
        merged = len(self.segments) < pre
        self.exported = False
        self._save_segments()
        self.refresh()
        self._scroll_to_label(new_label)   # keep the relabeled span visible on Tracks
        self.status.showMessage(f"Relabeled {s}-{e}: {old} -> {new_label}"
                                + ("  (merged with an adjacent same-label span)" if merged else ""))
        self._log(f"relabel -> {old} => {new_label}  {s}-{e}  "
                  f"({s / self.fps:.1f}s-{e / self.fps:.1f}s)"
                  + ("  [merged with adjacent same-label span]" if merged else ""))

    # ---------- numeric span editor (Edit spans…) ----------
    def _edit_spans(self):
        """Open the table editor to retype phase spans by number, then apply on Save.
        Deliberate editor (like relabel): allowed under the lock; read-only review blocks it."""
        if not self._can_edit() or self.cap is None or self.nframes == 0:
            return
        self._stop_play()                # don't leave the video playing unseen behind the modal
        dlg = SegmentEditor(self.segments, self.nframes, self.fps,
                            parent=self, default_start=self.cur)
        accepted = dlg.exec() == QtWidgets.QDialog.Accepted
        new_segs = dlg.result_segments() if accepted else None   # read before disposing
        dlg.deleteLater()                # don't leak the dialog (parented to the window)
        if not accepted:
            return
        if new_segs == merge_adjacent(self.segments):   # compare normalized: a no-edit Save is a true no-op
            self.status.showMessage("Edit spans: no changes.")
            return
        self.segments = new_segs
        self.exported = False
        self._save_segments()
        self.refresh()
        n_ov = len(detect_overlaps(self.segments))
        self.status.showMessage(f"Edited spans — {len(self.segments)} phase span(s)"
                                + (f", {n_ov} cross-phase overlap(s) remain" if n_ov else ", no overlaps"))
        self._log(f"edit spans (table) -> {len(self.segments)} span(s)"
                  + (f", {n_ov} cross-phase overlap(s) remain" if n_ov else ", no overlaps"))

    def _on_segment_edited(self, label, old_s, old_e, new_s, new_e):
        self.segments.sort(key=lambda x: x[0])
        pre = len(self.segments)
        self.segments = merge_adjacent(self.segments)   # a drag may bring same-label spans together
        merged = len(self.segments) < pre
        self.exported = False
        self._save_segments()
        self.refresh()
        self.status.showMessage(f"Adjusted {label}: {new_s}-{new_e}"
                                + ("  (merged)" if merged else ""))
        self._log(f"drag edit -> {label}  {old_s}-{old_e} => {new_s}-{new_e}  "
                  f"({new_s / self.fps:.1f}s-{new_e / self.fps:.1f}s)"
                  + ("  [merged with adjacent same-label span]" if merged else ""))

    # ---------- overlap check (before export) ----------
    def _overlap_lines(self, segments, fps) -> list[str]:
        out = []
        for _i, _j, la, lb, s, e in detect_overlaps(segments):
            out.append(f"  {la} ∩ {lb}  frames {s}-{e}  ({s / fps:.1f}s-{e / fps:.1f}s)")
        return out

    def _log_export(self, msg):
        """Folder-level (not per-video) export log -> logs/_export.log + the panel, so a
        cross-video report is not misattributed to whichever video is currently selected."""
        line = f"[{datetime.now():%Y-%m-%d %H:%M:%S}] {msg}"
        if getattr(self, "log_dir", None):
            append_log(self.log_dir / "_export.log", line)
        self.log_view.appendPlainText(line)

    def _confirm_overlaps(self, segments, scope="") -> bool:
        """Log an overlap report for the current video; if overlaps exist, ask Export/Cancel."""
        lines = self._overlap_lines(segments, self.fps)
        if not lines:
            self._log("overlap check: no phase overlaps")
            return True
        self._log(f"overlap check: {len(lines)} overlapping pair(s):")
        for ln in lines:
            self._log(ln)
        resp = QtWidgets.QMessageBox.question(
            self, "Phase overlaps detected",
            f"{len(lines)} overlapping phase pair(s) in {scope}:\n\n" + "\n".join(lines) + "\n\nExport anyway?",
            QtWidgets.QMessageBox.StandardButton.Yes | QtWidgets.QMessageBox.StandardButton.Cancel)
        return resp == QtWidgets.QMessageBox.StandardButton.Yes

    def _confirm_overlaps_all(self) -> bool:
        """Overlap report across every video for the all-videos export (each video's own fps)."""
        report, total = [], 0
        for p in self.videos:
            cap = cv2.VideoCapture(str(p))
            fps = _safe_fps(cap.get(cv2.CAP_PROP_FPS))
            cap.release()
            lines = self._overlap_lines(self._load_segments(p), fps)
            if lines:
                total += len(lines)
                report.append(f"{p.name}: {len(lines)} overlap(s)")
                report.extend(lines)
        if total == 0:
            self._log_export("overlap check (all videos): no phase overlaps")
            return True
        self._log_export(f"overlap check (all videos): {total} overlapping pair(s):")
        for ln in report:
            self._log_export(ln)
        resp = QtWidgets.QMessageBox.question(
            self, "Phase overlaps detected",
            f"{total} overlapping phase pair(s) across videos:\n\n" + "\n".join(report) + "\n\nExport anyway?",
            QtWidgets.QMessageBox.StandardButton.Yes | QtWidgets.QMessageBox.StandardButton.Cancel)
        return resp == QtWidgets.QMessageBox.StandardButton.Yes

    # ---------- review mode (open any video + CSV, read-only) ----------
    def _set_editing_enabled(self, on):
        for b in self.label_btns:
            b.setEnabled(on)
        for w in (self.b_start, self.b_end, self.b_del, self.note_edit,
                  self.annotator_edit, self.export_btn, self.export_all_btn,
                  self.edit_spans_btn):
            w.setEnabled(on)

    def _choose_review(self):
        if not self._confirm_leave_review():        # don't lose unsaved review edits
            return
        vpath, _ = QtWidgets.QFileDialog.getOpenFileName(
            self, "Choose a video to review", str(self.video_dir),
            "Videos (*.mp4 *.mov *.avi *.mkv *.m4v);;All files (*)")
        if not vpath:
            return
        cpath, _ = QtWidgets.QFileDialog.getOpenFileName(
            self, "Choose the labels CSV", str(Path(vpath).parent),
            "CSV (*.csv);;All files (*)")
        if not cpath:
            return
        self.open_review(Path(vpath), Path(cpath))

    def open_review(self, video_path: Path, csv_path: Path):
        """Read-only QC: play `video_path` with labels from `csv_path` (segments or
        per-frame schema) and the phase banner; editing / saving are disabled."""
        try:
            segs = load_labels_csv(csv_path)
        except Exception as exc:
            QtWidgets.QMessageBox.warning(self, "Load labels CSV",
                                          f"Could not read {Path(csv_path).name}:\n{exc}")
            return
        if self._loaded and not self.review_mode:
            self._save_segments()
        if self.cap is not None:
            self.cap.release()
        self.cap = cv2.VideoCapture(str(video_path))
        self.nframes = int(self.cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        self.fps = _safe_fps(self.cap.get(cv2.CAP_PROP_FPS))
        self.cur = 0
        self.pending = None
        self._reset_note_field()
        self.segments = segs
        was_review = self.review_mode
        self.review_mode = True
        self.review_editable = False
        self.review_dirty = False
        self.review_video_path = Path(video_path)
        self.review_csv_path = Path(csv_path)
        self.review_schema = self._detect_csv_schema(csv_path)
        self.review_frames_canonical = (self.review_schema == "frames"
                                        and self._csv_header(csv_path) == ["frame", "time_s", "label"])
        # Preserve the reviewed CSV's own provenance for the save round-trip, and show its
        # annotator in the field (restored to the session's initials when leaving review).
        self._review_prov = load_provenance(csv_path) if self.review_schema == "segments" else {}
        if not was_review:
            self._annot_before_review = self.annotator_edit.text()   # session initials, restored on leave
        self.annotator_edit.setText(self._review_prov.get("annotator") or self._annot_before_review)
        self._review_return_idx = self.video_box.currentIndex()
        self._loaded = True
        self.loaded_idx = -1          # not a folder video -> _save_segments no-ops
        self.exported = True          # nothing to export/guard in review
        self._set_editing_enabled(False)  # read-only until the user ticks "Edit labels"
        self._apply_timeline_editable()   # review + not editable -> no drag
        self._update_review_ui()
        self._update_review_title()
        self.slider.setRange(0, max(0, self.nframes - 1))
        self.show_frame(0)
        self.refresh()
        self.status.showMessage(f"Review (read-only): {video_path.name} + {csv_path.name}"
                                + ("" if self.review_schema in ("segments", "frames")
                                   else "  — labels can't be saved back (multi-video/unknown schema)"))

    # ---------- editable review (unlock + save the reviewed CSV) ----------
    def _can_edit(self) -> bool:
        """Editing is allowed in normal annotation, and in review only once unlocked."""
        return (not self.review_mode) or self.review_editable

    @staticmethod
    def _csv_header(path) -> list:
        try:
            with open(path, newline="", encoding="utf-8") as fh:
                return next(csv.reader(fh), []) or []
        except OSError:
            return []

    def _detect_csv_schema(self, path) -> str:
        """'segments' | 'frames' | 'frames_multi' | 'unknown', from the CSV header, so a
        save can round-trip in the same format (and multi-video exports are refused)."""
        cols = set(self._csv_header(path))
        if {"start_frame", "end_frame"} <= cols:
            return "segments"
        if "frame" in cols and ("label" in cols or "phase" in cols):
            return "frames_multi" if "video" in cols else "frames"
        return "unknown"

    def _mark_review_dirty(self):
        if self.review_mode and self.review_editable and not self.review_dirty:
            self.review_dirty = True
            self._update_review_buttons()

    def _restore_annotator(self):
        """Put the session's own initials back in the annotator field after a review
        showed the reviewed CSV's annotator there."""
        if self._annot_before_review is not None:
            self.annotator_edit.setText(self._annot_before_review)
            self._annot_before_review = None

    def _toggle_review_edit(self, on):
        if not self.review_mode:
            return
        self.review_editable = on
        self._set_review_editing(on)
        self._apply_timeline_editable()
        if on:
            self._sync_note_field()          # bind the note field to the phase at the playhead
        else:
            self._reset_note_field()
        self._update_review_title()
        self._update_review_buttons()
        self.status.showMessage("Review editing ON — fix labels, then Save to CSV / Save as…"
                                if on else "Review editing OFF (read-only)")

    def _set_review_editing(self, on):
        """Enable the annotation controls for in-review editing, but NOT the folder-export
        buttons (they target the folder's annotations/ layout, not the reviewed file).
        The note field stays off for a per-frame file: that format has no notes column,
        so an 'editable' note would silently vanish on save (review finding)."""
        for b in self.label_btns:
            b.setEnabled(on)
        for wdg in (self.b_start, self.b_end, self.b_del,
                    self.annotator_edit, self.edit_spans_btn):
            wdg.setEnabled(on)
        self.note_edit.setEnabled(on and self.review_schema == "segments")
        self.export_btn.setEnabled(False)
        self.export_all_btn.setEnabled(False)

    def _update_review_ui(self):
        inrev = self.review_mode
        self.export_btn.setVisible(not inrev)     # export targets the folder layout -> hide in review
        self.export_all_btn.setVisible(not inrev)
        self.review_edit_chk.setVisible(inrev)    # the review-editing controls take their place
        self.review_save_btn.setVisible(inrev)
        self.review_saveas_btn.setVisible(inrev)
        self.review_edit_chk.blockSignals(True)
        self.review_edit_chk.setChecked(self.review_editable)
        self.review_edit_chk.blockSignals(False)
        self._update_review_buttons()

    def _update_review_buttons(self):
        roundtrippable = self.review_schema in ("segments", "frames")
        can_save = self.review_mode and self.review_editable and roundtrippable and self.review_dirty
        # Overwriting a per-frame file is only safe when its header is EXACTLY the canonical
        # frame,time_s,label — otherwise saving would rename a 'phase' column / drop extra
        # columns (e.g. model confidences). Save as… stays available: a NEW canonical file.
        can_overwrite = can_save and (self.review_schema == "segments" or self.review_frames_canonical)
        self.review_save_btn.setEnabled(can_overwrite)
        self.review_saveas_btn.setEnabled(can_save)
        if self.review_mode and self.review_editable and not roundtrippable:
            tip = ("This CSV has a 'video' column (multi-video export) — it can't be round-tripped per video."
                   if self.review_schema == "frames_multi" else "Unrecognized CSV schema — can't save back.")
        elif can_save and not can_overwrite:
            tip = ("This per-frame CSV has extra/renamed columns that an overwrite would destroy — "
                   "use Save as… to write the edited labels to a new file.")
        else:
            tip = "Overwrite the opened CSV with the edited labels"
        self.review_save_btn.setToolTip(tip)
        self.review_saveas_btn.setToolTip("Write the edited labels to a new CSV file")

    def _update_review_title(self):
        if not self.review_mode:
            return
        tag = "REVIEW · editing" if self.review_editable else "REVIEW"
        self.name_lbl.setText(f"[{tag}]  {self.review_video_path.name}   ·   {self.nframes} frames   ·   "
                              f"{self.fps:.2f} fps   ·   {self.review_csv_path.name}")

    def _confirm_leave_review(self) -> bool:
        """True if it is OK to leave review now (no unsaved edits, or the user agrees to discard)."""
        if not (self.review_mode and self.review_dirty):
            return True
        resp = QtWidgets.QMessageBox.question(
            self, "Unsaved review edits",
            f"You have unsaved edits to {self.review_csv_path.name}. Discard them and continue?",
            QtWidgets.QMessageBox.StandardButton.Discard | QtWidgets.QMessageBox.StandardButton.Cancel)
        return resp == QtWidgets.QMessageBox.StandardButton.Discard

    def _save_review(self):
        if self.review_schema == "frames" and not self.review_frames_canonical:
            QtWidgets.QMessageBox.warning(
                self, "Cannot overwrite",
                "This per-frame CSV has extra or renamed columns that an overwrite would "
                "destroy.\nUse Save as… to write the edited labels to a new file.")
            return
        self._write_review_csv(self.review_csv_path)

    def _save_review_as(self):
        path, _ = QtWidgets.QFileDialog.getSaveFileName(
            self, "Save edited labels as", str(self.review_csv_path), "CSV (*.csv);;All files (*)")
        if path:
            self._write_review_csv(Path(path))

    def _write_review_csv(self, path):
        """Write the (edited) reviewed labels back in their ORIGINAL schema: a segment CSV
        stays a segment CSV (labels + frames + notes), a per-frame CSV stays per-frame."""
        if self.review_schema not in ("segments", "frames"):
            QtWidgets.QMessageBox.warning(self, "Cannot save",
                "This labels file can't be saved back (multi-video or unrecognized schema).")
            return
        path = Path(path)
        if (self.review_schema == "frames" and not self.review_frames_canonical
                and path == self.review_csv_path):     # Save as… pointed back at the original
            QtWidgets.QMessageBox.warning(
                self, "Cannot overwrite",
                "Overwriting this per-frame CSV would rename/drop its extra columns — "
                "choose a different file name.")
            return
        lines = self._overlap_lines(self.segments, self.fps)
        if lines:
            resp = QtWidgets.QMessageBox.question(
                self, "Phase overlaps detected",
                f"{len(lines)} overlapping phase pair(s):\n\n" + "\n".join(lines) + "\n\nSave anyway?",
                QtWidgets.QMessageBox.StandardButton.Yes | QtWidgets.QMessageBox.StandardButton.Cancel)
            if resp != QtWidgets.QMessageBox.StandardButton.Yes:
                self.status.showMessage("Save cancelled (phase overlaps).")
                return
        if path.exists():
            resp = QtWidgets.QMessageBox.question(
                self, "Overwrite file",
                f"Overwrite {path.name} with the edited labels ({self.review_schema} format)?",
                QtWidgets.QMessageBox.StandardButton.Yes | QtWidgets.QMessageBox.StandardButton.Cancel)
            if resp != QtWidgets.QMessageBox.StandardButton.Yes:
                return
        if self.review_schema == "segments":
            # PRESERVE the file's own provenance columns; only fall back to parsing the
            # video filename when the original CSV carried none (review finding: saving
            # must not silently re-attribute someone else's annotations).
            if self._review_prov:
                vid, subj, side = (self._review_prov.get("video_id", ""),
                                   self._review_prov.get("subject", ""),
                                   self._review_prov.get("side", ""))
            else:
                vid, subj, side = self._parse_name(self.review_video_path.stem)
            save_segments(path, self.segments, self.fps, video_id=vid, subject=subj, side=side,
                          annotator=self.annotator_edit.text().strip())
        else:                                        # frames: overwrite per-frame labels
            export_frames_csv(path, self.segments, self.nframes, self.fps)
            self.review_frames_canonical = True      # what we just wrote IS the canonical header
        self.review_csv_path = path                  # Save As makes the new file the current document
        self.review_dirty = False
        self._update_review_title()
        self._update_review_buttons()
        self.status.showMessage(f"Saved edited labels -> {path}")

    # ---------- labeling ----------
    def set_active_label(self, idx):
        if not self._can_edit():                    # read-only QC: ignore the digit hotkeys
            return
        changed = idx != self.active_idx
        self.active_idx = idx
        for i, b in enumerate(self.label_btns):
            b.setChecked(i == idx)
            b.setStyleSheet(self._btn_css(LABELS[i][1], i == idx))
        self.status.showMessage(f"Active label: {LABEL_NAMES[idx]}   (Mark start = S, Mark end = E)")
        if changed:
            self._log(f"active label -> {LABEL_NAMES[idx]}")

    # ---------- Note field <-> phase-at-playhead binding ----------
    def _seg_at_playhead(self):
        """Topmost segment covering the playhead (last in paint order wins), or None."""
        hit = None
        for seg in self.segments:
            if seg[0] <= self.cur <= seg[1]:
                hit = seg
        return hit

    def _sync_note_field(self):
        """Bind the Note field to the phase under the playhead: show that phase's note and
        route edits to it. On unlabeled frames it unbinds and stages the next Mark end.
        Skipped while editing is off (read-only review) and while a mark is pending."""
        if not self._can_edit() or self.pending is not None:
            return
        if self.note_edit.hasFocus():
            return                            # user is actively typing -> never clobber/rebind mid-edit
                                              # (e.g. playback advancing the playhead under a focused field)
        seg = self._seg_at_playhead()
        if seg is self._note_seg:
            return                            # same target (or both None) -> leave the field alone
        self._note_seg = seg
        self.note_edit.blockSignals(True)     # programmatic load must not look like a user edit
        self.note_edit.setPlainText((seg[3] if seg is not None and len(seg) > 3 else "") or "")
        self.note_edit.blockSignals(False)

    def _on_note_changed(self):
        """Live-write the Note field into the phase it is bound to; the disk save is debounced.
        When bound to nothing (unlabeled/creating) the text stages the next Mark end, as before."""
        seg = self._note_seg
        if not self._can_edit() or seg is None or not any(seg is s for s in self.segments):
            return                            # staging, or the bound phase was merged/deleted away
        seg[3] = self.note_edit.toPlainText().strip()
        if self.review_mode:                  # editable review: mark dirty, persist on explicit Save
            self._mark_review_dirty()
        else:
            self._note_timer.start(400)       # notes don't touch the per-frame export, so leave `exported`

    def _reset_note_field(self):
        """Hard reset for video/folder/review changes: unbind and clear, so a staged note (or a
        prior video's note) never carries over. sync() then rebinds to the new video's playhead."""
        self._note_timer.stop()
        self._note_seg = None
        self.note_edit.blockSignals(True)
        self.note_edit.clear()
        self.note_edit.blockSignals(False)

    def mark_start(self):
        if self.cap is None or not self._can_edit():
            return
        if self._note_seg is not None:        # leaving a phase's note -> stage a fresh one for this mark
            self._note_seg = None
            self.note_edit.blockSignals(True); self.note_edit.clear(); self.note_edit.blockSignals(False)
        self.pending = self.cur
        self.status.showMessage(f"Recording '{LABEL_NAMES[self.active_idx]}' from frame {self.cur} … press E at the end")
        self._set_tl_state()
        self._log(f"mark start @ frame {self.cur} ({self.cur / self.fps:.1f}s)  label={LABEL_NAMES[self.active_idx]}")

    def mark_end(self):
        if not self._can_edit():
            return
        if self.cap is None or self.pending is None:
            self.status.showMessage("Press 'Mark start (S)' first."); return
        s, e = sorted((self.pending, self.cur))
        note = self.note_edit.toPlainText().strip()
        self.segments.append([s, e, LABEL_NAMES[self.active_idx], note])
        pre = len(self.segments)
        self.segments = merge_adjacent(self.segments)   # fold into same-label touching/overlapping spans
        merged = len(self.segments) < pre
        self.exported = False
        self.pending = None
        self.note_edit.clear()
        self._save_segments()
        self.refresh()
        self._scroll_to_label(LABEL_NAMES[self.active_idx])   # bring the row into view on Tracks
        self.status.showMessage(f"Added {LABEL_NAMES[self.active_idx]}: {s}-{e}"
                                + ("  (merged with an adjacent same-label span)" if merged else ""))
        note_1line = note.replace("\n", " ")   # keep the action log to one line per entry
        self._log(f"mark end -> {LABEL_NAMES[self.active_idx]}  {s}-{e}  "
                  f"({s / self.fps:.1f}s-{e / self.fps:.1f}s)"
                  + (f"  note={note_1line}" if note else "")
                  + ("  [merged with adjacent same-label span]" if merged else ""))

    def delete_at_playhead(self):
        if not self._can_edit():
            return
        hit = [seg for seg in self.segments if seg[0] <= self.cur <= seg[1]]
        if hit:
            seg = hit[-1]
            self.segments.remove(seg)
            self.exported = False
            self._save_segments(); self.refresh()
            self.status.showMessage("Deleted segment under playhead.")
            self._log(f"delete segment -> {seg[2]}  {seg[0]}-{seg[1]}")

    # ---------- derived data / stats ----------
    def frame_labels(self) -> list[str]:
        return expand_segments(self.segments, self.nframes)

    def refresh(self):
        self._set_tl_state()
        # stats — count unique painted frames (matches the exported per-frame labels,
        # so overlapping segments can't inflate the totals past 100%)
        counts = {n: 0 for n in LABEL_NAMES}
        for lab in expand_segments(self.segments, self.nframes):
            if lab:
                counts[lab] = counts.get(lab, 0) + 1
        labeled = sum(counts.values())
        pct = 100 * labeled / self.nframes if self.nframes else 0
        lines = [f"labeled: {labeled}/{self.nframes}  ({pct:4.1f}%)", ""]
        for n in LABEL_NAMES:
            c = counts[n]
            if c:
                lines.append(f"{n:<18} {c:>6}  {100*c/self.nframes:4.1f}%")
        self.stats.setPlainText("\n".join(lines))
        # done indicator on the current combo entry (skip in review mode: the combo still
        # points at a folder video that this review data does not belong to)
        idx = self.video_box.currentIndex()
        if not self.review_mode and 0 <= idx < len(self.videos):
            mark = "● " if self.segments else "○ "
            self.video_box.blockSignals(True)
            self.video_box.setItemText(idx, mark + self.videos[idx].name)
            self.video_box.blockSignals(False)
        done = sum(1 for p in self.videos if self._has_annot(p))
        self.done_lbl.setText(f"{done}/{len(self.videos)} videos started")
        self._update_banner()
        self._sync_note_field()    # rebind after any segment-list mutation (merge/relabel/edit replace objects)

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
        # Persist against the video actually in memory (loaded_idx), NOT the live combo
        # selection — otherwise switching/closing writes these segments to the wrong file.
        if self.review_mode:                        # review never auto-writes; editable review saves on demand
            self._mark_review_dirty()               # ...but record that an edit is pending an explicit Save
            return
        if not (0 <= self.loaded_idx < len(self.videos)):
            return
        path = self.videos[self.loaded_idx]
        seg_path = self._segments_path(path)
        if not self.segments:
            # nothing to persist: drop any stale (possibly header-only) CSV so the
            # "started" ● markers and the videos-started counter stay honest
            if seg_path.exists():
                seg_path.unlink()
            return
        video_id, subject, side = self._parse_name(path.stem)
        save_segments(seg_path, self.segments, self.fps,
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
    def _export_path(self, path: Path) -> Path:
        return self._segments_path(path).with_name(f"{path.stem}_frames.csv")

    def export_current(self, out_path: Path | None = None):
        path = self.current_path()
        if path is None:
            return None
        if not self._confirm_overlaps(self.segments, scope=path.name):
            self.status.showMessage("Export cancelled (phase overlaps).")
            return None
        out_path = Path(out_path) if out_path else self._export_path(path)
        export_frames_csv(out_path, self.segments, self.nframes, self.fps)
        self.exported = True
        self.status.showMessage(f"Exported per-frame CSV -> {out_path}")
        self._log(f"export per-frame CSV -> {out_path.name}")
        return out_path

    def export_all(self):
        if not self.videos:
            return
        self._save_segments()
        if not self._confirm_overlaps_all():
            self.status.showMessage("Export cancelled (phase overlaps).")
            return
        out = self.video_dir / "all_frames_labels.csv"
        with out.open("w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh)
            w.writerow(["video", "frame", "time_s", "label"])
            for p in self.videos:
                segs = self._load_segments(p)
                cap = cv2.VideoCapture(str(p))
                n = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
                fps = _safe_fps(cap.get(cv2.CAP_PROP_FPS))
                cap.release()
                arr = expand_segments(segs, n)
                for f, lab in enumerate(arr):
                    w.writerow([p.name, f, round(f / fps, 3), lab])
        QtWidgets.QMessageBox.information(self, "Export", f"Wrote {out}")
        self.exported = True
        self.status.showMessage(f"Exported all videos -> {out}")
        self._log(f"export all-videos CSV -> {out.name}")

    def closeEvent(self, ev):
        if not self._confirm_leave_review():        # unsaved review edits -> let the user cancel the close
            ev.ignore()
            return
        self._note_timer.stop()
        self._save_segments()          # in-memory notes are already on their segments -> persisted here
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
