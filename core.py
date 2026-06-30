"""
Pure (no-GUI) helpers for the CI Phase Annotator.

Kept free of PySide6 / OpenCV so the data logic (segments <-> per-frame labels,
CSV I/O, video listing) can be unit-tested on its own.
"""
from __future__ import annotations

import csv
from pathlib import Path

# label name -> colour.  Order defines button order and hotkeys 1..9.
LABELS = [
    ("mastoidectomy",     "#1f77b4"),
    ("cochleostomy",      "#2ca02c"),
    ("sizing",            "#9467bd"),
    ("insertion_loading", "#ff7f0e"),
    ("insertion",         "#d62728"),
    ("packing",           "#17becf"),
    ("IDLE",              "#bcbd22"),
    ("BLURRY",            "#8c564b"),
    ("junk",              "#e377c2"),
]
LABEL_NAMES = [n for n, _ in LABELS]
LABEL_COLOR = {n: c for n, c in LABELS}
UNLABELED = "#e9edf0"                       # gray for not-yet-labeled frames

VIDEO_EXTS = {".mp4", ".mov", ".avi", ".mkv", ".m4v"}
ANNOT_DIRNAME = "annotations"
LOG_DIRNAME = "logs"


def expand_segments(segments, nframes: int) -> list[str]:
    """[[start, end, label, (note)], ...] -> per-frame label list (last segment wins)."""
    arr = [""] * max(0, int(nframes))
    for s, e, lab, *_ in segments:
        for f in range(max(0, int(s)), min(len(arr), int(e) + 1)):
            arr[f] = lab
    return arr


def load_segments(path) -> list[list]:
    out: list[list] = []
    path = Path(path)
    if path.exists():
        with path.open() as fh:
            for row in csv.DictReader(fh):
                lab = row.get("phase") or row.get("label", "")   # new schema | legacy
                note = row.get("notes", "") or ""
                out.append([int(row["start_frame"]), int(row["end_frame"]), lab, note])
    return sorted(out, key=lambda x: x[0])


def save_segments(path, segments, fps: float, *, video_id: str = "", subject: str = "",
                  side: str = "", annotator: str = "") -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["video_id", "subject", "side", "phase", "start_frame", "end_frame",
                    "start_sec", "end_sec", "fps", "annotator", "notes"])
        for seg in sorted(segments, key=lambda x: x[0]):
            s, e, lab = seg[0], seg[1], seg[2]
            note = seg[3] if len(seg) > 3 else ""
            w.writerow([video_id, subject, side, lab, s, e,
                        round(s / fps, 3) if fps else 0, round(e / fps, 3) if fps else 0,
                        round(fps, 3) if fps else 0, annotator, note])


def export_frames_csv(path, segments, nframes: int, fps: float):
    path = Path(path)
    arr = expand_segments(segments, nframes)
    with path.open("w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["frame", "time_s", "label"])
        for f, lab in enumerate(arr):
            w.writerow([f, round(f / fps, 3) if fps else 0, lab])
    return path


def append_log(path, line: str) -> None:
    """Append one already-formatted line to a per-video action log (created on first write)."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as fh:
        fh.write(line + "\n")


def list_videos(folder) -> list[Path]:
    folder = Path(folder)
    if not folder.exists():
        return []
    return sorted(p for p in folder.glob("*")
                  if p.suffix.lower() in VIDEO_EXTS and not p.name.startswith("._"))
