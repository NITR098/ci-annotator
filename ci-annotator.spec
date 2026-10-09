# -*- mode: python ; coding: utf-8 -*-
# PyInstaller build spec for the CI Phase Annotator (cross-platform).
#
#   Build:   conda activate ci-annot          (the pip-only env from the README, ACTIVATED)
#            pyinstaller --clean ci-annotator.spec
#            -- never from a conda env whose numpy is the MKL build (e.g. a torch env):
#            the exe then fails at start-up importing numpy. README §4 has the details.
#   Result:  Windows -> dist\CI-Phase-Annotator.exe   (single file, no console)
#            macOS   -> dist/CI-Phase-Annotator.app   (application bundle)
#            Linux   -> dist/CI-Phase-Annotator       (single ELF executable)
#
# PyInstaller is not a cross-compiler: run it on each target OS (Windows for the
# .exe, macOS for the .app, Linux for the ELF binary). The whole assets/ folder
# (logos + window icon) is bundled in; the app resolves it via sys._MEIPASS when
# frozen (see app.py).

import sys

if sys.platform == 'darwin':
    icon_file = 'assets/logo.icns'
elif sys.platform == 'win32':
    icon_file = 'assets/logo.ico'
else:  # Linux/other: PyInstaller ignores the executable icon (Qt sets the window icon)
    icon_file = None

a = Analysis(
    ['app.py'],
    pathex=[],
    binaries=[],
    datas=[('assets', 'assets')],
    hiddenimports=[],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name='CI-Phase-Annotator',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    runtime_tmpdir=None,
    console=False,            # GUI app -> no console window
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,         # builds for the Mac's native arch (Intel or Apple Silicon)
    codesign_identity=None,
    entitlements_file=None,
    icon=icon_file,
)

# macOS: wrap the single-file executable in a proper .app bundle.
if sys.platform == 'darwin':
    app = BUNDLE(
        exe,
        name='CI-Phase-Annotator.app',
        icon='assets/logo.icns',
        bundle_identifier='edu.vanderbilt.bagl.ci-phase-annotator',
    )
