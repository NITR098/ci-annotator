"""Review mode: read-only QC plus opt-in editing with CSV save-back."""
from __future__ import annotations

import csv
import cv2
from pathlib import Path

from PySide6 import QtWidgets
from ..core import (save_segments, export_frames_csv, load_labels_csv,
                    load_provenance, _safe_fps)
from ..taxonomy import DEFAULT as DEFAULT_TAXONOMY, TAXONOMY_FILENAME, Taxonomy


class ReviewMixin:
    """Review mode: read-only QC plus opt-in editing with CSV save-back. (Annotator mixin.)"""

    # ---------- review mode (open any video + CSV, read-only) ----------
    def _set_editing_enabled(self, on):
        for b in self.label_btns:
            b.setEnabled(on)
        for w in (self.b_start, self.b_end, self.b_del, self.note_edit,
                  self.annotator_edit, self.export_btn, self.export_all_btn,
                  self.edit_spans_btn, self.split_btn, self.merge_btn, self.labels_btn):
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
        self._review_csv_stale = False     # fresh snapshot of the file as of now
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
        self._resolve_review_taxonomy(csv_path)   # beside the CSV, else derived from it
        self._set_editing_enabled(False)  # read-only until the user ticks "Edit labels"
        self._apply_timeline_editable()   # review + not editable -> no drag
        self._update_review_ui()
        self._update_review_title()
        self._update_folder_bar()
        self.slider.setRange(0, max(0, self.nframes - 1))
        timing_ok = self._probe_last_frame()    # same timing sanity check as the annotate tab
        self.show_frame(0)
        self.refresh()
        self.status.showMessage(f"Review (read-only): {video_path.name} + {csv_path.name}"
                                + ("" if self.review_schema in ("segments", "frames")
                                   else "  — labels can't be saved back (multi-video/unknown schema)")
                                + ("" if timing_ok else
                                   f"  ·  ⚠ last frame {self.nframes - 1} unreachable (container timing suspect)"))

    # ---------- what to show the reviewed CSV under ----------
    def _resolve_review_taxonomy(self, csv_path):
        """Beside the CSV (its own taxonomy.json) if there is one; else derived from the
        CSV's labels in order of first appearance, coloured from the library (a name the
        registry has never seen gets its own palette colour, never grey -- in Review every
        phase must be visible, including a model's 0/1/2); else the built-in phases."""
        beside = Taxonomy.load(Path(csv_path).parent / TAXONOMY_FILENAME)
        self._review_beside_tax = None if beside is DEFAULT_TAXONOMY else beside
        order = list(dict.fromkeys(s[2] for s in sorted(self.segments, key=lambda x: int(x[0]))))
        self._review_csv_tax = self.library.derive(order) if order else None
        if self._review_beside_tax is not None:
            self.library.remember(self._review_beside_tax)
            choice, tax = "beside", self._review_beside_tax
        elif self._review_csv_tax is not None:
            choice, tax = "csv", self._review_csv_tax
        else:
            choice, tax = "builtin", DEFAULT_TAXONOMY
        self._apply_taxonomy(tax)
        self._populate_review_picker(choice)

    def _review_tax_choices(self) -> list:
        """[(key, text)] the picker offers for the open CSV."""
        out = []
        if self._review_beside_tax is not None:
            out.append(("beside", "Beside the CSV (taxonomy.json)"))
        if self._review_csv_tax is not None:
            out.append(("csv", "From the CSV's own labels"))
        out.append(("builtin", f"Built-in {len(DEFAULT_TAXONOMY)}"))
        out += [(f"preset:{n}", f"Preset: {n}") for n in self.library.presets()]
        return out

    def _populate_review_picker(self, choice=None):
        """(Re)fill the picker -- also right before it pops up, so a preset saved on the
        other tab (same Library) is there without a signal round-trip. Keeps the current
        choice unless one is given."""
        box = self.review_tax_box
        want = choice if choice is not None else box.currentData()
        box.blockSignals(True)
        box.clear()
        for key, text in self._review_tax_choices():
            box.addItem(text, key)
        i = box.findData(want)
        box.setCurrentIndex(i if i >= 0 else 0)
        box.blockSignals(False)

    def _review_tax_for(self, key):
        if key == "beside":
            return self._review_beside_tax
        if key == "csv":
            return self._review_csv_tax
        if key == "builtin":
            return DEFAULT_TAXONOMY
        if isinstance(key, str) and key.startswith("preset:"):
            return self.library.load_preset(key[len("preset:"):])
        return None

    def _on_review_tax_changed(self, _idx):
        """Show the open CSV under the picked label set. Under a preset or the built-in
        phases, every label the CSV carries that is NOT in the set paints grey and is
        marked in the stats -- the QC view for 'is this file fully in the new phases?'."""
        if not self.review_mode:
            return
        tax = self._review_tax_for(self.review_tax_box.currentData())
        if tax is None:
            return
        self._apply_taxonomy(tax)
        self.refresh()
        missing = sorted({s[2] for s in self.segments} - set(tax.names))
        self.status.showMessage(
            f"Showing under: {self.review_tax_box.currentText()}"
            + (f"   —   {len(missing)} label(s) in this CSV are NOT in it: {', '.join(missing)}"
               if missing else "   —   every label in this CSV is in it"))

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
        switched = ""
        if on and self.review_tax_box.currentData() == "csv":
            # "From the CSV" is a VIEW: its buttons are only the labels already in the file,
            # so nothing could be relabeled to a phase the file lacks. Editing needs a full
            # set -- the one beside the CSV when there is one, else the built-in phases.
            key = "beside" if self._review_beside_tax is not None else "builtin"
            self.review_tax_box.setCurrentIndex(self.review_tax_box.findData(key))
            switched = (f"  ·  shown under {self.review_tax_box.currentText()} — editing needs a "
                        "full phase set; pick another in 'show under'")
        if on:
            self._sync_note_field()          # bind the note field to the phase at the playhead
        else:
            self._reset_note_field()
        self._update_review_title()
        self._update_review_buttons()
        self.status.showMessage(("Review editing ON — fix labels, then Save to CSV / Save as…" + switched)
                                if on else "Review editing OFF (read-only)")

    def _set_review_editing(self, on):
        """Enable the annotation controls for in-review editing, but NOT the folder-export
        buttons (they target the folder's annotations/ layout, not the reviewed file).
        The note field stays off for a per-frame file: that format has no notes column,
        so an 'editable' note would silently vanish on save (review finding)."""
        for b in self.label_btns:
            b.setEnabled(on)
        for wdg in (self.b_start, self.b_end, self.b_del,
                    self.annotator_edit, self.edit_spans_btn, self.split_btn, self.merge_btn):
            wdg.setEnabled(on)
        self.note_edit.setEnabled(on and self.review_schema == "segments")
        self.export_btn.setEnabled(False)
        self.export_all_btn.setEnabled(False)
        self.labels_btn.setEnabled(on)         # stamps the reviewed CSV's folder with a taxonomy.json

    def _update_review_ui(self):
        inrev = self.review_mode
        self.export_btn.setVisible(not inrev)     # export targets the folder layout -> hide in review
        self.export_all_btn.setVisible(not inrev)
        self.review_tax_lbl.setVisible(inrev)     # "show under" picker: review only (the folder's
        self.review_tax_box.setVisible(inrev)     # taxonomy.json is authoritative when annotating)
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
                              f"{self.fps:.4f} fps   ·   {self.review_csv_path.name}")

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
            if path == self.review_csv_path and self._review_csv_stale:
                # the file changed underneath (the Phase Annotation tab rewrote it after we
                # read it) — a generic overwrite prompt would hide that those changes die here
                msg = (f"{path.name} was modified by the Phase Annotation tab AFTER you opened "
                       "it here.\nOverwriting will discard those newer changes. Overwrite anyway?")
            else:
                msg = f"Overwrite {path.name} with the edited labels ({self.review_schema} format)?"
            resp = QtWidgets.QMessageBox.question(
                self, "Overwrite file", msg,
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
        # A "Save anyway" here is the same override as the export gate's, so it leaves the
        # same durable record next to the file just written (and clears it when clean).
        self._write_overlap_sidecar(
            path.with_name(f"{self.review_video_path.stem}_overlaps.txt"),
            self.review_video_path.name, lines)
        self.review_csv_path = path                  # Save As makes the new file the current document
        self.review_dirty = False
        self._review_csv_stale = False               # our content IS the file now
        self._update_review_title()
        self._update_folder_bar()
        self._update_review_buttons()
        self.status.showMessage(f"Saved edited labels -> {path}")
        self.csv_written.emit(str(path))             # let a sibling tab holding this file adopt it
