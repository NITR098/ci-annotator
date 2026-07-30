"""
Headless tests for magnetic snap-to-adjacency + the clean-contact cue.
Prints PASS/FAIL, exits non-zero on any failure.
"""
import os
import sys
import tempfile
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("PYTHONIOENCODING", "utf-8")

import numpy as np
import cv2

ANNOT_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ANNOT_DIR))
os.chdir(ANNOT_DIR)

from PySide6 import QtWidgets, QtGui, QtCore  # noqa: E402
import app as ci  # noqa: E402
import core  # noqa: E402

_MB = QtWidgets.QMessageBox
class FakeMB:
    StandardButton = _MB.StandardButton
    @staticmethod
    def question(*a, **k): return _MB.StandardButton.Yes
    @staticmethod
    def information(*a, **k): return None
    @staticmethod
    def warning(*a, **k): return None
ci.QtWidgets.QMessageBox = FakeMB

RESULTS = []
def check(name, cond, detail=""):
    RESULTS.append((name, bool(cond), detail))
    print(f"[{'PASS' if cond else 'FAIL'}] {name}" + (f"  -- {detail}" if detail else ""))

def mouse(w, kind, x, y=11):
    et = {"press": QtCore.QEvent.Type.MouseButtonPress, "move": QtCore.QEvent.Type.MouseMove,
          "release": QtCore.QEvent.Type.MouseButtonRelease}[kind]
    btn = QtCore.Qt.LeftButton
    buttons = btn if kind != "release" else QtCore.Qt.NoButton
    ev = QtGui.QMouseEvent(et, QtCore.QPointF(x, y), btn, buttons, QtCore.Qt.NoModifier)
    {"press": w.mousePressEvent, "move": w.mouseMoveEvent, "release": w.mouseReleaseEvent}[kind](ev)

tmp = Path(tempfile.mkdtemp(prefix="ci_snap_"))
vw = cv2.VideoWriter(str(tmp / "S_L_001.mp4"), cv2.VideoWriter_fourcc(*"mp4v"), 10.0, (64, 48))
for i in range(300):
    vw.write(np.full((48, 64, 3), i % 255, np.uint8))
vw.release()

qapp = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
w = ci.Annotator(video_dir=tmp)
L0, L1 = core.LABEL_NAMES[0], core.LABEL_NAMES[1]

# ---- Overview: width 300, nframes 300 => _x(f, 300) == f (1 px per frame) ----
tl = w.timeline
tl.nframes = 300
tl.resize(300, 46)
tl.editable = True
check("test geometry: _x(f,300)==f", tl._x(100, 300) == 100 and tl._x(51, 300) == 51)

# right edge snaps to exact adjacency when within SNAP_PX
tl.segments = [[10, 50, L0, ""], [100, 150, L1, ""]]
tl.segments[0][1] = 94                       # raw drag: end at 94 -> right seam 95, target 100, dist 5<=6
tl._apply_snap(0, "R")
check("right edge snaps to clean touch (end -> 99)", tl.segments[0][1] == 99, str(tl.segments[0]))
check("contact seam recorded at neighbour start", tl._find_contacts(0) == [tl._x(100, 300)],
      str(tl._find_contacts(0)))
check("snapped touch is NOT an overlap", core.detect_overlaps(tl.segments) == [])

# too far -> no snap, no contact
tl.segments = [[10, 50, L0, ""], [100, 150, L1, ""]]
tl.segments[0][1] = 80                        # seam 81, dist 19 > 6
tl._apply_snap(0, "R")
check("far edge does not snap", tl.segments[0][1] == 80, str(tl.segments[0]))
check("no contact when not adjacent", tl._find_contacts(0) == [])

# left edge snaps to sit just after a neighbour's end
tl.segments = [[10, 50, L0, ""], [100, 150, L1, ""]]
tl.segments[1][0] = 54                        # ds 54, neighbour right seam 51, dist 3 -> snap to 51
tl._apply_snap(1, "L")
check("left edge snaps to clean touch (start -> 51)", tl.segments[1][0] == 51, str(tl.segments[1]))
check("contact recorded for the left snap", tl._find_contacts(1) == [tl._x(51, 300)])

# body-move snaps while preserving length
tl.segments = [[55, 95, L0, ""], [100, 150, L1, ""]]   # len 40; right seam 96 near 100 (dist 4)
tl._apply_snap(0, "move")
check("move-mode snaps the span to adjacency (end -> 99)", tl.segments[0][1] == 99, str(tl.segments[0]))
check("move-mode preserves the span length", tl.segments[0][1] - tl.segments[0][0] == 40, str(tl.segments[0]))
check("move-mode records the contact", tl._find_contacts(0) == [tl._x(100, 300)])

# snapping is label-agnostic (same-label touch is also non-destructive; merges on release)
tl.segments = [[10, 50, L0, ""], [100, 150, L0, ""]]
tl.segments[0][1] = 96
tl._apply_snap(0, "R")
check("snap works regardless of label", tl.segments[0][1] == 99, str(tl.segments[0]))

# single segment: nothing to snap to, no crash, no contact
tl.segments = [[10, 50, L0, ""]]
tl.segments[0][1] = 45
tl._apply_snap(0, "R")
check("no snap with a single segment", tl.segments[0][1] == 45)
check("no contact with a single segment", tl._find_contacts(0) == [])

# guard: right-edge snap never inverts the span past its own start
tl.segments = [[40, 60, L0, ""], [5, 20, L1, ""]]   # neighbour start 5 -> target end 4 < own start 40
tl.segments[0][1] = 44
tl._apply_snap(0, "R")
check("R-snap refuses to cross the span's own start", tl.segments[0][1] == 44, str(tl.segments[0]))

L2 = "IDLE"   # a third, different label
# ---- review fix 1: cue is suppressed while the span cross-phase-overlaps a neighbour ----
# dragged L0=[200,260] touches N1(L1)=[100,199] at seam 200 BUT overlaps N3(IDLE)=[240,300] on 240-260
tl.segments = [[200, 260, L0, ""], [100, 199, L1, ""], [240, 300, L2, ""]]
check("cue suppressed when span overlaps a different phase", tl._find_contacts(0) == [],
      str(tl._find_contacts(0)))
check("(sanity) that position really is a cross-phase overlap",
      len(core.detect_overlaps(tl.segments)) >= 1)
# same setup but N3 is the SAME label as the dragged span -> overlap merges harmlessly -> cue stays
tl.segments = [[200, 260, L0, ""], [100, 199, L1, ""], [240, 300, L0, ""]]
check("cue NOT suppressed by a same-label overlap (merges, no overwrite)",
      tl._find_contacts(0) == [tl._x(200, 300)], str(tl._find_contacts(0)))
# clean touch on both sides (fills a gap exactly) -> both seams shown, nothing suppressed
tl.segments = [[51, 99, L0, ""], [10, 50, L1, ""], [100, 150, L2, ""]]
check("both-sided clean touch shows both seams",
      sorted(tl._find_contacts(0)) == sorted([tl._x(51, 300), tl._x(100, 300)]),
      str(tl._find_contacts(0)))

# ---- end-to-end drag through the event handlers: cue appears, then clears on release ----
w.segments = [[10, 50, L0, ""], [100, 150, L1, ""]]
w.nframes = 300
w._set_tl_state()                              # tl.segments becomes the shared w.segments
tl.resize(300, 46)
tl.editable = True
try:
    w.timeline.edited.disconnect()             # avoid the app slot re-sorting mid-test
except Exception:
    pass
got = []
w.timeline.edited.connect(lambda *a: got.append(a))
mouse(tl, "press", tl._x(51, 300))             # grab seg0's right edge (seam at 51)
mouse(tl, "move", 96)                           # drag near neighbour start (100)
check("drag snaps the edge to a clean touch (end -> 99)", w.segments[0][1] == 99, str(w.segments[0]))
check("contact cue is live during the touching drag", tl._contacts == [tl._x(100, 300)], str(tl._contacts))
mouse(tl, "release", 96)
check("release clears the contact cue", tl._contacts == [])
check("edit committed the snapped value", got and got[-1][4] == 99, str(got))

# ---- review fix 2: a no-op drag (span snaps back to origin) still repaints to clear the cue ----
w.segments = [[10, 20, L0, ""], [21, 40, L1, ""]]     # already clean-adjacent
w._set_tl_state()
tl.resize(300, 46); tl.editable = True
try:
    w.timeline.edited.disconnect()
except Exception:
    pass
updates = {"n": 0}
_real_update = tl.update
tl.update = lambda *a, **k: updates.__setitem__("n", updates["n"] + 1)
mouse(tl, "press", tl._x(21, 300))                    # grab the boundary at frame 21
mouse(tl, "move", tl._x(21, 300) + 4)                 # nudge > DRAG_THRESH; snap pins it back (no net change)
check("no-op drag paints the cue during the nudge", tl._contacts == [tl._x(21, 300)], str(tl._contacts))
updates["n"] = 0
mouse(tl, "release", tl._x(21, 300) + 4)
tl.update = _real_update
check("no-op release repaints to clear the stale cue (update called)", updates["n"] >= 1, str(updates["n"]))
check("no-op release cleared the contacts", tl._contacts == [])

# a plain click (no drag) never shows a cue
w.segments = [[10, 50, L0, ""], [100, 150, L1, ""]]
w._set_tl_state()
mouse(tl, "press", 200)
mouse(tl, "release", 200)
check("plain click leaves no contact cue", tl._contacts == [])

# ---- Tracks view uses the same logic with the gutter offset ----
tr = w.tracks
GUT = ci.TrackTimeline.GUTTER
tr.nframes = 300
tr.resize(GUT + 300, 100)                       # track width 300 => _x(f) == GUT + f
tr.editable = True
check("tracks geometry: _x(f) == GUTTER + f", tr._x(100) == GUT + 100)
tr.segments = [[10, 50, L0, ""], [100, 150, L1, ""]]
tr.segments[0][1] = 95
tr._apply_snap(0, "R")
check("tracks right edge snaps to adjacency", tr.segments[0][1] == 99, str(tr.segments[0]))
check("tracks contact seam recorded (gutter-offset)", tr._find_contacts(0) == [tr._x(100)],
      str(tr._find_contacts(0)))

print("\n" + "=" * 60)
n_fail = sum(1 for _, ok, _ in RESULTS if not ok)
print(f"{len(RESULTS)} checks, {n_fail} failed")
sys.exit(1 if n_fail else 0)
