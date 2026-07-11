"""The Annotator main window, assembled from focused functional mixins.

Every mixin operates on the shared Annotator instance (plain-object mixins, no
__init__ of their own), so behaviour is identical to the original single-class
implementation -- the split only organizes the methods by concern.
"""
from __future__ import annotations

from pathlib import Path

from PySide6 import QtCore, QtGui, QtWidgets

from ..paths import VIDEO_DIR, asset
from .ui import UiMixin
from .storage import StorageMixin
from .playback import PlaybackMixin
from .editing import EditingMixin
from .labeling import LabelingMixin
from .review import ReviewMixin
from .exporting import ExportMixin


class Annotator(UiMixin, StorageMixin, PlaybackMixin, EditingMixin,
                LabelingMixin, ReviewMixin, ExportMixin, QtWidgets.QMainWindow):
    def __init__(self, video_dir: Path = VIDEO_DIR):
        super().__init__()
        self.setWindowTitle("CI Phase Annotator")
        if asset("logo.png").exists():
            self.setWindowIcon(QtGui.QIcon(str(asset("logo.png"))))
        # open sized to fit the screen (macOS laptops are shorter than the default 760)
        scr = QtGui.QGuiApplication.primaryScreen()
        avail = scr.availableGeometry() if scr else QtCore.QRect(0, 0, 1180, 760)
        self.resize(min(1180, avail.width()), min(760, avail.height()))
        self.move(avail.topLeft())

        self.video_dir = Path(video_dir)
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
        self._annot_before_review = None  # session annotator initials to restore after review
        self._play_dir = 1           # playback direction: +1 forward, -1 reverse
        self._note_seg = None        # segment the Note field is bound to (edits it); None = staging next mark
        self._build_ui()
        self._shortcuts()
        self.timer = QtCore.QTimer(self)
        self.timer.timeout.connect(self._tick)
        self._note_timer = QtCore.QTimer(self)   # debounced autosave while typing a phase's note
        self._note_timer.setSingleShot(True)
        self._note_timer.timeout.connect(self._save_segments)
        self.load_folder(self.video_dir)

    def closeEvent(self, ev):
        if not self._confirm_leave_review():        # unsaved review edits -> let the user cancel the close
            ev.ignore()
            return
        self._note_timer.stop()
        self._save_segments()          # in-memory notes are already on their segments -> persisted here
        if self.cap is not None:
            self.cap.release()
        super().closeEvent(ev)

__all__ = ["Annotator"]
