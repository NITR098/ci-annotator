"""
Pure (no-GUI) helpers for the CI Phase Annotator.

Kept free of PySide6 / OpenCV so the data logic (segments <-> per-frame labels,
CSV I/O, video listing) can be unit-tested on its own.
"""
from __future__ import annotations

import csv
from pathlib import Path

# label name -> colour.  Order defines button order and the number-key hotkeys
# (only the first 9 labels get a 1..9 shortcut).
LABELS = [
    ("Mastoidectomy",       "#1f77b4"),
    ("Cochleostomy",        "#2ca02c"),
    ("Sizing",              "#9467bd"),
    ("Electrode Loading",   "#ff7f0e"),
    ("Electrode Insertion", "#d62728"),
    ("Fluid Suction",       "#843c39"),
    ("Lubrication",         "#8c6d31"),
    ("Packing",             "#17becf"),
    ("IDLE",                "#bcbd22"),
    ("Hand Occlusion",      "#393b79"),
    ("Blurry",              "#8c564b"),
    ("Junk",                "#e377c2"),
]
LABEL_NAMES = [n for n, _ in LABELS]
LABEL_COLOR = {n: c for n, c in LABELS}
UNLABELED = "#e9edf0"                       # gray for not-yet-labeled frames

VIDEO_EXTS = {".mp4", ".mov", ".avi", ".mkv", ".m4v"}
ANNOT_DIRNAME = "annotations"
LOG_DIRNAME = "logs"


def expand_segments(segments, nframes: int) -> list[str]:
    """[[start, end, label, (note)], ...] -> per-frame label list.

    Segments are painted in the order given; on overlapping frames the segment
    painted later overwrites earlier ones. Callers keep `segments` sorted by
    start_frame, so in practice the later-*starting* segment wins an overlap (not
    necessarily the most recently added). Overlap detection/resolution is left to
    the caller.
    """
    arr = [""] * max(0, int(nframes))
    for s, e, lab, *_ in segments:
        for f in range(max(0, int(s)), min(len(arr), int(e) + 1)):
            arr[f] = lab
    return arr


def load_segments(path) -> list[list]:
    out: list[list] = []
    path = Path(path)
    if path.exists():
        with path.open(newline="", encoding="utf-8") as fh:
            for row in csv.DictReader(fh):
                lab = row.get("phase") or row.get("label", "")   # new schema | legacy
                note = row.get("notes", "") or ""
                try:
                    s, e = int(row["start_frame"]), int(row["end_frame"])
                except (KeyError, ValueError, TypeError):
                    continue                                     # skip malformed rows
                out.append([s, e, lab, note])
    return sorted(out, key=lambda x: x[0])


def save_segments(path, segments, fps: float, *, video_id: str = "", subject: str = "",
                  side: str = "", annotator: str = "") -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as fh:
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
    with path.open("w", newline="", encoding="utf-8") as fh:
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


def detect_overlaps(segments) -> list[tuple]:
    """Pairs of segments whose inclusive [start, end] frame ranges intersect.

    Returns [(i, j, label_i, label_j, ov_start, ov_end), ...] for i < j (indices into
    `segments`), where ov_start..ov_end (inclusive) is the overlapping frame range.
    """
    out: list[tuple] = []
    segs = list(segments)
    for i in range(len(segs)):
        s_i, e_i = int(segs[i][0]), int(segs[i][1])
        for j in range(i + 1, len(segs)):
            s_j, e_j = int(segs[j][0]), int(segs[j][1])
            ov_s, ov_e = max(s_i, s_j), min(e_i, e_j)
            if ov_s <= ov_e:
                out.append((i, j, segs[i][2], segs[j][2], ov_s, ov_e))
    return out


def load_labels_csv(path) -> list[list]:
    """Load a labels CSV for review, auto-detecting the schema:

      * segments schema (has start_frame + end_frame) -> load_segments()
      * per-frame schema (has frame + label|phase)     -> group consecutive equal,
        non-empty labels into [start, end, label, ""] runs

    Returns a segments list. Raises ValueError if neither schema is recognized.
    """
    path = Path(path)
    with path.open(newline="", encoding="utf-8") as fh:
        reader = csv.DictReader(fh)
        cols = set(reader.fieldnames or [])
        if {"start_frame", "end_frame"} <= cols:
            return load_segments(path)
        key = "label" if "label" in cols else ("phase" if "phase" in cols else None)
        if "frame" in cols and key:
            runs: list[list] = []
            cur_lab, cur_start, last_f = None, None, None
            for row in reader:
                try:
                    f = int(row["frame"])
                except (KeyError, ValueError, TypeError):
                    continue
                lab = (row.get(key) or "").strip() or None
                # close the current run on a label change OR a frame gap, so frames
                # absent from a sparse/strided CSV are not swallowed into one span
                if cur_lab is not None and (lab != cur_lab or f != last_f + 1):
                    runs.append([cur_start, last_f, cur_lab, ""])
                    cur_lab = None
                if lab is not None and cur_lab is None:
                    cur_lab, cur_start = lab, f
                last_f = f
            if cur_lab is not None:
                runs.append([cur_start, last_f, cur_lab, ""])
            return runs
    raise ValueError(f"Unrecognized labels CSV schema in {path.name} (need start_frame/end_frame "
                     f"or frame + label/phase)")
