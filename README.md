# CI Phase Annotator

A simple desktop app to label cochlear-implant surgery **phases** on video and
export per-frame CSV labels. Built with **PySide6 (Qt)** + OpenCV.

Layout (matches the design sketch): video picker on top, current frame on the
left with play / prev / next + a frame slider, a grid of phase-label buttons on
the right (*labeling*), and a colored **timeline** at the bottom — labeled spans
are colored, the remaining is gray — plus live statistics and CSV export.

![The CI Phase Annotator interface (standalone Windows build)](assets/app_screenshot.png)

## 1. Create a fresh environment (one time)

This app gets its **own** conda env so the GUI packages stay isolated:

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
| `annotations/<video>.csv` | segments (auto-saved): `video_id, subject, side, phase, start_frame, end_frame, start_sec, end_sec, fps, annotator, notes` |
| `<video>_frames.csv` | per-frame labels for one video (**Export CSV (this video)**) |
| `all_frames_labels.csv` | per-frame labels for every video (**Export CSV (all videos)**) |
| `logs/<video>.log` | timestamped action log (auto-saved): label changes, mark start/end, deletes, video opens, exports |

Per-frame rows are `frame, time_s, label` (empty `label` = unlabeled), ready to
feed a phase-recognition model.

The **log (this video)** panel in the right column mirrors `logs/<video>.log` and
reloads it when you reopen a video, so you can audit later whether anything was
labeled wrong. Sample lines:

```
[2026-06-28 14:32:20] mark start @ frame 1200 (40.0s)  label=insertion
[2026-06-28 14:32:28] mark end -> insertion  1200-1850  (40.0s-61.7s)
[2026-06-28 14:33:01] delete segment -> insertion  1200-1850
```

## 6. Acknowledgment

This tool was written by Ehsan Khodapanah Aghdam as part of the
[Biomedical Image Analysis for Image-Guided Interventions Laboratory (BAGL)](https://my.vanderbilt.edu/bagl/),
led by [Dr. Jack H. Noble](https://my.vanderbilt.edu/jacknoble/) at **Vanderbilt University**.

For questions or feedback, reach out to the author at
[ehsan.khodapanah.aghdam@vanderbilt.edu](mailto:ehsan.khodapanah.aghdam@vanderbilt.edu).
