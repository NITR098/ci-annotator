"""
Headless tests for the on-canvas version badge and the restored 1.2.1 decode behaviour.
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
import app as ci
import annotator
from annotator.window.playback import PlaybackMixin

RESULTS = []
def check(name, cond, detail=""):
    RESULTS.append((name, bool(cond), detail))
    print(f"[{'PASS' if cond else 'FAIL'}] {name}" + (f"  -- {detail}" if detail else ""))

tmp = Path(tempfile.mkdtemp(prefix="ci_ver_"))
vw = cv2.VideoWriter(str(tmp / "A_L_001.mp4"), cv2.VideoWriter_fourcc(*"mp4v"), 10.0, (64, 48))
for i in range(60):
    vw.write(np.full((48, 64, 3), i % 255, np.uint8))
vw.release()

qapp = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)

# ---- the version string ----
check("package exposes a version", bool(annotator.__version__), annotator.__version__)
check("package exposes a build date", bool(annotator.BUILD_DATE), annotator.BUILD_DATE)
lbl = annotator.version_label()
check("label carries version and build date",
      annotator.__version__ in lbl and annotator.BUILD_DATE in lbl, lbl)

# ---- the badge on the canvas, in BOTH tabs ----
w = ci.MainWindow(video_dir=tmp)
w.resize(1180, 800)
w.show(); qapp.processEvents()
for name, c in (("annotate", w.annotate_tab), ("review", w.review_tab)):
    g, v = c.version_lbl.geometry(), c.view
    check(f"{name} tab: badge shows the version", c.version_lbl.text() == lbl, c.version_lbl.text())
    check(f"{name} tab: badge is visible on the canvas", c.version_lbl.isVisibleTo(v))
    check(f"{name} tab: badge sits bottom-right",
          g.right() > v.width() - 60 and g.bottom() > v.height() - 60,
          f"badge={g.right()},{g.bottom()} view={v.width()}x{v.height()}")

# it follows a resize
w.resize(900, 640); qapp.processEvents()
a = w.annotate_tab
a._place_version_label()
g, v = a.version_lbl.geometry(), a.view
check("badge stays bottom-right after a resize",
      g.right() > v.width() - 60 and g.bottom() > v.height() - 60,
      f"badge={g.right()},{g.bottom()} view={v.width()}x{v.height()}")
check("badge does not cover the phase banner (which sits at the top)",
      g.top() > 60, str(g.top()))
w.hide()

# ---- decode behaviour is back to 1.2.1: a failed read simply reports and stops ----
check("no reopen-and-retry helper", not hasattr(PlaybackMixin, "_retry_decode"))
check("no forward-walk helper", not hasattr(PlaybackMixin, "_decode_forward_to"))

w2 = ci.Annotator(video_dir=tmp)
class DeadCap:
    def set(self, *a): return True
    def read(self): return (False, None)
    def release(self): pass
    def get(self, *a): return 0
w2.seek(5)
before = w2.cur
w2.cap = DeadCap()
check("a failed read returns False", w2.show_frame(30) is False)
check("playhead stays put on a failed read", w2.cur == before, str(w2.cur))
check("status reports the frame unavailable", "unavailable" in w2.status.currentMessage(),
      w2.status.currentMessage())

print("\n" + "=" * 60)
n_fail = sum(1 for _, ok, _ in RESULTS if not ok)
print(f"{len(RESULTS)} checks, {n_fail} failed")
sys.exit(1 if n_fail else 0)
