"""Video folder handling, segment persistence, and the action log."""
from __future__ import annotations

import csv
import os
import shutil
import cv2
from datetime import datetime
from pathlib import Path

from PySide6 import QtWidgets
from ..core import (ANNOT_DIRNAME, LOG_DIRNAME, append_log, load_segments,
                    save_segments, list_videos, _safe_fps)
from ..taxonomy import TAXONOMY_FILENAME


class StorageMixin:
    """Video folder handling, segment persistence, and the action log. (Annotator mixin.)"""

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
        # a new folder always starts on its own default annotations dir; the user can
        # redirect it afterwards with the Annotations… button (per-folder setting)
        self._annot_custom = False
        self.annot_dir = self.video_dir / ANNOT_DIRNAME
        self.annot_dir.mkdir(exist_ok=True) if self.videos else None
        self.log_dir = self.video_dir / LOG_DIRNAME
        self.log_dir.mkdir(exist_ok=True) if self.videos else None
        # the folder's own label set, if it has one (else the built-in phases)
        self._load_folder_taxonomy(self.annot_dir)
        self._update_annot_ui()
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
        return (self.annot_dir / f"{p.stem}.csv").exists()

    # ---------- annotations folder (redirect reads/writes away from the originals) ----------
    def _choose_annot_dir(self):
        """Pick the folder the annotation CSVs are read from and saved to. Redirecting it
        lets the user re-annotate (or correct) already-annotated videos WITHOUT touching
        the original CSVs: work continues in the chosen folder, originals stay put."""
        if self.review_mode or not self.videos:
            return
        d = QtWidgets.QFileDialog.getExistingDirectory(
            self, "Choose annotations folder", str(self.annot_dir))
        if d:
            self._set_annot_dir(Path(d))

    def _set_annot_dir(self, new_dir: Path):
        new_dir = Path(new_dir)
        if new_dir == self.annot_dir:
            return
        if self._loaded:
            self._note_timer.stop()
            self._save_segments()             # flush in-memory work to the OLD folder first
        is_default = new_dir == self.video_dir / ANNOT_DIRNAME
        # A custom folder remembers which video folder it belongs to (.annot_source), so
        # reusing it for a DIFFERENT video folder — where same-named videos would silently
        # cross-contaminate and overwrite each other's passes — is flagged first.
        marker = new_dir / ".annot_source"
        if not is_default and marker.exists():
            try:
                src = marker.read_text(encoding="utf-8").strip()
            except OSError:
                src = ""
            if src and src != str(self.video_dir):
                resp = QtWidgets.QMessageBox.question(
                    self, "Folder belongs to another video folder",
                    f"{new_dir}\nholds annotations for a different video folder:\n{src}\n\n"
                    "Using it here risks mixing unrelated passes. Continue anyway?",
                    QtWidgets.QMessageBox.StandardButton.Yes
                    | QtWidgets.QMessageBox.StandardButton.Cancel)
                if resp != QtWidgets.QMessageBox.StandardButton.Yes:
                    return
        have_now = [p for p in self.videos if self._has_annot(p)]
        overlap = [p for p in have_now if (new_dir / f"{p.stem}.csv").exists()]
        missing_there = [p for p in have_now if p not in overlap]

        def _names(ps):
            return ", ".join(p.stem for p in ps[:6]) + (", …" if len(ps) > 6 else "")

        copied = 0
        if missing_there:                     # current work exists that the new folder lacks
            msg = (f"{len(missing_there)} current annotation CSV(s) do not exist in\n{new_dir}\n"
                   f"({_names(missing_there)})\n\n")
            if overlap:                       # be explicit: existing files there win, always
                msg += (f"{len(overlap)} already exist there and those versions will be used "
                        f"as-is — existing files are never overwritten ({_names(overlap)}).\n\n")
            msg += ("Yes — copy the missing one(s) there and continue editing the copies\n"
                    "        (the files in the current folder are left untouched)\n"
                    "No — copy nothing: the folder's own CSVs (if any) are used,\n"
                    "        videos without one start empty\n"
                    "Cancel — keep the current annotations folder")
            resp = QtWidgets.QMessageBox.question(
                self, "Bring the current annotations along?", msg,
                QtWidgets.QMessageBox.StandardButton.Yes | QtWidgets.QMessageBox.StandardButton.No
                | QtWidgets.QMessageBox.StandardButton.Cancel)
            if resp == QtWidgets.QMessageBox.StandardButton.Cancel:
                return
            if resp == QtWidgets.QMessageBox.StandardButton.Yes:
                try:
                    new_dir.mkdir(parents=True, exist_ok=True)
                    for p in missing_there:   # labels + their per-frame export, so the
                        for src_f in (self._segments_path(p), self._export_path(p),
                                      self._overlaps_path(p)):   # ...and any overlap warning
                            if not src_f.exists():           # exported state carries over
                                continue                     # (else the export-required guard
                            dst = new_dir / src_f.name       # would block every video switch)
                            if dst.exists():
                                continue                     # never overwrite the target's files
                            tmp = dst.with_name(dst.name + ".part")
                            shutil.copy2(src_f, tmp)         # atomic: an interrupted copy can
                            os.replace(tmp, dst)             # never leave a torn CSV behind
                        copied += 1
                    # the pass's label set travels with its CSVs (never over a target's own)
                    tsrc, tdst = self.annot_dir / TAXONOMY_FILENAME, new_dir / TAXONOMY_FILENAME
                    if tsrc.exists() and not tdst.exists():
                        shutil.copy2(tsrc, tdst)
                except OSError as exc:
                    for part in new_dir.glob("*.part"):      # best-effort temp cleanup
                        try:
                            part.unlink()
                        except OSError:
                            pass
                    QtWidgets.QMessageBox.warning(
                        self, "Copy failed",
                        f"Could not copy the annotation CSVs to\n{new_dir}\n\n{exc}\n\n"
                        "The annotations folder was NOT changed — you are still working "
                        "in the current one.")
                    return                                   # do NOT switch on failure
        elif overlap:
            # nothing to copy, but the target's existing CSVs would silently become the
            # working copies — say so instead of switching without a word
            resp = QtWidgets.QMessageBox.question(
                self, "Use this folder's annotations?",
                f"All {len(overlap)} annotation CSV(s) already exist in\n{new_dir}\n"
                f"({_names(overlap)})\n\nThose versions will be loaded and become the working "
                "copies (the current folder stays untouched). Continue?",
                QtWidgets.QMessageBox.StandardButton.Yes
                | QtWidgets.QMessageBox.StandardButton.Cancel)
            if resp != QtWidgets.QMessageBox.StandardButton.Yes:
                return
        old = self.annot_dir
        self.annot_dir = new_dir
        self._annot_custom = not is_default
        if self._annot_custom:                # stamp the folder's provenance (best-effort)
            try:
                new_dir.mkdir(parents=True, exist_ok=True)
                marker.write_text(str(self.video_dir), encoding="utf-8")
            except OSError:
                pass
        # keep the ORIGINAL tree untouched when redirected: logs move with the folder
        self.log_dir = (self.annot_dir / LOG_DIRNAME) if self._annot_custom \
            else (self.video_dir / LOG_DIRNAME)
        # switching folders switches label sets: this is how one video folder can carry a
        # 13-label pass in annotations/ and a 3-phase pass in another folder side by side
        self._load_folder_taxonomy(self.annot_dir)
        self._update_annot_ui()
        # reload the loaded video's state from the new folder; an open Mark start (just a
        # frame number) and a STAGED note survive — only a note bound to the old segment
        # objects must be dropped (the reload re-binds via refresh -> _sync_note_field)
        if 0 <= self.loaded_idx < len(self.videos):
            path = self.videos[self.loaded_idx]
            self._note_timer.stop()
            if self._note_seg is not None:
                self._reset_note_field()
            self.segments = self._load_segments(path)
            self.refresh()
            self._load_log_view(path)
            self.exported = self._export_path(path).exists()
        self.video_box.blockSignals(True)     # refresh every ● started marker
        for i, p in enumerate(self.videos):
            self.video_box.setItemText(i, ("● " if self._has_annot(p) else "○ ") + p.name)
        self.video_box.blockSignals(False)
        # no status echo of the path: the folder line under the timeline shows it and the
        # log line below records the switch (+ copies) -- just drop any now-stale message
        self.status.clearMessage()
        self._log(f"annotations folder -> {new_dir}  (was {old})"
                  + (f"  [{copied} CSV(s) copied in]" if copied else ""))

    def _update_annot_ui(self):
        """Reflect the active folders on the Annotations… button (tooltip + marker) and
        in the folder line under the timeline."""
        if not hasattr(self, "annot_btn"):
            return
        self.annot_btn.setText("Annotations*…" if self._annot_custom else "Annotations…")
        self.annot_btn.setToolTip("Annotation CSVs are read from and saved to:\n"
                                  f"{self.annot_dir}"
                                  + ("" if not self._annot_custom else
                                     "\n(redirected — the video folder's own annotations/ is untouched)"))
        self._update_folder_bar()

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
            # back to the folder's own label set (review may have shown the CSV's)
            self._load_folder_taxonomy(self.annot_dir)
            self._update_folder_bar()         # ...and the folder's own paths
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
        # full precision: the real rates span 29.9700-30.001 per file, and two decimals
        # hid exactly the variation behind the frame-index drift
        timing_ok = self._probe_last_frame()
        self.name_lbl.setText(f"{path.name}   ·   {self.nframes} frames   ·   {self.fps:.4f} fps"
                              + ("" if timing_ok else "   ·   ⚠ last frame unreachable"))
        self.slider.setRange(0, max(0, self.nframes - 1))
        self.show_frame(0)
        self.refresh()
        self._load_log_view(path)
        self._log(f"open video: {path.name}  ({self.nframes} frames, {self.fps:.4f} fps)")
        if not timing_ok:
            self.status.showMessage(
                f"⚠ {path.name}: the declared final frame ({self.nframes - 1}) cannot be displayed — "
                "the container's timing is inconsistent (misdeclared rate or variable timestamps). "
                "Frames near the end may be unreachable; consider repairing the file's timestamps.")
            self._log(f"WARNING: last frame {self.nframes - 1} unreachable — container timing suspect")
        self.loaded_idx = idx
        self.exported = self._export_path(path).exists()   # already exported -> no need to re-export
        self._loaded = True

    # ---------- persistence ----------
    def current_path(self):
        i = self.video_box.currentIndex()
        return self.videos[i] if 0 <= i < len(self.videos) else None

    def _segments_path(self, path: Path) -> Path:
        return self.annot_dir / f"{path.stem}.csv"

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
                self.csv_written.emit(str(seg_path))   # tell the sibling tab the file is gone
            return
        video_id, subject, side = self._parse_name(path.stem)
        save_segments(seg_path, self.segments, self.fps,
                      video_id=video_id, subject=subject, side=side,
                      annotator=self.annotator_edit.text().strip())
        self.csv_written.emit(str(seg_path))           # keep the sibling tab's copy coherent

    def _on_sibling_csv_written(self, path_str):
        """The other tab wrote (or removed) a labels CSV. Keep this canvas coherent with
        the disk so the two tabs can never clobber each other (review finding):
          * annotate canvas: if it is the file backing OUR loaded video, adopt it —
            reload the segments from disk, so our autosaves carry the sibling's save
            forward instead of reverting it with a stale in-memory copy;
          * review canvas: if it is the file we are reviewing, flag the snapshot as
            out of date so Save warns before overwriting the newer content."""
        path = Path(path_str)
        if self.review_mode:
            if self.review_csv_path is not None and path == Path(self.review_csv_path):
                self._review_csv_stale = True
                self.status.showMessage("Heads-up: the Phase Annotation tab rewrote this CSV after you "
                                        "opened it — Save will ask before overwriting those changes.")
            return
        if not (0 <= self.loaded_idx < len(self.videos)):
            return
        video = self.videos[self.loaded_idx]
        if path != self._segments_path(video):
            return
        self._note_timer.stop()                        # a pending note write targets dead objects
        self._note_seg = None
        self.segments = self._load_segments(video)
        self.exported = False                          # the per-frame export no longer matches
        self.refresh()
        self.status.showMessage(f"Annotations for {video.name} were saved from the Review tab — reloaded here.")
        self._log("reloaded annotations (rewritten by the Review tab)")

    # ---------- action log ----------
    def _log_path(self, path: Path) -> Path:
        return self.log_dir / f"{path.stem}.log"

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
        if path is not None:
            lp = self._log_path(path)
        elif self.review_mode and self.review_video_path is not None:
            # The Review tab never loads a video FOLDER, so current_path() is always None
            # there and every edit made in editable review (relabel, split, Edit spans)
            # used to leave no record at all. Keep it beside the reviewed video instead.
            rv = Path(self.review_video_path)
            lp = rv.parent / LOG_DIRNAME / f"{rv.stem}.log"
        else:
            return
        line = f"[{datetime.now():%Y-%m-%d %H:%M:%S}] {msg}"
        append_log(lp, line)
        self.log_view.appendPlainText(line)
