#!/usr/bin/env python3
"""
CI Phase Annotator -- launcher. Opens the tabbed window (Phase Annotation | Review).

The implementation lives in the annotator/ package (widgets/, window/, core.py,
paths.py); this thin entry point keeps `python app.py` and the PyInstaller spec
working, and re-exports the public names so scripts importing `app` keep working.

Run (see README for the conda env):
    conda activate ci-annot
    python app.py
"""
from PySide6 import QtCore, QtGui, QtWidgets                     # noqa: F401
from PySide6.QtCore import Qt                                    # noqa: F401

from annotator import Annotator, MainWindow, Timeline, TrackTimeline, SegmentEditor  # noqa: F401
from annotator.core import (LABELS, LABEL_NAMES, LABEL_COLOR, UNLABELED, VIDEO_EXTS, ANNOT_DIRNAME, LOG_DIRNAME, append_log, expand_segments, load_segments, save_segments, export_frames_csv, list_videos, detect_overlaps, find_gaps, can_retag, retag_range, load_labels_csv, merge_adjacent, load_provenance, _safe_fps)  # noqa: F401
from annotator.paths import APP_DIR, ASSETS_DIR, asset, VIDEO_DIR, LEFT_LOGO, RIGHT_LOGO  # noqa: F401
from annotator.__main__ import main

if __name__ == "__main__":
    main()
