"""
Pure (no-GUI) helpers for the CI Phase Annotator.

Kept free of PySide6 / OpenCV so the data logic (segments <-> per-frame labels,
CSV I/O, video listing) can be unit-tested on its own.
"""
from __future__ import annotations

import csv
import math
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
    ("Unknown",             "#7f7f7f"),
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


def load_provenance(path) -> dict:
    """video_id/subject/side/annotator from the first data row of a segments CSV (these
    are per-file constants repeated on every row). {} when the file/columns are absent.
    Lets a review-edit round-trip PRESERVE the original attribution instead of
    regenerating it from the video filename."""
    path = Path(path)
    if path.exists():
        with path.open(newline="", encoding="utf-8") as fh:
            for row in csv.DictReader(fh):
                out = {k: (row.get(k) or "") for k in ("video_id", "subject", "side", "annotator")}
                return out if any(out.values()) else {}
    return {}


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
    """Pairs of DIFFERENT-label segments whose inclusive [start, end] ranges intersect.

    Returns [(i, j, label_i, label_j, ov_start, ov_end), ...] for i < j (indices into
    `segments`), where ov_start..ov_end (inclusive) is the overlapping frame range.
    Same-label overlaps are skipped: they are not a phase conflict (and are merged by
    merge_adjacent), so only cross-phase overlaps are reported.
    """
    out: list[tuple] = []
    segs = list(segments)
    for i in range(len(segs)):
        s_i, e_i = int(segs[i][0]), int(segs[i][1])
        for j in range(i + 1, len(segs)):
            if segs[j][2] == segs[i][2]:
                continue                                  # same phase -> not a conflict
            s_j, e_j = int(segs[j][0]), int(segs[j][1])
            ov_s, ov_e = max(s_i, s_j), min(e_i, e_j)
            if ov_s <= ov_e:
                out.append((i, j, segs[i][2], segs[j][2], ov_s, ov_e))
    return out


def find_gaps(segments, nframes: int) -> list[tuple]:
    """Runs of frames carrying no label, as inclusive (start, end) pairs.

    The complement of expand_segments over [0, nframes): every frame outside all
    segments. Used by the coverage stat, the gap jump, and the export gate, so the
    three can never disagree about what "unlabeled" means.
    """
    out: list[tuple] = []
    start = None
    for i, lab in enumerate(expand_segments(segments, nframes)):
        if not lab and start is None:
            start = i
        elif lab and start is not None:
            out.append((start, i - 1))
            start = None
    if start is not None:
        out.append((start, int(nframes) - 1))
    return out


def merge_adjacent(segments) -> list[list]:
    """Collapse same-label segments that overlap or touch (no gap) into one span.

    Two same-label segments are merged when the second starts no later than one frame
    after the first ends (`start <= end + 1`), producing a single [start, end] covering
    their union. Different-label segments are left untouched; a real gap (unlabeled
    frames between two same-label spans) is preserved. Non-empty notes from the merged
    pieces are combined with '; ' (order-preserving, de-duplicated). Returns a new list
    sorted by start_frame.
    """
    from collections import OrderedDict
    buckets: "OrderedDict[str, list]" = OrderedDict()
    for seg in segments:
        s, e, lab = int(seg[0]), int(seg[1]), seg[2]
        note = seg[3] if len(seg) > 3 else ""
        buckets.setdefault(lab, []).append((s, e, note))
    out: list[list] = []
    for lab, spans in buckets.items():
        spans.sort(key=lambda x: (x[0], x[1]))
        cs, ce, notes = spans[0][0], spans[0][1], ([spans[0][2]] if spans[0][2] else [])
        for s, e, note in spans[1:]:
            if s <= ce + 1:                               # overlap or touching -> merge
                ce = max(ce, e)
                if note and note not in notes:
                    notes.append(note)
            else:                                         # real gap -> keep as separate spans
                out.append([cs, ce, lab, "; ".join(notes)])
                cs, ce, notes = s, e, ([note] if note else [])
        out.append([cs, ce, lab, "; ".join(notes)])
    out.sort(key=lambda x: x[0])
    return out


def can_retag(segments, idx, a, b, new_label=None, allowed=None) -> str:
    """"" when retagging frames [a, b] inside segments[idx] to new_label is a legal edit,
    else a short human-readable reason why it is not.

    With new_label=None only the SHAPE is checked, so a caller can decide whether to offer
    the action before it knows which phase the user will pick. Both the menu's enabled
    state and the commit guard go through here, so the two can never disagree -- the same
    trick find_gaps plays for the coverage stat, the G jump, and the export gate.

    `allowed` is the taxonomy in force (defaults to the built-in LABEL_NAMES); labels
    already present in `segments` are always legal targets on top of it.
    """
    if not (0 <= idx < len(segments)):
        return "that phase span no longer exists"
    seg = segments[idx]
    s, e, old = int(seg[0]), int(seg[1]), seg[2]
    a, b = int(a), int(b)
    if a > b:
        return "the range is empty"
    if a < s or b > e:
        return f"frames {a}-{b} are not inside {old} {s}-{e}"
    if a == s and b == e:
        return f"that covers the whole {old} span -- relabel it instead of splitting it"
    if new_label is None:
        return ""
    if new_label == old:
        return (f"both pieces would be {old}, and same-phase spans that touch are always "
                "merged back into one -- pick a different phase")
    # A span loaded from an old CSV can carry a label outside the current taxonomy. Allow
    # any label already present in this file, so retagging a piece BACK to its original
    # phase stays possible (LABEL_NAMES alone would strand a legacy span after one split).
    base = set(LABEL_NAMES) if allowed is None else set(allowed)
    if new_label not in (base | {str(x[2]) for x in segments}):
        return f"unknown phase '{new_label}'"
    return ""


def retag_range(segments, idx, a, b, new_label, allowed=None):
    """Give frames [a, b] inside segments[idx] to new_label, leaving the untouched
    remainder(s) on the original phase. Returns a new merged list, or None when the edit
    is illegal (see can_retag).

    This is the one primitive behind splitting a phase, because a *bare* split is
    impossible: merge_adjacent buckets by label and folds same-label spans that touch, so
    cutting one span into two same-label halves is an exact no-op. Cutting and assigning a
    different phase in ONE commit puts the pieces in different buckets, which survives.

    Three shapes fall out of the one function:
        a = playhead, b = seg end   -> split, the tail becomes new_label
        a = seg start, b = playhead -> split, the head becomes new_label
        seg start < a, b < seg end  -> carve a different phase out of the middle

    The remainder keeps the original note verbatim; the new piece starts with none (a
    copy would follow the new label into whatever span it later merges with, describing
    frames it never covered).
    """
    if can_retag(segments, idx, a, b, new_label, allowed):
        return None
    seg = segments[idx]
    s, e, old = int(seg[0]), int(seg[1]), seg[2]
    note = seg[3] if len(seg) > 3 else ""
    a, b = int(a), int(b)
    pieces = [[a, b, new_label, ""]]
    if a > s:
        pieces.append([s, a - 1, old, note])
    if b < e:
        pieces.append([b + 1, e, old, note])
    rest = [list(x) for i, x in enumerate(segments) if i != idx]
    return merge_adjacent(rest + pieces)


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


def _safe_fps(fps) -> float:
    """Fall back to 30 fps when the container reports a missing (0) or non-finite (NaN) rate."""
    return float(fps) if (fps and math.isfinite(fps) and fps > 0) else 30.0
