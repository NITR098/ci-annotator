# CI Phase Annotator

A desktop app to label cochlear-implant surgery **phases** on video and export
per-frame CSV labels, ready to feed a phase-recognition model. Built with
**PySide6 (Qt)** + OpenCV.

![The CI Phase Annotator interface (standalone Windows build)](assets/app_screenshot.png)

The window has two tabs — **Phase Annotation** (folder-based labeling) and
**Review** (open any video + labels CSV to check and optionally fix) — each an
independent workspace with its own video, timeline, and state.

![The Review tab](assets/review_tab_screenshot.png)

**Full user guide:** the annotation workflow, timeline editing, review mode,
phase taxonomy, keyboard shortcuts, and CSV file formats are all documented in
[`ci-annotator-report/report.pdf`](ci-annotator-report/report.pdf).
Release history is in [`CHANGELOG.md`](CHANGELOG.md).

## 1. Quick start

One-time environment (its own conda env, so the GUI packages stay isolated):

```bash
conda create -n ci-annot python=3.11 -y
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
**PyInstaller** — the build is declared in `ci-annotator.spec`:

```bash
conda activate ci-annot
pip install pyinstaller
pyinstaller ci-annotator.spec
```

| Platform | Output |
|----------|--------|
| Windows  | `dist\CI-Phase-Annotator.exe` (single file) |
| macOS    | `dist/CI-Phase-Annotator.app` (app bundle)  |
| Linux    | `dist/CI-Phase-Annotator` (single binary)   |

PyInstaller is **not a cross-compiler** — build on the OS (and, for Macs, the chip)
you are targeting. On macOS the unsigned `.app` is blocked by Gatekeeper on first
launch: right-click → **Open**, or clear the quarantine flag once with
`xattr -dr com.apple.quarantine dist/CI-Phase-Annotator.app`. To rebuild from
scratch, delete `build/` and `dist/` first.

## 5. Acknowledgment

This tool was written by Ehsan Khodapanah Aghdam as part of the
[Biomedical Image Analysis for Image-Guided Interventions Laboratory (BAGL)](https://my.vanderbilt.edu/bagl/),
led by [Dr. Jack H. Noble](https://www.vanderbilt.edu/vise/people/jack-noble/) at **Vanderbilt University**.

For questions or feedback, reach out to the author at
[ehsan.khodapanah.aghdam@vanderbilt.edu](mailto:ehsan.khodapanah.aghdam@vanderbilt.edu).
