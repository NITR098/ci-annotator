"""
Headless regression test for the CI Phase Annotator bug fixes.
Drives the real Annotator widget (offscreen) against synthetic videos and asserts
each fix. Prints PASS/FAIL per case and exits non-zero on any failure.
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

from PySide6 import QtWidgets  # noqa: E402
import app as ci  # noqa: E402
import core  # noqa: E402

# Answer every dialog instead of blocking offscreen (the 1.3.0 coverage gate asks
# on exports of incompletely labeled videos — which these fixtures all are).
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

def make_video(path, nframes=30, w=64, h=48, fps=10.0):
    vw = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), fps, (w, h))
    for i in range(nframes):
        vw.write(np.full((h, w, 3), (i * 5) % 255, dtype=np.uint8))
    vw.release()

def new_folder(names):
    tmp = Path(tempfile.mkdtemp(prefix="ci_reg_"))
    for n in names:
        make_video(tmp / n)
    return tmp

qapp = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)

# ---------------------------------------------------------------- unit: _safe_fps (#4)
check("_safe_fps(NaN) -> 30", ci._safe_fps(float("nan")) == 30.0)
check("_safe_fps(0.0) -> 30", ci._safe_fps(0.0) == 30.0)
check("_safe_fps(inf) -> 30", ci._safe_fps(float("inf")) == 30.0)
check("_safe_fps(29.97) kept", abs(ci._safe_fps(29.97) - 29.97) < 1e-6)

# ---------------------------------------------------------------- unit: malformed CSV (#6)
tmpf = new_folder(["A_L_001.mp4"])
bad = tmpf / core.ANNOT_DIRNAME / "A_L_001.csv"
bad.parent.mkdir(parents=True, exist_ok=True)
bad.write_text("video_id,phase,start_frame,end_frame,notes\n"
               "A,insertion,,,badrow\n"                       # empty start/end -> ValueError
               "A,packing,5,9,ok\n"                            # good row
               "A,junk,notanint,10,x\n", encoding="utf-8")    # non-numeric -> ValueError
try:
    segs = core.load_segments(bad)
    check("load_segments skips malformed rows, keeps good", segs == [[5, 9, "packing", "ok"]], str(segs))
except Exception as e:
    check("load_segments skips malformed rows, keeps good", False, f"raised {e!r}")

# ---------------------------------------------------------------- unit: utf-8 round-trip (#3)
uf = new_folder(["U_R_001.mp4"])
upath = uf / core.ANNOT_DIRNAME / "U_R_001.csv"
core.save_segments(upath, [[0, 5, "insertion", "résumé café — naïve"]], 10.0, video_id="U")
back = core.load_segments(upath)
check("utf-8 note round-trips", back and back[0][3] == "résumé café — naïve", str(back))

# ---------------------------------------------------------------- BUG A: switch no longer corrupts (#1)
f = new_folder(["V0_L_001.mp4", "V1_R_001.mp4"])
win = ci.Annotator(video_dir=f)
win.set_active_label(0)
win.seek(3); win.mark_start(); win.seek(12); win.mark_end()
win.export_current()
v0_csv = f / core.ANNOT_DIRNAME / "V0_L_001.csv"
v1_csv = f / core.ANNOT_DIRNAME / "V1_R_001.csv"
win.video_box.setCurrentIndex(1)   # switch
check("switch: V1 annot NOT created from V0 data", not v1_csv.exists(),
      f"v1 exists={v1_csv.exists()}")
check("switch: in-memory segments for V1 are empty", win.segments == [], str(win.segments))
check("switch: V0 CSV still holds V0 segment", core.load_segments(v0_csv) == [[3, 12, core.LABEL_NAMES[0], ""]],
      str(core.load_segments(v0_csv)))

# ---------------------------------------------------------------- BUG: empty open leaves no file (#9)
f2 = new_folder(["E0_L_001.mp4", "E1_R_001.mp4"])
win2 = ci.Annotator(video_dir=f2)     # loads E0, no annotations
win2.video_box.setCurrentIndex(1)     # leave E0 without annotating
e0_csv = f2 / core.ANNOT_DIRNAME / "E0_L_001.csv"
check("empty video leaves no header-only CSV", not e0_csv.exists(), f"exists={e0_csv.exists()}")

# ---------------------------------------------------------------- delete-all removes CSV (#12)
f3 = new_folder(["D_L_001.mp4"])
win3 = ci.Annotator(video_dir=f3)
win3.set_active_label(1); win3.seek(2); win3.mark_start(); win3.seek(8); win3.mark_end()
d_csv = f3 / core.ANNOT_DIRNAME / "D_L_001.csv"
check("after mark, CSV exists", d_csv.exists())
win3.seek(5); win3.delete_at_playhead()
check("after delete-all, CSV removed (honest counter)", not d_csv.exists(), f"exists={d_csv.exists()}")

# ---------------------------------------------------------------- overlap stats <=100% (#11)
win3.segments = [[0, 19, "mastoidectomy", ""], [10, 29, "insertion", ""]]
win3.nframes = 30
win3.refresh()
txt = win3.stats.toPlainText().splitlines()[0]
check("overlap stats show unique coverage <=100%", txt.startswith("labeled: 30/30") and "133" not in txt, txt)

# ---------------------------------------------------------------- save targets loaded, not combo (#1/#7)
fS = new_folder(["S0_L_001.mp4", "S1_R_001.mp4"])
winS = ci.Annotator(video_dir=fS)       # loaded_idx=0
winS.segments = [[1, 4, "packing", ""]]
winS.video_box.blockSignals(True); winS.video_box.setCurrentIndex(1); winS.video_box.blockSignals(False)
winS._save_segments()                    # combo says 1, loaded_idx says 0
s0 = fS / core.ANNOT_DIRNAME / "S0_L_001.csv"
s1 = fS / core.ANNOT_DIRNAME / "S1_R_001.csv"
check("save writes to loaded video (S0), not combo (S1)", s0.exists() and not s1.exists(),
      f"s0={s0.exists()} s1={s1.exists()}")

# ---------------------------------------------------------------- decode failure gates position (#5/#10)
fF = new_folder(["F_L_001.mp4"])
winF = ci.Annotator(video_dir=fF)
winF.seek(5)
before = winF.cur
class _FailCap:                          # cv2.VideoCapture.read is read-only, so stub the cap
    def set(self, *a): pass
    def read(self): return (False, None)
winF.cap = _FailCap()
ok = winF.show_frame(20)
check("show_frame returns False on decode failure", ok is False)
check("cur unchanged on decode failure (no mislabel)", winF.cur == before, f"cur={winF.cur} before={before}")

# ---------------------------------------------------------------- shortcut focus guard (#2)
fG = new_folder(["G_L_001.mp4"])
winG = ci.Annotator(video_dir=fG)
fired = []
winG.focusWidget = lambda: winG.note_edit           # pretend a QLineEdit has focus
winG._fire_shortcut(lambda: fired.append("x"))
check("shortcut suppressed while QLineEdit focused", fired == [], str(fired))
winG.focusWidget = lambda: winG.b_play              # a non-lineedit widget
winG._fire_shortcut(lambda: fired.append("y"))
check("shortcut fires when a non-lineedit has focus", fired == ["y"], str(fired))

# ---------------------------------------------------------------- load_folder reset, no spurious guard (#8)
fA = new_folder(["A0_L_001.mp4", "A1_R_001.mp4", "A2_R_001.mp4", "A3_R_001.mp4"])
winL = ci.Annotator(video_dir=fA)
winL.video_box.setCurrentIndex(3)                    # loaded_idx=3
winL.set_active_label(0); winL.seek(2); winL.mark_start(); winL.seek(7); winL.mark_end()  # unexported
fB = new_folder(["B0_L_001.mp4"])                    # smaller new folder
try:
    winL.load_folder(fB)                             # must not raise / get stuck
    loaded_ok = (winL.loaded_idx == 0 and winL.current_path().name == "B0_L_001.mp4"
                 and winL.segments == [])
    check("load_folder into smaller folder loads new video cleanly", loaded_ok,
          f"loaded_idx={winL.loaded_idx} name={winL.current_path().name if winL.current_path() else None} segs={winL.segments}")
except Exception as e:
    check("load_folder into smaller folder loads new video cleanly", False, f"raised {e!r}")
# and the old folder's video 3 got flushed with its real data
a3 = fA / core.ANNOT_DIRNAME / "A3_R_001.csv"
check("old folder video-3 annotations flushed on folder change", core.load_segments(a3) == [[2, 7, core.LABEL_NAMES[0], ""]],
      str(core.load_segments(a3)))

# ---------------------------------------------------------------- summary
print("\n" + "=" * 60)
n_fail = sum(1 for _, ok, _ in RESULTS if not ok)
print(f"{len(RESULTS) - n_fail}/{len(RESULTS)} checks passed")
sys.exit(1 if n_fail else 0)
