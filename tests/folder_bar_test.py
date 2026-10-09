"""
Headless tests for the folder lines under the timeline (v1.6.1): the open video folder
with the annotations folder under it -- in Review, the reviewed video's folder and its
labels CSV -- stay on screen in both tabs instead of flashing by as a status message.
Prints PASS/FAIL, exits non-zero on any failure.
"""
import os, sys, tempfile
from pathlib import Path
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("PYTHONIOENCODING", "utf-8")
import numpy as np, cv2
AD = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(AD)); os.chdir(AD)
from PySide6 import QtWidgets, QtCore
import app as ci, core
from annotator.window.ui import _PathLabel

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

def make_video(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    vw = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), 10.0, (64, 48))
    for i in range(60):
        vw.write(np.full((48, 64, 3), i % 255, np.uint8))
    vw.release()

def elided(text):                  # Qt uses U+2026 when the font has it, else "..."
    return "…" in text or "..." in text

tmp = Path(tempfile.mkdtemp(prefix="ci_folders_"))
set1, set2 = tmp / "videos_set1", tmp / "videos_set2"
make_video(set1 / "A_L_001.mp4")
make_video(set2 / "B_R_001.mp4")
L0 = core.LABEL_NAMES[0]

qapp = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
w = ci.MainWindow(video_dir=set1)
w.resize(1180, 800)
w.show(); qapp.processEvents()
A, R = w.annotate_tab, w.review_tab

# ---- Phase Annotation tab: the open folders, on screen ----
check("annotate: captions name both folders",
      A.video_dir_cap.text() == "Video folder:" and A.annot_dir_cap.text() == "Annotations folder:",
      f"{A.video_dir_cap.text()!r} {A.annot_dir_cap.text()!r}")
check("annotate: shows the video folder", A.video_dir_path.path() == str(set1), A.video_dir_path.path())
check("annotate: shows the annotations folder",
      A.annot_dir_path.path() == str(set1 / "annotations"), A.annot_dir_path.path())
check("annotate: full paths in the tooltips",
      A.video_dir_path.toolTip() == str(set1) and A.annot_dir_path.toolTip() == str(set1 / "annotations"))
check("annotate: visible", A.video_dir_path.isVisibleTo(A) and A.annot_dir_path.isVisibleTo(A))

def top(wdg, canvas):
    return wdg.mapTo(canvas, QtCore.QPoint(0, 0)).y()
def left(wdg, canvas):
    return wdg.mapTo(canvas, QtCore.QPoint(0, 0)).x()
check("two lines under the timeline: video, then annotations, then the status bar",
      top(A.tl_stack, A) < top(A.video_dir_path, A) < top(A.annot_dir_path, A) < top(A.status, A),
      f"timeline={top(A.tl_stack, A)} video={top(A.video_dir_path, A)} "
      f"annotations={top(A.annot_dir_path, A)} status={top(A.status, A)}")
check("the annotations line does not overlap the video line",
      top(A.annot_dir_path, A) >= top(A.video_dir_path, A) + A.video_dir_path.height(),
      f"video={top(A.video_dir_path, A)}+{A.video_dir_path.height()} annotations={top(A.annot_dir_path, A)}")
for i, (name, c) in enumerate((("annotate", A), ("review", R))):
    w.tabs.setCurrentIndex(i)                      # a hidden tab is not laid out
    qapp.processEvents()
    check(f"{name}: captions start in one column", left(c.video_dir_cap, c) == left(c.annot_dir_cap, c),
          f"{left(c.video_dir_cap, c)} vs {left(c.annot_dir_cap, c)}")
    check(f"{name}: paths start in one column, right of the captions",
          left(c.video_dir_path, c) == left(c.annot_dir_path, c)
          > left(c.annot_dir_cap, c) + c.annot_dir_cap.width() - 1,
          f"{left(c.video_dir_path, c)} vs {left(c.annot_dir_path, c)}")
w.tabs.setCurrentIndex(0)
qapp.processEvents()
check("not part of the status bar (messages cannot hide it)", not A.status.isAncestorOf(A.video_dir_path))
A.status.showMessage("a long status message " * 4)
qapp.processEvents()
check("a status message leaves it on screen",
      A.video_dir_path.isVisibleTo(A) and A.video_dir_path.path() == str(set1))

# ---- it follows Folder… and Annotations… ----
A.load_folder(set2)
check("Folder…: shows the new video folder", A.video_dir_path.path() == str(set2), A.video_dir_path.path())
check("Folder…: annotations follow to the new folder's default",
      A.annot_dir_path.path() == str(set2 / "annotations"), A.annot_dir_path.path())
redirect = tmp / "second_pass"
A.status.showMessage("an earlier message")
A._set_annot_dir(redirect)
check("Annotations…: shows the redirected folder", A.annot_dir_path.path() == str(redirect),
      A.annot_dir_path.path())
check("Annotations…: the video folder stays", A.video_dir_path.path() == str(set2), A.video_dir_path.path())
check("Annotations…: no status-bar echo of the path, and no stale message",
      A.status.currentMessage() == "", repr(A.status.currentMessage()))
check("Annotations…: the switch is still recorded in the log panel",
      f"annotations folder -> {redirect}" in A.log_view.toPlainText(), A.log_view.toPlainText()[-200:])

# ---- Review tab: dashes until something is open, then the video's folder + its CSV ----
check("review: the second caption names the labels CSV", R.annot_dir_cap.text() == "Labels CSV:",
      R.annot_dir_cap.text())
check("review: dashes before anything is open",
      R.video_dir_path.path() == "—" and R.annot_dir_path.path() == "—",
      f"{R.video_dir_path.path()!r} {R.annot_dir_path.path()!r}")
check("review: visible", R.video_dir_path.isVisibleTo(R) and R.annot_dir_path.isVisibleTo(R))
labels_dir = tmp / "model_out"                    # labels kept apart from the videos
csv1 = labels_dir / "A_L_001.csv"
core.save_segments(csv1, [[0, 30, L0, ""]], 10.0)
R.open_review(set1 / "A_L_001.mp4", csv1)
check("review: shows the reviewed video's folder", R.video_dir_path.path() == str(set1),
      R.video_dir_path.path())
check("review: shows the labels CSV", R.annot_dir_path.path() == str(csv1), R.annot_dir_path.path())
check("review: the Phase Annotation tab keeps its own folders",
      A.video_dir_path.path() == str(set2) and A.annot_dir_path.path() == str(redirect))
csv2 = labels_dir / "A_L_001_fixed.csv"
R._write_review_csv(csv2)                         # Save as… makes the new file the document
check("review: Save as… shows the new CSV", R.annot_dir_path.path() == str(csv2), R.annot_dir_path.path())

# ---- a standalone canvas that enters review and leaves it again ----
s = ci.Annotator(video_dir=set1)
s.open_review(set2 / "B_R_001.mp4", csv1)
check("annotate canvas in review: shows the reviewed paths",
      s.video_dir_path.path() == str(set2) and s.annot_dir_path.path() == str(csv1)
      and s.annot_dir_cap.text() == "Labels CSV:",
      f"{s.video_dir_path.path()} | {s.annot_dir_cap.text()} {s.annot_dir_path.path()}")
s.open_video(0)                                   # back to the folder's video
check("leaving review: back to the folder's own paths",
      s.video_dir_path.path() == str(set1) and s.annot_dir_path.path() == str(set1 / "annotations")
      and s.annot_dir_cap.text() == "Annotations folder:",
      f"{s.video_dir_path.path()} | {s.annot_dir_cap.text()} {s.annot_dir_path.path()}")

# ---- a long path shortens in the middle and never widens the window ----
long_path = ("C:\\" + "\\".join(f"segment_{i:02d}_of_a_long_dataset_path" for i in range(12))
             + "\\renamed_surgery_videos_set1")
lbl = _PathLabel()
lbl.set_path(long_path)
lbl.show()
lbl.resize(300, lbl.sizeHint().height())
shown = lbl.text()
check("narrow: shortened in the middle", elided(shown) and len(shown) < len(long_path), shown)
check("narrow: keeps the drive and the folder's own name",
      shown.startswith("C:\\") and shown.endswith("set1"), shown)
check("narrow: fits its width", lbl.fontMetrics().horizontalAdvance(shown) <= 300)
check("narrow: full path in the tooltip", lbl.toolTip() == long_path)
lbl.resize(lbl.sizeHint().width(), lbl.sizeHint().height())
check("given room: shown whole", lbl.text() == long_path, lbl.text())
lbl.hide()

min_w = A.minimumSizeHint().width()
A.video_dir_path.set_path(long_path)
A.annot_dir_path.set_path(long_path)
qapp.processEvents()
check("a long path does not widen the window", A.minimumSizeHint().width() == min_w,
      f"{min_w} -> {A.minimumSizeHint().width()}")
check("in the window: a long path is elided to fit", elided(A.video_dir_path.text()), A.video_dir_path.text())
A._update_folder_bar()

# ---- the two lines still fit: both canvases stay inside the laptop budget ----
for name, c in (("annotate", A), ("review", R)):
    mh = c.minimumSizeHint().height()
    check(f"{name} canvas min height stays laptop-friendly (<=760)", mh <= 760, str(mh))
w.hide()

print("\n" + "=" * 60)
n_fail = sum(1 for _, ok, _ in RESULTS if not ok)
print(f"{len(RESULTS)} checks, {n_fail} failed")
sys.exit(1 if n_fail else 0)
