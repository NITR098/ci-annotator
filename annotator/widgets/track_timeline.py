"""Tracks timeline: one row per phase in use."""
from __future__ import annotations

from PySide6 import QtCore, QtGui, QtWidgets
from PySide6.QtCore import Qt
from ..core import UNLABELED
from ..taxonomy import DEFAULT as DEFAULT_TAXONOMY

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
        self.tax = DEFAULT_TAXONOMY      # colours + row order come from the canvas's taxonomy
        self._press = None               # press/drag state; see mousePressEvent
        self._contacts = []              # seam x-positions flagging a clean touch during a drag
        self.rows: list[str] = []        # labels in use, taxonomy order

    def set_state(self, nframes, segments, cur, pending, tax=None):
        self.nframes = max(1, nframes)
        self.segments = segments
        self.cur = cur
        self.pending = pending
        if tax is not None:
            self.tax = tax
        used = {s[2] for s in segments}
        rows = [n for n in self.tax.names if n in used]
        # labels outside the current taxonomy (an old CSV, or a pass mid-way through a
        # relabel to a new label set): append, so nothing in the file is ever hidden
        rows += [l for l in dict.fromkeys(s[2] for s in segments) if l not in self.tax]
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
                       QtGui.QColor(self.tax.color(lab)))
            p.setPen(QtGui.QPen(QtGui.QColor("#22333a")))
            p.drawText(20, y, self.GUTTER - 24, self.ROW_H, Qt.AlignVCenter | Qt.AlignLeft, lab)
            for s, e, l, *_ in self.segments:                              # this row's segments
                if l != lab:
                    continue
                x0, x1 = self._x(int(s)), self._x(int(e) + 1)
                p.fillRect(x0, y + 3, max(1, x1 - x0), self.ROW_H - 7,
                           QtGui.QColor(self.tax.color(lab)))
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
