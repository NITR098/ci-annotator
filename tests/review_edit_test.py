"""
Headless tests for editable review: unlock editing of a reviewed CSV and save it back.
Prints PASS/FAIL, exits non-zero on any failure.
"""
import os, sys, tempfile, csv as _csv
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
    resp = _MB.StandardButton.Yes          # settable per-operation
    n_question = 0                          # dialog counter (double-prompt regression)
    @classmethod
    def question(cls, *a, **k):
        cls.n_question += 1
        return cls.resp
    @staticmethod
    def information(*a, **k): return None
    @staticmethod
    def warning(*a, **k): return None
ci.QtWidgets.QMessageBox = FakeMB

class FakeFD:
    saveas = None
    @staticmethod
    def getSaveFileName(*a, **k): return (str(FakeFD.saveas), "CSV (*.csv)")
    @staticmethod
    def getOpenFileName(*a, **k): return ("", "")
    @staticmethod
    def getExistingDirectory(*a, **k): return ""
ci.QtWidgets.QFileDialog = FakeFD

RESULTS = []
def check(name, cond, detail=""):
    RESULTS.append((name, bool(cond), detail))
    print(f"[{'PASS' if cond else 'FAIL'}] {name}" + (f"  -- {detail}" if detail else ""))

tmp = Path(tempfile.mkdtemp(prefix="ci_revedit_"))
VID = tmp / "A_L_001.mp4"
for nm in ("A_L_001.mp4", "B_L_002.mp4"):      # 2 videos: needed for the combo-leave scenarios
    vw = cv2.VideoWriter(str(tmp / nm), cv2.VideoWriter_fourcc(*"mp4v"), 10.0, (64, 48))
    for i in range(120):
        vw.write(np.full((48, 64, 3), i % 255, np.uint8))
    vw.release()
L0, L1, L2 = core.LABEL_NAMES[0], core.LABEL_NAMES[1], core.LABEL_NAMES[2]

def make_seg_csv(p):
    core.save_segments(p, [[10, 40, L0, "keepnote"], [50, 80, L1, ""]], 10.0,
                       video_id="A_L_001", subject="A", side="L", annotator="EKA")
def make_frame_csv(p):
    core.export_frames_csv(p, [[10, 40, L0, ""], [50, 80, L1, ""]], 120, 10.0)
def make_multi_csv(p):
    with open(p, "w", newline="", encoding="utf-8") as fh:
        w = _csv.writer(fh); w.writerow(["video", "frame", "time_s", "label"])
        for f in range(20):
            w.writerow(["A_L_001.mp4", f, round(f / 10, 3), L0 if 10 <= f <= 15 else ""])

seg_csv, frame_csv, multi_csv = tmp / "labels_seg.csv", tmp / "labels_frames.csv", tmp / "all_frames_labels.csv"
make_seg_csv(seg_csv); make_frame_csv(frame_csv); make_multi_csv(multi_csv)

qapp = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
w = ci.Annotator(video_dir=tmp)

# ================= A. read-only review of a segment CSV =================
w.open_review(VID, seg_csv)
check("review_mode on, editable off, schema=segments",
      w.review_mode and not w.review_editable and w.review_schema == "segments")
check("read-only: _can_edit() is False", not w._can_edit())
check("read-only: edit controls disabled",
      not w.b_start.isEnabled() and not w.edit_spans_btn.isEnabled() and not w.label_btns[0].isEnabled())
check("read-only: timeline not draggable", w.timeline.editable is False)
check("in review: Export hidden, Edit-labels shown",     # isHidden(): reflects the flag headless
      w.export_btn.isHidden() and (not w.review_edit_chk.isHidden()))
# editing actions are no-ops
before = [list(s) for s in w.segments]
w.set_active_label(1); check("read-only: set_active_label ignored", w.active_idx != 1 or w.active_idx == 0)
w.seek(20); w.mark_start(); check("read-only: mark_start ignored", w.pending is None)
w.seek(20); w.delete_at_playhead()
check("read-only: delete ignored", [list(s) for s in w.segments] == before)
disk0 = seg_csv.read_bytes()
check("read-only: nothing written to disk", seg_csv.read_bytes() == disk0)

# ================= B. unlock editing =================
w.review_edit_chk.setChecked(True)        # -> _toggle_review_edit(True)
check("edit unlocked: _can_edit() True and editable True", w._can_edit() and w.review_editable)
check("edit unlocked: controls enabled", w.b_start.isEnabled() and w.edit_spans_btn.isEnabled())
check("edit unlocked: Export stays disabled (folder-only)", not w.export_btn.isEnabled())
check("edit unlocked but clean: Save disabled", not w.review_save_btn.isEnabled())

# ================= C. relabel in editable review (in memory, dirty) =================
idx = [i for i, s in enumerate(w.segments) if s[0] == 50][0]
w.seek(60); w._apply_relabel(idx, L2)     # rename the second phase
check("relabel applied in memory", any(s[2] == L2 for s in w.segments))
check("relabel marks review dirty + enables Save", w.review_dirty and w.review_save_btn.isEnabled())
check("relabel NOT yet written to disk", seg_csv.read_bytes() == disk0)

# ================= D. Save to CSV (segment schema round-trip) =================
FakeMB.resp = _MB.StandardButton.Yes      # overwrite confirm
w._save_review()
saved = {s[2]: s[3] for s in core.load_segments(seg_csv)}
check("Save wrote the relabel to the segment CSV", L2 in saved, str(saved))
check("Save preserved the note", saved.get(L0) == "keepnote", str(saved))
check("Save cleared dirty + disabled Save", (not w.review_dirty) and (not w.review_save_btn.isEnabled()))

# ================= E. note edit in editable review, then Save =================
w.seek(20)                                # onto the L0 phase -> note field binds
w.note_edit.setPlainText("edited in review")
check("note edit marks dirty", w.review_dirty)
FakeMB.resp = _MB.StandardButton.Yes
w._save_review()
check("note edit persisted to the segment CSV",
      {s[2]: s[3] for s in core.load_segments(seg_csv)}.get(L0) == "edited in review")

# ================= F. per-frame CSV: edit + Save stays per-frame =================
w.open_review(VID, frame_csv)
check("per-frame review: schema=frames", w.review_schema == "frames")
w.review_edit_chk.setChecked(True)
idx = [i for i, s in enumerate(w.segments) if s[0] == 50][0]
w.seek(60); w._apply_relabel(idx, L2)
FakeMB.resp = _MB.StandardButton.Yes
w._save_review()
with open(frame_csv, newline="", encoding="utf-8") as fh:
    rdr = _csv.DictReader(fh)
    hdr = rdr.fieldnames
    labels_at = {int(r["frame"]): r["label"] for r in rdr}
check("per-frame save kept the per-frame header", hdr == ["frame", "time_s", "label"], str(hdr))
check("per-frame save reflects the relabel", labels_at.get(60) == L2, str(labels_at.get(60)))

# ================= G. Save As to a new file =================
w.seek(20); w._apply_relabel([i for i, s in enumerate(w.segments) if s[0] == 10][0], L1)
FakeFD.saveas = tmp / "frames_copy.csv"
FakeMB.resp = _MB.StandardButton.Yes
w._save_review_as()
check("Save As wrote a new file", (tmp / "frames_copy.csv").exists())
check("Save As made the new file the current document", w.review_csv_path == tmp / "frames_copy.csv")

# ================= H. multi-video CSV can't be saved back =================
w.open_review(VID, multi_csv)
check("multi-video review: schema=frames_multi", w.review_schema == "frames_multi")
w.review_edit_chk.setChecked(True)
w.seek(12)
w._apply_relabel([i for i, s in enumerate(w.segments) if s[0] <= 12 <= s[1]][0], L2) if any(s[0] <= 12 <= s[1] for s in w.segments) else None
check("multi-video: Save/Save-as stay disabled", not w.review_save_btn.isEnabled() and not w.review_saveas_btn.isEnabled())
mdisk = multi_csv.read_bytes()
w._write_review_csv(multi_csv)            # refused
check("multi-video: _write_review_csv refuses (disk unchanged)", multi_csv.read_bytes() == mdisk)

# ================= I. discard guard when leaving review with unsaved edits =================
make_seg_csv(seg_csv)
w.open_review(VID, seg_csv); w.review_edit_chk.setChecked(True)
w.seek(60); w._apply_relabel([i for i, s in enumerate(w.segments) if s[0] == 50][0], L2)
check("dirty before leaving", w.review_dirty)
FakeMB.resp = _MB.StandardButton.Cancel   # cancel the discard
w.open_video(0)                            # try to leave to the folder video
check("Cancel keeps us in review", w.review_mode)
FakeMB.resp = _MB.StandardButton.Discard  # discard and leave
w.open_video(0)
check("Discard leaves review", not w.review_mode)
check("leaving restores Export + hides review controls",
      (not w.export_btn.isHidden()) and w.review_edit_chk.isHidden() and (not w.review_editable))

# ================= J. overlap check before save =================
make_seg_csv(seg_csv)
w.open_review(VID, seg_csv); w.review_edit_chk.setChecked(True)
# drag the L1 span left so it overlaps L0 (different phases) -> cross-phase overlap
seg1 = [s for s in w.segments if s[2] == L1][0]
seg1[0] = 30                               # now [30,80] overlaps L0 [10,40]
w._save_segments()                         # marks dirty (review)
check("overlap present before save", len(core.detect_overlaps(w.segments)) >= 1)
disk_before = seg_csv.read_bytes()
FakeMB.resp = _MB.StandardButton.Cancel    # cancel at the overlap prompt
w._save_review()
check("overlap + Cancel aborts the save (disk unchanged)", seg_csv.read_bytes() == disk_before)
check("still dirty after cancelled save", w.review_dirty)
FakeMB.resp = _MB.StandardButton.Yes       # save anyway (overlap prompt + overwrite prompt both Yes)
w._save_review()
check("overlap + Yes saves", seg_csv.read_bytes() != disk_before and not w.review_dirty)

# ================= K. provenance preserved on review save (workflow finding 1) =================
prov_csv = tmp / "labels_prov.csv"
core.save_segments(prov_csv, [[10, 40, L0, "n1"], [50, 80, L1, ""]], 10.0,
                   video_id="case_4863_run2", subject="4863", side="L", annotator="JN")
w.open_review(VID, prov_csv)              # video name A_L_001 does NOT match the CSV's ids
check("annotator field shows the CSV's annotator", w.annotator_edit.text() == "JN")
w.review_edit_chk.setChecked(True)
w.seek(60); w._apply_relabel([i for i, s in enumerate(w.segments) if s[0] == 50][0], L2)
FakeMB.resp = _MB.StandardButton.Yes
w._save_review()
import csv as _csv2
with open(prov_csv, newline="", encoding="utf-8") as fh:
    rows = list(_csv2.DictReader(fh))
check("save preserves the CSV's video_id/subject/side",
      rows[0]["video_id"] == "case_4863_run2" and rows[0]["subject"] == "4863" and rows[0]["side"] == "L",
      str({k: rows[0][k] for k in ("video_id", "subject", "side")}))
check("save preserves the original annotator (field untouched)", rows[0]["annotator"] == "JN",
      rows[0]["annotator"])
# re-stamping the annotator marks dirty and saves the new value (finding 4)
w.annotator_edit.setText("EKA2")
check("annotator-only edit marks dirty + enables Save", w.review_dirty and w.review_save_btn.isEnabled())
w._save_review()
with open(prov_csv, newline="", encoding="utf-8") as fh:
    rows = list(_csv2.DictReader(fh))
check("re-stamped annotator persisted, ids still original",
      rows[0]["annotator"] == "EKA2" and rows[0]["subject"] == "4863", str(rows[0]["annotator"]))
# leaving review restores the session initials
FakeMB.resp = _MB.StandardButton.Discard
w.open_video(0)
check("leaving review restores the session annotator", w.annotator_edit.text() == "EKA",
      w.annotator_edit.text())

# ================= L. cancelled combo leave does NOT double-prompt (finding 2) =================
make_seg_csv(seg_csv)
w.open_review(VID, seg_csv); w.review_edit_chk.setChecked(True)
w.seek(60); w._apply_relabel([i for i, s in enumerate(w.segments) if s[0] == 50][0], L2)
# User clicks video #1 in the combo while reviewing (entered from index 0):
# Qt fires currentIndexChanged(1) -> open_video(1), then activated(1).
FakeMB.resp = _MB.StandardButton.Cancel
FakeMB.n_question = 0
w.video_box.blockSignals(True); w.video_box.setCurrentIndex(1); w.video_box.blockSignals(False)
w.open_video(1)                            # currentIndexChanged path: dialog #1, user cancels -> revert
check("cancel reverts the combo to the review's entry", w.video_box.currentIndex() == 0)
w._on_video_activated(1)                   # Qt's paired activated(1) arrives next...
check("cancelled leave shows exactly one dialog (no re-prompt from activated)",
      FakeMB.n_question == 1, f"dialogs={FakeMB.n_question}")
check("still in review after the cancelled leave", w.review_mode)
# re-selecting the CURRENT combo entry still leaves review (the activated path must not be dead)
FakeMB.resp = _MB.StandardButton.Discard
w._on_video_activated(w.video_box.currentIndex())
check("activated on the current entry still leaves review", not w.review_mode)

# ================= M. non-canonical per-frame CSV: overwrite refused, Save-as OK (finding 3) =================
noncanon = tmp / "preds.csv"
with open(noncanon, "w", newline="", encoding="utf-8") as fh:
    wtr = _csv2.writer(fh); wtr.writerow(["frame", "time_s", "phase", "confidence"])
    for f in range(100):
        wtr.writerow([f, round(f / 10, 3), L0 if 10 <= f <= 40 else "", 0.9])
w.open_review(VID, noncanon)
check("non-canonical frames file detected", w.review_schema == "frames" and not w.review_frames_canonical)
w.review_edit_chk.setChecked(True)
check("note field stays disabled for a frames-schema review", not w.note_edit.isEnabled())
w.seek(20); w._apply_relabel([i for i, s in enumerate(w.segments) if s[0] == 10][0], L2)
check("dirty but overwrite disabled; Save-as enabled",
      w.review_dirty and (not w.review_save_btn.isEnabled()) and w.review_saveas_btn.isEnabled())
nd = noncanon.read_bytes()
FakeMB.resp = _MB.StandardButton.Yes
w._save_review()                           # refused with a warning
check("Save refuses to overwrite the non-canonical file", noncanon.read_bytes() == nd)
w._write_review_csv(noncanon)              # even a direct Save-as back onto the original is refused
check("Save-as onto the original non-canonical file is refused", noncanon.read_bytes() == nd)
FakeFD.saveas = tmp / "preds_edited.csv"
w._save_review_as()                        # new canonical file
check("Save-as writes a new canonical file", (tmp / "preds_edited.csv").exists())
with open(tmp / "preds_edited.csv", newline="", encoding="utf-8") as fh:
    hdr = next(_csv2.reader(fh))
check("new file has the canonical header", hdr == ["frame", "time_s", "label"], str(hdr))
check("original prediction file untouched", noncanon.read_bytes() == nd)
check("canonical flag set after Save-as (subsequent Save may overwrite the new file)",
      w.review_frames_canonical and w.review_csv_path == tmp / "preds_edited.csv")

# canonical per-frame files keep note editing disabled too (format has no notes column)
w.open_review(VID, frame_csv)
w.review_edit_chk.setChecked(True)
check("canonical frames review also keeps notes disabled", not w.note_edit.isEnabled())
w.review_edit_chk.setChecked(False)

print("\n" + "=" * 60)
n_fail = sum(1 for _, ok, _ in RESULTS if not ok)
print(f"{len(RESULTS)} checks, {n_fail} failed")
sys.exit(1 if n_fail else 0)
