"""
Headless tests for the three new features:
  1. drag-edit timeline regions
  2. overlap check (with Export anyway / Cancel dialog) before export
  3. QC phase banner + read-only review picker
Drives the real widgets offscreen. Prints PASS/FAIL, exits non-zero on any failure.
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

RESULTS = []
def check(name, cond, detail=""):
    RESULTS.append((name, bool(cond), detail))
    print(f"[{'PASS' if cond else 'FAIL'}] {name}" + (f"  -- {detail}" if detail else ""))

def make_video(path, nframes=100, w=64, h=48, fps=10.0):
    vw = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), fps, (w, h))
    for i in range(nframes):
        vw.write(np.full((h, w, 3), (i * 2) % 255, dtype=np.uint8))
    vw.release()

def new_folder(names, nframes=100):
    tmp = Path(tempfile.mkdtemp(prefix="ci_feat_"))
    for n in names:
        make_video(tmp / n, nframes=nframes)
    return tmp

# ---- patch QMessageBox so dialogs don't block; control the question() answer ----
_RealMB = QtWidgets.QMessageBox
_QCALLS = {"question": 0}
_RESP = [_RealMB.StandardButton.Yes]
class FakeMB:
    StandardButton = _RealMB.StandardButton
    @staticmethod
    def question(*a, **k):
        _QCALLS["question"] += 1
        return _RESP[0]
    @staticmethod
    def information(*a, **k):
        return None
    @staticmethod
    def warning(*a, **k):
        return None
ci.QtWidgets.QMessageBox = FakeMB

qapp = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)

# =================================================== 2. overlap detection (core, pure)
ov = core.detect_overlaps([[0, 15, "a", ""], [10, 20, "b", ""], [30, 40, "c", ""]])
check("detect_overlaps finds the one overlapping pair", len(ov) == 1 and ov[0][4:] == (10, 15), str(ov))
check("detect_overlaps: none when disjoint", core.detect_overlaps([[0, 5, "a", ""], [6, 9, "b", ""]]) == [])

# =================================================== 3a. load_labels_csv schemas (core, pure)
lf = new_folder(["L_L_001.mp4"])
seg_csv = lf / "seg.csv"
core.save_segments(seg_csv, [[3, 8, "insertion", "n"]], 10.0, video_id="L")
check("load_labels_csv reads segments schema", core.load_labels_csv(seg_csv) == [[3, 8, "insertion", "n"]],
      str(core.load_labels_csv(seg_csv)))
pf_csv = lf / "frames.csv"
pf_csv.write_text("frame,time_s,label\n0,0,\n1,0,mastoidectomy\n2,0,mastoidectomy\n3,0,\n4,0,insertion\n",
                  encoding="utf-8")
runs = core.load_labels_csv(pf_csv)
check("load_labels_csv groups per-frame runs",
      runs == [[1, 2, "mastoidectomy", ""], [4, 4, "insertion", ""]], str(runs))

# =================================================== 1. drag-edit resize right edge
fd = new_folder(["DR_L_001.mp4"], nframes=100)
win = ci.Annotator(video_dir=fd)                 # loads DR at idx 0, loaded_idx=0
win.lock_chk.setChecked(False)                   # drag tests need editing unlocked (lock is on by default)
win.segments = [[10, 50, "insertion", ""]]
win.nframes = 100
win.refresh()                                    # push segments+nframes into the timeline
win.timeline.resize(300, 48)                     # known geometry: x = frame/100*300 = 3*frame
def _mouse(widget, kind, x):
    et = {"press": QtCore.QEvent.Type.MouseButtonPress,
          "move": QtCore.QEvent.Type.MouseMove,
          "release": QtCore.QEvent.Type.MouseButtonRelease}[kind]
    btn = QtCore.Qt.LeftButton
    buttons = QtCore.Qt.LeftButton if kind != "release" else QtCore.Qt.NoButton
    ev = QtGui.QMouseEvent(et, QtCore.QPointF(x, 20), btn, buttons, QtCore.Qt.NoModifier)
    {"press": widget.mousePressEvent, "move": widget.mouseMoveEvent,
     "release": widget.mouseReleaseEvent}[kind](ev)
# right edge of [10,50] is at x = _x(51) = int(51/100*300) = 153; drag to frame 80 -> x=240
_mouse(win.timeline, "press", 153)
_mouse(win.timeline, "move", 240)
_mouse(win.timeline, "release", 240)
check("drag resize: in-memory end moved to ~80", win.segments[0][1] == 80, str(win.segments))
check("drag resize: start unchanged", win.segments[0][0] == 10, str(win.segments))
disk = core.load_segments(fd / core.ANNOT_DIRNAME / "DR_L_001.csv")
check("drag resize: change auto-saved to disk", disk == [[10, 80, "insertion", ""]], str(disk))
log_txt = (fd / core.LOG_DIRNAME / "DR_L_001.log").read_text(encoding="utf-8")
check("drag resize: logged", "drag edit -> insertion  10-50 => 10-80" in log_txt)

# drag the body (move), preserving length
win.segments = [[10, 30, "packing", ""]]; win.refresh(); win.timeline.resize(300, 48)
_mouse(win.timeline, "press", 60)     # inside body (frame 20 -> x=60)
_mouse(win.timeline, "move", 120)     # +20 frames
_mouse(win.timeline, "release", 120)
check("drag move: length preserved, shifted +20", win.segments[0] == [30, 50, "packing", ""], str(win.segments))

# =================================================== 2. overlap check gates export
fo = new_folder(["OV_L_001.mp4"], nframes=100)
wino = ci.Annotator(video_dir=fo)
exp_path = fo / core.ANNOT_DIRNAME / "OV_L_001_frames.csv"

# no overlap -> exports, no dialog (full coverage, so the 1.3.0 gap gate stays silent too)
_QCALLS["question"] = 0
wino.segments = [[0, 49, "insertion", ""], [50, 99, "packing", ""]]
r = wino.export_current()
check("no-overlap export writes file without a dialog", r is not None and exp_path.exists() and _QCALLS["question"] == 0,
      f"dialog_calls={_QCALLS['question']}")

# overlap + Cancel -> aborts, no file
exp_path.unlink(missing_ok=True)
_QCALLS["question"] = 0; _RESP[0] = FakeMB.StandardButton.Cancel
wino.segments = [[0, 15, "insertion", ""], [10, 25, "packing", ""]]
r = wino.export_current()
check("overlap + Cancel aborts export", r is None and not exp_path.exists() and _QCALLS["question"] == 1,
      f"ret={r} exists={exp_path.exists()} calls={_QCALLS['question']}")

# overlap + Yes -> exports (again fully covered: exactly ONE dialog, the overlap one)
_QCALLS["question"] = 0; _RESP[0] = FakeMB.StandardButton.Yes
wino.segments = [[0, 60, "insertion", ""], [55, 99, "packing", ""]]
r = wino.export_current()
check("overlap + Yes exports anyway", r is not None and exp_path.exists() and _QCALLS["question"] == 1,
      f"ret={r} calls={_QCALLS['question']}")
lt = (fo / core.LOG_DIRNAME / "OV_L_001.log").read_text(encoding="utf-8")
check("overlap report written to log", "overlap check:" in lt and "insertion ∩ packing" in lt)

# =================================================== 3b. banner
fb = new_folder(["BN_L_001.mp4"], nframes=100)
winb = ci.Annotator(video_dir=fb)
winb.segments = [[5, 10, "insertion", ""], [20, 30, "packing", ""]]
check("_phase_at inside a segment", winb._phase_at(7) == "insertion", winb._phase_at(7))
check("_phase_at in a gap is empty", winb._phase_at(15) == "")
winb.cur = 25; winb._update_banner()   # isHidden() reflects explicit show/hide (window not shown offscreen)
check("banner shows the active phase", (not winb.banner.isHidden()) and "packing" in winb.banner.text(), winb.banner.text())
winb.cur = 15; winb._update_banner()
check("banner shows unlabeled in a gap", (not winb.banner.isHidden()) and "unlabeled" in winb.banner.text(), winb.banner.text())
winb.banner_chk.setChecked(False); winb._update_banner()
check("banner hidden when toggle off", winb.banner.isHidden())

# =================================================== 3c. review mode (read-only)
fr = new_folder(["RV_L_001.mp4"], nframes=100)
winr = ci.Annotator(video_dir=fr)
winr.lock_chk.setChecked(False)                  # so timeline.editable is True again after leaving review
pf = fr / "review_frames.csv"
pf.write_text("frame,time_s,label\n0,0,\n1,0,insertion\n2,0,insertion\n3,0,\n", encoding="utf-8")
winr.open_review(fr / "RV_L_001.mp4", pf)
check("review: segments loaded from per-frame CSV", winr.segments == [[1, 2, "insertion", ""]], str(winr.segments))
check("review: review_mode on", winr.review_mode is True)
check("review: editing disabled", (not winr.label_btns[0].isEnabled()) and (not winr.export_btn.isEnabled())
      and (winr.timeline.editable is False))
# a save attempt must not write anything (loaded_idx=-1 + review guard)
before = set((fr / core.ANNOT_DIRNAME).glob("*.csv")) if (fr / core.ANNOT_DIRNAME).exists() else set()
winr._save_segments()
after = set((fr / core.ANNOT_DIRNAME).glob("*.csv")) if (fr / core.ANNOT_DIRNAME).exists() else set()
check("review: _save_segments is a no-op", before == after, f"{before} vs {after}")
# re-selecting the same folder video (via activated) exits review and re-enables editing
winr.video_box.activated.emit(0)
check("review: re-selecting the folder video exits review", (not winr.review_mode)
      and winr.label_btns[0].isEnabled() and winr.timeline.editable is True
      and "[REVIEW]" not in winr.name_lbl.text(), winr.name_lbl.text())

# =================================================== review-findings fixes
# F5: per-frame grouping breaks a run on a frame gap (no fabricated labels)
pf_gap = lf / "gap.csv"
pf_gap.write_text("frame,label\n10,insertion\n11,insertion\n12,insertion\n20,insertion\n21,insertion\n",
                  encoding="utf-8")
check("F5 load_labels_csv breaks a run on a frame gap",
      core.load_labels_csv(pf_gap) == [[10, 12, "insertion", ""], [20, 21, "insertion", ""]],
      str(core.load_labels_csv(pf_gap)))

# F3 / F2: click and sub-threshold jitter over a segment seek instead of editing
fc = new_folder(["CL_L_001.mp4"], nframes=100)
winc = ci.Annotator(video_dir=fc)
winc.lock_chk.setChecked(False)                  # drag/clamp tests need editing unlocked
seeks = []
winc.timeline.seeked.connect(lambda f: seeks.append(f))
winc.segments = [[10, 60, "insertion", ""]]; winc.refresh(); winc.timeline.resize(300, 48)
_mouse(winc.timeline, "press", 90); _mouse(winc.timeline, "release", 90)          # plain click, no move
check("F3 click on a segment body seeks (does not edit)",
      bool(seeks) and winc.segments == [[10, 60, "insertion", ""]], f"seeks={seeks} segs={winc.segments}")
seeks.clear()
_mouse(winc.timeline, "press", 90); _mouse(winc.timeline, "move", 92); _mouse(winc.timeline, "release", 92)  # 2px
check("F2 sub-threshold jitter does not edit a segment",
      bool(seeks) and winc.segments == [[10, 60, "insertion", ""]], f"seeks={seeks} segs={winc.segments}")

# F8: moving an over-long loaded segment clamps its end to <= nframes-1
winc.segments = [[10, 850, "insertion", ""]]; winc.nframes = 100; winc.refresh(); winc.timeline.resize(300, 48)
_mouse(winc.timeline, "press", 100); _mouse(winc.timeline, "move", 200); _mouse(winc.timeline, "release", 200)
check("F8 move clamps an over-long segment end to <= nframes-1", winc.segments[0][1] <= 99, str(winc.segments))

# F1: digit hotkeys are ignored in review mode
fr1 = new_folder(["R1_L_001.mp4"], nframes=100)
winr1 = ci.Annotator(video_dir=fr1)
pf1 = fr1 / "r1.csv"; pf1.write_text("frame,label\n0,insertion\n1,insertion\n", encoding="utf-8")
winr1.open_review(fr1 / "R1_L_001.mp4", pf1)
winr1.set_active_label(3)
check("F1 set_active_label ignored in review mode", winr1.active_idx == 0, str(winr1.active_idx))

# F6: all-videos overlap report goes to folder _export.log, not a per-video log
fa = new_folder(["AA_L_001.mp4", "BB_L_001.mp4"], nframes=100)
wina = ci.Annotator(video_dir=fa)                     # loads AA (no overlaps)
core.save_segments(fa / core.ANNOT_DIRNAME / "BB_L_001.csv",
                   [[0, 20, "insertion", ""], [10, 30, "packing", ""]], 10.0, video_id="BB")
wina.segments = []
_RESP[0] = FakeMB.StandardButton.Yes
wina.export_all()
exp_log = fa / core.LOG_DIRNAME / "_export.log"
exp_txt = exp_log.read_text(encoding="utf-8") if exp_log.exists() else ""
check("F6 all-videos overlap report -> folder _export.log",
      exp_log.exists() and "overlap check (all videos)" in exp_txt and "BB_L_001.mp4" in exp_txt, exp_txt[-160:])
aa_log = fa / core.LOG_DIRNAME / "AA_L_001.log"
aa_txt = aa_log.read_text(encoding="utf-8") if aa_log.exists() else ""
check("F6 per-video log not polluted with other videos' overlaps",
      "overlap check (all videos)" not in aa_txt and "insertion ∩ packing" not in aa_txt)

# =================================================== summary
print("\n" + "=" * 60)
n_fail = sum(1 for _, ok, _ in RESULTS if not ok)
print(f"{len(RESULTS) - n_fail}/{len(RESULTS)} checks passed")
sys.exit(1 if n_fail else 0)
