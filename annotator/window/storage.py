"""Video folder handling, segment persistence, and the action log."""
from __future__ import annotations

import csv
import cv2
from datetime import datetime
from pathlib import Path

from PySide6 import QtWidgets
from ..core import (ANNOT_DIRNAME, LOG_DIRNAME, append_log, load_segments,
                    save_segments, list_videos, _safe_fps)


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
