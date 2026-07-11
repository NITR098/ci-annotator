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


def asset(name: str) -> Path:
    return ASSETS_DIR / name


# corner logos shown in the top bar (swap the two values to switch sides)
LEFT_LOGO = "vandy_logo.png"
RIGHT_LOGO = "BAGL_lab_logo.png"
