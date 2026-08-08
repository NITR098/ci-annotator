"""
Headless tests for the version indicator in the window's bottom-right corner, and
for the restored 1.2.1 decode behaviour.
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

# ---- shown bottom-right of the window, in BOTH tabs ----
w = ci.MainWindow(video_dir=tmp)
w.resize(1180, 800)
w.show(); qapp.processEvents()
for name, c in (("annotate", w.annotate_tab), ("review", w.review_tab)):
    check(f"{name} tab: shows the version", c.version_lbl.text() == lbl, c.version_lbl.text())
    check(f"{name} tab: lives in the status bar", c.version_lbl.parent() is not None
          and c.status.isAncestorOf(c.version_lbl))
    check(f"{name} tab: visible", c.version_lbl.isVisibleTo(c))
    g = c.version_lbl.mapTo(c, c.version_lbl.rect().bottomRight())
    check(f"{name} tab: sits in the bottom-right corner",
          g.x() > c.width() - 220 and g.y() > c.height() - 60,
          f"pos={g.x()},{g.y()} canvas={c.width()}x{c.height()}")

# a status message must not displace it (permanent widgets keep their place)
a = w.annotate_tab
a.status.showMessage("a long status message " * 4)
qapp.processEvents()
g2 = a.version_lbl.mapTo(a, a.version_lbl.rect().bottomRight())
check("a status message does not push the version out of the corner",
      g2.x() > a.width() - 220, f"pos={g2.x()} width={a.width()}")
check("version is no longer overlaid on the video canvas",
      not a.view.isAncestorOf(a.version_lbl))
w.hide()

# ---- decode behaviour is back to 1.2.1: a failed read reports and stops ----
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
