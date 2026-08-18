"""Overlap checks and per-frame CSV exports."""
from __future__ import annotations

import csv
import cv2
from datetime import datetime
from pathlib import Path

from PySide6 import QtWidgets
from ..core import (append_log, expand_segments, export_frames_csv,
                    detect_overlaps, find_gaps, _safe_fps)


class ExportMixin:
    """Overlap checks and per-frame CSV exports. (Annotator mixin.)"""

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

    def _confirm_gaps_all(self) -> bool:
        """Coverage report across every video for the all-videos export."""
        report, total = [], 0
        for p in self.videos:
            cap = cv2.VideoCapture(str(p))
            n = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
            cap.release()
            gaps = find_gaps(self._load_segments(p), n)
            if gaps:
                miss = sum(e - s + 1 for s, e in gaps)
                total += miss
                report.append(f"{p.name}: {miss} unlabeled frame(s) in {len(gaps)} gap(s)")
        if total == 0:
            self._log_export("coverage check (all videos): every frame labeled")
            return True
        self._log_export(f"coverage check (all videos): {total} unlabeled frame(s):")
        for ln in report:
            self._log_export(ln)
        resp = QtWidgets.QMessageBox.question(
            self, "Unlabeled frames",
            f"{total} unlabeled frame(s) across videos:\n\n" + "\n".join(report)
            + "\n\nThese frames export with an empty label. Export anyway?",
            QtWidgets.QMessageBox.StandardButton.Yes | QtWidgets.QMessageBox.StandardButton.Cancel)
        return resp == QtWidgets.QMessageBox.StandardButton.Yes

    # ---------- coverage check (before export) ----------
    def _gap_lines(self, segments, nframes) -> list[str]:
        gaps = find_gaps(segments, nframes)
        return [(f"  frame {s}" if s == e else f"  frames {s}-{e}") + f"  ({e - s + 1})"
                for s, e in gaps]

    def _confirm_gaps(self, segments, nframes, scope="") -> bool:
        """Log unlabeled frames for the current video; if any exist, ask Export/Cancel.
        Same shape as the overlap gate: an incomplete video must not export silently —
        the old rounded percentage let 16 videos ship looking 100% labeled."""
        gaps = find_gaps(segments, nframes)
        if not gaps:
            self._log("coverage check: every frame labeled")
            return True
        lines = self._gap_lines(segments, nframes)
        total = sum(e - s + 1 for s, e in gaps)
        self._log(f"coverage check: {total} unlabeled frame(s) in {len(lines)} gap(s):")
        for ln in lines:
            self._log(ln)
        shown = lines[:12] + ([f"  … and {len(lines) - 12} more gap(s)"] if len(lines) > 12 else [])
        resp = QtWidgets.QMessageBox.question(
            self, "Unlabeled frames",
            f"{total} unlabeled frame(s) in {scope}:\n\n" + "\n".join(shown)
            + "\n\nThese frames export with an empty label. Export anyway?",
            QtWidgets.QMessageBox.StandardButton.Yes | QtWidgets.QMessageBox.StandardButton.Cancel)
        return resp == QtWidgets.QMessageBox.StandardButton.Yes

    # ---------- durable record of an "Export anyway" override ----------
    def _overlaps_path(self, path: Path) -> Path:
        return self._segments_path(path).with_name(f"{path.stem}_overlaps.txt")

    def _write_overlap_sidecar(self, sidecar: Path, name: str, lines: list[str],
                               *, clear_when_clean: bool = True) -> None:
        """Record known overlaps beside the labels, or clear the record when there are none.

        Overriding the overlap gate used to be a decision with no memory: the dialog
        closed and nothing the user sees again said the file had known overlaps. This
        sidecar keeps that decision visible in the folder listing until the write that
        actually resolves it. `clear_when_clean=False` for a caller that does NOT rewrite
        the file the record describes, so it can arm the warning but never disarm it."""
        if not lines:
            if clear_when_clean and sidecar.exists():
                sidecar.unlink()       # resolved -> the warning must not outlive the problem
            return
        sidecar.parent.mkdir(parents=True, exist_ok=True)
        sidecar.write_text(
            f"{name}: written with {len(lines)} known cross-phase overlap(s)\n"
            f"[{datetime.now():%Y-%m-%d %H:%M:%S}]  (the overlap warning was overridden)\n\n"
            + "\n".join(lines)
            + "\n\nThe per-frame CSV resolves each overlap by paint order (the later-starting\n"
              "span wins), so those frames carry one label with no record of the conflict.\n"
              "Fix the spans and export again — this file is deleted by a clean export.\n",
            encoding="utf-8")

    # ---------- export ----------
    def _export_path(self, path: Path) -> Path:
        return self._segments_path(path).with_name(f"{path.stem}_frames.csv")

    def export_current(self, out_path: Path | None = None):
        # Export the video actually in memory (loaded_idx), NOT the live combo selection —
        # they can diverge transiently, and exporting the wrong file would pair one video's
        # name with another's labels (mirrors the _save_segments fix).
        path = self.videos[self.loaded_idx] if 0 <= self.loaded_idx < len(self.videos) else None
        if path is None:
            return None
        lines = self._overlap_lines(self.segments, self.fps)
        if not self._confirm_overlaps(self.segments, scope=path.name):
            self.status.showMessage("Export cancelled (phase overlaps).")
            return None
        if not self._confirm_gaps(self.segments, self.nframes, scope=path.name):
            self.status.showMessage("Export cancelled (unlabeled frames — G jumps to the next gap).")
            return None
        out_path = Path(out_path) if out_path else self._export_path(path)
        export_frames_csv(out_path, self.segments, self.nframes, self.fps)
        # remember an override; this call DOES rewrite <video>_frames.csv, so it may clear
        self._write_overlap_sidecar(self._overlaps_path(path), path.name, lines)
        self.exported = True
        self.status.showMessage(f"Exported per-frame CSV -> {out_path}"
                                + (f"  ⚠ {len(lines)} known overlap(s) recorded in "
                                   f"{self._overlaps_path(path).name}" if lines else ""))
        self._log(f"export per-frame CSV -> {out_path.name}"
                  + (f"  [exported with {len(lines)} known overlap(s) -> "
                     f"{self._overlaps_path(path).name}]" if lines else ""))
        return out_path

    def export_all(self):
        if not self.videos:
            return
        self._save_segments()
        if not self._confirm_overlaps_all():
            self.status.showMessage("Export cancelled (phase overlaps).")
            return
        if not self._confirm_gaps_all():
            self.status.showMessage("Export cancelled (unlabeled frames).")
            return
        # with a redirected annotations folder the combined export belongs there too,
        # so the original video tree stays untouched
        out = (self.annot_dir if self._annot_custom else self.video_dir) / "all_frames_labels.csv"
        with out.open("w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh)
            w.writerow(["video", "frame", "time_s", "label"])
            for p in self.videos:
                segs = self._load_segments(p)
                cap = cv2.VideoCapture(str(p))
                n = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
                fps = _safe_fps(cap.get(cv2.CAP_PROP_FPS))
                cap.release()
                # Same durable record per video, so a bulk override is not silent either.
                # This export does not rewrite <video>_frames.csv, so it may only retract a
                # warning when no such per-video export exists for the warning to describe.
                self._write_overlap_sidecar(self._overlaps_path(p), p.name,
                                            self._overlap_lines(segs, fps),
                                            clear_when_clean=not self._export_path(p).exists())
                arr = expand_segments(segs, n)
                for f, lab in enumerate(arr):
                    w.writerow([p.name, f, round(f / fps, 3), lab])
        QtWidgets.QMessageBox.information(self, "Export", f"Wrote {out}")
        self.exported = True
        self.status.showMessage(f"Exported all videos -> {out}")
        self._log(f"export all-videos CSV -> {out.name}")
