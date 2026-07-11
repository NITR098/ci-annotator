"""Timeline segment editing: drag commit, relabel menu, Edit spans."""
from __future__ import annotations

from PySide6 import QtGui, QtWidgets
from ..core import LABELS, LABEL_NAMES, detect_overlaps, merge_adjacent
from ..widgets import SegmentEditor


class EditingMixin:
    """Timeline segment editing: drag commit, relabel menu, Edit spans. (Annotator mixin.)"""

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
