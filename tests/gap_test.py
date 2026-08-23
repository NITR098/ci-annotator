"""
Headless tests for v1.3.0 frame-coverage integrity:
  * find_gaps (pure)
  * the coverage stat that cannot round up to 100%
  * the gap jump (G)
  * the export gate on unlabeled frames
  * fps shown at full precision
Prints PASS/FAIL, exits non-zero on any failure.
"""
import os, sys, tempfile
from pathlib import Path
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("PYTHONIOENCODING", "utf-8")
import numpy as np, cv2
AD = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(AD)); os.chdir(AD)
from PySide6 import QtWidgets
import app as ci, core

_MB = QtWidgets.QMessageBox
ANSWER = {"value": _MB.StandardButton.Yes}
ASKED = []
class FakeMB:
    StandardButton = _MB.StandardButton
    @staticmethod
    def question(parent, title, text, *a, **k):
        ASKED.append((title, text))
        return ANSWER["value"]
    @staticmethod
    def information(*a, **k): return None
    @staticmethod
    def warning(*a, **k): return None
ci.QtWidgets.QMessageBox = FakeMB
import annotator.window.exporting as _exp
_exp.QtWidgets.QMessageBox = FakeMB

RESULTS = []
def check(name, cond, detail=""):
    RESULTS.append((name, bool(cond), detail))
    print(f"[{'PASS' if cond else 'FAIL'}] {name}" + (f"  -- {detail}" if detail else ""))

# ---------- find_gaps (pure) ----------
L0, L1 = core.LABEL_NAMES[0], core.LABEL_NAMES[1]
check("find_gaps: empty segments -> one full-range gap",
      core.find_gaps([], 10) == [(0, 9)])
check("find_gaps: full coverage -> no gaps",
      core.find_gaps([[0, 9, L0, ""]], 10) == [])
check("find_gaps: head, middle, tail",
      core.find_gaps([[2, 3, L0, ""], [6, 7, L1, ""]], 10) == [(0, 1), (4, 5), (8, 9)])
check("find_gaps: single missing final frame (the classic step-size tail)",
      core.find_gaps([[0, 8, L0, ""]], 10) == [(9, 9)])
check("find_gaps: zero frames -> no gaps", core.find_gaps([], 0) == [])
check("find_gaps: overlapping segments still cover",
      core.find_gaps([[0, 6, L0, ""], [4, 9, L1, ""]], 10) == [])

tmp = Path(tempfile.mkdtemp(prefix="ci_gap_"))
vw = cv2.VideoWriter(str(tmp / "G_L_001.mp4"), cv2.VideoWriter_fourcc(*"mp4v"), 10.0, (64, 48))
for i in range(300):
    vw.write(np.full((48, 64, 3), i % 255, np.uint8))
vw.release()

qapp = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
w = ci.Annotator(video_dir=tmp)
w.exported = True

# ---------- the coverage stat ----------
w.segments = [[0, 298, L0, ""]]           # 299 of 300 labeled: the case that printed 100.0%
w.refresh()
stats = w.stats.toPlainText().splitlines()[0]
check("299/300 does NOT display as 100%", "100" not in stats, stats)
check("shortfall is stated as a count", "1 frame unlabeled" in stats, stats)
w.segments = [[0, 299, L0, ""]]
w.refresh()
stats = w.stats.toPlainText().splitlines()[0]
check("full coverage says complete", "complete" in stats, stats)
w.segments = []
w.refresh()
stats = w.stats.toPlainText().splitlines()[0]
check("nothing labeled: full count reported", "300 frames unlabeled" in stats, stats)

# ---------- the gap jump (G) ----------
w.segments = [[0, 99, L0, ""], [200, 299, L1, ""]]
w._set_tl_state()
w.seek(0)
w.jump_to_gap()
check("jumps to the first gap after the playhead", w.cur == 100, str(w.cur))
check("status names the gap range", "100-199" in w.status.currentMessage(),
      w.status.currentMessage())
w.seek(250)
w.jump_to_gap()
check("wraps to the first gap when none lies ahead", w.cur == 100, str(w.cur))
w.seek(150)                                # playhead already inside the gap
w.jump_to_gap()
check("inside a gap: stays put (no jump backwards)", w.cur == 150, str(w.cur))
w.segments = [[0, 299, L0, ""]]
w._set_tl_state()
w.seek(42)
w.jump_to_gap()
check("complete video: no jump", w.cur == 42, str(w.cur))
check("complete video: says so", "complete" in w.status.currentMessage(),
      w.status.currentMessage())
w.segments = [[0, 298, L0, ""]]
w._set_tl_state()
w.timer.start(50)
w.jump_to_gap()
check("gap jump stops playback", not w.timer.isActive())
check("lands on the missing final frame", w.cur == 299, str(w.cur))

# ---------- the export gate ----------
w.segments = [[0, 199, L0, ""]]           # 100-frame tail unlabeled
w._set_tl_state()
ASKED.clear()
ANSWER["value"] = _MB.StandardButton.Cancel
out = w.export_current()
check("gaps + Cancel -> export blocked", out is None)
check("the dialog listed the gap", any("200-299" in t for _, t in ASKED),
      str([t[:80] for _, t in ASKED]))
check("status explains the cancel", "unlabeled" in w.status.currentMessage(),
      w.status.currentMessage())
ASKED.clear()
ANSWER["value"] = _MB.StandardButton.Yes
out = w.export_current()
check("gaps + Yes -> export proceeds", out is not None and Path(out).exists(),
      str(out))
rows = Path(out).read_text(encoding="utf-8").splitlines()
check("overridden export leaves gap frames empty-labeled",
      rows[201].endswith(","), rows[201])
ASKED.clear()
w.segments = [[0, 299, L0, ""]]
w._set_tl_state()
out = w.export_current()
check("complete video: no gap dialog at all",
      not any("Unlabeled" in t for t, _ in ASKED), str([t for t, _ in ASKED]))
check("complete video exports", out is not None)

# ---------- the frame counter: index / LAST index ----------
w.seek(299)                                # 300-frame video: final frame is index 299
check("on the final frame the counter's two numbers agree",
      w.frame_lbl.text().startswith("299 / 299"), w.frame_lbl.text())
w.seek(0)
check("counter denominator is the last index, not the count",
      "/ 299" in w.frame_lbl.text() and "/ 300" not in w.frame_lbl.text(), w.frame_lbl.text())

# ---------- fps precision ----------
check("fps shown at 4 decimals in the title", "10.0000 fps" in w.name_lbl.text(),
      w.name_lbl.text())

# ---------- the timing probe wiring ----------
check("healthy synthetic video: no unreachable warning in the title",
      "unreachable" not in w.name_lbl.text(), w.name_lbl.text())
check("_probe_last_frame reports True on a healthy file", w._probe_last_frame())

print("\n" + "=" * 60)
n_fail = sum(1 for _, ok, _ in RESULTS if not ok)
print(f"{len(RESULTS)} checks, {n_fail} failed")
sys.exit(1 if n_fail else 0)
