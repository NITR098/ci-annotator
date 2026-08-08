"""
Headless tests for transient-decode recovery: one failed read must not permanently
wall off the rest of a video (cloud-synced file not yet materialized, network hiccup,
or a capture gone stale after thousands of seeks).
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
import annotator.window.playback as pb

_MB = QtWidgets.QMessageBox
class FakeMB:
    StandardButton = _MB.StandardButton
    resp = _MB.StandardButton.Yes
    @classmethod
    def question(cls, *a, **k): return cls.resp
    @staticmethod
    def information(*a, **k): return None
    @staticmethod
    def warning(*a, **k): return None
ci.QtWidgets.QMessageBox = FakeMB

RESULTS = []
def check(name, cond, detail=""):
    RESULTS.append((name, bool(cond), detail))
    print(f"[{'PASS' if cond else 'FAIL'}] {name}" + (f"  -- {detail}" if detail else ""))

tmp = Path(tempfile.mkdtemp(prefix="ci_retry_"))
vw = cv2.VideoWriter(str(tmp / "A_L_001.mp4"), cv2.VideoWriter_fourcc(*"mp4v"), 10.0, (64, 48))
for i in range(120):
    vw.write(np.full((48, 64, 3), i % 255, np.uint8))
vw.release()
L0 = core.LABEL_NAMES[0]

qapp = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
w = ci.Annotator(video_dir=tmp)
real_cap = w.cap

class FlakyCap:
    """Fails every read — stands in for a capture whose file region is not there yet."""
    def __init__(self): self.reads = 0
    def set(self, *a): return True
    def read(self):
        self.reads += 1
        return (False, None)
    def release(self): pass
    def get(self, *a): return 0

# ---- a transient failure is recovered by reopening ----
w.cap = FlakyCap()
w.seek(10)                                   # prime a known-good position first
before_cur = w.cur
w.cap = FlakyCap()
ok = w.show_frame(60)
check("transient read failure is recovered", ok is True)
check("playhead reached the requested frame", w.cur == 60, str(w.cur))
check("status reports the recovery", "recovered" in w.status.currentMessage(),
      w.status.currentMessage())
check("the capture was replaced with a working one", not isinstance(w.cap, FlakyCap))

# ---- the recovered capture keeps working (no half-open state) ----
check("normal seeking works after the recovery", w.show_frame(20) is True and w.cur == 20)
check("playback stepping works after the recovery", w.show_frame(25) is True)

# ---- a genuinely unavailable frame still fails honestly ----
missing = tmp / "gone.mp4"
missing.write_bytes(b"not a video")
w.cap = FlakyCap()
w.videos = [missing]
w.loaded_idx = 0
before = w.cur
ok2 = w.show_frame(30)
check("an unreadable file still reports failure", ok2 is False)
check("playhead does NOT move on a real failure", w.cur == before, str(w.cur))
check("failure message is the honest one", "unavailable" in w.status.currentMessage(),
      w.status.currentMessage())

# ---- no video path at all -> no crash, honest failure ----
w.cap = FlakyCap()
w.videos = []
w.loaded_idx = -1
check("no capture path -> honest failure, no crash", w.show_frame(5) is False)

# ---- review mode retries against the reviewed video ----
w.videos = [tmp / "A_L_001.mp4"]
w.loaded_idx = 0
w.cap = real_cap
segcsv = tmp / "labels.csv"
core.save_segments(segcsv, [[0, 20, L0, ""]], 10.0, video_id="A_L_001")
w.exported = True
w.open_review(tmp / "A_L_001.mp4", segcsv)
w.cap = FlakyCap()
check("review mode recovers too", w.show_frame(40) is True and w.cur == 40, str(w.cur))
check("_capture_path uses the reviewed video in review mode",
      w._capture_path() == tmp / "A_L_001.mp4", str(w._capture_path()))

print("\n" + "=" * 60)
n_fail = sum(1 for _, ok, _ in RESULTS if not ok)
print(f"{len(RESULTS)} checks, {n_fail} failed")
sys.exit(1 if n_fail else 0)
