"""
Compatibility shim: the pure (no-GUI) helpers live in annotator/core.py.
Kept so existing scripts and docs that `import core` keep working.
"""
from annotator.core import (  # noqa: F401
    LABELS,
    LABEL_NAMES,
    LABEL_COLOR,
    UNLABELED,
    VIDEO_EXTS,
    ANNOT_DIRNAME,
    LOG_DIRNAME,
    append_log,
    expand_segments,
    load_segments,
    save_segments,
    export_frames_csv,
    list_videos,
    detect_overlaps,
    find_gaps,
    can_retag,
    retag_range,
    load_labels_csv,
    merge_adjacent,
    load_provenance,
    _safe_fps,
)
