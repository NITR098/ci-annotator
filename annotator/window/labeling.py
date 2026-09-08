"""Label selection, mark start/end, delete, and the note binding."""
from __future__ import annotations

from ..core import can_retag, find_gaps, merge_adjacent


class LabelingMixin:
    """Label selection, mark start/end, delete, and the note binding. (Annotator mixin.)"""

    # ---------- labeling ----------
    def set_active_label(self, idx):
        if not self._can_edit():                    # read-only QC: ignore the digit hotkeys
            return
        if not (0 <= idx < len(self.tax)):          # 1..9 are always bound; a digit past the
            return                                  # taxonomy's length is simply a no-op
        changed = idx != self.active_idx
        self.active_idx = idx
        self._style_label_buttons()
        self.status.showMessage(f"Active label: {self.tax.names[idx]}   (Mark start = S, Mark end = E)")
        if changed:
            self._log(f"active label -> {self.tax.names[idx]}")

    # ---------- resume jump (back to where annotation left off) ----------
    def jump_to_resume(self):
        """Jump the playhead to where annotation should continue: the pending Mark
        start if one is open, else the first frame AFTER the last annotated phase
        (its end + 1, so an immediate Mark start can't overlap the previous phase
        by one frame). Pure navigation — works under the lock and in review.
        Success messages are shown only when the seek actually lands: on a decode
        failure show_frame keeps the playhead put and reports the bad frame, and
        that warning must stay visible (a false 'Resumed' would invite a mark at
        the wrong position). S/E hints are offered only where S/E work."""
        if self.cap is None or self.nframes == 0:
            return
        self._stop_play()                       # land exactly; don't keep rolling past the target
        hint = self._can_edit()                 # no "press S/E" advice in read-only review
        if self.pending is not None:
            if self.show_frame(self.pending):
                self.status.showMessage(f"Resumed at the pending Mark start (frame {self.pending})"
                                        + (" — press E at the phase end to finish it" if hint else ""))
            return
        if not self.segments:
            self.status.showMessage("Nothing annotated yet"
                                    + (" — press S to mark the first phase start." if hint else "."))
            return
        last_end = max(int(s[1]) for s in self.segments)
        if last_end >= self.nframes - 1:
            if self.show_frame(self.nframes - 1):
                self.status.showMessage("Annotation already reaches the end of the video.")
            return
        if self.show_frame(last_end + 1):
            self.status.showMessage(f"Resumed after the last annotated phase (frame {last_end + 1})"
                                    + (" — press S to start the next phase" if hint else ""))

    # ---------- gap jump (to the next unlabeled frame) ----------
    def jump_to_gap(self):
        """G: jump to the first unlabeled frame at or after the playhead, wrapping to
        the start. Pure navigation like jump_to_resume — works under the lock and in
        review. Finds the tails the stepped playhead leaves behind (step 2/15/30 stops
        short of the end, so the last span ends a few frames early and the shortfall
        is invisible on the timeline)."""
        if self.cap is None or self.nframes == 0:
            return
        self._stop_play()                       # land exactly; don't keep rolling past the target
        gaps = find_gaps(self.segments, self.nframes)
        if not gaps:
            self.status.showMessage("No unlabeled frames — coverage is complete.")
            return
        nxt = next((g for g in gaps if g[1] >= self.cur), gaps[0])   # at/after playhead, else wrap
        total = sum(e - s + 1 for s, e in gaps)
        target = self.cur if nxt[0] <= self.cur <= nxt[1] else nxt[0]   # already in a gap -> stay put
        if self.show_frame(target):
            span = f"frame {nxt[0]}" if nxt[0] == nxt[1] else f"frames {nxt[0]}-{nxt[1]}"
            self.status.showMessage(
                f"Unlabeled: {span}  ({len(gaps)} gap{'s' if len(gaps) != 1 else ''}, "
                f"{total} frame{'s' if total != 1 else ''} total)"
                + (" — press S to label it" if self._can_edit() else ""))

    # ---------- split the phase at the playhead (X) ----------
    def retag_at_playhead(self, direction="tail"):
        """X / Shift+X: cut the phase under the playhead and hand one side to another
        phase, picked from a chip menu. X gives away the tail (from here on), Shift+X the
        head (up to here).

        The cut lands on the PLAYHEAD, the only frame-exact cursor there is: a 30k-frame
        video maps ~21 frames to one timeline pixel, and this boundary is the annotation
        product. With a Mark start open inside the same span, X instead carves out the
        S..playhead range -- a short interruption punched into the middle of a long phase,
        without the cross-phase overlap that S..E would leave behind.

        Note there is no bare split: two touching same-phase spans are always merged back
        into one (merge_adjacent), so a cut must assign a different phase to survive."""
        if not self._can_edit() or self.cap is None or self.nframes == 0:
            return
        seg = self._seg_at_playhead()
        if seg is None:
            self.status.showMessage(f"No phase at frame {self.cur} to split"
                                    " — press S to start labeling this gap.")
            return
        idx = next(i for i, x in enumerate(self.segments) if x is seg)
        s, e = int(seg[0]), int(seg[1])
        rng = self._pending_range(s, e, self.cur, self.pending)
        consume = rng is not None
        if rng is None:
            rng = (s, self.cur - 1) if direction == "head" else (self.cur, e)
        reason = can_retag(self.segments, idx, rng[0], rng[1])   # shape only: no phase picked yet
        if reason:
            side = "up to here" if direction == "head" else "from here on"
            self.status.showMessage(f"Cannot split {side} — {reason}.")
            return
        self._retag_menu(idx, rng[0], rng[1], consume_pending=consume)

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
        self.status.showMessage(f"Recording '{self.tax.names[self.active_idx]}' from frame {self.cur} … press E at the end")
        self._set_tl_state()
        self._log(f"mark start @ frame {self.cur} ({self.cur / self.fps:.1f}s)  label={self.tax.names[self.active_idx]}")

    def mark_end(self):
        if not self._can_edit():
            return
        if self.cap is None or self.pending is None:
            self.status.showMessage("Press 'Mark start (S)' first."); return
        s, e = sorted((self.pending, self.cur))
        note = self.note_edit.toPlainText().strip()
        self._snapshot(f"add {self.tax.names[self.active_idx]} {s}-{e}")
        self.segments.append([s, e, self.tax.names[self.active_idx], note])
        pre = len(self.segments)
        self.segments = merge_adjacent(self.segments)   # fold into same-label touching/overlapping spans
        merged = len(self.segments) < pre
        self.exported = False
        self.pending = None
        self.note_edit.clear()
        self._save_segments()
        self.refresh()
        self._scroll_to_label(self.tax.names[self.active_idx])   # bring the row into view on Tracks
        self.status.showMessage(f"Added {self.tax.names[self.active_idx]}: {s}-{e}"
                                + ("  (merged with an adjacent same-label span)" if merged else ""))
        note_1line = note.replace("\n", " ")   # keep the action log to one line per entry
        self._log(f"mark end -> {self.tax.names[self.active_idx]}  {s}-{e}  "
                  f"({s / self.fps:.1f}s-{e / self.fps:.1f}s)"
                  + (f"  note={note_1line}" if note else "")
                  + ("  [merged with adjacent same-label span]" if merged else ""))

    def delete_at_playhead(self):
        if not self._can_edit():
            return
        hit = [seg for seg in self.segments if seg[0] <= self.cur <= seg[1]]
        if hit:
            seg = hit[-1]
            self._snapshot(f"delete {seg[2]} {int(seg[0])}-{int(seg[1])}")
            self.segments.remove(seg)
            self.exported = False
            self._save_segments(); self.refresh()
            self.status.showMessage("Deleted segment under playhead.")
            self._log(f"delete segment -> {seg[2]}  {seg[0]}-{seg[1]}")
