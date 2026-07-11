# CI Phase Annotator

A simple desktop app to label cochlear-implant surgery **phases** on video and
export per-frame CSV labels. Built with **PySide6 (Qt)** + OpenCV.

Layout (matches the design sketch): video picker on top, current frame on the
left with a 2×2 playback pad (reverse/forward play, single-frame steps) + a frame
slider, a grid of phase-label buttons on the right (*labeling*), and a **timeline**
at the bottom with two views — a compact colored Overview bar and a per-phase
Tracks view — plus live statistics and CSV export.

![The CI Phase Annotator interface (standalone Windows build)](assets/app_screenshot.png)

## 1. Create a fresh environment (one time)

This app gets its **own** conda env so the GUI packages stay isolated:

```bash
conda create -n ci-annot python=3.11 -y
conda activate ci-annot
cd path/to/ci-annotator
pip install -r requirements.txt
```

## 2. Run

```bash
conda activate ci-annot
python app.py
```

It opens on your home folder by default. Use the **Folder…** button to choose
your video folder.

## 3. How to annotate

1. Pick a video from the **videos** dropdown (or ◀ vid / vid ▶).
2. Choose a phase with the **label buttons** (or number keys `1`–`9`).
3. Scrub to where the phase starts and press **S** (*Mark start*); scrub to the
   end and press **E** (*Mark end*) — a colored segment is added to the timeline.
4. Fix a segment without redoing it: drag its **edge** to move a boundary, or its
   **body** to slide the whole span. A plain click on the timeline still seeks.
   As a dragged phase comes within a few pixels of exactly meeting a neighbor, it
   **snaps** to sit flush against it and a **bright green seam** lights up at the
   contact point — your cue that the two phases are touching with *no overlap*, so
   neither one's frames get overwritten. (Slide a bit further to overshoot the snap
   if you actually want a gap or an overlap.)
   For a precise fix — or to clean up an accidental overlap that is too thin to
   grab by dragging — click **Edit spans…** (above the timeline) and type the exact
   start/end frames per phase in a table (add/delete rows too). It shows a live
   cross-phase overlap count as you type and merges same-label spans on **Save**, so
   you can watch overlaps drop to zero before you export.
5. Gave a span the wrong phase? **Right-click it** (either view) and pick the
   correct label from the menu — the current one is checked, and the span is
   reassigned in place.
6. Repeat for each phase. Unlabeled frames stay **gray**; the stats panel shows
   how much of the video is labeled.

Two spans of the **same** label that touch or overlap (no gap between them) are
folded into a single entry automatically — so marking `1`–`516` then `517`–`600`
for one phase becomes one `1`–`600` row (any notes are joined). A gap between them,
or a *different* label, is kept separate.

The timeline has two switchable views (**Overview | Tracks** buttons above it):
**Overview** is the compact single bar; **Tracks** gives each phase *in use* its own
row (name + color chip on the left), adding a row the first time you mark a new
phase and scrolling when there are more rows than fit. Overlapping phases appear as
stacked bars on their own rows, so edits are easy to see and grab — dragging in a
row edits exactly that phase, even where phases overlap.

The **lock annotations** checkbox (next to the timeline) is **on by default**, so a
phase can't be nudged by accident: dragging is off while click-to-seek, marking
(S/E), right-click relabeling, and the **Edit spans…** table keep working — in both
views. Untick it when you want to drag-edit a boundary. (Relabeling and Edit spans
stay available under the lock because they are explicit, deliberate actions, not
something a stray mouse move can trigger.)

**Playback:** the controls sit in a 2×2 pad — **◀ Play / Play ▶** on top run the
video in reverse / forward, stepping by the *step* size at the video's frame rate;
**|◀ frame / frame ▶|** below step a single frame (the triangle-against-bar marks
the single-step buttons). Pressing a Play button while it is playing pauses;
pressing the other flips the direction.

A color-coded **phase banner** across the top of the video names the current phase
as it plays; toggle it with the *phase banner* checkbox. It is handy for
quality-checking a labeled video.

**Shortcuts:** `Space` play/pause · `←/→` step one frame · `Shift+←/→` step 10 ·
`1`–`9` pick label · `S` start · `E` end · `Del` delete the segment under the
playhead · click the timeline to seek · drag a segment's edge or body to resize or
move it.

Phases auto-save to `annotations/<video>.csv` as you go (so you can stop and
resume; started videos are marked ● in the dropdown).

## 4. Phase labels

The default labels follow the PI taxonomy. Edit the `LABELS` list at the top of
`annotator/core.py` to rename, recolor, or reorder them:

```python
LABELS = [
    ("Mastoidectomy",       "#1f77b4"),
    ("Cochleostomy",        "#2ca02c"),
    ("Sizing",              "#9467bd"),
    ("Electrode Loading",   "#ff7f0e"),
    ("Electrode Insertion", "#d62728"),
    ("Fluid Suction",       "#843c39"),
    ("Lubrication",         "#8c6d31"),
    ("Packing",             "#17becf"),
    ("IDLE",                "#bcbd22"),
    ("Unknown",             "#7f7f7f"),
    ("Hand Occlusion",      "#393b79"),
    ("Blurry",              "#8c564b"),
    ("Junk",                "#e377c2"),
]
```

`Unknown` is a catch-all for operative activity that is clearly happening but does
not match a defined phase (jot a **note** describing it, for later triage).

Order sets the button layout and the number-key shortcuts: only the **first nine**
labels get a `1`–`9` hotkey, so with this list `Unknown`, `Hand Occlusion`,
`Blurry`, and `Junk` are click-only.

The **note** field (right panel) follows the phase **under the playhead**: land on a
phase and its note loads there, and whatever you type is saved to *that* phase (the
`notes` column of `annotations/<video>.csv`) — so you can annotate a phase before *or*
after you mark it. On unlabeled frames the field is empty and stages the note for your
next Mark start/end. It clears automatically when you switch videos. The box is
multi-line and scrolls for longer remarks. (Notes are **not** in the per-frame export
`<video>_frames.csv`, which is `frame,time_s,label`; they live only in the segment CSV,
and you can also edit them in the **Edit spans…** table.)

## 5. Outputs

| File | Contents |
|------|----------|
| `annotations/<video>.csv` | segments (auto-saved): `video_id, subject, side, phase, start_frame, end_frame, start_sec, end_sec, fps, annotator, notes` |
| `<video>_frames.csv` | per-frame labels for one video (**Export (this)**) |
| `all_frames_labels.csv` | per-frame labels for every video (**Export (all)**) |
| `logs/<video>.log` | timestamped action log (auto-saved): label changes, mark start/end, deletes, drag edits, relabels, table span edits, video opens, exports |
| `logs/_export.log` | overlap report from **Export (all)** |

Per-frame rows are `frame, time_s, label` (empty `label` = unlabeled), ready to
feed a phase-recognition model.

Same-label spans are merged automatically (above), so the only overlaps left are
between *different* phases. Before either export, the app lists each such
**different-phase overlap** in the log; if any exist it asks whether to export
anyway or cancel. The single-video report goes to that video's `logs/<video>.log`,
and the all-videos report goes to `logs/_export.log`.

To review labels for quality, use **Review…**: pick any video and any labels file —
a segment CSV or a per-frame CSV, detected automatically — and play it back with the
phase banner. Review opens **read-only** so a quality check can't change the labels by
accident.

To *fix* something you spot, tick **Edit labels** (next to Review…): that unlocks the
full toolset on the reviewed file — right-click relabel, drag, **Edit spans…**,
Mark/Delete, notes — with edits held in memory. **Save to CSV** writes them back to the
exact file you opened, in the **same format** (a segment CSV stays a segment CSV with
notes; a per-frame CSV stays `frame,time_s,label`), after an overlap check and an
overwrite confirmation; **Save as…** writes to a new file instead. A `video`-column
export (`all_frames_labels.csv`) can't be round-tripped per video, so saving is disabled
for it. Leaving Review with unsaved edits asks first.

The **log (this video)** panel in the right column mirrors `logs/<video>.log` and
reloads it when you reopen a video, so you can audit later whether anything was
labeled wrong. Sample lines:

```
[2026-06-28 14:32:20] mark start @ frame 1200 (40.0s)  label=Electrode Insertion
[2026-06-28 14:32:28] mark end -> Electrode Insertion  1200-1850  (40.0s-61.7s)
[2026-06-28 14:33:01] delete segment -> Electrode Insertion  1200-1850
```

## 6. Code layout

The implementation lives in the `annotator/` package, one small module per concern.
`app.py` at the root is the entry point (and re-exports the public names, so
`python app.py` and older scripts keep working); `python -m annotator` works too.

```
app.py                       # entry point (python app.py); re-exports the public names
core.py                      # shim -> annotator/core.py
annotator/
├── __init__.py              # re-exports Annotator + the widgets
├── __main__.py              # python -m annotator
├── core.py                  # pure logic (no Qt/OpenCV): labels, segments <-> frames, CSV I/O
├── paths.py                 # asset locations (PyInstaller-frozen aware)
├── widgets/
│   ├── timeline.py          # Overview bar (drag edit, snap, contact cue)
│   ├── track_timeline.py    # per-phase Tracks rows
│   └── segment_editor.py    # "Edit spans…" numeric table dialog
└── window/                  # the main window, one mixin per concern
    ├── __init__.py          # Annotator = the mixins + QMainWindow
    ├── ui.py                # layout, timeline pages, shortcuts, stats
    ├── storage.py           # folder/videos, segment autosave, action log
    ├── playback.py          # frames, play/reverse, phase banner, lock
    ├── editing.py           # drag commit, right-click relabel, Edit spans
    ├── labeling.py          # label buttons, mark start/end, note binding
    ├── review.py            # Review mode + Edit labels + CSV save-back
    └── exporting.py         # overlap checks, per-frame exports
```

`annotator/core.py` has no Qt/OpenCV imports, so its data logic is unit-tested on its own.

## 7. Build a standalone app (Windows / macOS / Linux)

To hand the tool to someone without a Python environment, bundle it into a single
application with **PyInstaller**. The build is described by `ci-annotator.spec`
(one file, no console window, with the `assets/` folder and the window icon
included), so one command does it:

```bash
conda activate ci-annot
pip install pyinstaller
pyinstaller ci-annotator.spec
```

| Platform | Output | Icon used |
|----------|--------|-----------|
| Windows  | `dist\CI-Phase-Annotator.exe` (single file) | `assets/logo.ico` |
| macOS    | `dist/CI-Phase-Annotator.app` (app bundle)  | `assets/logo.icns` |
| Linux    | `dist/CI-Phase-Annotator` (single binary)   | — |

The spec sets the right icon on Windows and macOS (both files already live in
`assets/`); on Linux the icon is ignored. Either way the `assets/` folder is
bundled into the app and loaded from there when frozen, so the result runs with no
Python install.

**PyInstaller is not a cross-compiler.** Build on the OS you are targeting: run it
on Windows for the `.exe`, on a Mac for the `.app`, and on Linux for the bare
binary. To match a Mac's chip, build on that chip — `target_arch=None` in the spec
keeps the native architecture (Apple Silicon or Intel).

**macOS first launch.** The `.app` is unsigned, so Gatekeeper blocks a plain
double-click the first time. Right-click the app and choose **Open** (then **Open**
in the dialog), or clear the quarantine flag once:

```bash
xattr -dr com.apple.quarantine dist/CI-Phase-Annotator.app
```

**Linux.** Launch it with `./dist/CI-Phase-Annotator`. On a minimal install you may
also need Qt's runtime libraries present on the host — for example `libgl1` and the
`xcb` libraries — which you can add with the distro's package manager if the app
reports a missing `libGL` or `xcb` library at start-up.

To rebuild from scratch, delete the `build/` and `dist/` folders first.

## 8. Acknowledgment

This tool was written by Ehsan Khodapanah Aghdam as part of the
[Biomedical Image Analysis for Image-Guided Interventions Laboratory (BAGL)](https://my.vanderbilt.edu/bagl/),
led by [Dr. Jack H. Noble](https://my.vanderbilt.edu/jacknoble/) at **Vanderbilt University**.

For questions or feedback, reach out to the author at
[ehsan.khodapanah.aghdam@vanderbilt.edu](mailto:ehsan.khodapanah.aghdam@vanderbilt.edu).
