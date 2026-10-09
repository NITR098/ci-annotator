"""
Headless tests for v1.5.0 -- the editable, per-folder phase taxonomy:
  * Taxonomy (pure): load / save / defaults / colour + text-colour fallbacks
  * per-folder switching: taxonomy.json beside the CSVs drives the buttons and hotkeys
  * Annotations… copy-in carries taxonomy.json along (and never overwrites)
  * mid-migration: a video holding old AND new labels keeps both visible everywhere
  * Merge labels…: the mapping-table commit, remembered mapping, one undo, gates
  * Labels… editor: the non-modal model (add / remove / move / recolour / validate)
  * Review: a CSV shows under the taxonomy that sits beside it
Prints PASS/FAIL, exits non-zero on any failure.
"""
import json, os, sys, tempfile
from pathlib import Path
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("PYTHONIOENCODING", "utf-8")
import numpy as np, cv2
AD = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(AD)); os.chdir(AD)
from PySide6 import QtWidgets
import app as ci, core
from annotator.taxonomy import Taxonomy, DEFAULT, FALLBACK_COLOR, TAXONOMY_FILENAME, text_color_for
from annotator.widgets import LabelEditor, MergeDialog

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

RESULTS = []
def check(name, cond, detail=""):
    RESULTS.append((name, bool(cond), detail))
    print(f"[{'PASS' if cond else 'FAIL'}] {name}" + (f"  -- {detail}" if detail else ""))

L0, L1, L2 = core.LABEL_NAMES[0], core.LABEL_NAMES[1], core.LABEL_NAMES[2]
T3 = Taxonomy([("Phase 1", "#1f77b4"), ("Phase 2", "#d62728"), ("Phase 3", "#ffee88")])

# ================= A. Taxonomy (pure) =================
tmpd = Path(tempfile.mkdtemp(prefix="ci_tax_"))
check("DEFAULT is the built-in 13, in order", DEFAULT.names == core.LABEL_NAMES and len(DEFAULT) == 13)
check("load: missing file -> DEFAULT", Taxonomy.load(tmpd / "nope.json") is DEFAULT)
(tmpd / "bad.json").write_text("{not json", encoding="utf-8")
check("load: malformed file -> DEFAULT", Taxonomy.load(tmpd / "bad.json") is DEFAULT)
(tmpd / "empty.json").write_text('{"labels": []}', encoding="utf-8")
check("load: empty label list -> DEFAULT (never zero buttons)", Taxonomy.load(tmpd / "empty.json") is DEFAULT)
(tmpd / "junk.json").write_text('{"labels": [{"name": ""}, {"nope": 1}, 3]}', encoding="utf-8")
check("load: only unusable rows -> DEFAULT", Taxonomy.load(tmpd / "junk.json") is DEFAULT)
T3.save(tmpd / "t3.json")
back = Taxonomy.load(tmpd / "t3.json")
check("save -> load round-trips names, colours and order", back == T3 and back.names == ["Phase 1", "Phase 2", "Phase 3"])
check("save: file is the documented schema",
      json.loads((tmpd / "t3.json").read_text())["labels"][0] == {"name": "Phase 1", "color": "#1f77b4"})
check("color: unknown label -> grey fallback", T3.color("Mastoidectomy") == FALLBACK_COLOR)
check("color: bad hex in the file -> grey fallback", Taxonomy([("A", "red")]).color("A") == FALLBACK_COLOR)
check("dedup: a duplicate name keeps the first", Taxonomy([("A", "#111111"), ("A", "#222222")]).labels == [("A", "#111111")])
check("blank names are dropped", Taxonomy([("", "#111111"), ("B", "#222222")]).names == ["B"])
check("index: present / absent", T3.index("Phase 2") == 1 and T3.index("nope") == -1)
check("text colour: pale -> black, dark -> white",
      text_color_for("#ffee88") == "#000000" and text_color_for("#1f77b4") == "#ffffff")
check("text colour: garbage -> white (never raises)", text_color_for("") == "#ffffff")
check("__contains__", "Phase 3" in T3 and "Sizing" not in T3)

# ================= B. per-folder switching =================
def make_folder(name, n_videos=1):
    d = Path(tempfile.mkdtemp(prefix=f"ci_{name}_"))
    for i in range(n_videos):
        vw = cv2.VideoWriter(str(d / f"V_L_00{i+1}.mp4"), cv2.VideoWriter_fourcc(*"mp4v"), 10.0, (64, 48))
        for f in range(100):
            vw.write(np.full((48, 64, 3), f % 255, np.uint8))
        vw.release()
    return d

qapp = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
A = make_folder("A", 2)
B = make_folder("B")
(B / core.ANNOT_DIRNAME).mkdir()
T3.save(B / core.ANNOT_DIRNAME / TAXONOMY_FILENAME)

w = ci.Annotator(video_dir=A)
check("folder without taxonomy.json -> 13 buttons", len(w.label_btns) == 13 and w.tax == DEFAULT)
check("buttons are numbered in taxonomy order", w.label_btns[0].text() == f"1. {L0}")
w.set_active_label(8)
check("active label 9 selected under 13", w.active_idx == 8)
w.load_folder(B)
check("folder with taxonomy.json -> its 3 buttons",
      [b.text() for b in w.label_btns] == ["1. Phase 1", "2. Phase 2", "3. Phase 3"], str([b.text() for b in w.label_btns]))
check("active_idx clamped after a 13 -> 3 shrink", w.active_idx == 2, str(w.active_idx))
# the old buttons must be gone from the canvas at once -- deleteLater alone leaves them
# parented (and painted over the video) until the event loop reaps them
leftover = [b for b in w.findChildren(QtWidgets.QPushButton)
            if b.text()[:1].isdigit() and ". " in b.text() and b not in w.label_btns]
check("rebuild: no orphaned label buttons linger on the canvas", leftover == [],
      str([b.text() for b in leftover]))
check("button carries the taxonomy colour", "#d62728" in w.label_btns[1].styleSheet())
check("pale button gets black text", "color:#000000" in w.label_btns[2].styleSheet(), w.label_btns[2].styleSheet())
w.set_active_label(0); w.set_active_label(7)
check("hotkey 8 under 3 labels is a no-op", w.active_idx == 0)
w.set_active_label(2); w.seek(10); w.mark_start(); w.seek(30); w.mark_end()
check("marking uses the folder's own label names", w.segments == [[10, 30, "Phase 3", ""]], str(w.segments))
check("timeline widgets received the taxonomy", w.timeline.tax == T3 and w.tracks.tax == T3)
check("SegmentEditor gets the folder's names",
      ci.SegmentEditor(w.segments, 100, 10.0, parent=w, label_names=w.tax.names).table.cellWidget(0, 0).count() == 3)
w.exported = True
w.load_folder(A)
check("switching back restores the 13", len(w.label_btns) == 13 and w.tax == DEFAULT)

# ================= C. Annotations… copy-in carries taxonomy.json =================
w.segments = [[0, 20, L0, ""]]; w._save_segments(); w.exported = True
T3.save(w.annot_dir / TAXONOMY_FILENAME)          # A's own pass now has a custom taxonomy
w._apply_taxonomy(Taxonomy.load(w.annot_dir / TAXONOMY_FILENAME))
C = A / "annotations_3phase"
ANSWER["value"] = _MB.StandardButton.Yes; ASKED.clear()
w._set_annot_dir(C)
check("copy-in (Yes): the CSV came along", (C / "V_L_001.csv").exists())
check("copy-in (Yes): taxonomy.json came along", (C / TAXONOMY_FILENAME).exists()
      and Taxonomy.load(C / TAXONOMY_FILENAME) == T3)
check("copy-in: the new folder is shown under the copied taxonomy", w.tax == T3 and len(w.label_btns) == 3)
# never overwrite a target's own taxonomy
D = A / "annotations_other"; D.mkdir()
own = Taxonomy([("Only", "#123456")]); own.save(D / TAXONOMY_FILENAME)
w.exported = True; ANSWER["value"] = _MB.StandardButton.Yes
w._set_annot_dir(D)
check("copy-in: a target's existing taxonomy.json is never overwritten",
      Taxonomy.load(D / TAXONOMY_FILENAME) == own and w.tax == own, str(w.tax))
# "No" copies nothing, including the taxonomy
E = A / "annotations_no"; E.mkdir()
w.exported = True; ANSWER["value"] = _MB.StandardButton.No
w._set_annot_dir(E)
check("copy-in (No): no taxonomy.json copied -> built-in 13", not (E / TAXONOMY_FILENAME).exists() and w.tax == DEFAULT)
ANSWER["value"] = _MB.StandardButton.Yes
w.exported = True
w._set_annot_dir(C)                                # back to the 3-phase pass for the next sections
check("back on the 3-phase pass", w.tax == T3)

# ================= D. mid-migration: old + new labels in one video =================
w.segments = [[0, 30, L0, "drill"], [31, 60, "Phase 1", ""], [61, 90, L1, ""]]; w.refresh()
stats = w.stats.toPlainText()
check("stats: legacy labels are still listed, and marked",
      L0 in stats and L1 in stats and "Phase 1" in stats and "(not in taxonomy)" in stats, stats)
check("stats: taxonomy labels come first", stats.index("Phase 1") < stats.index(L0))
check("tracks: one row per label present, taxonomy first", w.tracks.rows == ["Phase 1", L0, L1], str(w.tracks.rows))
check("timeline paints a legacy label grey", w.timeline.tax.color(L0) == FALLBACK_COLOR)
chips = [n for n, _ in w._chip_labels(L0)]
check("relabel chips offer the legacy label AND the taxonomy", chips[0] == L0 and chips[1:] == T3.names, str(chips))
w._apply_relabel(0, "Phase 2")
check("relabel: legacy -> taxonomy label works", w.segments[0][2] == "Phase 2")
# that was the ONLY span carrying L0, so L0 is now in neither the taxonomy nor the file:
# relabel-back is refused (no phantom labels), and Ctrl+Z is the recovery path
w._apply_relabel(0, L0)
check("relabel: a legacy label no longer in the file is not a target", w.segments[0][2] == "Phase 2")
w.undo_last()
check("relabel: undo brings the legacy label back", w.segments[0][2] == L0, str(w.segments))
w.segments[2][2] = L0                              # a second L0 span -> L0 is present again
w._apply_relabel(0, "Phase 2"); w._apply_relabel(0, L0)
check("relabel: back to a legacy label that IS still in the file works", w.segments[0][2] == L0)
w.segments[2][2] = L1
w.seek(45)
w._apply_retag(1, 45, 60, "Phase 3")
check("split under the new taxonomy", any(s[2] == "Phase 3" for s in w.segments), str(w.segments))
w.undo_last()

# ================= E. Merge labels… =================
seg_csv = C / "V_L_001.csv"
log_txt = A / "annotations_3phase" / core.LOG_DIRNAME / "V_L_001.log"
w.segments = [[0, 50, L0, "a"], [51, 100, L1, "b"], [101, 150, "Electrode Loading", ""]]
w.nframes = 200; w.refresh(); w.exported = True; w._last_merge = {}
present = w._present_labels()
check("present labels: {label: frames}, taxonomy order first then legacy",
      list(present) == [L0, L1, "Electrode Loading"] and present[L0] == 51, str(present))
w._apply_merge({L0: "Phase 1", L1: "Phase 1"})
check("merge: mapped spans relabeled and folded into one",
      w.segments == [[0, 100, "Phase 1", "a; b"], [101, 150, "Electrode Loading", ""]], str(w.segments))
check("merge: clears exported", w.exported is False)
check("merge: saved to disk", core.load_segments(seg_csv)[0][2] == "Phase 1")
check("merge: logged", "merge labels -> " in log_txt.read_text(encoding="utf-8"))
check("merge: remembered for the next video", w._last_merge == {L0: "Phase 1", L1: "Phase 1"}, str(w._last_merge))
check("merge: status says what happened", "2 span(s) relabeled" in w.status.currentMessage()
      and "1 folded" in w.status.currentMessage(), w.status.currentMessage())
w.undo_last()
check("merge: ONE undo restores the original list, notes included",
      w.segments == [[0, 50, L0, "a"], [51, 100, L1, "b"], [101, 150, "Electrode Loading", ""]], str(w.segments))
before = [list(s) for s in w.segments]; w.exported = True
w._apply_merge({L0: L0, "NotHere": "Phase 2"})
check("merge: identity rows and absent labels are a true no-op",
      [list(s) for s in w.segments] == before and w.exported is True and "no changes" in w.status.currentMessage())
w._apply_merge({})
check("merge: empty mapping is a no-op", [list(s) for s in w.segments] == before)

# the dialog model (never exec'd): pre-filled from the remembered mapping
dlg = MergeDialog(w._present_labels(), w.tax.names, w._last_merge, parent=w)
check("dialog: one row per label present", dlg.table.rowCount() == 3)
check("dialog: opens pre-filled from the remembered mapping",
      dlg._combos[L0].currentText() == "Phase 1" and dlg._combos[L1].currentText() == "Phase 1")
check("dialog: an unmapped label defaults to itself", dlg._combos["Electrode Loading"].currentText() == "Electrode Loading")
check("dialog: targets = taxonomy + legacy labels present",
      [dlg._combos[L0].itemText(i) for i in range(dlg._combos[L0].count())] == T3.names + [L0, L1, "Electrode Loading"])
dlg.set_target("Electrode Loading", "Phase 2")
check("dialog: mapping() returns only the changed rows",
      dlg.mapping() == {L0: "Phase 1", L1: "Phase 1", "Electrode Loading": "Phase 2"}, str(dlg.mapping()))
dlg.deleteLater()
# folding a whole pass lists every change: the status line must wrap, not widen the dialog
many = {f"legacy phase number {i}": 10 for i in range(12)}
wide = MergeDialog(many, ["coarse"], {k: "coarse" for k in many}, parent=w)
check("dialog: a long change list wraps instead of widening the dialog",
      wide.minimumSizeHint().width() < 900, str(wide.minimumSizeHint().width()))
wide.deleteLater()

# gates
w.lock_chk.setChecked(True)
w._apply_merge({L0: "Phase 1"})
check("merge: works under the lock (deliberate editor, like Edit spans)", w.segments[0][2] == "Phase 1")
w.undo_last(); w.lock_chk.setChecked(False)
pf = A / "review_frames.csv"
pf.write_text("frame,label\n" + "".join(f"{i},{L0}\n" for i in range(100)), encoding="utf-8")
w.exported = True
w.open_review(A / "V_L_001.mp4", pf)
before_rev = [list(s) for s in w.segments]
w._apply_merge({L0: "Phase 1"})
check("merge: blocked in read-only review", [list(s) for s in w.segments] == before_rev)
check("Labels… is disabled in review (no folder to save into)", not w.labels_btn.isEnabled())
w.review_edit_chk.setChecked(True)
w._apply_merge({L0: L1})
check("merge: allowed in editable review, marks dirty", w.segments[0][2] == L1 and w.review_dirty)
check("Labels… is enabled in editable review (it stamps the reviewed CSV's folder)", w.labels_btn.isEnabled())
w.review_edit_chk.setChecked(False); w.review_dirty = False
w.video_box.activated.emit(0)
check("left review; Labels… enabled again; folder taxonomy restored",
      not w.review_mode and w.labels_btn.isEnabled() and w.tax == T3)

# ================= F. Labels… editor (non-modal model) =================
w.segments = [[0, 50, "Phase 1", ""], [51, 80, L0, ""]]; w._save_segments()
usage = w._label_usage()
check("usage: counts videos and frames per label across the folder",
      usage["Phase 1"] == (1, 51) and usage[L0][0] >= 1, str(usage))
ed = LabelEditor(w.tax, usage, parent=w)
check("editor: rows = the taxonomy", ed.table.rowCount() == 3 and ed._rows() == T3.labels)
check("editor: usage shown per row", "51 frames" in ed.table.item(0, 2).text(), ed.table.item(0, 2).text())
ed.add_label("Phase 4")
check("editor: add appends with the next unused palette colour",
      ed._rows()[3][0] == "Phase 4" and ed._rows()[3][1] not in {c for _, c in T3.labels})
ed.set_color(3, "#abcdef")
check("editor: recolour", ed._rows()[3][1] == "#abcdef")
ed.move_row(3, -1)
check("editor: move up", [n for n, _ in ed._rows()] == ["Phase 1", "Phase 2", "Phase 4", "Phase 3"])
ed.set_name(2, "Phase 1")
check("editor: duplicate name is refused", "duplicate" in ed._validate(), ed._validate())
ed.set_name(2, "")
check("editor: empty name is refused", "name" in ed._validate())
ed.set_name(2, "Phase 4")
check("editor: valid again", ed._validate() == "")
ASKED.clear(); ANSWER["value"] = _MB.StandardButton.Cancel
ed.remove_row(0)                                   # "Phase 1" is in use -> asks, we cancel
check("editor: removing an in-use label asks first, Cancel keeps it",
      ed.table.rowCount() == 4 and ASKED and "in use" in ASKED[-1][0].lower(), str(ASKED[-1:]))
ANSWER["value"] = _MB.StandardButton.Yes
ed.remove_row(0)
check("editor: Yes removes it from the list", [n for n, _ in ed._rows()] == ["Phase 2", "Phase 4", "Phase 3"])
ed.remove_row(0); ed.remove_row(0); ed.remove_row(0)
check("editor: cannot save an empty list", "at least one" in ed._validate())
ed.add_label("Solo", "#112233")
check("editor: result_taxonomy reflects the table", ed.result_taxonomy().labels == [("Solo", "#112233")])
ed.deleteLater()

# applying a new taxonomy through the canvas: saved, buttons rebuilt, spans kept
new_tax = Taxonomy([("Phase 2", "#d62728"), ("Phase 3", "#ffee88")])   # drops Phase 1, which is in use
w._set_taxonomy(new_tax)
check("set_taxonomy: written beside the CSVs", Taxonomy.load(C / TAXONOMY_FILENAME) == new_tax)
check("set_taxonomy: buttons rebuilt", [b.text() for b in w.label_btns] == ["1. Phase 2", "2. Phase 3"])
check("set_taxonomy: spans of the removed label are KEPT", w.segments[0][2] == "Phase 1", str(w.segments))
check("set_taxonomy: ...and still counted in the stats", "Phase 1" in w.stats.toPlainText() and "(not in taxonomy)" in w.stats.toPlainText())
check("set_taxonomy: status names what was removed", "removed: Phase 1" in w.status.currentMessage(), w.status.currentMessage())
check("set_taxonomy: logged", "taxonomy -> 2 label(s)" in log_txt.read_text(encoding="utf-8"))

# ================= G. Review shows the taxonomy beside the CSV =================
r = ci.Annotator(video_dir=A, mode="review")
check("review canvas starts on the built-in 13", len(r.label_btns) == 13)
r.open_review(A / "V_L_001.mp4", C / "V_L_001.csv")   # C has taxonomy.json (now 2 labels)
check("review: a CSV with taxonomy.json beside it shows those buttons",
      [b.text() for b in r.label_btns] == ["1. Phase 2", "2. Phase 3"], str([b.text() for b in r.label_btns]))
check("review: Labels… is shown but disabled on the review tab until Edit labels",
      not r.labels_btn.isHidden() and not r.labels_btn.isEnabled())
r.review_dirty = False
r.open_review(A / "V_L_001.mp4", pf)                   # pf sits in A (no taxonomy.json)
check("review: a CSV without one -> derived from its own labels",
      r.review_tax_box.currentData() == "csv" and [b.text() for b in r.label_btns] == [f"1. {L0}"],
      str([b.text() for b in r.label_btns]))
r.shutdown()

# ================= H. wiring =================
check("Labels… sits in the top bar; Merge labels… in the timeline header",
      hasattr(w, "labels_btn") and hasattr(w, "merge_btn") and w.merge_btn.text() == "Merge labels…")
check("shortcuts: digits 1-9 are all bound (taxonomy can change at runtime)",
      {str(i) for i in range(1, 10)} <= {s.key().toString() for s in w.findChildren(ci.QtGui.QShortcut)})

print("\n" + "=" * 60)
n_fail = sum(1 for _, ok, _ in RESULTS if not ok)
print(f"{len(RESULTS)} checks, {n_fail} failed")
sys.exit(1 if n_fail else 0)
