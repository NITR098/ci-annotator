"""CI Phase Annotator -- label cochlear-implant surgery phases on video."""
from .version import __version__, BUILD_DATE, version_label
from .widgets import Timeline, TrackTimeline, SegmentEditor
from .window import Annotator, MainWindow

__all__ = ["Annotator", "MainWindow", "Timeline", "TrackTimeline", "SegmentEditor",
           "__version__", "BUILD_DATE", "version_label"]
