"""
Headless tests for the durable overlap record (BUGS.md #1):
  1. "Export anyway" writes <video>_overlaps.txt beside the CSVs; a clean export removes it.
  2. A standing warning banner stays up while the loaded labels still overlap.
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

tmp = Path(tempfile.mkdtemp(prefix="ci_ovlmem_"))
for nm in ("A_L_001.mp4", "B_L_002.mp4"):
    vw = cv2.VideoWriter(str(tmp / nm), cv2.VideoWriter_fourcc(*"mp4v"), 10.0, (64, 48))
    for i in range(120):
        vw.write(np.full((48, 64, 3), i % 255, np.uint8))
    vw.release()
L0, L1 = core.LABEL_NAMES[0], core.LABEL_NAMES[1]

qapp = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
w = ci.Annotator(video_dir=tmp)
side_a = tmp / "annotations" / "A_L_001_overlaps.txt"

# ================= 1. sidecar on override =================
w.segments = [[10, 50, L0, ""], [45, 90, L1, ""]]        # overlap 45-50
w._save_segments()
FakeMB.resp = _MB.StandardButton.Cancel                  # cancel -> nothing exported, no record
w.export_current()
check("cancelled export writes no sidecar", not side_a.exists())

FakeMB.resp = _MB.StandardButton.Yes                     # "Export anyway"
w.export_current()
check("Export anyway writes the sidecar", side_a.exists())
txt = side_a.read_text(encoding="utf-8")
check("sidecar names the video", "A_L_001" in txt)
check("sidecar lists the overlapping pair + frames", f"{L0} ∩ {L1}" in txt and "45-50" in txt, txt.splitlines()[3] if len(txt.splitlines()) > 3 else txt)
check("sidecar says the warning was overridden", "overridden" in txt)
check("sidecar explains the arbitrary resolution", "paint order" in txt)
check("sidecar sits beside the CSVs", side_a.parent == w._segments_path(w.videos[0]).parent)
check("the export itself still happened", w._export_path(w.videos[0]).exists() and w.exported)

# a clean export removes the record
w.segments = [[10, 44, L0, ""], [45, 90, L1, ""]]        # overlap resolved
w._save_segments()
w.export_current()
check("clean export deletes the stale sidecar", not side_a.exists())

# re-introducing overlaps re-arms it
w.segments = [[10, 50, L0, ""], [45, 90, L1, ""]]
w._save_segments(); w.export_current()
check("sidecar returns when overlaps come back", side_a.exists())

# ---- export (all) records per video, and clears the clean ones ----
side_b = tmp / "annotations" / "B_L_002_overlaps.txt"
w.exported = True
w.video_box.setCurrentIndex(1)
w.segments = [[0, 20, L0, ""], [10, 30, L1, ""]]         # B overlaps too
w._save_segments()
w.export_all()
check("export (all) writes a sidecar per overlapping video", side_a.exists() and side_b.exists())
w.segments = [[0, 9, L0, ""], [10, 30, L1, ""]]          # fix B only
w._save_segments()
w.export_all()
check("export (all) clears a fixed video with no per-video export", not side_b.exists())
check("export (all) keeps the still-broken video's sidecar", side_a.exists())

# ---- a redirected annotations folder takes its sidecars along ----
work = tmp / "pass2"
FakeMB.resp = _MB.StandardButton.Yes
w.exported = True
w._set_annot_dir(work)
w.exported = True            # the switch guard re-reads the new folder; B has no per-video export
w.video_box.setCurrentIndex(0)
w.export_current()
check("sidecar follows the redirected annotations folder",
      (work / "A_L_001_overlaps.txt").exists())
check("original folder's sidecar untouched by the redirected export", side_a.exists())
w.exported = True
w.load_folder(tmp)                                        # back to the default folder

# ================= 2. standing banner while overlaps remain =================
w.video_box.setCurrentIndex(0)
w.segments = [[10, 50, L0, ""], [45, 90, L1, ""]]
w.refresh()
check("overlap banner shows while labels overlap", w.overlap_banner.isVisibleTo(w.view))
check("banner counts the overlaps", "1 cross-phase overlap" in w.overlap_banner.text(),
      w.overlap_banner.text())
check("banner points at the fix", "Edit spans" in w.overlap_banner.text())

# it is NOT tied to the phase-banner checkbox (that one is a QC convenience)
w.banner_chk.setChecked(False)
check("overlap banner survives turning the phase banner off", w.overlap_banner.isVisibleTo(w.view))
check("phase banner is off", not w.banner.isVisibleTo(w.view))
w.banner_chk.setChecked(True)

# fixing the labels takes it away, without any export
w._apply_relabel(0, L1)                                   # same label both spans -> merge, no overlap
check("(setup) overlaps resolved", core.detect_overlaps(w.segments) == [])
check("banner disappears once resolved", not w.overlap_banner.isVisibleTo(w.view))

# reopening a video whose saved labels overlap shows it again (the BUGS.md scenario)
w.segments = [[10, 50, L0, ""], [45, 90, L1, ""]]
w._save_segments()
FakeMB.resp = _MB.StandardButton.Yes
w.export_current()                                        # "Export anyway" -> looks clean afterwards
w.exported = True
w.video_box.setCurrentIndex(1)
w.exported = True                                         # B has no per-video export -> free the guard
w.video_box.setCurrentIndex(0)                            # reopen the offending video
check("reopened the offending video", w.loaded_idx == 0, str(w.loaded_idx))
check("reopening the video re-raises the standing warning", w.overlap_banner.isVisibleTo(w.view))
check("...and the sidecar is still on disk to be noticed in the folder", side_a.exists())

# a clean video shows nothing
w.exported = True
w.video_box.setCurrentIndex(1)
check("no banner for a video without overlaps", not w.overlap_banner.isVisibleTo(w.view),
      str(core.detect_overlaps(w.segments)))

# ---- review mode gets the warning too (read-only QC is exactly when you want it) ----
segcsv = tmp / "review_labels.csv"
core.save_segments(segcsv, [[0, 20, L0, ""], [10, 30, L1, ""]], 10.0, video_id="A_L_001")
w.exported = True
w.open_review(w.videos[0], segcsv)
check("review mode shows the overlap warning for the loaded CSV",
      w.overlap_banner.isVisibleTo(w.view))

# ================= review-findings regressions =================
w.exported = True
w.load_folder(tmp)
w.video_box.setCurrentIndex(0)
vid_a = w.videos[0]

# R1/R5: the Review tab's "Save anyway" is the same override -> same durable record
w.segments = [[10, 40, L0, ""], [50, 90, L1, ""]]        # clean
w._save_segments(); w.export_current()
check("(setup) clean export leaves no sidecar", not side_a.exists())
FakeMB.resp = _MB.StandardButton.Yes
w.open_review(vid_a, w._segments_path(vid_a))
w.review_edit_chk.setChecked(True)
w.segments[0][1] = 60                                     # now overlaps 50-60
w._save_review()
check("review 'Save anyway' writes the sidecar too", side_a.exists())
check("review sidecar names the overlap", "50-60" in side_a.read_text(encoding="utf-8"))
# ...and fixing it in review clears the stale record
w.segments[0][1] = 40
w._save_review()
check("review save of clean labels clears the stale sidecar", not side_a.exists())

# R3: export (all) must never RETRACT a warning it did not resolve
w.exported = True
w.load_folder(tmp)
w.video_box.setCurrentIndex(0)
w.segments = [[10, 50, L0, ""], [45, 90, L1, ""]]
w._save_segments(); w.export_current()                    # arms the sidecar (Export anyway)
check("(setup) sidecar armed", side_a.exists())
w.segments = [[10, 44, L0, ""], [45, 90, L1, ""]]         # fix the SEGMENTS only
w._save_segments()
w.export_all()                                            # rewrites all_frames_labels.csv only
check("export (all) keeps the warning for a stale per-video export", side_a.exists())
w.export_current()                                        # this DOES rewrite A_frames.csv
check("export (this) clears it once the per-video export is refreshed", not side_a.exists())

# R2: redirecting the annotations folder carries the record along
w.segments = [[10, 50, L0, ""], [45, 90, L1, ""]]
w._save_segments(); w.export_current()
check("(setup) sidecar armed again", side_a.exists())
pass3 = tmp / "pass3"
FakeMB.resp = _MB.StandardButton.Yes
w._set_annot_dir(pass3)
check("redirect copies the overlap warning with the CSVs",
      (pass3 / "A_L_001_overlaps.txt").exists())
check("redirect copies the labels too", (pass3 / "A_L_001.csv").exists())
w.exported = True
w.load_folder(tmp)

# R4: a multi-video CSV must not fabricate overlaps in the banner
w.video_box.setCurrentIndex(0)
w.segments = [[10, 40, L0, ""], [60, 90, L1, ""]]
w._save_segments()
w.exported = True
w.video_box.setCurrentIndex(1)
w.segments = [[20, 50, L1, ""], [70, 100, L0, ""]]        # each video individually clean
w._save_segments()
w.export_all()
allcsv = tmp / "all_frames_labels.csv"
w.open_review(vid_a, allcsv)
check("(setup) review loaded the multi-video CSV", w.review_schema == "frames_multi",
      str(w.review_schema))
check("no fabricated overlap banner for a multi-video CSV",
      not w.overlap_banner.isVisibleTo(w.view))

print("\n" + "=" * 60)
n_fail = sum(1 for _, ok, _ in RESULTS if not ok)
print(f"{len(RESULTS)} checks, {n_fail} failed")
sys.exit(1 if n_fail else 0)
