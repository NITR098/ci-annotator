"""
Headless tests for the redirectable annotations folder (Annotations… button):
re-annotate or correct existing CSVs in a separate path without touching the originals.
Covers the adversarial-review fixes: exported-state carry-over, honest mixed-target
dialogs, atomic guarded copies, folder provenance markers, and pending/staged-note
survival. Prints PASS/FAIL, exits non-zero on any failure.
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
import annotator.window.storage as storage_mod

_MB = QtWidgets.QMessageBox
class FakeMB:
    StandardButton = _MB.StandardButton
    resp = _MB.StandardButton.Yes
    n_question = 0
    n_information = 0
    @classmethod
    def question(cls, *a, **k):
        cls.n_question += 1
        return cls.resp
    @classmethod
    def information(cls, *a, **k):
        cls.n_information += 1
        return None
    @staticmethod
    def warning(*a, **k): return None
ci.QtWidgets.QMessageBox = FakeMB

RESULTS = []
def check(name, cond, detail=""):
    RESULTS.append((name, bool(cond), detail))
    print(f"[{'PASS' if cond else 'FAIL'}] {name}" + (f"  -- {detail}" if detail else ""))

tmp = Path(tempfile.mkdtemp(prefix="ci_annotdir_"))
for nm in ("A_L_001.mp4", "B_L_002.mp4"):
    vw = cv2.VideoWriter(str(tmp / nm), cv2.VideoWriter_fourcc(*"mp4v"), 10.0, (64, 48))
    for i in range(120):
        vw.write(np.full((48, 64, 3), i % 255, np.uint8))
    vw.release()
L0, L1 = core.LABEL_NAMES[0], core.LABEL_NAMES[1]

qapp = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
w = ci.Annotator(video_dir=tmp)          # standalone annotate canvas

# ---- defaults ----
check("default annotations dir is <videos>/annotations", w.annot_dir == tmp / "annotations")
check("not flagged custom by default", not w._annot_custom)
check("button label has no redirect marker", w.annot_btn.text() == "Annotations…")

# annotate + EXPORT both videos in the DEFAULT dir (the 'originals')
w.set_active_label(0)
w.segments = [[10, 50, L0, "orig note"]]
w._save_segments()
w.export_current()                       # A_frames.csv -> exported True -> switching allowed
w.video_box.setCurrentIndex(1)           # switch via the combo, like a real user
w.segments = [[5, 30, L1, ""]]
w._save_segments()
w.export_current()
w.video_box.setCurrentIndex(0)
orig_a = tmp / "annotations" / "A_L_001.csv"
orig_b = tmp / "annotations" / "B_L_002.csv"
check("(setup) originals + exports exist", orig_a.exists() and orig_b.exists()
      and (tmp / "annotations" / "A_L_001_frames.csv").exists())
orig_a_bytes, orig_b_bytes = orig_a.read_bytes(), orig_b.read_bytes()

# ---- redirect WITH copy (edit existing annotations elsewhere) ----
work = tmp / "second_pass"
FakeMB.resp = _MB.StandardButton.Yes            # "Yes = copy the missing ones there"
FakeMB.n_question = 0
w._set_annot_dir(work)
check("copy redirect asks exactly one question", FakeMB.n_question == 1, str(FakeMB.n_question))
check("annot dir switched", w.annot_dir == work)
check("flagged custom + button marker", w._annot_custom and w.annot_btn.text() == "Annotations*…")
check("both CSVs copied into the working folder",
      (work / "A_L_001.csv").exists() and (work / "B_L_002.csv").exists())
check("per-frame exports copied along (exported state carries over)",
      (work / "A_L_001_frames.csv").exists() and (work / "B_L_002_frames.csv").exists())
check("exported flag survives the copy redirect", w.exported)
check("provenance marker records the video folder",
      (work / ".annot_source").read_text(encoding="utf-8") == str(tmp))
check("loaded segments came along (copy)", w.segments and w.segments[0][2] == L0, str(w.segments))
check("logs now live under the working folder", w.log_dir == work / "logs")

# review fix: video switching is NOT blocked after a copy redirect of an exported pass
FakeMB.n_information = 0
w.video_box.setCurrentIndex(1)
check("switching videos after the copy redirect is not blocked",
      w.loaded_idx == 1 and FakeMB.n_information == 0,
      f"loaded_idx={w.loaded_idx} infos={FakeMB.n_information}")
w.video_box.setCurrentIndex(0)

# edits go ONLY to the working folder
w._apply_relabel(0, L1)
check("edit saved to the working copy", core.load_segments(work / "A_L_001.csv")[0][2] == L1)
check("original A untouched by the edit", orig_a.read_bytes() == orig_a_bytes)
check("edit re-arms the export flag", not w.exported)

# per-frame export lands in the working folder
w.export_current()
check("re-export follows the working folder",
      core.load_labels_csv(work / "A_L_001_frames.csv")[0][2] == L1)
check("originals' export untouched",
      core.load_labels_csv(tmp / "annotations" / "A_L_001_frames.csv")[0][2] == L0)

# all-videos export lands in the working folder too
w.export_all()
check("all-videos export follows the working folder", (work / "all_frames_labels.csv").exists())
check("no all-videos export in the video folder", not (tmp / "all_frames_labels.csv").exists())

# ---- redirect FRESH (redo from scratch elsewhere); pending + staged note survive ----
w.seek(100)                                     # unlabeled space -> the note field stages
w.note_edit.setPlainText("staged for the next mark")
w.mark_start()                                  # pending mark open at frame 100
redo = tmp / "redo_pass"
FakeMB.resp = _MB.StandardButton.No             # "No = copy nothing / start empty"
w._set_annot_dir(redo)
check("fresh switch: segments cleared", w.segments == [], str(w.segments))
check("fresh switch: no CSVs created yet", not (redo / "A_L_001.csv").exists())
check("started markers cleared", w.video_box.itemText(0).startswith("○"))
check("open Mark start survives the redirect", w.pending == 100, str(w.pending))
check("staged note survives the redirect",
      w.note_edit.toPlainText() == "staged for the next mark", repr(w.note_edit.toPlainText()))
w.pending = None
w.note_edit.clear()
w.segments = [[20, 40, L0, ""]]
w._save_segments()
check("new work saved to the redo folder", (redo / "A_L_001.csv").exists())
check("originals still byte-identical", orig_a.read_bytes() == orig_a_bytes
      and orig_b.read_bytes() == orig_b_bytes)
check("working-folder copy untouched by the redo",
      core.load_segments(work / "A_L_001.csv")[0][2] == L1)

# ---- cancel keeps everything as-is ----
FakeMB.resp = _MB.StandardButton.Cancel
w._set_annot_dir(tmp / "elsewhere")
check("cancel keeps the current folder", w.annot_dir == redo)

# ---- switching to a folder that already has ALL the CSVs asks before adopting them ----
FakeMB.resp = _MB.StandardButton.Yes
FakeMB.n_question = 0
w.exported = True
w._set_annot_dir(tmp / "annotations")           # back to the originals
check("adopting a folder's existing CSVs asks once", FakeMB.n_question == 1, str(FakeMB.n_question))
check("switch back loads the originals",
      w.annot_dir == tmp / "annotations" and w.segments and w.segments[0][3] == "orig note",
      str(w.segments))
check("custom flag cleared on the default dir", not w._annot_custom)
check("logs back at the video folder", w.log_dir == tmp / "logs")
check("started markers restored", w.video_box.itemText(0).startswith("●"))

# ---- mixed target: existing files there are never overwritten, and win ----
mix = tmp / "mixed"
mix.mkdir()
core.save_segments(mix / "B_L_002.csv", [[0, 3, L0, "old pass"]], 10.0, video_id="B_L_002")
old_mix_b = (mix / "B_L_002.csv").read_bytes()
FakeMB.resp = _MB.StandardButton.Yes
w._set_annot_dir(mix)                           # A is missing there -> copied; B exists -> kept
check("missing CSV copied into the mixed target", (mix / "A_L_001.csv").exists())
check("existing CSV in the target NOT overwritten", (mix / "B_L_002.csv").read_bytes() == old_mix_b)

# ---- a folder stamped for another video folder is flagged ----
foreign = tmp / "foreign"
foreign.mkdir()
(foreign / ".annot_source").write_text(r"C:\somewhere\else", encoding="utf-8")
FakeMB.resp = _MB.StandardButton.Cancel
w._set_annot_dir(foreign)
check("foreign-folder warning can abort the switch", w.annot_dir == mix)

# ---- a failed copy aborts the switch entirely (never half-switched) ----
def _boom(src, dst):
    raise OSError("disk full")
orig_copy2 = storage_mod.shutil.copy2
storage_mod.shutil.copy2 = _boom
faildir = tmp / "faildir"
FakeMB.resp = _MB.StandardButton.Yes
w._set_annot_dir(faildir)
storage_mod.shutil.copy2 = orig_copy2
check("failed copy leaves the annotations folder unchanged", w.annot_dir == mix)
check("failed copy leaves no torn .part files",
      not faildir.exists() or not list(faildir.glob("*.part")))

# ---- load_folder resets any redirect ----
w.exported = True
w.load_folder(tmp)
check("load_folder resets to the default annotations dir",
      w.annot_dir == tmp / "annotations" and not w._annot_custom)

# ---- the review-mode canvas hides the button ----
mw = ci.MainWindow(video_dir=tmp)
check("review tab hides the Annotations button", mw.review_tab.annot_btn.isHidden())
check("annotate tab shows it", not mw.annotate_tab.annot_btn.isHidden())
mw.annotate_tab.shutdown(); mw.review_tab.shutdown()

print("\n" + "=" * 60)
n_fail = sum(1 for _, ok, _ in RESULTS if not ok)
print(f"{len(RESULTS)} checks, {n_fail} failed")
sys.exit(1 if n_fail else 0)
