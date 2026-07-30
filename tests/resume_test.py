"""
Headless tests for the Resume jump (⟲ Resume button / R): back to where annotation left off.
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

tmp = Path(tempfile.mkdtemp(prefix="ci_resume_"))
vw = cv2.VideoWriter(str(tmp / "R_L_001.mp4"), cv2.VideoWriter_fourcc(*"mp4v"), 10.0, (64, 48))
for i in range(300):
    vw.write(np.full((48, 64, 3), i % 255, np.uint8))
vw.release()

qapp = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
w = ci.Annotator(video_dir=tmp)
w.exported = True
L0, L1 = core.LABEL_NAMES[0], core.LABEL_NAMES[1]

# ---- nothing annotated: no jump, helpful status ----
w.seek(200)
w.jump_to_resume()
check("no annotations -> playhead unchanged", w.cur == 200, str(w.cur))
check("no annotations -> helpful status", "Nothing annotated" in w.status.currentMessage(),
      w.status.currentMessage())

# ---- segments only: jump to last end + 1 ----
w.segments = [[10, 50, L0, ""], [100, 150, L1, ""]]
w._set_tl_state()
w.seek(280)
w.jump_to_resume()
check("jumps to last phase end + 1", w.cur == 151, str(w.cur))
check("status says press S", "press S" in w.status.currentMessage(), w.status.currentMessage())

# 'last' = max end frame, regardless of segment list order
w.segments = [[100, 150, L1, ""], [10, 50, L0, ""]]
w.seek(0); w.jump_to_resume()
check("uses the MAX end frame (timeline tail), not list order", w.cur == 151, str(w.cur))

# ---- pending mark takes priority ----
w.set_active_label(0)
w.seek(180); w.mark_start()               # pending = 180
w.seek(280)
w.jump_to_resume()
check("pending mark wins: jumps to the open Start", w.cur == 180, str(w.cur))
check("pending preserved by the jump", w.pending == 180, str(w.pending))
check("status says press E", "press E" in w.status.currentMessage(), w.status.currentMessage())
w.seek(220); w.mark_end()                 # finish it -> [180,220]
w.seek(0); w.jump_to_resume()
check("after finishing, jumps past the new phase", w.cur == 221, str(w.cur))

# ---- annotation reaching the final frame ----
w.segments = [[10, 299, L0, ""]]          # 300-frame video: last frame 299
w._set_tl_state()
w.seek(0); w.jump_to_resume()
check("tail at video end -> clamps to the final frame", w.cur == 299, str(w.cur))
check("status says annotation reaches the end", "end of the video" in w.status.currentMessage(),
      w.status.currentMessage())

# ---- jumping stops playback ----
w.segments = [[10, 50, L0, ""]]
w._set_tl_state()
w.timer.start(50)
w.jump_to_resume()
check("jump stops playback", not w.timer.isActive())
check("landed after the phase", w.cur == 51, str(w.cur))

# ---- the button exists, is wired, and works under the default lock ----
check("Resume button exists with the rotate glyph", w.b_resume.text() == "⟲ Resume", w.b_resume.text())
check("lock is on by default (navigation unaffected)", w.lock_chk.isChecked())
w.seek(280)
w.b_resume.click()
check("button click performs the jump", w.cur == 51, str(w.cur))

# ---- review fix 1: a failed decode must NOT be masked by a success message ----
w.segments = [[10, 50, L0, ""]]
w._set_tl_state()
w.seek(200)
_orig_sf = w.show_frame
def _failing_sf(i):
    w.status.showMessage(f"frame {i} unavailable (end of stream or corrupt)")
    return False
w.show_frame = _failing_sf
w.jump_to_resume()
w.show_frame = _orig_sf
check("failed decode keeps show_frame's warning (no false 'Resumed')",
      "unavailable" in w.status.currentMessage(), w.status.currentMessage())
check("failed decode leaves the playhead where it was", w.cur == 200, str(w.cur))

# ---- review mode: pure navigation, still allowed; no dead-key hints (fix 2) ----
segcsv = tmp / "labels.csv"
core.save_segments(segcsv, [[20, 80, L0, ""]], 10.0, video_id="R_L_001", annotator="EKA")
w.exported = True
w.open_review(w.videos[0], segcsv)
w.seek(250)
w.jump_to_resume()
check("review mode: resume jump still navigates (to loaded tail + 1)", w.cur == 81, str(w.cur))
check("read-only review: no 'press S' hint (S is a no-op there)",
      "press S" not in w.status.currentMessage(), w.status.currentMessage())
w.review_edit_chk.setChecked(True)          # editable review -> hints come back
w.seek(250); w.jump_to_resume()
check("editable review: the 'press S' hint returns", "press S" in w.status.currentMessage(),
      w.status.currentMessage())

print("\n" + "=" * 60)
n_fail = sum(1 for _, ok, _ in RESULTS if not ok)
print(f"{len(RESULTS)} checks, {n_fail} failed")
sys.exit(1 if n_fail else 0)
