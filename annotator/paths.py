"""Asset locations and app-level path defaults (frozen-aware).

When bundled by PyInstaller the assets are unpacked under sys._MEIPASS; in a
normal checkout they live in the repo's assets/ folder next to this package.
"""
import sys
from pathlib import Path

# folder the app opens on by default (or use the Folder… button)
VIDEO_DIR = Path.home()

if getattr(sys, "frozen", False):
    APP_DIR = Path(sys._MEIPASS)
else:
    APP_DIR = Path(__file__).resolve().parent.parent
ASSETS_DIR = APP_DIR / "assets"

# The folder the user SEES the app in -- where the portable label library (library/) lives.
# Frozen: beside the executable; on macOS beside the .app BUNDLE, never inside it (a one-file
# build extracts to a temp folder on every launch, and /Applications is read-only).
if getattr(sys, "frozen", False):
    _exe = Path(sys.executable).resolve()
    if sys.platform == "darwin" and len(_exe.parents) > 3 and _exe.parents[2].suffix == ".app":
        PORTABLE_DIR = _exe.parents[3]          # .../Name.app/Contents/MacOS/Name -> its folder
    else:
        PORTABLE_DIR = _exe.parent
else:
    PORTABLE_DIR = APP_DIR                       # the checkout: next to app.py
LIBRARY_DIRNAME = "library"


def asset(name: str) -> Path:
    return ASSETS_DIR / name


# corner logos shown in the top bar (swap the two values to switch sides)
LEFT_LOGO = "vandy_logo.png"
RIGHT_LOGO = "BAGL_lab_logo.png"
