"""
Headless tests for the Note-field <-> phase binding (both reported bugs + the new behavior).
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

tmp = Path(tempfile.mkdtemp(prefix="ci_notes_"))
for nm in ("A_L_001.mp4", "B_L_002.mp4"):
    vw = cv2.VideoWriter(str(tmp / nm), cv2.VideoWriter_fourcc(*"mp4v"), 10.0, (64, 48))
    for i in range(200):
        vw.write(np.full((48, 64, 3), i % 255, np.uint8))
    vw.release()

qapp = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
w = ci.Annotator(video_dir=tmp)
L0, L1, L2 = core.LABEL_NAMES[0], core.LABEL_NAMES[1], core.LABEL_NAMES[2]

def notes_in_csv(stem):
    p = w._segments_path(Path(stem))
    return {s[2]: s[3] for s in core.load_segments(p)} if p.exists() else {}

# make sure we're on video A
w.open_video(0)

# ================= Bug 2 (scenario B): Mark end FIRST, then type the note =================
w.set_active_label(0); w.seek(60); w.mark_start(); w.seek(90); w.mark_end()   # seg [60,90] L0, empty note
check("after mark_end the field is bound to the new phase", w._note_seg is w._seg_at_playhead())
check("bound phase is the one just marked", w._note_seg is not None and w._note_seg[0] == 60)
w.note_edit.setPlainText("added after marking")           # simulate typing on the marked phase
check("typing writes the note onto the bound phase (in memory)",
      w._seg_at_playhead()[3] == "added after marking", str(w._seg_at_playhead()))
w._save_segments()
check("note reaches the segment CSV (scenario B fixed)", notes_in_csv("A_L_001").get(L0) == "added after marking",
      str(notes_in_csv("A_L_001")))

# ================= Bug 2 (user's exact flow): ... then relabel =================
idx = [i for i, s in enumerate(w.segments) if s[0] == 60][0]
w._apply_relabel(idx, L1)                                   # rename the phase
w._save_segments()
check("note survives relabel in the CSV", notes_in_csv("A_L_001").get(L1) == "added after marking",
      str(notes_in_csv("A_L_001")))
check("field still shows the note after relabel (rebound to merged object)",
      w.note_edit.toPlainText() == "added after marking", repr(w.note_edit.toPlainText()))

# ================= note edits do NOT force a re-export =================
w.exported = True
w.seek(75)                                                 # inside the (now L1) phase
w.note_edit.setPlainText("edited note")
check("editing a note leaves the exported flag alone (notes aren't in the per-frame CSV)", w.exported is True)
check("edited note written to the bound phase", w._seg_at_playhead()[3] == "edited note")

# ================= field follows the playhead =================
w.seek(5)                                                  # unlabeled -> field clears, unbinds
check("seek to unlabeled space clears the field", w.note_edit.toPlainText() == "", repr(w.note_edit.toPlainText()))
check("seek to unlabeled space unbinds", w._note_seg is None)
w.seek(75)                                                 # back inside the phase -> note reloads
check("seek back onto the phase reloads its note", w.note_edit.toPlainText() == "edited note",
      repr(w.note_edit.toPlainText()))

# ================= create-with-note still works (staging preserved through Mark start) =================
w.set_active_label(2); w.seek(120); w.mark_start()          # frame 120 unlabeled -> staging
w.note_edit.setPlainText("typed during marking")
w.seek(150); w.mark_end()
seg_c = [s for s in w.segments if s[0] == 120][0]
check("note typed between Mark start/end still attaches", seg_c[3] == "typed during marking", str(seg_c))

# ================= Mark start on a phase clears the field for a fresh note =================
w.seek(75)                                                 # onto the L1 phase (field shows its note)
assert w.note_edit.toPlainText() == "edited note"
w.set_active_label(0); w.mark_start()                      # begin a new mark here
check("Mark start on a bound phase clears the field", w.note_edit.toPlainText() == "",
      repr(w.note_edit.toPlainText()))
check("Mark start on a bound phase unbinds", w._note_seg is None)
w.pending = None                                           # abandon that mark for the rest of the test

# ================= Bug 1: staged note is cleared on video switch =================
w.seek(5)                                                  # unlabeled
w.note_edit.setPlainText("STAGED, never marked")           # staging note, not attached to any phase
check("staging note is not written to any phase", all(s[3] != "STAGED, never marked" for s in w.segments))
w.exported = True
w.open_video(1)                                            # -> video B
check("Bug 1: Note field cleared on video switch", w.note_edit.toPlainText() == "",
      repr(w.note_edit.toPlainText()))
check("binding reset on video switch", w._note_seg is None)

# ================= switching a video persists an in-progress note to the LEAVING video =================
w.open_video(0)
w.seek(75)                                                 # L1 phase with "edited note"
w.note_edit.setPlainText("note before leaving")
w.exported = True
w.open_video(1)                                            # leaves A -> _save_segments flushes A
check("note is persisted to the leaving video's CSV on switch",
      notes_in_csv("A_L_001").get(L1) == "note before leaving", str(notes_in_csv("A_L_001")))

# ================= review fix: a focused (being-typed) field is never clobbered by playhead moves =================
w.open_video(0)                                            # 200-frame video (frames 0..199)
w.segments = [[50, 100, L0, "noteX"], [110, 190, L1, "noteY"]]
w._set_tl_state()
w.seek(70)                                                 # inside X -> bind to X
xseg = w._note_seg
check("bound to X at frame 70", xseg is not None and xseg[0] == 50)
w.note_edit.hasFocus = lambda: True                        # simulate the user editing the field
w.seek(150)                                                # playback-style advance into Y; field is focused
check("focused field is NOT rebound when the playhead moves", w._note_seg is xseg)
check("focused field keeps X's note (not clobbered)", w.note_edit.toPlainText() == "noteX",
      repr(w.note_edit.toPlainText()))
w.note_edit.setPlainText("noteX edited while playing")     # keystroke while focused
check("keystrokes while focused still target the original phase X", xseg[3] == "noteX edited while playing")
check("the phase under the playhead (Y) is left untouched", w.segments[1][3] == "noteY", str(w.segments[1]))
w.note_edit.hasFocus = lambda: False                       # simulate focus leaving the field
w.seek(150)                                                # now unfocused -> normal follow-the-playhead
check("once focus leaves, seek rebinds to the phase under the playhead", w._note_seg is w.segments[1])

# ================= review mode does not touch the field =================
segcsv = w._segments_path(Path("A_L_001"))
w.open_review(w.videos[0], segcsv)
before = w.note_edit.toPlainText()
w.seek(75)
check("review mode leaves the Note field alone", w.note_edit.toPlainText() == before)
check("Note field disabled in review", not w.note_edit.isEnabled())

print("\n" + "=" * 60)
n_fail = sum(1 for _, ok, _ in RESULTS if not ok)
print(f"{len(RESULTS)} checks, {n_fail} failed")
sys.exit(1 if n_fail else 0)
