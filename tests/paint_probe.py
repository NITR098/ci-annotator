import os, sys
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, r"C:\Users\engte\Documents\Files\Cohlear_Implant\ci-annotator")
os.chdir(r"C:\Users\engte\Documents\Files\Cohlear_Implant\ci-annotator")
from PySide6 import QtWidgets, QtGui
import app as ci, core
app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
L0, L1 = core.LABEL_NAMES[0], core.LABEL_NAMES[1]

CUE = (0, 230, 118)   # exact #00e676 seam colour (distinct from any phase colour)
def is_cue(c):
    return (c.red(), c.green(), c.blue()) == CUE

def render(tl, w, h):
    tl.resize(w, h)
    img = QtGui.QImage(w, h, QtGui.QImage.Format_RGB32)
    tl.render(img)
    return img

# Overview: two touching phases; cue at the shared seam (frame 51)
tl = ci.Timeline()
tl.nframes = 300
tl.set_state(300, [[10, 50, L0, ""], [51, 150, L1, ""]], 0, None)
cx = tl._x(51, 300)
tl._contacts = [cx]
img = render(tl, 300, 46)
col = img.pixelColor(cx, 23)
green = is_cue(col)
print(f"Overview seam@{cx}: rgb=({col.red()},{col.green()},{col.blue()}) is_cue={green}")
col2 = img.pixelColor(max(0, cx - 20), 23)
print(f"Overview off-seam:  rgb=({col2.red()},{col2.green()},{col2.blue()}) is_cue={is_cue(col2)}")
tl._contacts = []
img2 = render(tl, 300, 46)
c3 = img2.pixelColor(cx, 23)
cue_gone = not is_cue(c3)
print(f"Overview no-cue@{cx}: rgb=({c3.red()},{c3.green()},{c3.blue()}) cue_absent={cue_gone}")

# Tracks: full-height green line at the seam x
tr = ci.TrackTimeline()
tr.nframes = 300
tr.set_state(300, [[10, 50, L0, ""], [51, 150, L1, ""]], 0, None)
tcx = tr._x(51)
tr._contacts = [tcx]
timg = render(tr, ci.TrackTimeline.GUTTER + 300, 80)
tcol = timg.pixelColor(tcx, 60)
tgreen = is_cue(tcol)
print(f"Tracks seam@{tcx}: rgb=({tcol.red()},{tcol.green()},{tcol.blue()}) is_cue={tgreen}")

ok = green and cue_gone and tgreen
print("RESULT", "PASS" if ok else "FAIL")
sys.exit(0 if ok else 1)
