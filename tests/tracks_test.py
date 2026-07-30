"""
Headless tests for the two-page timeline (Overview | Tracks).
Prints PASS/FAIL, exits non-zero on any failure.
"""
import os
import sys
import tempfile
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np
import cv2

ANNOT_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ANNOT_DIR))
os.chdir(ANNOT_DIR)

from PySide6 import QtWidgets, QtGui, QtCore  # noqa: E402
import app as ci  # noqa: E402
import core  # noqa: E402

# patch dialogs so nothing blocks offscreen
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

tmp = Path(tempfile.mkdtemp(prefix="ci_tracks_"))
vw = cv2.VideoWriter(str(tmp / "T_L_001.mp4"), cv2.VideoWriter_fourcc(*"mp4v"), 10.0, (64, 48))
for i in range(100):
    vw.write(np.full((48, 64, 3), i % 255, np.uint8))
vw.release()

qapp = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
w = ci.Annotator(video_dir=tmp)
GUT, ROW = ci.TrackTimeline.GUTTER, ci.TrackTimeline.ROW_H

# ---- default page + switching ----
check("default page is Overview", w.tl_stack.currentIndex() == 0 and w.view_overview_btn.isChecked())
check("stack height matches Overview const", w.tl_stack.height() == ci.Annotator.OVERVIEW_VIEW_H, str(w.tl_stack.height()))
w.view_tracks_btn.click()
check("click Tracks -> page 1", w.tl_stack.currentIndex() == 1)
check("stack height grows on Tracks", w.tl_stack.height() == ci.Annotator.TRACKS_VIEW_H, str(w.tl_stack.height()))
w.view_overview_btn.click()
check("back to Overview -> height restored", w.tl_stack.currentIndex() == 0 and w.tl_stack.height() == ci.Annotator.OVERVIEW_VIEW_H)
w.view_tracks_btn.click()

# ---- rows expand as phases are used (taxonomy order), shrink on delete ----
check("no rows before any marks", w.tracks.rows == [], str(w.tracks.rows))
w.exported = True
w.set_active_label(4)                                   # Electrode Insertion
w.seek(30); w.mark_start(); w.seek(60); w.mark_end()
w.set_active_label(0)                                   # Mastoidectomy
w.seek(0); w.mark_start(); w.seek(20); w.mark_end()
check("rows appear in taxonomy order", w.tracks.rows == ["Mastoidectomy", "Electrode Insertion"],
      str(w.tracks.rows))
check("min height = rows * ROW_H", w.tracks.minimumHeight() == 2 * ROW, str(w.tracks.minimumHeight()))
w.seek(10); w.delete_at_playhead()                      # remove the Mastoidectomy segment
check("row disappears with its last segment", w.tracks.rows == ["Electrode Insertion"], str(w.tracks.rows))

# ---- seek from the tracks page ----
w.tracks.resize(GUT + 300, 2 * ROW)
w.lock_chk.setChecked(True)                             # locked: click still seeks
seeks = []
w.tracks.seeked.connect(lambda f: seeks.append(f))
mouse(w.tracks, "press", GUT + 150); mouse(w.tracks, "release", GUT + 150)
check("click on tracks seeks (locked ok)", seeks == [50], str(seeks))
gutter_seeks = list(seeks)
mouse(w.tracks, "press", GUT - 30); mouse(w.tracks, "release", GUT - 30)
check("click in the name gutter does nothing", seeks == gutter_seeks, str(seeks))

# ---- drag-edit scoped to the row's phase ----
w.lock_chk.setChecked(False)
w.segments = [[10, 50, "Mastoidectomy", ""], [30, 80, "Electrode Insertion", ""]]
w.refresh(); w.tracks.resize(GUT + 300, 2 * ROW)
# rows: Mastoidectomy (row 0), Electrode Insertion (row 1). Drag E.I.'s RIGHT edge in row 1.
x_edge = GUT + int(81 / 100 * 300)                       # right edge of [30,80]
mouse(w.tracks, "press", x_edge, ROW + 11)
mouse(w.tracks, "move", GUT + int(90 / 100 * 300), ROW + 11)
mouse(w.tracks, "release", GUT + int(90 / 100 * 300), ROW + 11)
ei = [s for s in w.segments if s[2] == "Electrode Insertion"][0]
ma = [s for s in w.segments if s[2] == "Mastoidectomy"][0]
check("row-scoped drag edits ONLY that row's phase", ei[1] in (89, 90) and ma == [10, 50, "Mastoidectomy", ""],
      f"ei={ei} ma={ma}")
disk = core.load_segments(tmp / core.ANNOT_DIRNAME / "T_L_001.csv")
check("row drag auto-saved", any(s[2] == "Electrode Insertion" and s[1] == ei[1] for s in disk), str(disk))

# overlapping region: dragging in row 0 grabs Mastoidectomy even where E.I. overlaps
x_mid_ma = GUT + int(40 / 100 * 300)                     # inside both [10,50] and [30,80]
mouse(w.tracks, "press", x_mid_ma, 11)
mouse(w.tracks, "move", x_mid_ma + 30, 11)
mouse(w.tracks, "release", x_mid_ma + 30, 11)
ma2 = [s for s in w.segments if s[2] == "Mastoidectomy"][0]
check("overlap zone: row 0 drag moves Mastoidectomy only", ma2[0] > 10 and ma2[1] - ma2[0] == 40,
      f"ma={ma2}")

# ---- lock + review gate the tracks page too ----
w.lock_chk.setChecked(True)
before = [list(s) for s in w.segments]
mouse(w.tracks, "press", x_edge, ROW + 11); mouse(w.tracks, "move", x_edge - 40, ROW + 11); mouse(w.tracks, "release", x_edge - 40, ROW + 11)
check("locked: tracks drag does not edit", [list(s) for s in w.segments] == before)
w.lock_chk.setChecked(False)
pf = tmp / "r.csv"
pf.write_text("frame,label\n0,IDLE\n1,IDLE\n", encoding="utf-8")
w.open_review(tmp / "T_L_001.mp4", pf)
check("review: tracks not editable, rows from review CSV",
      w.tracks.editable is False and w.tracks.rows == ["IDLE"], str(w.tracks.rows))

# ---- overview page still intact after all this ----
w.view_overview_btn.click()
check("overview page still works", w.tl_stack.currentIndex() == 0 and w.timeline.segments == w.segments)

# ---- window height budget ----
mh = w.minimumSizeHint().height()
check("window min height stays laptop-friendly (<=760)", mh <= 760, str(mh))

# ---- review findings: mid-drag mutations + non-left buttons ----
def mouse_btn(w2, kind, x, y=11, btn=QtCore.Qt.LeftButton):
    et = {"press": QtCore.QEvent.Type.MouseButtonPress, "move": QtCore.QEvent.Type.MouseMove,
          "release": QtCore.QEvent.Type.MouseButtonRelease}[kind]
    buttons = btn if kind != "release" else QtCore.Qt.NoButton
    ev = QtGui.QMouseEvent(et, QtCore.QPointF(x, y), btn, buttons, QtCore.Qt.NoModifier)
    {"press": w2.mousePressEvent, "move": w2.mouseMoveEvent, "release": w2.mouseReleaseEvent}[kind](ev)

w.video_box.activated.emit(0)                        # leave review mode (same index -> use activated)
w.lock_chk.setChecked(False)
check("left review for drag-guard tests", (not w.review_mode) and w.tracks.editable is True,
      f"review={w.review_mode} editable={w.tracks.editable}")
edits = []
w.tracks.edited.connect(lambda *a: edits.append(a))

# F1a: list REPLACED mid-drag (as mark_end/merge does) -> drag abandoned, no crash, no edit
w.segments = [[10, 50, "Mastoidectomy", ""], [60, 90, "Electrode Insertion", ""]]
w.refresh(); w.tracks.resize(GUT + 300, 2 * ROW)
x_edge = GUT + int(91 / 100 * 300)                   # right edge of E.I. [60,90] in row 1
mouse_btn(w.tracks, "press", x_edge, ROW + 11)
mouse_btn(w.tracks, "move", x_edge - 20, ROW + 11)   # drag is live (seg mutating)
w.segments = [list(s) for s in w.segments]           # rebind: new list, new objects (mark_end-style)
w._set_tl_state()
edits.clear()
try:
    mouse_btn(w.tracks, "move", x_edge - 40, ROW + 11)
    mouse_btn(w.tracks, "release", x_edge - 40, ROW + 11)
    check("F1 rebind mid-drag: abandoned, no crash, no edit", edits == [], str(edits))
except Exception as e:
    check("F1 rebind mid-drag: abandoned, no crash, no edit", False, repr(e))

# F1b: earlier segment DELETED mid-drag (index shift) -> bounds/identity guard abandons
w.segments = [[10, 50, "Mastoidectomy", ""], [60, 90, "Electrode Insertion", ""]]
w.refresh(); w.tracks.resize(GUT + 300, 2 * ROW)
mouse_btn(w.tracks, "press", x_edge, ROW + 11)
mouse_btn(w.tracks, "move", x_edge - 20, ROW + 11)
w.segments.pop(0)                                    # in-place removal shifts indices
edits.clear()
try:
    mouse_btn(w.tracks, "move", x_edge - 40, ROW + 11)
    mouse_btn(w.tracks, "release", x_edge - 40, ROW + 11)
    check("F1 delete mid-drag: abandoned, no crash, no edit", edits == [], str(edits))
except Exception as e:
    check("F1 delete mid-drag: abandoned, no crash, no edit", False, repr(e))

# F1c: shortcut guard — S/E/Del are suppressed while a timeline drag is live
w.segments = [[10, 50, "Mastoidectomy", ""]]
w.refresh(); w.tracks.resize(GUT + 300, ROW)
mouse_btn(w.tracks, "press", GUT + 100, 11)          # press held (drag armed)
fired = []
w._fire_shortcut(lambda: fired.append("x"))
check("shortcuts suppressed during a live timeline press", fired == [], str(fired))
mouse_btn(w.tracks, "release", GUT + 100, 11)
w._fire_shortcut(lambda: fired.append("y"))
check("shortcuts fire again after release", fired == ["y"], str(fired))

# F2: right-click must neither clobber a live drag nor seek
w.segments = [[10, 50, "Mastoidectomy", ""]]
w.refresh(); w.tracks.resize(GUT + 300, ROW)
seeks2 = []
w.tracks.seeked.connect(lambda f: seeks2.append(f))
x_e = GUT + int(51 / 100 * 300)
mouse_btn(w.tracks, "press", x_e, 11)
mouse_btn(w.tracks, "move", x_e + 60, 11)            # drag live
mouse_btn(w.tracks, "press", x_e + 60, 11, QtCore.Qt.RightButton)    # stray right press
mouse_btn(w.tracks, "release", x_e + 60, 11, QtCore.Qt.RightButton)  # stray right release
edits.clear(); seeks2.clear()
mouse_btn(w.tracks, "release", x_e + 60, 11)         # finish the left drag
check("F2 right-click mid-drag: drag survives and commits", len(edits) == 1 and seeks2 == [],
      f"edits={edits} seeks={seeks2}")
seeks2.clear()
mouse_btn(w.tracks, "press", GUT + 200, 11, QtCore.Qt.RightButton)
mouse_btn(w.tracks, "release", GUT + 200, 11, QtCore.Qt.RightButton)
check("F2 pure right-click does not seek", seeks2 == [], str(seeks2))

# ---- relabel via right-click ----
from PySide6.QtCore import QPoint
from PySide6.QtGui import QContextMenuEvent

# app-level: _apply_relabel changes the phase, saves, logs, clears exported
w.segments = [[10, 50, "Mastoidectomy", ""], [60, 90, "Electrode Insertion", ""]]
w.refresh(); w.exported = True
w._apply_relabel(0, "Sizing")
check("relabel: label reassigned", w.segments[0][2] == "Sizing", str(w.segments))
check("relabel: exported cleared", w.exported is False)
disk = core.load_segments(tmp / core.ANNOT_DIRNAME / "T_L_001.csv")
check("relabel: saved to disk", any(s[2] == "Sizing" and s[0] == 10 for s in disk), str(disk))
logtxt = (tmp / core.LOG_DIRNAME / "T_L_001.log").read_text(encoding="utf-8")
check("relabel: logged", "relabel -> Mastoidectomy => Sizing  10-50" in logtxt)

# merge on relabel: neighbour becomes same label -> one span
w.segments = [[10, 50, "Mastoidectomy", ""], [51, 90, "Electrode Insertion", ""]]
w.refresh()
w._apply_relabel(1, "Mastoidectomy")
check("relabel: merges with touching same-label neighbour", w.segments == [[10, 90, "Mastoidectomy", ""]],
      str(w.segments))

# unknown label / same label -> no-op
before_rl = [list(s) for s in w.segments]
w._apply_relabel(0, "NotALabel"); w._apply_relabel(0, "Mastoidectomy")
check("relabel: same/unknown label is a no-op", [list(s) for s in w.segments] == before_rl)

# review mode blocks _relabel_segment before any menu opens
pf2 = tmp / "r2.csv"
pf2.write_text("frame,label\n0,IDLE\n1,IDLE\n", encoding="utf-8")
w.open_review(tmp / "T_L_001.mp4", pf2)
before_rl = [list(s) for s in w.segments]
w._relabel_segment(0, QPoint(0, 0))          # returns before opening the modal menu
check("relabel: blocked in review mode", [list(s) for s in w.segments] == before_rl)
w.video_box.activated.emit(0)                # leave review

# widget-level: contextMenuEvent emits the right index (disconnect the real slot first)
w.timeline.relabelRequested.disconnect()
w.tracks.relabelRequested.disconnect()
got = []
w.timeline.relabelRequested.connect(lambda i, p: got.append(("ov", i)))
w.tracks.relabelRequested.connect(lambda i, p: got.append(("tr", i)))
w.segments = [[10, 50, "Mastoidectomy", ""], [60, 90, "Electrode Insertion", ""]]
w.refresh()
w.timeline.resize(300, 46); w.tracks.resize(GUT + 300, 2 * ROW)
def ctx(widget, x, y=11):
    widget.contextMenuEvent(QContextMenuEvent(QContextMenuEvent.Reason.Mouse,
                                              QPoint(int(x), int(y)), QPoint(int(x), int(y))))
ctx(w.timeline, int(30 / 100 * 300))                      # overview: inside [10,50]
ctx(w.tracks, GUT + int(70 / 100 * 300), ROW + 11)        # tracks: E.I. row
ctx(w.tracks, GUT - 40, 11)                               # gutter -> no emit
check("right-click hit-testing (overview + tracks, gutter ignored)",
      got == [("ov", 0), ("tr", 1)], str(got))
# locked: right-click still emits (relabel is allowed under lock)
w.lock_chk.setChecked(True)
ctx(w.timeline, int(30 / 100 * 300))
check("right-click works while locked", got[-1] == ("ov", 0), str(got))
w.lock_chk.setChecked(False)

# ---- relabel strict hit-testing (no 6px edge tolerance; review finding) ----
w.timeline.relabelRequested.disconnect()
w.tracks.relabelRequested.disconnect()
got2 = []
w.timeline.relabelRequested.connect(lambda i, p: got2.append(("ov", i)))
w.tracks.relabelRequested.connect(lambda i, p: got2.append(("tr", i)))
# contiguous A|B: A=[10,50] Mastoidectomy, B=[51,90] Electrode Insertion; width 300 -> x=3*frame
w.segments = [[10, 50, "Mastoidectomy", ""], [51, 90, "Electrode Insertion", ""]]
w.refresh(); w.timeline.resize(300, 46)
def ctx2(widget, x, y=11):
    widget.contextMenuEvent(QContextMenuEvent(QContextMenuEvent.Reason.Mouse,
                                              QPoint(int(x), int(y)), QPoint(int(x), int(y))))
# right-click at the last pixels INSIDE A (frame ~49) must select A (idx 0), not B
got2.clear(); ctx2(w.timeline, w.timeline._x(49, 300) + 1)
check("strict right-click hits A near the A|B boundary (not B)", got2 == [("ov", 0)], str(got2))
# right-click on bare gray track well past the last segment -> no menu
got2.clear(); ctx2(w.timeline, w.timeline._x(95, 300))
check("strict right-click on bare track selects nothing", got2 == [], str(got2))
# right-click just a few px left of segment start (bare track) -> no menu (was captured by 6px band)
got2.clear(); ctx2(w.timeline, w.timeline._x(10, 300) - 4)
check("strict right-click just outside a start selects nothing", got2 == [], str(got2))
# right-click clearly inside B
got2.clear(); ctx2(w.timeline, w.timeline._x(70, 300))
check("strict right-click inside B selects B", got2 == [("ov", 1)], str(got2))

# menu is not leaked: children QMenu count stays flat across relabels
w.timeline.relabelRequested.disconnect(); w.tracks.relabelRequested.disconnect()
w.timeline.relabelRequested.connect(w._relabel_segment)
w.tracks.relabelRequested.connect(w._relabel_segment)
import gc
n0 = len(w.findChildren(QtWidgets.QMenu))
for _ in range(5):
    w.segments = [[10, 50, "Mastoidectomy", ""]]
    w._apply_relabel(0, "Sizing"); w._apply_relabel(0, "Mastoidectomy")   # apply path (menu path is modal)
gc.collect()
n1 = len(w.findChildren(QtWidgets.QMenu))
check("no QMenu accumulation from relabel apply path", n1 <= n0 + 1, f"n0={n0} n1={n1}")

print("\n" + "=" * 60)
n_fail = sum(1 for _, ok, _ in RESULTS if not ok)
print(f"{len(RESULTS) - n_fail}/{len(RESULTS)} checks passed")
sys.exit(1 if n_fail else 0)
