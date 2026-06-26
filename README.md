# CI Phase Annotator

A simple desktop app to label cochlear-implant surgery **phases** on video and
export per-frame CSV labels. Built with **PySide6 (Qt)** + OpenCV.

Layout (matches the design sketch): video picker on top, current frame on the
left with play / prev / next + a frame slider, a grid of phase-label buttons on
the right (*labeling*), and a colored **timeline** at the bottom — labeled spans
are colored, the remaining is gray — plus live statistics and CSV export.

## 1. Create a fresh environment (one time)

This app gets its **own** conda env (separate from `torch`) so the GUI packages
stay isolated:

```bash
conda create -n ci-annot python=3.11 -y
conda activate ci-annot
cd /Users/ehsan/Documents/Cohlear_Implant/ci-annotator
pip install -r requirements.txt          # PySide6 + opencv-python
```

## 2. Run

```bash
conda activate ci-annot
python app.py
```

It opens on `…/CL_Data/videos/renamed_videos` by default. Use the **Folder…**
button to point it anywhere else.

### Logos & images

All images live in **`assets/`**, next to `app.py`, and are resolved relative to
the script location (`APP_DIR = Path(__file__).parent`), so they load no matter
which directory you launch from. Three logo slots are used:

| File | Where it appears |
|------|------------------|
| `assets/logo.png` | the **app / window icon** (the spiral mark) |
| `assets/Flat_Gold_Pinstripe_V_Black_Lockup.png` | **top-left** (Vanderbilt University) |
| `assets/BAGL_lab_logo.png` | **top-right** (BAGL lab) |

The two corner logos are configured near the top of `app.py`:

```python
LEFT_LOGO  = "Flat_Gold_Pinstripe_V_Black_Lockup.png"   # top-left
RIGHT_LOGO = "BAGL_lab_logo.png"                         # top-right
```

Swap those two values to switch sides, or point them at other PNGs (scaled to
~40 px tall). On macOS the Dock icon only changes if the app is bundled; the
window icon updates either way. (The leftover `logo_left.png` / `logo_right.png`
placeholders are unused and can be deleted.)

## 3. How to annotate

1. Pick a video from the **videos** dropdown (or ◀ vid / vid ▶).
2. Choose a phase with the **label buttons** (or number keys `1`–`9`).
3. Scrub to where the phase starts and press **S** (*Mark start*); scrub to the
   end and press **E** (*Mark end*) — a colored segment is added to the timeline.
4. Repeat for each phase. Unlabeled frames stay **gray**; the stats panel shows
   how much of the video is labeled.

**Shortcuts:** `Space` play/pause · `←/→` step one frame · `Shift+←/→` step 10 ·
`1`–`9` pick label · `S` start · `E` end · `Del` delete the segment under the
playhead · click the timeline to seek.

Phases auto-save to `annotations/<video>.csv` as you go (so you can stop and
resume; started videos are marked ● in the dropdown).

## 4. Phase labels

The default labels follow the PI taxonomy. Edit the `LABELS` list at the top of
`app.py` to rename, recolor, or reorder them:

```python
LABELS = [
    ("mastoidectomy",     "#1f77b4"),
    ("cochleostomy",      "#2ca02c"),
    ("sizing",            "#9467bd"),
    ("insertion_loading", "#ff7f0e"),
    ("insertion",         "#d62728"),
    ("packing",           "#17becf"),
    ("IDLE",              "#bcbd22"),
    ("BLURRY",            "#8c564b"),
    ("junk",              "#e377c2"),
]
```

## 5. Outputs

| File | Contents |
|------|----------|
| `annotations/<video>.csv` | segments: `start_frame, end_frame, label, start_s, end_s` (auto-saved) |
| `<video>_frames.csv` | per-frame labels for one video (**Export CSV (this video)**) |
| `all_frames_labels.csv` | per-frame labels for every video (**Export CSV (all videos)**) |

Per-frame rows are `frame, time_s, label` (empty `label` = unlabeled), ready to
feed a phase-recognition model.
