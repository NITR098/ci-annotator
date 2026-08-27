"""
Headless tests for v1.4.0 in-timeline splitting:
  * can_retag / retag_range (pure)
  * _apply_retag: the commit, the same-phase refusal, fold reporting, overlap reporting
  * retag_at_playhead (X / Shift+X) and the S..playhead carve
  * one-level undo (Ctrl+Z), including the neighbour-absorption case that makes it necessary
  * the lock / review gates, and logging from a real review canvas
Prints PASS/FAIL, exits non-zero on any failure.
"""
import gc, os, sys, tempfile
from pathlib import Path
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("PYTHONIOENCODING", "utf-8")
import numpy as np, cv2
AD = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(AD)); os.chdir(AD)
from PySide6 import QtWidgets, QtCore
import app as ci, core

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

L0, L1, L2 = core.LABEL_NAMES[0], core.LABEL_NAMES[1], core.LABEL_NAMES[2]

# ================= A. the pure functions =================
S = [[10, 100, L0, "drilling"]]

check("retag_range: tail split",
      core.retag_range(S, 0, 50, 100, L1) == [[10, 49, L0, "drilling"], [50, 100, L1, ""]],
      str(core.retag_range(S, 0, 50, 100, L1)))
check("retag_range: head split",
      core.retag_range(S, 0, 10, 49, L1) == [[10, 49, L1, ""], [50, 100, L0, "drilling"]],
      str(core.retag_range(S, 0, 10, 49, L1)))
carve = core.retag_range(S, 0, 40, 60, L1)
check("retag_range: mid-span carve -> 3 spans",
      carve == [[10, 39, L0, "drilling"], [40, 60, L1, ""], [61, 100, L0, "drilling"]], str(carve))
check("retag_range: the carve leaves NO cross-phase overlap", core.detect_overlaps(carve) == [])
check("retag_range: frame coverage is unchanged by a carve",
      sum(1 for x in core.expand_segments(S, 120) if x)
      == sum(1 for x in core.expand_segments(carve, 120) if x))
check("retag_range: the remainder keeps the note, the new piece starts with none",
      carve[0][3] == "drilling" and carve[2][3] == "drilling" and carve[1][3] == "")

# refusals -> None, each with a reason
check("can_retag: same phase is refused (merge_adjacent would fold it straight back)",
      core.retag_range(S, 0, 50, 100, L0) is None and "merged back" in core.can_retag(S, 0, 50, 100, L0),
      core.can_retag(S, 0, 50, 100, L0))
check("can_retag: the whole span is a relabel, not a split",
      core.retag_range(S, 0, 10, 100, L1) is None and "whole" in core.can_retag(S, 0, 10, 100, L1),
      core.can_retag(S, 0, 10, 100, L1))
check("can_retag: a range outside the span is refused",
      core.retag_range(S, 0, 200, 300, L1) is None)
check("can_retag: an empty range is refused", core.retag_range(S, 0, 60, 50, L1) is None)
check("can_retag: a bad index is refused", core.retag_range(S, 7, 20, 30, L1) is None)
check("can_retag: an unknown phase is refused", core.retag_range(S, 0, 50, 100, "NotAPhase") is None)
check("can_retag: new_label=None checks the SHAPE only",
      core.can_retag(S, 0, 50, 100, None) == "" and core.can_retag(S, 0, 10, 100, None) != "")

# a legacy label (from an old CSV) stays reachable, so a split can be partly undone
LEG = [[0, 100, "OldPhaseName", "n"]]
step1 = core.retag_range(LEG, 0, 50, 100, L2)
check("legacy label: a legacy span can be split",
      step1 == [[0, 49, "OldPhaseName", "n"], [50, 100, L2, ""]], str(step1))
back = core.retag_range(step1, 1, 60, 100, "OldPhaseName")
check("legacy label: a piece can be given back to the legacy phase",
      back == [[0, 49, "OldPhaseName", "n"], [50, 59, L2, ""], [60, 100, "OldPhaseName", ""]], str(back))

# the desirable merge is KEPT: a tail that touches a same-label neighbour folds into it
fold = core.retag_range([[0, 100, L0, "n"], [101, 150, L1, "next"]], 0, 50, 100, L1)
check("retag_range: the new piece folds into a touching same-label neighbour",
      fold == [[0, 49, L0, "n"], [50, 150, L1, "next"]], str(fold))

# ================= B. app-level commit =================
tmp = Path(tempfile.mkdtemp(prefix="ci_retag_"))
vw = cv2.VideoWriter(str(tmp / "X_L_001.mp4"), cv2.VideoWriter_fourcc(*"mp4v"), 10.0, (64, 48))
for i in range(300):
    vw.write(np.full((48, 64, 3), i % 255, np.uint8))
vw.release()
qapp = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
w = ci.Annotator(video_dir=tmp)
seg_csv = tmp / core.ANNOT_DIRNAME / "X_L_001.csv"
log_txt = tmp / core.LOG_DIRNAME / "X_L_001.log"

w.segments = [[0, 200, L0, "drilling"]]; w.refresh(); w.exported = True
w.seek(100)
w._apply_retag(0, 100, 200, L1)
check("_apply_retag: two spans, cut at the frame given",
      w.segments == [[0, 99, L0, "drilling"], [100, 200, L1, ""]], str(w.segments))
check("_apply_retag: clears exported", w.exported is False)
check("_apply_retag: saved to disk",
      any(s[2] == L1 and s[0] == 100 for s in core.load_segments(seg_csv)),
      str(core.load_segments(seg_csv)))
check("_apply_retag: logged", "retag -> " in log_txt.read_text(encoding="utf-8"))
check("_apply_retag: status names the phase and the landed range",
      L1 in w.status.currentMessage() and "100-200" in w.status.currentMessage(),
      w.status.currentMessage())

# the cut uses the range it was GIVEN, not wherever the playhead drifted to
w.segments = [[0, 200, L0, ""]]; w.refresh()
w.seek(10)
w._apply_retag(0, 150, 200, L1)
check("_apply_retag: cuts at the frame passed in, not at self.cur",
      w.segments == [[0, 149, L0, ""], [150, 200, L1, ""]], str(w.segments))

# ---- the same-phase refusal is OBSERVABLE, not silent ----
w.segments = [[0, 200, L0, "n"]]; w.refresh(); w._save_segments()
w.exported = True
before_disk = seg_csv.read_bytes()
before_log = log_txt.read_text(encoding="utf-8")
w._apply_retag(0, 100, 200, L0)
check("same-phase split: segments untouched", w.segments == [[0, 200, L0, "n"]], str(w.segments))
check("same-phase split: exported NOT cleared", w.exported is True)
check("same-phase split: nothing written to disk", seg_csv.read_bytes() == before_disk)
check("same-phase split: nothing logged", log_txt.read_text(encoding="utf-8") == before_log)
check("same-phase split: the status bar explains why",
      "Cannot split" in w.status.currentMessage() and "merged back" in w.status.currentMessage(),
      w.status.currentMessage())

# ---- fold reporting: the status must name what LANDED, not what was asked for ----
w.segments = [[0, 100, L0, "n"], [101, 150, L1, "next"]]; w.refresh()
w._apply_retag(0, 50, 100, L1)
check("fold: the tail merged into the touching same-label neighbour",
      w.segments == [[0, 49, L0, "n"], [50, 150, L1, "next"]], str(w.segments))
check("fold: the status reports the POST-merge bounds (50-150), not the requested 50-100",
      "50-150" in w.status.currentMessage() and "merged" in w.status.currentMessage(),
      w.status.currentMessage())

# ---- a new cross-phase overlap is reported ----
w.segments = [[0, 100, L0, "n"], [120, 160, L1, ""], [130, 200, L1, ""]]
w.segments = core.merge_adjacent(w.segments); w.refresh()
ov_before = len(core.detect_overlaps(w.segments))
w._apply_retag(0, 50, 100, L1)
check("overlap: a retag that creates one says so",
      len(core.detect_overlaps(w.segments)) == ov_before
      or "overlap" in w.status.currentMessage(), w.status.currentMessage())

# ================= C. retag_at_playhead (X / Shift+X) =================
# drive the menu without exec()ing it: capture the range the fast path resolves
CALLS = []
real_menu = ci.Annotator._retag_menu
def fake_menu(self, idx, a, b, *, consume_pending=False):
    CALLS.append((idx, a, b, consume_pending))
ci.Annotator._retag_menu = fake_menu

w.segments = [[0, 200, L0, ""]]; w.refresh(); w.pending = None
w.seek(80); CALLS.clear(); w.retag_at_playhead()
check("X: tail range is playhead..span end", CALLS == [(0, 80, 200, False)], str(CALLS))
CALLS.clear(); w.retag_at_playhead(direction="head")
check("Shift+X: head range is span start..playhead-1", CALLS == [(0, 0, 79, False)], str(CALLS))

# a Mark start inside the span turns X into the mid-span carve, and consumes the mark
w.pending = 50; w.seek(80); CALLS.clear(); w.retag_at_playhead()
check("S..X: carves the marked range and consumes the Mark start",
      CALLS == [(0, 50, 80, True)], str(CALLS))
w.pending = None

# refusals never open a menu
w.seek(0); CALLS.clear(); w.retag_at_playhead(direction="head")
check("X on the span's first frame: no menu, status explains",
      CALLS == [] and "Cannot split" in w.status.currentMessage(), w.status.currentMessage())
w.segments = [[0, 50, L0, ""]]; w.refresh(); w.seek(120)
CALLS.clear(); w.retag_at_playhead()
check("X on an unlabeled frame: no menu, status points at S",
      CALLS == [] and "No phase at frame" in w.status.currentMessage(), w.status.currentMessage())

# X picks the TOPMOST span at the playhead, so it agrees with the phase banner
w.segments = [[0, 200, L0, ""], [50, 150, L1, ""]]; w.refresh()
w.seek(100); CALLS.clear(); w.retag_at_playhead()
check("X targets the same span the phase banner shows (topmost)",
      CALLS and CALLS[0][0] == 1, str(CALLS))
ci.Annotator._retag_menu = real_menu

# ================= D. undo =================
w.segments = [[0, 200, L0, "drilling"]]; w.refresh(); w.exported = True
w._apply_retag(0, 100, 200, L1)
w.undo_last()
check("undo: restores the exact list, notes included",
      w.segments == [[0, 200, L0, "drilling"]], str(w.segments))
check("undo: written back to disk",
      core.load_segments(seg_csv) == [[0, 200, L0, "drilling"]], str(core.load_segments(seg_csv)))
check("undo: logged", "undo -> " in log_txt.read_text(encoding="utf-8"))
check("undo: only one level", (w.undo_last(), "Nothing to undo" in w.status.currentMessage())[1],
      w.status.currentMessage())

# THE case undo exists for: a split whose tail absorbs the next phase. Relabeling the
# piece back does NOT restore it -- it swallows the neighbour whole.
orig = [[0, 1000, L0, "m"], [1001, 1100, L1, "f"]]
w.segments = [[*s] for s in orig]; w.refresh()
w._apply_retag(0, 800, 1000, L1)
check("absorption: the tail swallowed the neighbouring phase",
      w.segments == [[0, 799, L0, "m"], [800, 1100, L1, "f"]], str(w.segments))
naive = core.merge_adjacent([[0, 799, L0, "m"], [800, 1100, L0, "f"]])
check("absorption: 'relabel it back' would DESTROY the neighbour (why undo is required)",
      naive == [[0, 1100, L0, "m; f"]], str(naive))
w.undo_last()
check("absorption: undo restores both phases exactly", w.segments == orig, str(w.segments))

# undo also covers the other mutating edits
w.segments = [[0, 100, L0, ""]]; w.refresh()
w.seek(150); w.delete_at_playhead()
w.seek(50); w.delete_at_playhead()
check("undo: covers delete", (w.undo_last(), w.segments == [[0, 100, L0, ""]])[1], str(w.segments))
w.segments = []; w.refresh()
w.set_active_label(0); w.seek(10); w.mark_start(); w.seek(40); w.mark_end()
check("undo: covers mark end", (w.undo_last(), w.segments == [])[1], str(w.segments))
w.segments = [[0, 100, L0, ""]]; w.refresh()
w._apply_relabel(0, L1)
check("undo: covers relabel", (w.undo_last(), w.segments == [[0, 100, L0, ""]])[1], str(w.segments))
# a drag edits the row in place, so the snapshot must rebuild the PRE-drag list
w.segments = [[0, 100, L0, ""]]; w.refresh()
w.segments[0][1] = 150                      # what the widget does during the drag
w._on_segment_edited(L0, 0, 100, 0, 150)
check("undo: covers a timeline drag (pre-drag bounds restored)",
      (w.undo_last(), w.segments == [[0, 100, L0, ""]])[1], str(w.segments))

# an open Mark start is part of the snapshot
w.segments = [[0, 200, L0, ""]]; w.refresh()
w.pending = 50; w.seek(80)
w._apply_retag(0, 50, 80, L1, consume_pending=True)
check("carve: the Mark start is consumed", w.pending is None)
w.undo_last()
check("undo: restores the open Mark start too", w.pending == 50, str(w.pending))
w.pending = None

# ================= E. gates =================
w.segments = [[0, 200, L0, ""]]; w.refresh()
w.lock_chk.setChecked(True)
w._apply_retag(0, 100, 200, L1)
check("lock: splitting works while annotations are locked (deliberate, like relabel)",
      len(w.segments) == 2, str(w.segments))
w.undo_last(); w.lock_chk.setChecked(False)

pf = tmp / "review_frames.csv"
pf.write_text("frame,label\n" + "".join(f"{i},{L0}\n" for i in range(200)), encoding="utf-8")
w.open_review(tmp / "X_L_001.mp4", pf)
before_rev = [list(s) for s in w.segments]
w._apply_retag(0, 100, 150, L1)
check("review: read-only review blocks the split",
      [list(s) for s in w.segments] == before_rev, str(w.segments))
CALLS.clear(); ci.Annotator._retag_menu = fake_menu
w.seek(100); w.retag_at_playhead()
check("review: read-only review opens no menu", CALLS == [], str(CALLS))
ci.Annotator._retag_menu = real_menu
w.undo_last()
check("review: read-only review blocks undo too",
      [list(s) for s in w.segments] == before_rev, str(w.segments))
w.review_edit_chk.setChecked(True)
w._apply_retag(0, 100, 150, L1)
check("review: unlocked review allows the split", len(w.segments) > len(before_rev), str(w.segments))
# a per-frame CSV with a non-canonical header can only be written via Save as…
check("review: the split marks the review dirty (saves on demand, not straight to disk)",
      w.review_dirty and w.review_saveas_btn.isEnabled())
w.review_edit_chk.setChecked(False)
w.review_dirty = False                       # FakeMB answers Yes, not Discard -> clear it by hand
w.video_box.activated.emit(0)                # leave review
check("review: left review mode", w.review_mode is False and w._can_edit())

# ---- logging from a REAL review canvas (a mode="review" tab never loads a folder,
# ---- so current_path() is None there and edits used to leave no record at all)
r = ci.Annotator(video_dir=tmp, mode="review")
r.open_review(tmp / "X_L_001.mp4", pf)
r.review_edit_chk.setChecked(True)
check("review canvas: current_path() is None (this is what silenced the log)",
      r.current_path() is None)
r._apply_retag(0, 100, 150, L1)
rlog = tmp / core.LOG_DIRNAME / "X_L_001.log"
check("review canvas: the split IS logged, beside the reviewed video",
      rlog.exists() and "retag -> " in rlog.read_text(encoding="utf-8").splitlines()[-1],
      rlog.read_text(encoding="utf-8").splitlines()[-1] if rlog.exists() else "no log")
r.review_dirty = False
r.shutdown()

# ================= F. the note binding survives a split =================
w.segments = [[0, 200, L0, "a note"]]; w.refresh()
w.seek(50); w._sync_note_field()
check("note: bound to the phase at the playhead before the split", w._note_seg is not None)
w.note_edit.hasFocus = lambda: True          # the field keeps focus -> _sync_note_field bails
w._apply_retag(0, 100, 200, L1)
check("note: the dead binding is dropped, not left pointing at a replaced row",
      w._note_seg is None)
w.note_edit.hasFocus = lambda: False
w.seek(50); w._sync_note_field()
check("note: rebinds afterwards and still shows the phase's note",
      w._note_seg is not None and w.note_edit.toPlainText() == "a note",
      w.note_edit.toPlainText())

# ================= G. the menu contents =================
# Never exec() a menu in a headless test -- it is modal and would block forever. Build the
# same sections _relabel_segment builds and inspect the actions, as tracks_test does for
# the relabel path.
def build(idx, at, pend=None):
    """(top-level action texts, submenu titles) for the right-click menu on segments[idx]."""
    w.seek(at)
    w.pending = pend
    seg = w.segments[idx]
    s, e, old = int(seg[0]), int(seg[1]), seg[2]
    menu = QtWidgets.QMenu(w)
    menu.addAction(f"{old}  ·  {s}–{e}  ·  {e - s + 1} frames").setEnabled(False)
    w._add_label_chips(menu, old, lambda name: name)
    w._add_retag_items(menu, idx, s, e, old, w.cur, w.pending)
    texts = [a.text() for a in menu.actions()]
    subs = [a.text() for a in menu.actions() if a.menu() is not None]
    datas = [a.data() for a in menu.actions() if a.menu() is None]
    menu.deleteLater()
    w.pending = None
    return texts, subs, datas

w.segments = [[0, 200, L0, ""]]; w.refresh()
texts, subs, datas = build(0, 100)
check("menu: the 13 phase chips are still there, carrying a plain label payload",
      sum(1 for d in datas if d in core.LABEL_NAMES) == len(core.LABEL_NAMES), str(datas))
check("menu: a disabled header names the span and its size",
      any("0–200" in t and "201 frames" in t for t in texts), str(texts))
check("menu: both split directions are offered at a mid-span playhead",
      len(subs) == 2 and all("frame 100" in t for t in subs), str(subs))

texts, subs, _ = build(0, 0)
check("menu: on the span's first frame no split is offered, and it says why",
      subs == [] and any("first frame" in t for t in texts), str(texts))

texts, subs, _ = build(0, 200)
check("menu: on the span's last frame the head split is still offered",
      len(subs) >= 1, str(subs))

_, subs, _ = build(0, 100, pend=60)
check("menu: an open Mark start adds the carve submenu",
      any("Mark start" in t for t in subs), str(subs))

# playhead outside the clicked span -> one disabled row instead of the submenus
w.segments = [[0, 50, L0, ""], [100, 200, L1, ""]]; w.refresh()
texts, subs, _ = build(0, 150)               # right-click the span the playhead is NOT in
check("menu: playhead outside the clicked span -> no split, and it says why",
      subs == [] and any("outside this phase" in t for t in texts), str(texts))

# the submenu chips carry the retag payload, and the host's own phase is greyed out
w.segments = [[0, 200, L0, ""]]; w.refresh(); w.seek(100)
menu = QtWidgets.QMenu(w)
w._add_retag_items(menu, 0, 0, 200, L0, 100, None)
sub = menu.actions()[0].menu()
payloads = [a.data() for a in sub.actions()]
check("submenu: every chip carries a ('retag', start, end, phase) payload",
      all(isinstance(d, tuple) and d[0] == "retag" and d[1:3] == (100, 200) for d in payloads),
      str(payloads[:3]))
check("submenu: the span's own phase is disabled (it could only merge back)",
      all(not a.isEnabled() for a in sub.actions() if a.data()[3] == L0)
      and all(a.isEnabled() for a in sub.actions() if a.data()[3] != L0))
menu.deleteLater()

def reap():
    """deleteLater() only takes effect once DeferredDelete events are delivered;
    processEvents() alone does not deliver them."""
    qapp.processEvents()
    QtCore.QCoreApplication.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)
    gc.collect()

w.segments = [[0, 200, L0, ""]]; w.refresh()
reap()
before_menus = len(w.findChildren(QtWidgets.QMenu))
for _ in range(5):
    build(0, 120)                            # one menu + two submenus per call
reap()
after_menus = len(w.findChildren(QtWidgets.QMenu))
check("menu: building it repeatedly does not leak menus (submenus go with the parent)",
      after_menus <= before_menus + 1, f"{before_menus} -> {after_menus}")

# ================= H. the wiring (shortcuts + button) =================
from PySide6 import QtGui
keys = sorted(s.key().toString() for s in w.findChildren(QtGui.QShortcut))
for want in ("X", "Shift+X", "Ctrl+Z"):
    check(f"shortcut: {want} is bound", want in keys, str(keys))
check("shortcut: the split keys did not displace an existing one",
      {"S", "E", "R", "G", "Space", "Del", "Backspace"} <= set(keys), str(keys))
check("button: Split / Retag sits in the timeline header row, next to Edit spans…",
      hasattr(w, "split_btn") and "X" in w.split_btn.text())

w.segments = [[0, 200, L0, ""]]; w.refresh(); w.seek(100); w.pending = None
fired = []
w._retag_menu = lambda idx, a, b, **k: fired.append((idx, a, b, k.get("consume_pending")))
for s in w.findChildren(QtGui.QShortcut):
    if s.key().toString() == "X":
        s.activated.emit()
check("shortcut: pressing X reaches the split with the tail range",
      fired == [(0, 100, 200, False)], str(fired))
fired.clear()
w.split_btn.click()
check("button: clicking Split / Retag does the same as X", fired == [(0, 100, 200, False)], str(fired))
del w._retag_menu

# typing in the note field must not be hijacked by the single-key shortcuts
fired2 = []
w.retag_at_playhead = lambda *a, **k: fired2.append(1)
w.note_edit.setFocus()
w.note_edit.hasFocus = lambda: True
w.focusWidget = lambda: w.note_edit
w._fire_shortcut(w.retag_at_playhead)
check("shortcut: X is suppressed while typing a note", fired2 == [], str(fired2))
del w.focusWidget, w.retag_at_playhead

print("\n" + "=" * 60)
n_fail = sum(1 for _, ok, _ in RESULTS if not ok)
print(f"{len(RESULTS)} checks, {n_fail} failed")
sys.exit(1 if n_fail else 0)
