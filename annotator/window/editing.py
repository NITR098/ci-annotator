"""Timeline segment editing: drag commit, relabel/retag menus, undo, Edit spans,
Merge labels, and the Labels… taxonomy editor."""
from __future__ import annotations

from pathlib import Path

from PySide6 import QtGui, QtWidgets
from ..core import can_retag, detect_overlaps, merge_adjacent, retag_range
from ..taxonomy import FALLBACK_COLOR, TAXONOMY_FILENAME
from ..widgets import LabelEditor, MergeDialog, SegmentEditor


class EditingMixin:
    """Timeline segment editing: drag commit, relabel/retag menus, undo, Edit spans,
    Merge labels, and the Labels… taxonomy editor. (Annotator mixin.)"""

    # ---------- one-level undo ----------
    def _snapshot(self, desc, rows=None):
        """Remember the segment list (and any open Mark start) before a mutating edit, so
        one Ctrl+Z can put it back. One level, no redo: every edit autosaves straight to
        the CSV, and a split that folds into a neighbour is otherwise unrecoverable --
        relabeling the piece back does NOT restore it, it swallows the neighbour whole.

        `rows` overrides the source list for edits that have already mutated in place
        (a timeline drag edits the segment live, so the caller rebuilds the pre-drag one).
        """
        src = self.segments if rows is None else rows
        self._undo = ([[*s] for s in src], self.pending, desc)

    def undo_last(self):
        """Ctrl+Z: restore the segment list as it was before the last mutating edit.
        Pure state restore, so it works under the lock; read-only review blocks it."""
        if not self._can_edit():
            return
        if self._undo is None:
            self.status.showMessage("Nothing to undo.")
            return
        segs, pending, desc = self._undo
        self._undo = None
        self._note_timer.stop()          # a pending note write targets the objects we drop
        self._note_seg = None
        self.segments = segs
        self.pending = pending
        self.exported = False
        self._save_segments()
        self.refresh()
        self.status.showMessage(f"Undone: {desc}")
        self._log(f"undo -> {desc}")

    # ---------- shared phase-chip menu ----------
    def _chip_labels(self, current):
        """The taxonomy, plus the span's own phase when it is outside it (an old CSV, or a
        pass mid-way through folding one label set into another) -- otherwise such a span
        could be relabeled away but never restored (SegmentEditor keeps it in its dropdown
        for the same reason)."""
        if current in self.tax:
            return list(self.tax.labels)
        return [(current, FALLBACK_COLOR)] + list(self.tax.labels)

    def _add_label_chips(self, menu, current, make_data, disable_current=False):
        """Add the colour-chipped phase list to `menu`. `make_data(name)` builds each
        action's payload, so one chip list drives both the whole-span relabel and the
        retag submenus. `disable_current` greys the span's own phase, which a retag can
        never use (both pieces would merge straight back into one)."""
        for name, color in self._chip_labels(current):
            act = menu.addAction(QtGui.QIcon(self._chip_pixmap(color)), name)
            act.setCheckable(True)
            act.setChecked(name == current)
            act.setData(make_data(name))
            if disable_current and name == current:
                act.setEnabled(False)
        return menu

    @staticmethod
    def _chip_pixmap(color):
        pm = QtGui.QPixmap(12, 12)
        pm.fill(QtGui.QColor(color))
        return pm

    # ---------- relabel / split (right-click a segment) ----------
    def _relabel_segment(self, idx, global_pos):
        """Right-click on a segment: relabel the whole span, or split it at the playhead
        and hand one side to another phase. Deliberate two-step action, so it works even
        while annotations are locked; read-only review blocks it (allowed once review
        editing is unlocked)."""
        if not self._can_edit() or not (0 <= idx < len(self.segments)):
            return
        self._stop_play()                # a live timer would move self.cur behind the modal menu
        seg = self.segments[idx]
        s, e, old = int(seg[0]), int(seg[1]), seg[2]
        at, pend = self.cur, self.pending      # freeze the cut point before the menu opens
        menu = QtWidgets.QMenu(self)
        title = menu.addAction(f"{old}  ·  {s}–{e}  ·  {e - s + 1} frames")
        title.setEnabled(False)                # a header, so the blast radius is never a guess
        menu.addSeparator()
        self._add_label_chips(menu, old, lambda name: name)
        menu.addSeparator()
        self._add_retag_items(menu, idx, s, e, old, at, pend)
        chosen = menu.exec(global_pos)
        menu.deleteLater()               # don't leak the menu (parented to the window)
        # the menu is modal (timers keep running): re-validate before applying
        if chosen is None or idx >= len(self.segments) or self.segments[idx] is not seg:
            return
        data = chosen.data()
        if isinstance(data, tuple):      # ("retag", start, end, phase)
            _, a, b, name = data
            if (int(seg[0]), int(seg[1]), seg[2]) != (s, e, old):
                return                   # the span moved under the menu -> don't cut blind
            used_pending = self._pending_range(s, e, at, pend) == (a, b)
            self._apply_retag(idx, a, b, name, consume_pending=used_pending)
        else:
            self._apply_relabel(idx, data)

    def _pending_range(self, s, e, at, pend):
        """The (start, end) an open Mark start carves out of this span, or None."""
        if pend is None or not (s <= pend <= e) or pend == at or not (s <= at <= e):
            return None
        a, b = sorted((pend, at))
        return None if (a == s and b == e) else (a, b)

    def _add_retag_items(self, menu, idx, s, e, old, at, pend):
        """The split section of the right-click menu. Illegal shapes become one disabled
        row that says why, so the menu never silently offers a no-op."""
        if not (s <= at <= e):
            act = menu.addAction(f"Split — the playhead (frame {at}) is outside this phase")
            act.setEnabled(False)
            return
        for label, rng in ((f"Split at frame {at} — from here on becomes", (at, e)),
                           (f"Split at frame {at} — up to here becomes", (s, at - 1))):
            if can_retag(self.segments, idx, rng[0], rng[1]):
                continue                 # shape-illegal (playhead on the first frame, etc.)
            sub = QtWidgets.QMenu(label, menu)
            self._add_label_chips(sub, old, lambda n, a=rng[0], b=rng[1]: ("retag", a, b, n),
                                  disable_current=True)
            menu.addMenu(sub)
        if at == s:                      # both splits above are degenerate -> say so once
            act = menu.addAction(f"Split — the playhead is on this phase's first frame "
                                 f"(use the list above to relabel all {e - s + 1} frames)")
            act.setEnabled(False)
        rng = self._pending_range(s, e, at, pend)
        if rng and not can_retag(self.segments, idx, rng[0], rng[1]):
            sub = QtWidgets.QMenu(f"Retag {rng[0]}–{rng[1]} (Mark start → playhead) becomes", menu)
            self._add_label_chips(sub, old, lambda n, a=rng[0], b=rng[1]: ("retag", a, b, n),
                                  disable_current=True)
            menu.addMenu(sub)

    def _apply_relabel(self, idx, new_label):
        seg = self.segments[idx]
        old = seg[2]
        # a label already in this file is a legal target even outside the taxonomy, so a
        # span relabeled away from one can be put back (can_retag allows the same set)
        if new_label == old or new_label not in (set(self.tax.names) | {str(x[2]) for x in self.segments}):
            return
        s, e = int(seg[0]), int(seg[1])
        self._snapshot(f"relabel {old} {s}-{e} -> {new_label}")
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

    # ---------- retag a frame range inside a span (the split) ----------
    def _retag_menu(self, idx, a, b, *, consume_pending=False):
        """The phase-chip menu for a retag whose range is already decided (the X fast path).
        Popped at the cursor: Timeline._x(frame, w) and TrackTimeline._x(frame) take
        different arguments and Tracks lives in a QScrollArea, so there is no shared
        'at the playhead' screen point to anchor on."""
        if not self._can_edit() or not (0 <= idx < len(self.segments)):
            return
        self._stop_play()                # a live timer would move self.cur behind the modal menu
        seg = self.segments[idx]
        s, e, old = int(seg[0]), int(seg[1]), seg[2]
        menu = QtWidgets.QMenu(self)
        title = menu.addAction(f"Frames {a}–{b} of {old} ({s}–{e}) become…")
        title.setEnabled(False)
        menu.addSeparator()
        self._add_label_chips(menu, old, lambda name: name, disable_current=True)
        active = self.tax.names[self.active_idx] if 0 <= self.active_idx < len(self.tax) else None
        for act in menu.actions():       # preselect the active phase, so the gesture is X, Return
            if act.isEnabled() and act.data() == active:
                menu.setActiveAction(act)
                break
        chosen = menu.exec(QtGui.QCursor.pos())
        menu.deleteLater()
        # modal, but the timers are not: re-validate the span's identity AND its bounds
        # before cutting, or the cut lands at a frame the user never chose
        if chosen is None or idx >= len(self.segments) or self.segments[idx] is not seg:
            return
        if (int(seg[0]), int(seg[1]), seg[2]) != (s, e, old):
            return
        self._apply_retag(idx, a, b, chosen.data(), consume_pending=consume_pending)

    def _apply_retag(self, idx, a, b, new_label, *, consume_pending=False):
        """Give frames [a, b] of segments[idx] to new_label, keeping the remainder on the
        original phase. One atomic commit: the pieces carry DIFFERENT labels, which is the
        only way a split survives merge_adjacent."""
        if not self._can_edit():
            return
        reason = can_retag(self.segments, idx, a, b, new_label, self.tax.names)
        if reason:
            self.status.showMessage(f"Cannot split here — {reason}.")
            return
        seg = self.segments[idx]
        s, e, old = int(seg[0]), int(seg[1]), seg[2]
        a, b = int(a), int(b)
        ov_before = len(detect_overlaps(self.segments))
        self._snapshot(f"retag {a}-{b} in {old} -> {new_label}")
        self.segments = retag_range(self.segments, idx, a, b, new_label, self.tax.names)
        self.exported = False
        if consume_pending:
            self.pending = None          # the Mark start was spent on this carve
        self._note_timer.stop()          # merge_adjacent replaced every row: the bound note is dead
        self._note_seg = None
        self._save_segments()
        self.refresh()
        self._scroll_to_label(new_label)
        # Report what actually LANDED, read back out of the committed list: merge_adjacent
        # folds the new piece into a touching (or overlapping) same-label neighbour, which
        # can widen it well past the range the user picked.
        got = next((x for x in self.segments
                    if x[2] == new_label and int(x[0]) <= a and b <= int(x[1])), None)
        where = f"{int(got[0])}-{int(got[1])}" if got else f"{a}-{b}"
        folded = got is not None and (int(got[0]) < a or int(got[1]) > b)
        new_ov = len(detect_overlaps(self.segments)) - ov_before
        self.status.showMessage(
            f"Split {old} ({s}-{e}) — frames {a}-{b} are now {new_label} {where}"
            + ("  (merged with an adjacent same-label span)" if folded else "")
            + (f"  — {new_ov} new cross-phase overlap(s)" if new_ov > 0 else ""))
        self._log(f"retag -> {old} {s}-{e}: frames {a}-{b} => {new_label}  "
                  f"({a / self.fps:.1f}s-{b / self.fps:.1f}s)  now {where}"
                  + ("  [merged with adjacent same-label span]" if folded else "")
                  + (f"  [{new_ov} new cross-phase overlap(s)]" if new_ov > 0 else ""))

    # ---------- numeric span editor (Edit spans…) ----------
    def _edit_spans(self):
        """Open the table editor to retype phase spans by number, then apply on Save.
        Deliberate editor (like relabel): allowed under the lock; read-only review blocks it."""
        if not self._can_edit() or self.cap is None or self.nframes == 0:
            return
        self._stop_play()                # don't leave the video playing unseen behind the modal
        dlg = SegmentEditor(self.segments, self.nframes, self.fps,
                            parent=self, default_start=self.cur, label_names=self.tax.names)
        accepted = dlg.exec() == QtWidgets.QDialog.Accepted
        new_segs = dlg.result_segments() if accepted else None   # read before disposing
        dlg.deleteLater()                # don't leak the dialog (parented to the window)
        if not accepted:
            return
        if new_segs == merge_adjacent(self.segments):   # compare normalized: a no-edit Save is a true no-op
            self.status.showMessage("Edit spans: no changes.")
            return
        self._snapshot(f"edit spans (table) -> {len(new_segs)} span(s)")
        self.segments = new_segs
        self.exported = False
        self._save_segments()
        self.refresh()
        n_ov = len(detect_overlaps(self.segments))
        self.status.showMessage(f"Edited spans — {len(self.segments)} phase span(s)"
                                + (f", {n_ov} cross-phase overlap(s) remain" if n_ov else ", no overlaps"))
        self._log(f"edit spans (table) -> {len(self.segments)} span(s)"
                  + (f", {n_ov} cross-phase overlap(s) remain" if n_ov else ", no overlaps"))

    # ---------- Merge labels… (per-video bulk relabel) ----------
    def _present_labels(self) -> dict:
        """{label: frames} for every phase in the loaded video, taxonomy order first."""
        counts = {}
        for s, e, lab, *_ in self.segments:
            counts[lab] = counts.get(lab, 0) + (int(e) - int(s) + 1)
        order = [n for n in self.tax.names if n in counts] + [n for n in counts if n not in self.tax]
        return {n: counts[n] for n in order}

    def _merge_labels(self):
        """Open the mapping table for this video, then apply it. Deliberate editor (like
        Edit spans…): allowed under the lock; read-only review blocks it."""
        if not self._can_edit() or self.cap is None or not self.segments:
            self.status.showMessage("Merge labels: nothing labeled in this video yet.")
            return
        self._stop_play()                # don't leave the video playing unseen behind the modal
        dlg = MergeDialog(self._present_labels(), self.tax.names, self._last_merge, parent=self)
        accepted = dlg.exec() == QtWidgets.QDialog.Accepted
        mapping = dlg.mapping() if accepted else {}   # read before disposing
        dlg.deleteLater()
        if accepted:
            self._apply_merge(mapping)

    def _apply_merge(self, mapping):
        """Relabel every span whose phase is a key of `mapping` to its value, then fold
        touching same-phase spans. One commit, one undo. The mapping is remembered so the
        next video's dialog opens pre-filled -- the way a whole folder is moved from one
        label set to another, one deliberate Apply per video."""
        mapping = {k: v for k, v in dict(mapping).items() if v and v != k}
        if not self._can_edit():
            return
        hit = [s for s in self.segments if s[2] in mapping]
        if not mapping or not hit:
            self.status.showMessage("Merge labels: no changes.")
            return
        self._last_merge.update(mapping)
        desc = ", ".join(f"{k} -> {v}" for k, v in mapping.items())
        ov_before = len(detect_overlaps(self.segments))
        self._snapshot(f"merge labels ({desc})")
        for s in hit:
            s[2] = mapping[s[2]]
        pre = len(self.segments)
        self.segments = merge_adjacent(self.segments)
        folded = pre - len(self.segments)
        self.exported = False
        self._note_timer.stop()          # merge_adjacent replaced every row: the bound note is dead
        self._note_seg = None
        self._save_segments()
        self.refresh()
        new_ov = len(detect_overlaps(self.segments)) - ov_before
        self.status.showMessage(
            f"Merged labels: {desc} — {len(hit)} span(s) relabeled"
            + (f", {folded} folded into neighbours" if folded else "")
            + (f"  — {new_ov} new cross-phase overlap(s)" if new_ov > 0 else ""))
        self._log(f"merge labels -> {desc}  [{len(hit)} span(s)"
                  + (f", {folded} folded" if folded else "") + "]"
                  + (f"  [{new_ov} new cross-phase overlap(s)]" if new_ov > 0 else ""))

    # ---------- Labels… (the folder's taxonomy) ----------
    def _label_usage(self) -> dict:
        """{label: (videos, frames)} across every CSV in this annotations folder, with the
        loaded video read from memory (it may be ahead of its file)."""
        usage = {}
        for i, p in enumerate(self.videos):
            segs = self.segments if i == self.loaded_idx else self._load_segments(p)
            per = {}
            for s, e, lab, *_ in segs:
                per[lab] = per.get(lab, 0) + (int(e) - int(s) + 1)
            for lab, n in per.items():
                v, f = usage.get(lab, (0, 0))
                usage[lab] = (v + 1, f + n)
        return usage

    def _edit_labels(self):
        """Open the taxonomy editor for this annotations folder; Save writes
        <annot_dir>/taxonomy.json and rebuilds the buttons. Not in review: there is no
        folder to save into (review shows the CSV under whatever taxonomy sits beside it)."""
        if self.review_mode:
            if not self.review_editable or self.review_csv_path is None:
                return                   # read-only review never writes beside the CSV
            per = {}
            for s, e, lab, *_ in self.segments:
                per[lab] = per.get(lab, 0) + (int(e) - int(s) + 1)
            usage = {lab: (1, n) for lab, n in per.items()}
        elif self.videos:
            usage = self._label_usage()
        else:
            return
        self._stop_play()
        dlg = LabelEditor(self.tax, usage, parent=self, library=self.library)
        accepted = dlg.exec() == QtWidgets.QDialog.Accepted
        new_tax = dlg.result_taxonomy() if accepted else None   # read before disposing
        dlg.deleteLater()
        if not accepted or new_tax == self.tax:
            return
        self._set_taxonomy(new_tax)

    def _set_taxonomy(self, tax):
        """Adopt `tax`: save it beside the CSVs (beside the reviewed CSV in editable
        review), remember its colours in the library, rebuild the buttons, refresh the
        stats (labels now outside the taxonomy stay listed, marked)."""
        old = self.tax.names
        where = Path(self.review_csv_path).parent if self.review_mode else self.annot_dir
        tax.save(where / TAXONOMY_FILENAME)
        self.library.remember(tax)
        if self.review_mode:             # the CSV now HAS a taxonomy beside it
            self._review_beside_tax = tax
            self._apply_taxonomy(tax)
            self._populate_review_picker("beside")
        else:
            self._apply_taxonomy(tax)
        self.refresh()
        if self.library.warning:
            self.status.showMessage(self.library.warning)
        gone = [n for n in old if n not in tax]
        self.status.showMessage(f"Labels: {', '.join(tax.names)}"
                                + (f"   (removed: {', '.join(gone)} — their spans are kept)" if gone else ""))
        self._log(f"taxonomy -> {len(tax)} label(s): {', '.join(tax.names)}"
                  + (f"  [removed: {', '.join(gone)}]" if gone else ""))

    def _on_segment_edited(self, label, old_s, old_e, new_s, new_e):
        # the widget edited the segment IN PLACE during the drag, so snapshotting the
        # current list would capture the post-drag state; rebuild the pre-drag one instead
        pre, restored = [], False
        for row in self.segments:
            row = [*row]
            if not restored and row[2] == label and (int(row[0]), int(row[1])) == (new_s, new_e):
                row[0], row[1] = old_s, old_e
                restored = True
            pre.append(row)
        self._snapshot(f"drag {label} {old_s}-{old_e} -> {new_s}-{new_e}", rows=pre)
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
