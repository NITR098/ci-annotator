"""
Headless tests for the v1.1 tabbed window (MainWindow): two independent canvases.
Prints PASS/FAIL, exits non-zero on any failure.
"""
import os, sys, tempfile
from pathlib import Path
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("PYTHONIOENCODING", "utf-8")
import numpy as np, cv2
AD = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(AD)); os.chdir(AD)
from PySide6 import QtWidgets, QtGui, QtCore
import app as ci, core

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

tmp = Path(tempfile.mkdtemp(prefix="ci_tabs_"))
vw = cv2.VideoWriter(str(tmp / "T_L_001.mp4"), cv2.VideoWriter_fourcc(*"mp4v"), 10.0, (64, 48))
for i in range(200):
    vw.write(np.full((48, 64, 3), i % 255, np.uint8))
vw.release()
L0, L1 = core.LABEL_NAMES[0], core.LABEL_NAMES[1]

qapp = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
w = ci.MainWindow(video_dir=tmp)
A, R = w.annotate_tab, w.review_tab

# ---- structure ----
check("two tabs", w.tabs.count() == 2)
check("tab titles are Phase Annotation / Review",
      [w.tabs.tabText(i) for i in range(2)] == ["Phase Annotation", "Review"],
      str([w.tabs.tabText(i) for i in range(2)]))
check("annotate tab is annotate mode; review tab is review mode",
      A.mode == "annotate" and R.mode == "review")

# ---- independence: separate instances + separate mutable state ----
check("the two canvases are distinct objects", A is not R)
check("separate segments lists", A.segments is not R.segments)
check("separate video captures / timers", A.cap is not R.cap and A.timer is not R.timer)
A.segments = [[10, 50, L0, ""]]
check("editing one tab does not touch the other", R.segments == [], str(R.segments))

# ---- per-mode top controls ----
check("annotate tab hides the Review opener (Review is its own tab)", A.review_btn.isHidden())
check("annotate tab keeps the folder picker", not A.folder_btn.isHidden())
check("review tab hides the folder/videos picker", R.folder_btn.isHidden() and R.video_box.isHidden())
check("review tab hides folder-export buttons", R.export_btn.isHidden() and R.export_all_btn.isHidden())
check("review tab opener is relabeled", R.review_btn.text() == "Open video + labels…")

# ---- the annotate tab loaded the folder; the review tab starts empty ----
check("annotate tab loaded the folder video", len(A.videos) == 1 and A.cap is not None)
check("review tab starts with no folder / no video", R.videos == [] and R.cap is None)

# ---- switching tabs pauses the other tab's playback (no two decoders at once) ----
A.timer.start(50)
w.tabs.setCurrentIndex(1)                       # -> Review; annotate playback should stop
check("switching away pauses the other tab's playback", not A.timer.isActive())

# ---- review tab: full review-edit flow works in its own canvas ----
segcsv = tmp / "labels.csv"
core.save_segments(segcsv, [[20, 80, L0, ""]], 10.0, video_id="T_L_001", annotator="EKA")
R.open_review(tmp / "T_L_001.mp4", segcsv)
check("review tab enters review mode on open", R.review_mode and R.cap is not None)
check("review-edit checkbox is shown after opening", not R.review_edit_chk.isHidden())
check("annotate tab is unaffected by the review open", not A.review_mode)
R.review_edit_chk.setChecked(True)
R._apply_relabel(0, L1)
check("editing in the review tab marks it dirty", R.review_dirty)

# ---- top-bar geometry: the right logo sits flush right in BOTH tabs ----
check("review tab shows the top-bar spacer", R._top_spacer.isVisibleTo(R))
check("annotate tab keeps the spacer hidden (dropdown owns the stretch)", A._top_spacer.isHidden())
w.resize(1180, 800)
w.show()                                        # offscreen: forces layout geometry to compute
qapp.processEvents()
for tab_idx in (0, 1):
    w.tabs.setCurrentIndex(tab_idx)
    qapp.processEvents()
ar = A.logo_right.geometry().right() / max(1, A.width())
rr = R.logo_right.geometry().right() / max(1, R.width())
check("annotate tab: right logo flush right", ar > 0.9, f"{ar:.2f}")
check("review tab: right logo flush right (was drifting to center)", rr > 0.9, f"{rr:.2f}")
check("logo positions match across tabs", abs(A.logo_right.geometry().right() - R.logo_right.geometry().right()) <= 2,
      f"A={A.logo_right.geometry().right()} R={R.logo_right.geometry().right()}")
w.hide()
w.tabs.setCurrentIndex(1)                       # restore state expected by the sections below

# ---- Space = unconditional pause (either direction), in any tab/mode ----
A._toggle_play(-1)                              # playing in REVERSE
check("(setup) reverse playback running", A.timer.isActive() and A._play_dir == -1)
A.play_pause()
check("Space pauses REVERSE playback (not flip to forward)", not A.timer.isActive())
A._toggle_play(+1)                              # playing forward
A.play_pause()
check("Space pauses forward playback", not A.timer.isActive())
A.play_pause()                                  # paused -> Space starts forward play
check("Space while paused starts forward play", A.timer.isActive() and A._play_dir == +1)
A._stop_play()
# end-to-end through the real Space QShortcut (routes via _fire_shortcut)
space_sc = [s for s in A.findChildren(QtGui.QShortcut)
            if s.key().toString() == "Space"]
check("the canvas has exactly one Space shortcut", len(space_sc) == 1, str(len(space_sc)))
A._toggle_play(-1)
space_sc[0].activated.emit()
check("Space shortcut fires play_pause (reverse playback paused)", not A.timer.isActive())
# ...but typing a space in the note field must not pause playback
A._toggle_play(-1)
_orig_fw = A.focusWidget
A.focusWidget = lambda: A.note_edit             # simulate focus in the note box
space_sc[0].activated.emit()
A.focusWidget = _orig_fw
check("Space while typing in the note field does NOT touch playback", A.timer.isActive())
A._stop_play()
# review tab: same unconditional pause behaviour
R._toggle_play(-1)
R.play_pause()
check("review tab: Space pauses reverse playback too", not R.timer.isActive())

# ---- cross-tab CSV coherence (review findings: stale clobber / unlink / stale review save) ----
L2 = core.LABEL_NAMES[2]
annot_csv = A._segments_path(A.videos[0])
A.segments = [[10, 50, L0, ""]]
A._save_segments()                              # the shared file: annotations/T_L_001.csv
check("(setup) annotate tab wrote its annotations CSV", annot_csv.exists())
FakeMB.resp = _MB.StandardButton.Discard        # drop the labels.csv edits from the section above
R.open_review(tmp / "T_L_001.mp4", annot_csv)   # review tab opens the SAME file
FakeMB.resp = _MB.StandardButton.Yes
R.review_edit_chk.setChecked(True)
R._apply_relabel(0, L1)                         # fix a label in review
R._save_review()
check("review save wrote the fix to disk", core.load_segments(annot_csv)[0][2] == L1)
check("annotate tab ADOPTED the review save (reloaded, not stale)",
      bool(A.segments) and A.segments[0][2] == L1, str(A.segments))
A._save_segments()                              # the close-path flush that used to revert the fix
check("annotate flush after adoption preserves the fix (no stale revert)",
      core.load_segments(annot_csv)[0][2] == L1)
# reverse direction: annotate edits after the review snapshot -> review Save warns first
A._apply_relabel(0, L2)                         # relabels + autosaves + notifies the review tab
check("review tab flagged its snapshot as stale", R._review_csv_stale)
check("annotate write reached disk", core.load_segments(annot_csv)[0][2] == L2)
FakeMB.resp = _MB.StandardButton.Cancel
R._save_review()                                # user heeds the changed-underneath warning
check("cancelled stale-overwrite leaves the newer file alone",
      core.load_segments(annot_csv)[0][2] == L2)
FakeMB.resp = _MB.StandardButton.Yes
R._save_review()                                # user insists -> review version wins, annotate adopts
check("confirmed stale-overwrite writes the review version", core.load_segments(annot_csv)[0][2] == L1)
check("annotate tab adopted again after the confirmed overwrite", A.segments[0][2] == L1)
check("stale flag cleared after saving", not R._review_csv_stale)
# unlink protection: empty annotate memory must not delete a file the review tab just saved
A.segments = []                                 # in-memory only, simulating an unannotated video
A._set_tl_state()
R._write_review_csv(annot_csv)                  # review saves the file again
check("annotate tab adopted the review content (segments no longer empty)",
      len(A.segments) == 1, str(A.segments))
A._save_segments()                              # the close-path flush that used to unlink the file
check("close-path flush does NOT delete the review-saved file", annot_csv.exists())
# tab bar never takes keyboard focus (shortcut dead-zone fix)
check("tab bar refuses keyboard focus", w.tabs.tabBar().focusPolicy() == QtCore.Qt.NoFocus)
# (restore the dirty-review state the close-veto section below expects)
R._apply_relabel(0, L2)
check("(restore) review tab dirty again for the close checks", R.review_dirty)

# ---- close is vetoable when a tab has unsaved review edits ----
FakeMB.resp = _MB.StandardButton.Cancel
ev = QtGui.QCloseEvent()
w.closeEvent(ev)
check("close is vetoed while a tab has unsaved review edits", not ev.isAccepted())
check("still alive after the vetoed close (review tab still dirty)", R.review_dirty)
FakeMB.resp = _MB.StandardButton.Discard
ev2 = QtGui.QCloseEvent()
w.closeEvent(ev2)
check("close proceeds once the user discards", ev2.isAccepted())
check("shutdown released both captures", A.cap is None and R.cap is None)

print("\n" + "=" * 60)
n_fail = sum(1 for _, ok, _ in RESULTS if not ok)
print(f"{len(RESULTS)} checks, {n_fail} failed")
sys.exit(1 if n_fail else 0)
