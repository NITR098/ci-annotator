"""
Headless tests for v1.6.0 -- the app-level label library and the Review "show under" picker:
  * Library (pure): registry remember/persist, presets save/load/delete/import, slugs,
    atomic writes, broken files, unwritable root, in-memory mode
  * derive(): registry colours for known names, distinct non-grey colours for unknown
  * canvases: folder taxonomies are remembered; one Library shared by both tabs
  * Review: beside-the-CSV / from-the-CSV / built-in resolution, the picker, the QC view,
    Labels… in editable review stamping the CSV's folder
  * Labels… editor with a library: completer, remembered colours, presets, import, delete
  * wiring: picker only in review; Library.default() honours the env var; the app-name path;
    the REAL app-data folder is never touched by this suite
Prints PASS/FAIL, exits non-zero on any failure.
"""
import json, os, sys, tempfile
from pathlib import Path
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("PYTHONIOENCODING", "utf-8")
LIBDIR = Path(tempfile.mkdtemp(prefix="ci_libdefault_"))
os.environ["CI_ANNOTATOR_DATA_DIR"] = str(LIBDIR)      # any Library.default() in this suite lands here
import numpy as np, cv2
AD = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(AD)); os.chdir(AD)
from PySide6 import QtCore, QtWidgets
QtCore.QCoreApplication.setOrganizationName("BAGL")      # as __main__ does
QtCore.QCoreApplication.setApplicationName("CI Phase Annotator")
import app as ci, core
from annotator.library import Library, ENV_DIR, REGISTRY_FILENAME, PRESETS_DIRNAME, _slug
from annotator.taxonomy import Taxonomy, DEFAULT, FALLBACK_COLOR, PALETTE, TAXONOMY_FILENAME
from annotator.widgets import LabelEditor

_MB = QtWidgets.QMessageBox
ANSWER = {"value": _MB.StandardButton.Yes}
ASKED = []
class FakeMB:
    StandardButton = _MB.StandardButton
    @staticmethod
    def question(parent, title, text, *a, **k):
        ASKED.append((title, text)); return ANSWER["value"]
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
T3 = Taxonomy([("Phase 1", "#1f77b4"), ("Phase 2", "#d62728"), ("Phase 3", "#2ca02c")])

# the real per-user folder must be untouched by everything below
qapp = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
REAL = Path(QtCore.QStandardPaths.writableLocation(QtCore.QStandardPaths.StandardLocation.AppDataLocation))
real_before = (REAL.exists(), sorted(p.name for p in REAL.rglob("*")) if REAL.exists() else [])

# ================= A. Library (pure) =================
mem = Library(None)
check("in-memory: remember works, nothing to save", mem.remember(T3) is True and mem.color_for("Phase 2") == "#d62728")
check("in-memory: no presets, save_preset -> None", mem.presets() == [] and mem.save_preset("x", T3) is None)
check("in-memory: probe is silent", mem.probe() == "")

root = Path(tempfile.mkdtemp(prefix="ci_lib_"))
lib = Library(root)
check("construct: creates nothing", not (root / REGISTRY_FILENAME).exists() and not (root / PRESETS_DIRNAME).exists())
check("probe: writable root -> no warning, still creates nothing", lib.probe() == "" and not (root / PRESETS_DIRNAME).exists())
check("remember: first time -> True + written", lib.remember(T3) is True and (root / REGISTRY_FILENAME).exists())
check("remember: same again -> False (nothing new)", lib.remember(T3) is False)
check("registry file is the documented schema",
      json.loads((root / REGISTRY_FILENAME).read_text())["labels"]["Phase 1"] == "#1f77b4")
check("no .part left behind", not list(root.glob("*.part")))
lib2 = Library(root)
check("registry persists across instances", lib2.color_for("Phase 3") == "#2ca02c" and lib2.color_for("nope") is None)
lib.remember(Taxonomy([("Phase 1", "#000000")]))
check("remember: a new colour for a known name wins (last write)", Library(root).color_for("Phase 1") == "#000000")
lib.remember(T3)

p = lib.save_preset("CI 3-phase", T3)
check("preset: saved as presets/<slug>.json", p == root / PRESETS_DIRNAME / "ci-3-phase.json" and p.exists(), str(p))
check("preset: file is a taxonomy.json with a display name",
      json.loads(p.read_text())["name"] == "CI 3-phase" and Taxonomy.load(p) == T3)
check("preset: listed by display name", lib.presets() == ["CI 3-phase"], str(lib.presets()))
check("preset: load round-trips", lib.load_preset("CI 3-phase") == T3)
check("preset: unknown name -> None", lib.load_preset("nope") is None)
check("slug: punctuation and case fold", _slug("  CI 3 Phase!! ") == "ci-3-phase" and _slug("!!!") == "preset")
check("preset: existing_name_at sees a slug collision",
      lib.existing_name_at("CI 3 phase") == "CI 3-phase" and lib.existing_name_at("other") is None)
lib.save_preset("Fine 13", DEFAULT)
check("preset: two presets, sorted case-insensitively", lib.presets() == ["CI 3-phase", "Fine 13"], str(lib.presets()))
check("preset: delete", lib.delete_preset("Fine 13") is True and lib.presets() == ["CI 3-phase"])
check("preset: delete unknown -> False", lib.delete_preset("Fine 13") is False)
check("preset: empty name / empty taxonomy refused", lib.save_preset("  ", T3) is None and lib.save_preset("x", Taxonomy([])) is None)
# import a folder's taxonomy.json
fold = root / "some_pass"; fold.mkdir()
Taxonomy([("A", "#111111"), ("B", "#222222")]).save(fold / TAXONOMY_FILENAME)
imp = lib.import_taxonomy(fold / TAXONOMY_FILENAME)
check("import: named after its folder, listed, loadable",
      imp is not None and "some_pass" in lib.presets() and lib.load_preset("some_pass").names == ["A", "B"], str(lib.presets()))
check("import: its colours were remembered too", lib.color_for("B") == "#222222")
check("import: a missing / broken file -> None", lib.import_taxonomy(fold / "nope.json") is None)
# broken files never crash
(root / REGISTRY_FILENAME).write_text("{not json", encoding="utf-8")
check("broken labels.json -> empty registry, no crash", Library(root).registry == {})
(root / PRESETS_DIRNAME / "junk.json").write_text("[1,2,3]", encoding="utf-8")
(root / PRESETS_DIRNAME / "empty.json").write_text('{"labels": []}', encoding="utf-8")
check("broken / empty preset files are skipped", set(Library(root).presets()) == {"CI 3-phase", "some_pass"}, str(Library(root).presets()))
lib.remember(T3)                                        # restore a good registry
# unwritable root (a FILE where the folder should be)
bad = root / "notadir"; bad.write_text("x", encoding="utf-8")
ul = Library(bad)
check("unwritable: constructs, presets empty, probe warns",
      ul.presets() == [] and "not writable" in ul.probe(), ul.probe())
check("unwritable: remember keeps working in memory, save fails silently with a warning",
      ul.remember(T3) is True and ul.color_for("Phase 1") == "#1f77b4" and ul.save_preset("x", T3) is None and ul.warning)

# ================= B. derive =================
d = lib.derive(["Phase 2", "0", "1", "Phase 1", "2", "0"])
check("derive: one entry per distinct label, input order",
      d.names == ["Phase 2", "0", "1", "Phase 1", "2"], str(d.names))
check("derive: known names take registry colours", d.color("Phase 2") == "#d62728" and d.color("Phase 1") == "#1f77b4")
unk = [d.color(n) for n in ("0", "1", "2")]
check("derive: unknown names get DISTINCT, non-grey palette colours",
      len(set(unk)) == 3 and FALLBACK_COLOR not in unk and all(c in PALETTE for c in unk), str(unk))
check("derive: skips colours already used by known names", "#d62728" not in unk and "#1f77b4" not in unk)
check("derive: deterministic", lib.derive(["Phase 2", "0", "1", "Phase 1", "2"]) == d)
check("derive: empty -> empty taxonomy", len(lib.derive([])) == 0)

# ================= C. canvases share one library; folders are remembered =================
def make_folder(name, n_videos=1):
    dd = Path(tempfile.mkdtemp(prefix=f"ci_{name}_"))
    for i in range(n_videos):
        vw = cv2.VideoWriter(str(dd / f"V_L_00{i+1}.mp4"), cv2.VideoWriter_fourcc(*"mp4v"), 10.0, (64, 48))
        for f in range(100):
            vw.write(np.full((48, 64, 3), f % 255, np.uint8))
        vw.release()
    return dd

A = make_folder("A")
B = make_folder("B")
(B / core.ANNOT_DIRNAME).mkdir()
TB = Taxonomy([("Approach", "#e6550d"), ("Implant", "#31a354")])
TB.save(B / core.ANNOT_DIRNAME / TAXONOMY_FILENAME)
shared = Library(Path(tempfile.mkdtemp(prefix="ci_shared_")))
w = ci.Annotator(video_dir=A, library=shared)
check("standalone canvas without a library gets an in-memory one", ci.Annotator(video_dir=A).library.root is None)
check("a folder without taxonomy.json remembers nothing", shared.registry == {})
w.load_folder(B)
check("load_folder: the folder's taxonomy.json is remembered", shared.color_for("Approach") == "#e6550d")
w.exported = True; w.load_folder(A)
w._set_taxonomy(T3)
check("Labels… Save remembers the new labels", shared.color_for("Phase 3") == "#2ca02c")
r = ci.Annotator(video_dir=A, mode="review", library=shared)
check("both canvases hold the SAME Library object", r.library is w.library)

# ================= D. Review: resolution, picker, QC view =================
check("picker hidden on the annotate tab", w.review_tax_box.isHidden() and w.review_tax_lbl.isHidden())
check("picker hidden on the review tab before anything is open", r.review_tax_box.isHidden())
# (1) a CSV WITHOUT taxonomy.json beside it, with labels the registry knows and one it does not
csv_dir = A / "model_out"; csv_dir.mkdir()
pf = csv_dir / "pred.csv"
pf.write_text("frame,label\n" + "".join(f"{i},Phase 2\n" for i in range(30))
              + "".join(f"{i},0\n" for i in range(30, 60)) + "".join(f"{i},Phase 1\n" for i in range(60, 100)), encoding="utf-8")
r.open_review(A / "V_L_001.mp4", pf)
check("review: picker shown once a file is open", not r.review_tax_box.isHidden())
check("review: no taxonomy.json beside -> 'From the CSV' is selected", r.review_tax_box.currentData() == "csv", str(r.review_tax_box.currentData()))
check("review: buttons = the CSV's labels in first-appearance order",
      [b.text() for b in r.label_btns] == ["1. Phase 2", "2. 0", "3. Phase 1"], str([b.text() for b in r.label_btns]))
check("review: known names in their registry colours", r.tax.color("Phase 2") == "#d62728" and r.tax.color("Phase 1") == "#1f77b4")
check("review: the unknown '0' has its own non-grey colour", r.tax.color("0") != FALLBACK_COLOR and r.tax.color("0") in PALETTE)
check("review: 'Beside the CSV' is NOT offered (there is none)", r.review_tax_box.findData("beside") == -1)
check("review: no presets yet -> none offered",
      not any(str(r.review_tax_box.itemData(i)).startswith("preset:") for i in range(r.review_tax_box.count())))
shared.save_preset("CI 3-phase", T3)
r._populate_review_picker()                              # what showPopup does
check("review: a preset saved on the OTHER canvas's library appears on popup refresh",
      r.review_tax_box.findData("preset:CI 3-phase") >= 0)
check("review: refresh kept the current choice", r.review_tax_box.currentData() == "csv")
# the QC view: show under the 3-phase preset -> '0' is a straggler
r.review_tax_box.setCurrentIndex(r.review_tax_box.findData("preset:CI 3-phase"))
check("QC view: buttons are the preset's", [b.text() for b in r.label_btns] == ["1. Phase 1", "2. Phase 2", "3. Phase 3"])
check("QC view: the straggler paints grey and is marked in the stats",
      r.timeline.tax.color("0") == FALLBACK_COLOR and "0" in r.stats.toPlainText() and "(not in taxonomy)" in r.stats.toPlainText(),
      r.stats.toPlainText())
check("QC view: status names the straggler", "NOT in it: 0" in r.status.currentMessage(), r.status.currentMessage())
r.review_tax_box.setCurrentIndex(r.review_tax_box.findData("builtin"))
check("built-in view: 13 buttons, all three CSV labels are stragglers",
      len(r.label_btns) == 13 and "3 label(s) in this CSV are NOT in it" in r.status.currentMessage(), r.status.currentMessage())
r.review_tax_box.setCurrentIndex(r.review_tax_box.findData("csv"))
check("back to 'From the CSV': colours restored, every label is in it",
      r.tax.color("0") != FALLBACK_COLOR and "every label in this CSV is in it" in r.status.currentMessage())
# 'From the CSV' is a view: editing needs a full set, so Edit labels switches (and says so)
r.review_edit_chk.setChecked(True)
check("edit under 'From the CSV' -> switches to the built-in set (no taxonomy.json beside) and says so",
      r.review_tax_box.currentData() == "builtin" and len(r.label_btns) == 13
      and "full phase set" in r.status.currentMessage(), r.status.currentMessage())
r._apply_relabel(0, L2)
check("...so a relabel to a phase the CSV lacks now works", r.segments[0][2] == L2, str(r.segments[0]))
r.review_edit_chk.setChecked(False); r.review_dirty = False
# (2) a CSV WITH taxonomy.json beside it
seg_dir = A / "pass3"; seg_dir.mkdir()
T3.save(seg_dir / TAXONOMY_FILENAME)
core.save_segments(seg_dir / "V_L_001.csv", [[0, 40, "Phase 1", ""], [41, 80, L0, ""]], 10.0)
r.review_dirty = False
r.open_review(A / "V_L_001.mp4", seg_dir / "V_L_001.csv")
check("review: taxonomy.json beside -> 'Beside the CSV' selected, its buttons",
      r.review_tax_box.currentData() == "beside" and [b.text() for b in r.label_btns] == ["1. Phase 1", "2. Phase 2", "3. Phase 3"])
check("review: the legacy Mastoidectomy span is a straggler under it", r.timeline.tax.color(L0) == FALLBACK_COLOR)
check("review: 'From the CSV' is still offered as an alternative", r.review_tax_box.findData("csv") >= 0)
# (3) Labels… in review: off when read-only, on with Edit labels, saves beside the CSV
check("review: Labels… disabled while read-only", not r.labels_btn.isEnabled())
r.review_edit_chk.setChecked(True)
check("review: Labels… enabled with Edit labels", r.labels_btn.isEnabled())
check("edit under 'Beside the CSV' keeps it (already a full set)", r.review_tax_box.currentData() == "beside")
r._set_taxonomy(Taxonomy([("Phase 1", "#1f77b4"), ("Mastoidectomy", "#9467bd")]))
check("review: Labels… Save wrote taxonomy.json BESIDE the reviewed CSV",
      Taxonomy.load(seg_dir / TAXONOMY_FILENAME).names == ["Phase 1", "Mastoidectomy"])
check("review: ...and the picker now shows 'Beside the CSV' with the new set",
      r.review_tax_box.currentData() == "beside" and len(r.label_btns) == 2)
check("review: nothing written to the annotate folder", not (A / core.ANNOT_DIRNAME / TAXONOMY_FILENAME).exists()
      or Taxonomy.load(A / core.ANNOT_DIRNAME / TAXONOMY_FILENAME) == T3)
r.review_edit_chk.setChecked(False); r.review_dirty = False
# (4) an empty CSV -> built-in
empty = csv_dir / "empty.csv"; empty.write_text("frame,label\n", encoding="utf-8")
r.open_review(A / "V_L_001.mp4", empty)
check("review: empty CSV -> built-in phases", r.review_tax_box.currentData() == "builtin" and len(r.label_btns) == 13)

# ================= E. Labels… editor with a library =================
ed = LabelEditor(w.tax, {}, parent=w, library=shared)
check("editor: preset buttons exist with a library", hasattr(ed, "preset_btn") and hasattr(ed, "save_preset_btn"))
check("editor: says where presets live and offers to open the folder",
      hasattr(ed, "open_folder_btn") and ed.open_folder_btn.isEnabled()
      and str(shared.root) in ed.open_folder_btn.toolTip(), ed.open_folder_btn.toolTip())
check("editor: in-memory library -> Open folder is disabled",
      not LabelEditor(w.tax, {}, parent=w, library=Library(None)).open_folder_btn.isEnabled())
check("editor: no preset buttons without one", not hasattr(LabelEditor(w.tax, {}, parent=w), "preset_btn"))
check("editor: name fields have a completer over the registry",
      ed.table.cellWidget(0, 1).completer() is not None
      and "Approach" in [ed.table.cellWidget(0, 1).completer().model().index(i, 0).data()
                         for i in range(ed.table.cellWidget(0, 1).completer().model().rowCount())])
ed.add_label("Approach")
check("editor: adding a remembered name brings its colour", ed._rows()[-1] == ("Approach", "#e6550d"), str(ed._rows()[-1]))
ed.add_label()                                          # blank auto row
ed.set_name(ed.table.rowCount() - 1, "Implant")
check("editor: typing a remembered name into an auto row fills its colour", ed._rows()[-1] == ("Implant", "#31a354"), str(ed._rows()[-1]))
ed.set_color(ed.table.rowCount() - 1, "#abcdef")
ed.set_name(ed.table.rowCount() - 1, "Approach2"); ed.set_name(ed.table.rowCount() - 1, "Approach")
check("editor: a user-picked colour is NOT overridden by a known name", ed._rows()[-1][1] == "#abcdef")
ed.remove_row(ed.table.rowCount() - 1); ed.remove_row(ed.table.rowCount() - 1)
ASKED.clear()
check("editor: save_as_preset writes it and remembers the name",
      ed.save_as_preset("My set") and shared.load_preset("My set") == ed.result_taxonomy() and ed.loaded_preset == "My set")
ANSWER["value"] = _MB.StandardButton.Cancel; ASKED.clear()
ed.add_label("Extra", "#123456")
check("editor: saving over an existing preset asks; Cancel leaves it",
      ed.save_as_preset("My set") is False and ASKED and "Overwrite" in ASKED[-1][0]
      and "Extra" not in shared.load_preset("My set").names)
ANSWER["value"] = _MB.StandardButton.Yes
check("editor: ...Yes overwrites", ed.save_as_preset("My set") and "Extra" in shared.load_preset("My set").names)
check("editor: a slug collision is treated as the same preset",
      (ASKED.clear(), ed.save_as_preset("my SET"))[1] and "same file as" in ASKED[-1][1], str(ASKED[-1:]))
check("editor: load_preset_named replaces the table", ed.load_preset_named("CI 3-phase") and ed._rows() == T3.labels)
check("editor: load of an unknown preset fails cleanly", ed.load_preset_named("nope") is False and "not found" in ed.status_lbl.text())
check("editor: import_file brings a folder's taxonomy.json in and loads it",
      ed.import_file(B / core.ANNOT_DIRNAME / TAXONOMY_FILENAME) and ed._rows() == TB.labels
      and core.ANNOT_DIRNAME in shared.presets())
ANSWER["value"] = _MB.StandardButton.Cancel
check("editor: delete asks; Cancel keeps it", ed.delete_preset_named("CI 3-phase") is False and "CI 3-phase" in shared.presets())
ANSWER["value"] = _MB.StandardButton.Yes
check("editor: delete removes it", ed.delete_preset_named("CI 3-phase") is True and "CI 3-phase" not in shared.presets())
ed._fill_preset_menu()
texts = [a.text() for a in ed.preset_menu.actions()]
check("editor: the preset menu lists presets, Import…, and a Delete submenu",
      "my SET" in texts and "Import taxonomy.json…" in texts and "Delete preset" in texts, str(texts))
ed.deleteLater()

# ================= F. wiring: default(), app-name path, the real folder =================
check("Library.default() honours the env var", Library.default().root == LIBDIR)
saved_env = os.environ.pop(ENV_DIR)
import annotator.library as libmod
from annotator.paths import PORTABLE_DIR, LIBRARY_DIRNAME
beside = PORTABLE_DIR / LIBRARY_DIRNAME
beside_before = beside.exists()
d = Library.default()
check("Library.default(): beside the app (portable) when that folder is writable",
      d.root == beside and PORTABLE_DIR == AD, f"{d.root}  (app dir {PORTABLE_DIR})")
check("constructing it created nothing beside the app", beside.exists() == beside_before)
check("...nor in the per-user app-data folder",
      real_before == (REAL.exists(), sorted(p.name for p in REAL.rglob("*")) if REAL.exists() else []))
# an app sitting somewhere read-only (/Applications, Program Files) falls back to app-data
ro = Path(tempfile.mkdtemp(prefix="ci_ro_")); os.chmod(ro, 0o555)
libmod.PORTABLE_DIR = ro
try:
    d2 = Library.default()
    check("Library.default(): read-only app folder -> Qt's app-data path under <org>/<app>",
          str(d2.root).endswith(os.path.join("BAGL", "CI Phase Annotator")), str(d2.root))
    check("...still creating nothing",
          real_before == (REAL.exists(), sorted(p.name for p in REAL.rglob("*")) if REAL.exists() else []))
finally:
    libmod.PORTABLE_DIR = PORTABLE_DIR
    os.chmod(ro, 0o755)
os.environ[ENV_DIR] = saved_env
mw = ci.MainWindow(video_dir=A)
check("MainWindow: one Library for both tabs, from the env dir",
      mw.annotate_tab.library is mw.review_tab.library and mw.annotate_tab.library.root == LIBDIR)
check("MainWindow: probe on a writable dir raised no warning", mw.annotate_tab.library.warning == "")
mw.annotate_tab._set_taxonomy(T3)
check("MainWindow: a save on the annotate tab lands in the env dir", (LIBDIR / REGISTRY_FILENAME).exists())
for c in mw.canvases():
    c.review_dirty = False
mw.close()
real_after = (REAL.exists(), sorted(p.name for p in REAL.rglob("*")) if REAL.exists() else [])
check("the REAL per-user app-data folder is untouched by this suite", real_after == real_before, f"{REAL}")
check("the repo's own library/ folder is untouched by this suite", beside.exists() == beside_before, str(beside))
r.shutdown(); w.shutdown()

print("\n" + "=" * 60)
n_fail = sum(1 for _, ok, _ in RESULTS if not ok)
print(f"{len(RESULTS)} checks, {n_fail} failed")
sys.exit(1 if n_fail else 0)
