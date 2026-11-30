# CI Phase Annotator

A desktop app to label cochlear-implant surgery **phases** on video and export
per-frame CSV labels, ready to feed a phase-recognition model. Built with
**PySide6 (Qt)** + OpenCV.

![The Phase Annotation tab: a fully labeled synthetic demo video, with the open video and annotations folders under the timeline](assets/app_screenshot.png)

The window has two tabs — **Phase Annotation** (folder-based labeling) and
**Review** (open any video + labels CSV to check and optionally fix) — each an
independent workspace with its own video, timeline, and state.

![The Review tab: a model's per-frame CSV shown under its own labels, with the video folder and the labels CSV under the timeline](assets/review_tab_screenshot.png)

**Full user guide:** the annotation workflow, timeline editing, review mode,
phase taxonomy, keyboard shortcuts, CSV file formats, and the standalone build are
documented, with screenshots and a version-by-version history, in
[`ci-annotator-report/report.pdf`](ci-annotator-report/report.pdf).
Detailed release notes for every version are in [`CHANGELOG.md`](CHANGELOG.md).
(The screenshots use a synthetic demo video, never surgical footage.)

## 1. Quick start

One-time environment (its own conda env, so the GUI packages stay isolated — it is
also the environment the standalone app is built from, §4):

```bash
conda create -n ci-annot python=3.12 -y
conda activate ci-annot
cd path/to/ci-annotator
pip install -r requirements.txt
```

Run:

```bash
conda activate ci-annot
python app.py
```

Use the **Folder…** button to open your video folder, mark phases with **S**/**E**,
and **Export** the per-frame CSV. Everything auto-saves to `annotations/<video>.csv`
as you go, so you can stop and resume anytime.

## 2. Features at a glance

- **Tabbed workspace** — independent **Phase Annotation** and **Review** tabs
- **Open folders always shown** — two lines under the timeline name the video folder
  and, under it, the annotations folder (in Review: the reviewed video's folder and its
  labels CSV); hover a shortened path for the full one
- **Redirectable annotations folder** (`Annotations…`) — redo or correct an
  earlier annotation pass in a separate folder, copying the existing CSVs in or
  starting fresh; the originals are never touched
- **Editable phase taxonomy, per annotations folder** — **Labels…** defines the
  phases (name, colour, order) and saves them to `<annotations folder>/taxonomy.json`;
  a folder without one uses the built-in 13. Hotkeys `1`–`9` follow the order. So one
  video folder can carry a 13-label pass in `annotations/` and a 3-phase pass in
  another folder, and switching folders switches the buttons
- **Merge labels…** — per video, map every phase to the phase it becomes (one table,
  one Apply, one Ctrl+Z); the mapping is remembered for the next video. Spans whose
  phase is not in the current taxonomy stay visible (grey, marked in the stats) and
  editable until you fold them in
- **Label library** — every label you save is remembered app-wide (name → colour), so
  the same phase gets the same colour everywhere and **Labels…** autocompletes it; and
  named **presets** ("CI 3-phase") load into any folder with one click. Plain JSON in
  **`library/` beside the app** — next to `app.py` in a checkout, next to the `.exe` /
  `.app` in a build — so it is easy to find on any platform and travels with the app
  folder or the repo (falls back to the OS app-data folder only if that spot is
  read-only; `CI_ANNOTATOR_DATA_DIR` overrides). **Labels…** shows the folder in use and
  opens it. A preset is itself a `taxonomy.json`, so it also moves as one file
- **Review "show under" picker** — a CSV with no `taxonomy.json` beside it is shown
  under its own labels in their remembered colours (a never-seen name gets its own
  colour, never grey); or pick a preset / the built-in phases, and every label the CSV
  carries that is *not* in that set shows grey and marked — the QC view for checking a
  folded video is fully in the new phases
- **Two timeline views** — compact Overview bar and per-phase Tracks rows
- **Non-destructive editing** — drag boundaries (with snap-to-touch + a green
  no-overlap cue), right-click **relabel**, and an **Edit spans…** table for
  typing exact frame numbers
- **Split a phase from the timeline** (`X` / `Shift+X`, or right-click a span) —
  cut at the playhead and hand the tail (or the head) to another phase; with a
  **Mark start** open inside the span, carves that range out of the middle
  instead. **Ctrl+Z** undoes the last edit
- **Per-phase notes** bound to the phase under the playhead
- **Resume** (`⟲` / `R`) — jump straight back to where annotation left off;
  `Space` always pauses playback, in either direction
- **Gap jump** (`G`) — jump to the next unlabeled frame; the coverage stat states
  the exact shortfall (it can never round up to “100%”)
- **Overlap check on export** — only cross-phase conflicts are flagged, and an
  “Export anyway” override is remembered: a `<video>_overlaps.txt` sits beside the
  CSVs and a standing banner warns on the video until the overlaps are resolved
- **Coverage check on export** — a video with unlabeled frames lists its gaps and
  asks before exporting (they would leave empty labels in the per-frame CSV)
- **Timing check at open** — if the declared final frame cannot be displayed
  (misdeclared rate / variable timestamps), the title, status bar and log say so
- **Review tab** — play any video against any labels CSV read-only; tick
  **Edit labels** to fix and save back to the same file (kept coherent with the
  Phase Annotation tab even when both hold the same CSV)
- **Action log** per video, so every labeling decision is auditable

## 3. Code layout

The implementation lives in the `annotator/` package, one small module per concern.
`app.py` at the root is the entry point (and re-exports the public names);
`python -m annotator` works too.

```
app.py                       # entry point (python app.py); re-exports the public names
core.py                      # shim -> annotator/core.py
annotator/
├── __init__.py              # re-exports Annotator + the widgets
├── __main__.py              # python -m annotator
├── core.py                  # pure logic (no Qt/OpenCV): labels, segments <-> frames, CSV I/O
├── paths.py                 # asset locations (PyInstaller-frozen aware)
├── taxonomy.py              # the phase label set: per annotations folder (taxonomy.json)
├── library.py               # app-level label library: registry + presets (app-data JSON)
├── version.py               # the version + build date shown bottom-right
├── widgets/
│   ├── timeline.py          # Overview bar (drag edit, snap, contact cue)
│   ├── track_timeline.py    # per-phase Tracks rows
│   ├── segment_editor.py    # "Edit spans…" numeric table dialog
│   ├── label_editor.py      # "Labels…" taxonomy editor (+ presets)
│   └── merge_dialog.py      # "Merge labels…" mapping table
└── window/                  # the main window, one mixin per concern
    ├── __init__.py          # Annotator = the mixins + QMainWindow
    ├── ui.py                # layout, timeline pages, shortcuts, stats
    ├── storage.py           # folder/videos, segment autosave, action log
    ├── playback.py          # frames, play/reverse, phase banner, lock
    ├── editing.py           # drag commit, right-click relabel, Edit spans
    ├── labeling.py          # label buttons, mark start/end, note binding
    ├── review.py            # Review mode + Edit labels + CSV save-back
    └── exporting.py         # overlap checks, per-frame exports
tests/                       # headless regression suites (offscreen Qt, no display needed)
```

`annotator/core.py` has no Qt/OpenCV imports, so its data logic is unit-tested on
its own. The `tests/` suites drive the real widgets offscreen
(`QT_QPA_PLATFORM=offscreen`); run any of them directly, e.g.
`python tests/regression_test.py`.

## 4. Build a standalone app (Windows / macOS / Linux)

To hand the tool to someone without a Python environment, bundle it with
**PyInstaller** — the build is declared in `ci-annotator.spec`.

### Clean build

Build from the dedicated `ci-annot` environment of §1 (pip packages only), with the
environment **activated**, and let PyInstaller start from a clean cache every time:

```bash
conda activate ci-annot
pip install -r requirements.txt pyinstaller    # once, and again after requirements change
pyinstaller --clean ci-annotator.spec
```

| Platform | Output |
|----------|--------|
| Windows  | `dist\CI-Phase-Annotator.exe` (single file, ~100 MB) |
| macOS    | `dist/CI-Phase-Annotator.app` (app bundle)  |
| Linux    | `dist/CI-Phase-Annotator` (single binary)   |

Then launch the result and check that the *CI Phase Annotator* window opens. A healthy
build log has no `could not resolve` warnings, and
`build/ci-annotator/warn-ci-annotator.txt` has no `missing module named PySide6`
(nor `numpy`, `cv2`).

Why each step matters:

- **The dedicated env, not a data-science one.** A conda env built around PyTorch or
  similar usually carries conda's MKL build of numpy, often layered over a pip install.
  `python app.py` runs fine there, but PyInstaller cannot follow numpy's BLAS
  forwarders into MKL (`libcblas.dll` → `mkl_rt.*.dll`), nor the MKL DLLs that load
  at run time, so the exe dies at start-up. The pip wheel of numpy carries its own
  OpenBLAS, which bundles cleanly (and keeps hundreds of MB of MKL out of the exe).
- **`--clean`.** PyInstaller reuses the analysis cached in `build/` until your code or
  the spec changes; installing a package does **not** invalidate it. A first build run
  before PySide6 was installed keeps producing an exe without PySide6.
- **Activated, not just its interpreter.** Conda's Python finds some DLLs (e.g.
  `ffi.dll` for `ctypes`) in the env's `Library\bin`, which is on `PATH` only once the
  env is activated.
- **Close the app first.** Windows locks a running exe, so the last build step fails.

| Symptom | Cause | Fix |
|---------|-------|-----|
| The exe shows *Unhandled exception in script* … `No module named 'PySide6'` | a stale `build/` cache from before PySide6 was installed, or an env without it | `pyinstaller --clean ci-annotator.spec` in `ci-annot` |
| The exe shows … `DLL load failed while importing _multiarray_umath` | numpy is conda's MKL build | build in the pip-only `ci-annot` env |
| The build ends with `PermissionError: [WinError 5] Access is denied` on `dist\CI-Phase-Annotator.exe` | the old exe is still running | close it and build again |

PyInstaller is **not a cross-compiler** — build on the OS (and, for Macs, the chip)
you are targeting. On macOS the unsigned `.app` is blocked by Gatekeeper on first
launch: right-click → **Open**, or clear the quarantine flag once with
`xattr -dr com.apple.quarantine dist/CI-Phase-Annotator.app`.

## 5. Acknowledgment

This tool was written by Ehsan Khodapanah Aghdam as part of the
[Biomedical Image Analysis for Image-Guided Interventions Laboratory (BAGL)](https://my.vanderbilt.edu/bagl/),
led by [Dr. Jack H. Noble](https://www.vanderbilt.edu/vise/people/jack-noble/) at **Vanderbilt University**.

For questions or feedback, reach out to the author at
[ehsan.khodapanah.aghdam@vanderbilt.edu](mailto:ehsan.khodapanah.aghdam@vanderbilt.edu).

## 6. License

Copyright (c) 2026 Ehsan Khodapanah Aghdam.

CI Phase Annotator is released under the
[PolyForm Noncommercial License 1.0.0](LICENSE). You may use, modify and share it
for any noncommercial purpose, including research and teaching. Commercial use is
not permitted under this license; for a commercial license, contact the author at
the address above.
