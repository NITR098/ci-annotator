"""The Annotator canvas (one per tab) and the tabbed main window.

`Annotator` is a self-contained QWidget canvas -- video view, timeline, labeling,
and playback -- assembled from focused functional mixins that all operate on the
shared instance. Each canvas owns its own independent state (video, playhead,
segments, timers), so two of them can run side by side.

`MainWindow` is a thin QMainWindow that hosts two canvases in a QTabWidget:
  - "Phase Annotation" -- folder-based annotation (mode="annotate")
  - "Review"           -- open any video + labels CSV, view and optionally edit
                          it, and save back (mode="review")
"""
from __future__ import annotations

from pathlib import Path

from PySide6 import QtCore, QtGui, QtWidgets
from PySide6.QtCore import Qt

from ..core import ANNOT_DIRNAME, LOG_DIRNAME
from ..library import Library
from ..paths import VIDEO_DIR, asset
from ..taxonomy import DEFAULT as DEFAULT_TAXONOMY
from .ui import UiMixin
from .storage import StorageMixin
from .playback import PlaybackMixin
from .editing import EditingMixin
from .labeling import LabelingMixin
from .review import ReviewMixin
from .exporting import ExportMixin


class Annotator(UiMixin, StorageMixin, PlaybackMixin, EditingMixin,
                LabelingMixin, ReviewMixin, ExportMixin, QtWidgets.QWidget):
    """One annotation canvas with its own independent state. Used standalone (tests)
    and as a tab inside MainWindow. `mode` picks which controls the canvas shows:
    'annotate' = folder videos + export; 'review' = open a video + CSV to view/edit."""

    # emitted with the path whenever this canvas writes (or removes) a labels CSV, so a
    # sibling canvas holding the same file can stay coherent instead of clobbering it
    csv_written = QtCore.Signal(str)

    def __init__(self, video_dir: Path = VIDEO_DIR, mode: str = "annotate", library=None):
        super().__init__()
        self.mode = mode
        # what is remembered ACROSS folders (registry + presets); one Library is shared by
        # both tabs of the windowed app, a standalone canvas (tests) gets an in-memory one
        self.library = library if library is not None else Library(None)
        # focusable so per-tab (WidgetWithChildrenShortcut) shortcuts fire only for the active tab
        self.setFocusPolicy(Qt.StrongFocus)

        self.video_dir = Path(video_dir)
        self.annot_dir = self.video_dir / ANNOT_DIRNAME   # overwritten by load_folder in annotate mode
        self.log_dir = self.video_dir / LOG_DIRNAME
        self._annot_custom = False   # annotations redirected away from <video folder>/annotations?
        self.videos: list[Path] = []
        self.cap = None
        self.nframes = 0
        self.fps = 30.0
        self.cur = 0
        self.segments: list[list] = []
        self.active_idx = 0
        self.pending = None
        self._loaded = False
        self.exported = False        # has the current video's CSV been exported since its last change?
        self.loaded_idx = -1         # index of the currently loaded video
        self.review_mode = False     # read-only QC playback (video + arbitrary CSV)
        self.review_editable = False # in review: has the user unlocked editing of the loaded labels?
        self.review_csv_path = None  # the labels file opened for review (Save target)
        self.review_video_path = None
        self.review_schema = None    # 'segments' | 'frames' | 'frames_multi' | 'unknown'
        self.review_frames_canonical = False  # frames file has the exact frame,time_s,label header?
        self.review_dirty = False    # unsaved edits made in editable review
        self._review_return_idx = -1 # combo index to restore if the user cancels leaving review
        self._review_prov = {}       # the reviewed CSV's original video_id/subject/side/annotator
        self._review_csv_stale = False  # the reviewed file was rewritten by the sibling tab after open
        self._annot_before_review = None  # session annotator initials to restore after review
        self._play_dir = 1           # playback direction: +1 forward, -1 reverse
        self._note_seg = None        # segment the Note field is bound to (edits it); None = staging next mark
        self._undo = None            # one-level snapshot: (segments, pending, description)
        # the label set in force: per annotations folder (<annot_dir>/taxonomy.json), the
        # built-in 13 when the folder has none. Per canvas, so the Review tab can show a
        # CSV under a different taxonomy than the Phase Annotation tab is using.
        self.tax = DEFAULT_TAXONOMY
        self._last_merge = {}        # Merge labels…: {label: target} remembered across videos
        self._review_beside_tax = None   # Review: the taxonomy.json beside the CSV, if any
        self._review_csv_tax = None      # Review: the taxonomy derived from the CSV's own labels
        self._build_ui()
        self._shortcuts()
        self.timer = QtCore.QTimer(self)
        self.timer.timeout.connect(self._tick)
        self._note_timer = QtCore.QTimer(self)   # debounced autosave while typing a phase's note
        self._note_timer.setSingleShot(True)
        self._note_timer.timeout.connect(self._save_segments)
        if self.mode == "annotate":
            self.load_folder(self.video_dir)     # the Review tab starts empty until a file is opened

    def shutdown(self):
        """Persist and release this canvas's resources (called per tab on app close)."""
        self._note_timer.stop()
        self._save_segments()          # in-memory notes already ride on their segments -> persisted here
        if self.cap is not None:
            self.cap.release()
            self.cap = None

    def closeEvent(self, ev):
        # Standalone use (e.g. tests close the canvas directly); MainWindow drives the tabs itself.
        if not self._confirm_leave_review():        # unsaved review edits -> let the user cancel
            ev.ignore()
            return
        self.shutdown()
        super().closeEvent(ev)


class MainWindow(QtWidgets.QMainWindow):
    """Tabbed shell: a Phase Annotation canvas and a Review canvas, each independent."""

    def __init__(self, video_dir: Path = VIDEO_DIR):
        super().__init__()
        self.setWindowTitle("CI Phase Annotator")
        if asset("logo.png").exists():
            self.setWindowIcon(QtGui.QIcon(str(asset("logo.png"))))
        # sized to fit the screen (macOS laptops are shorter); a little taller than the
        # single-window build to make room for the tab bar
        scr = QtGui.QGuiApplication.primaryScreen()
        avail = scr.availableGeometry() if scr else QtCore.QRect(0, 0, 1180, 800)
        self.resize(min(1180, avail.width()), min(800, avail.height()))
        self.move(avail.topLeft())

        self.tabs = QtWidgets.QTabWidget()
        # keyboard traversal must never park focus on the tab bar: with per-tab shortcuts
        # that would deaden Space/S/E and turn the arrow keys into tab switching
        self.tabs.tabBar().setFocusPolicy(Qt.NoFocus)
        lib = Library.default()             # shared: a preset saved on one tab is on the other
        self.annotate_tab = Annotator(video_dir, mode="annotate", library=lib)
        self.review_tab = Annotator(video_dir, mode="review", library=lib)
        self.tabs.addTab(self.annotate_tab, "Phase Annotation")
        self.tabs.addTab(self.review_tab, "Review")
        self.tabs.currentChanged.connect(self._on_tab_changed)
        self.setCentralWidget(self.tabs)
        # both tabs can hold the SAME annotations CSV (the review tab can open the video the
        # annotate tab has loaded); cross-wire their write notifications so neither ever
        # overwrites the other's save with a stale in-memory copy
        self.annotate_tab.csv_written.connect(self.review_tab._on_sibling_csv_written)
        self.review_tab.csv_written.connect(self.annotate_tab._on_sibling_csv_written)
        self.annotate_tab.setFocus()
        if lib.probe():                     # unwritable app-data folder: say so once, carry on
            self.annotate_tab.status.showMessage(lib.warning)

    def canvases(self):
        return [self.tabs.widget(i) for i in range(self.tabs.count())]

    def _on_tab_changed(self, _idx):
        active = self.tabs.currentWidget()
        for c in self.canvases():
            if c is not active:
                c._stop_play()          # don't decode two videos at once
        active.setFocus()               # route the keyboard shortcuts to the active tab

    def closeEvent(self, ev):
        for c in self.canvases():
            if not c._confirm_leave_review():   # a tab with unsaved review edits can veto the close
                ev.ignore()
                return
        for c in self.canvases():
            c.shutdown()
        super().closeEvent(ev)


__all__ = ["Annotator", "MainWindow"]
