"""
Headless tests for the numeric span editor (SegmentEditor + _edit_spans).
Prints PASS/FAIL, exits non-zero on any failure.
"""
import os
import sys
import tempfile
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("PYTHONIOENCODING", "utf-8")

import numpy as np
import cv2

ANNOT_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ANNOT_DIR))
os.chdir(ANNOT_DIR)

from PySide6 import QtWidgets, QtCore  # noqa: E402
import app as ci  # noqa: E402
import core  # noqa: E402
import annotator.window.editing as editing_mod  # _edit_spans resolves SegmentEditor here  # noqa: E402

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

def spins(dlg, r):
    return dlg.table.cellWidget(r, 1), dlg.table.cellWidget(r, 2)
def combo(dlg, r):
    return dlg.table.cellWidget(r, 0)

tmp = Path(tempfile.mkdtemp(prefix="ci_csvedit_"))
vw = cv2.VideoWriter(str(tmp / "E_L_001.mp4"), cv2.VideoWriter_fourcc(*"mp4v"), 10.0, (64, 48))
for i in range(200):
    vw.write(np.full((48, 64, 3), i % 255, np.uint8))
vw.release()

qapp = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
w = ci.Annotator(video_dir=tmp)
w.exported = True
L0, L1 = core.LABEL_NAMES[0], core.LABEL_NAMES[1]

# ---------- build the dialog from segments (with a cross-phase overlap) ----------
w.segments = [[10, 50, L0, "a"], [45, 90, L1, "b"]]   # overlap 45-50
dlg = ci.SegmentEditor(w.segments, w.nframes, w.fps, parent=w, default_start=w.cur)
check("dialog builds one row per segment", dlg.table.rowCount() == 2, str(dlg.table.rowCount()))
check("rows sorted by start (row0 = frame 10)", spins(dlg, 0)[0].value() == 10, str(spins(dlg, 0)[0].value()))
check("row0 phase is L0", combo(dlg, 0).currentText() == L0)
check("row1 phase is L1", combo(dlg, 1).currentText() == L1)
check("row0 note preserved", dlg.table.item(0, 4).text() == "a")
check("editing does NOT touch the caller's live segments",
      w.segments == [[10, 50, L0, "a"], [45, 90, L1, "b"]])

# spinboxes clamp to the video length
check("start spin max is nframes-1", spins(dlg, 0)[0].maximum() == w.nframes - 1, str(spins(dlg, 0)[0].maximum()))

# read-back matches the widgets
segs = dlg._current_segments()
check("_current_segments reads the table", segs == [[10, 50, L0, "a"], [45, 90, L1, "b"]], str(segs))
check("live status shows the 1 overlap", "1 cross-phase overlap" in dlg.status_lbl.text(), dlg.status_lbl.text())

# ---------- fix the overlap by typing: trim L0 end 50 -> 44 ----------
spins(dlg, 0)[1].setValue(44)
check("overlap cleared after retyping the end", "no overlaps" in dlg.status_lbl.text(), dlg.status_lbl.text())
check("seconds column recomputed", dlg.table.item(0, 3).text() == f"{10/w.fps:.1f}–{44/w.fps:.1f}s",
      dlg.table.item(0, 3).text())

# start>end is normalized (sorted) on read
spins(dlg, 1)[0].setValue(90); spins(dlg, 1)[1].setValue(60)   # inverted
segs = dlg._current_segments()
check("start>end normalized to (60,90) on read", segs[1][0] == 60 and segs[1][1] == 90, str(segs[1]))

# ---------- add / delete rows ----------
n0 = dlg.table.rowCount()
dlg._add_blank_row()
check("Add row appends a row", dlg.table.rowCount() == n0 + 1)
check("new row defaults to playhead frame", spins(dlg, n0)[0].value() == w.cur, str(spins(dlg, n0)[0].value()))
dlg.table.selectRow(n0)
dlg._delete_selected()
check("Delete row removes it", dlg.table.rowCount() == n0)

# ---------- result_segments merges same-label touching spans ----------
dlg2 = ci.SegmentEditor([[10, 20, L0, ""], [21, 30, L0, ""]], w.nframes, w.fps, parent=w)
res = dlg2.result_segments()
check("same-label touching spans merge in result", res == [[10, 30, L0, ""]], str(res))

# ---------- legacy label not in taxonomy is preserved, not rebranded ----------
dlg3 = ci.SegmentEditor([[5, 15, "LegacyPhase", ""]], w.nframes, w.fps, parent=w)
check("legacy label kept in the combo", combo(dlg3, 0).currentText() == "LegacyPhase")
check("legacy label survives result", dlg3.result_segments() == [[5, 15, "LegacyPhase", ""]])

# ---------- _edit_spans applies on accept, autosaves, resets exported ----------
w.segments = [[10, 50, L0, ""], [45, 90, L1, ""]]   # overlap again
w.exported = True

def fake_editor_factory(edits):
    """Return a SegmentEditor subclass whose exec() applies `edits` then accepts."""
    class _AutoEditor(ci.SegmentEditor):
        def exec(self):
            edits(self)
            return QtWidgets.QDialog.DialogCode.Accepted.value
    return _AutoEditor

orig = ci.SegmentEditor
editing_mod.SegmentEditor = fake_editor_factory(lambda d: spins(d, 0)[1].setValue(44))   # trim L0 to remove overlap
w._edit_spans()
editing_mod.SegmentEditor = orig
check("_edit_spans applied the edit (L0 end -> 44)",
      [s for s in w.segments if s[2] == L0][0][1] == 44, str(w.segments))
check("_edit_spans reset exported flag", w.exported is False)
seg_csv = w._segments_path(w.videos[0])
check("segment CSV autosaved", seg_csv.exists())
saved = core.load_segments(seg_csv)
check("saved CSV reflects the retyped span",
      [s for s in saved if s[2] == L0][0][1] == 44, str(saved))
check("no cross-phase overlaps remain after the fix", core.detect_overlaps(w.segments) == [],
      str(core.detect_overlaps(w.segments)))

# ---------- dialogs are disposed, not leaked, across repeated opens ----------
def _live(cls):
    qapp.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)
    return len(w.findChildren(cls))
editing_mod.SegmentEditor = fake_editor_factory(lambda d: None)
base0 = _live(orig)
for _ in range(6):
    w._edit_spans()
editing_mod.SegmentEditor = orig
check("SegmentEditor dialogs are not leaked across opens", _live(orig) <= base0 + 1,
      f"before={base0} after={_live(orig)}")

# ---------- no-op accept doesn't churn the exported flag ----------
w.exported = True
editing_mod.SegmentEditor = fake_editor_factory(lambda d: None)   # accept with no edits
w._edit_spans()
editing_mod.SegmentEditor = orig
check("no-change Save keeps exported True", w.exported is True)

# ---------- review mode / no video blocks the editor ----------
called = {"n": 0}
class _Boom(ci.SegmentEditor):
    def exec(self):
        called["n"] += 1
        return QtWidgets.QDialog.DialogCode.Rejected.value
editing_mod.SegmentEditor = _Boom
w.open_review(w.videos[0], seg_csv)
check("Edit spans button disabled in review mode", not w.edit_spans_btn.isEnabled())
w._edit_spans()
check("_edit_spans is a no-op in review mode", called["n"] == 0)
editing_mod.SegmentEditor = orig

# button re-enabled when we leave review back to annotation
w.load_folder(tmp)
check("Edit spans button re-enabled after leaving review", w.edit_spans_btn.isEnabled())

# ---------- Delete row resolves the row from the edited cell widget ----------
dlg4 = ci.SegmentEditor([[0, 10, L0, ""], [20, 30, L1, ""], [40, 50, L0, ""]], w.nframes, w.fps, parent=w)
sp1 = spins(dlg4, 1)[0]
check("_widget_row maps a cell widget to its row", dlg4._widget_row(sp1) == 1, str(dlg4._widget_row(sp1)))
kid = sp1.findChild(QtWidgets.QLineEdit)      # spinbox internal editor
check("_widget_row resolves a child widget up to its row",
      kid is None or dlg4._widget_row(kid) == 1, str(kid))
check("_widget_row returns -1 for an unrelated widget", dlg4._widget_row(w) == -1)
_fallback_ok = True
_orig_fw = QtWidgets.QApplication.focusWidget
try:
    QtWidgets.QApplication.focusWidget = lambda *a, **k: sp1   # simulate focus in row 1's spin
except Exception:
    _fallback_ok = False
if _fallback_ok:
    dlg4.table.clearSelection()
    dlg4._delete_selected()
    QtWidgets.QApplication.focusWidget = _orig_fw
    check("Delete removes the focused-widget row (no explicit selection)",
          [s[2] for s in dlg4._current_segments()] == [L0, L0], str(dlg4._current_segments()))
else:
    check("Delete via focus fallback (skipped: focusWidget unpatchable)", True)

# ---------- no-edit Save on an un-normalized (unmerged) list is a true no-op ----------
w.segments = [[10, 20, L0, ""], [21, 30, L0, ""]]   # same-label touching, NOT pre-merged
w.exported = True
editing_mod.SegmentEditor = fake_editor_factory(lambda d: None)   # accept, no edits
w._edit_spans()
editing_mod.SegmentEditor = orig
check("no-edit Save on unmerged segments keeps exported True (no rewrite)",
      w.exported is True, f"exported={w.exported}")

# ---------- opening the editor stops playback ----------
w.load_folder(tmp)
w.timer.start(50)
editing_mod.SegmentEditor = fake_editor_factory(lambda d: None)
w._edit_spans()
editing_mod.SegmentEditor = orig
check("opening Edit spans stops playback", not w.timer.isActive())

print("\n" + "=" * 60)
n_fail = sum(1 for _, ok, _ in RESULTS if not ok)
print(f"{len(RESULTS)} checks, {n_fail} failed")
sys.exit(1 if n_fail else 0)
