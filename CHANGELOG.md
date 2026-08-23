# Changelog

All notable changes to the CI Phase Annotator. Versions are git tags on `main`.

---

## [1.3.1] — 2026-08-12

### Changed

- **The frame counter shows `index / last index`** (`27464 / 27464`), not
  `index / count` (`27464 / 27465`). The old form put a 0-based index next to a
  1-based total, so every complete video looked one frame short — and a video that
  was genuinely one frame short looked the same. Now the two numbers agree on the
  final frame of a healthy video, and a real shortfall is visible. Indices stay
  0-based to match the CSVs and *Edit spans…*; the frame count stays in the title.

---

## [1.3.0] — 2026-08-12

Frame-coverage integrity. Prompted by an audit that found 364 unlabeled frames across
17 of 24 annotated videos — 16 of which the stats panel reported as "100.0%" labeled.

### Added

- **Jump to the next unlabeled frame (G).** Seeks to the first gap at or after the
  playhead, wrapping to the start; reports the gap's range and how many remain. The
  stepped playhead (step 2/15/30) tends to stop a few frames short of the video's end,
  and this makes those leftover tails a keypress to find instead of a hunt.
- **Export gate on unlabeled frames.** Exporting a video with gaps now lists them and
  asks Export anyway / Cancel — the same treatment overlaps already get. Export (all)
  reports per-video totals. An incomplete video can no longer export silently.
- **Timing check at video open.** One probe seek to the declared final frame; if it
  cannot be displayed, the title bar, status bar, and action log say so. A file whose
  container timing is wrong (misdeclared rate, variable timestamps) announces itself
  before annotation starts instead of failing quietly near the end.

### Changed

- **The coverage stat can no longer round up to 100%.** `labeled: 30329/30330` used to
  display "(100.0%)"; it now displays the exact shortfall ("1 frame unlabeled — G jumps
  there") and says "complete" only when every frame carries a label.
- **fps is shown at full precision** (29.9721, not 29.97). The dataset's declared rates
  span 29.9700–30.001 per file, and two decimals hid exactly the variation that caused
  the frame-index drift documented in `ci-video-processing/video_analysis.ipynb` §2.5.

---

## [1.2.3] — 2026-08-08

### Added

- **The running version is shown on the video canvas** (bottom right), so which build
  is in front of you is never in doubt.

### Changed

- **Reverted the decode-retry added in 1.2.2.** Frame decoding is back to the 1.2.1
  behaviour: a read that fails reports the frame unavailable and leaves the playhead
  where it was, with no reopen-and-retry and no forward walk.

---

## [1.2.2] — 2026-08-07  *(reverted in 1.2.3)*

### Fixed

- **A transient read failure no longer walls off the rest of a video.** One failed
  decode used to stop playback for good: the frame was reported unavailable and every
  later frame stayed unreachable, so the tail could never be annotated. A single
  failure is not proof the frame is bad — a cloud-synced file (iCloud, OneDrive) can
  fail a read of a region it has not materialized yet, a network share can hiccup, and
  a capture that has served thousands of seeks can go stale. The video is now reopened
  once and the frame retried before it is declared unavailable; a genuinely unreadable
  frame still fails honestly and leaves the playhead where it was.

> Tip: keep the video folder on local disk while annotating. A cloud-synced folder can
> evict file contents between sessions, which is indistinguishable from a corrupt file
> until the download catches up.

---

## [1.2.1] — 2026-08-07

### Fixed

- **An overlap override is no longer forgotten.** Answering *Export anyway* on the
  cross-phase overlap gate used to be a decision with no memory: the dialog closed,
  the CSVs looked clean, and reopening the video showed nothing — the only trace was
  a line in `logs/<video>.log`. A 21-video set shipped with two unnoticed overlaps
  for 27 days. The decision is now recorded on two durable surfaces:
  - a **`<video>_overlaps.txt`** sidecar beside the CSVs, listing the overlapping
    pairs and their frame ranges, and noting that the per-frame export resolves them
    by paint order. A later write that actually rewrites the file it describes — a
    clean **Export (this)**, or a clean review save — deletes it.
  - a **standing red banner** on the video naming the remaining overlap count and
    pointing at **Edit spans…**, shown on load and kept in sync with every edit, in
    either tab, independent of the *phase banner* checkbox.
- The Review tab's *Save anyway* writes the same record — it was the same defect
  reachable through a second door.
- Redirecting the annotations folder now carries the overlap record along with the
  labels, so a working copy can't inherit the overlaps silently.
- **Export (all)** may arm the warning but never retracts one it did not resolve: it
  does not rewrite `<video>_frames.csv`, so a stale per-video export keeps its record.
- The banner reports nothing for a multi-video CSV opened in review, whose
  concatenated frame space made spans from different videos falsely intersect.

> Not done, deliberately: marking contested frames in the per-frame CSV (a
> `contested` column, or writing them `UNLABELED`). It would change the schema the
> downstream loader already parses.

---

## [1.2] — 2026-07-29

### Added

- **Redirectable annotations folder** (**Annotations…**). Point the annotate tab at
  any folder for both reading and saving, so an earlier pass can be corrected or
  redone without touching the original CSVs. On switching, choose to copy the current
  CSVs across (continue editing the copies) or start clean. Everything follows the
  active folder — autosave, per-frame exports, `all_frames_labels.csv`, action logs,
  and the ● started markers — and the button reads **Annotations\*…** while redirected.
  - Files already in the chosen folder are never overwritten; the dialog names them.
  - Copies are atomic, and any I/O failure aborts the whole switch, so a failed
    redirect can never leave you silently editing the originals.
  - Each redirected folder is stamped with the video folder it belongs to, so reusing
    it for a different set of videos is flagged first.
  - An open *Mark start* and a staged note survive the switch.
- **Headless test suites live in the repo** under `tests/` — 12 suites driving the
  real widgets offscreen. Run any of them with `python tests/<suite>.py`.

### Fixed

- **Export (this)** exported the video selected in the dropdown rather than the one
  actually loaded; a transient divergence between the two would pair one video's name
  with another's labels.

---

## [1.1] — 2026-07-13

### Added

- **Tabbed workspace.** The window now has **Phase Annotation** and **Review** tabs,
  each a fully independent canvas with its own video, playhead, timeline, segments,
  and playback timer — so a video can be reviewed without disturbing an annotation
  session in progress. Keyboard shortcuts act on the focused tab; switching tabs
  pauses the other tab's playback; closing the app lets a tab with unsaved review
  edits veto the close.

### Changed

- **Space always pauses.** It was bound to the forward-play toggle, so pressing it
  during reverse playback flipped the video to forward play instead of pausing. Space
  is now an unconditional pause in either direction and in either tab (the Play
  buttons keep their flip-direction behaviour).

### Fixed

- The two tabs stay coherent when they hold the **same** annotations CSV: a review-tab
  save is adopted by the annotation tab immediately, and a review copy that has gone
  stale warns before overwriting newer changes. Previously the annotation tab's
  autosave could silently revert a fix saved from the Review tab — or delete the file
  outright.
- Keyboard focus can no longer park on the tab bar, where every shortcut went dead and
  the arrow keys switched tabs instead of stepping frames.
- The right-hand logo sits flush right on the Review tab, matching the annotation tab.

---

## [1.0] — 2026-07-11

First tagged release: the complete single-window annotation tool.

### Annotation

- Video-folder browser with per-video progress markers; phase marking with **S**/**E**
  and `1`–`9` hotkeys over a 13-label taxonomy; continuous autosave to
  `annotations/<video>.csv`; a timestamped per-video action log.
- **Two timeline views** — a compact Overview bar and per-phase Tracks rows.
- **Playback** — forward/reverse play, single-frame steps, a configurable step size,
  and a colour-coded phase banner over the video.

### Editing

- Drag a segment's edge or body to adjust it, with **snap-to-touch** and a green seam
  marking a clean, non-overlapping contact.
- **Right-click relabel** to reassign a span's phase in place.
- **Edit spans…** — a numeric table for typing exact start/end frames, with a live
  cross-phase overlap counter.
- **Resume** (**⟲** / **R**) jumps back to where annotation left off.
- Per-phase **notes** bound to the phase under the playhead.
- A **lock annotations** checkbox, on by default, prevents accidental drag-edits.

### Review and export

- **Review** any video against any labels CSV (segment or per-frame schema, detected
  automatically), read-only by default; tick **Edit labels** to correct it and save
  back to the same file — or **Save as…** — preserving the file's own schema and
  provenance.
- Per-frame CSV export for one video or all videos, gated by a **cross-phase overlap
  check**.

### Structure

- Implementation organised into the `annotator/` package: pure logic in `core.py`
  (no Qt/OpenCV, unit-tested on its own), custom widgets, and the window assembled
  from one mixin per concern.
- PyInstaller build spec for standalone Windows, macOS, and Linux applications.

[1.2.3]: https://github.com/NITR098/ci-annotator/releases/tag/v1.2.3
[1.2.2]: https://github.com/NITR098/ci-annotator/releases/tag/v1.2.2
[1.2.1]: https://github.com/NITR098/ci-annotator/releases/tag/v1.2.1
[1.2]: https://github.com/NITR098/ci-annotator/releases/tag/v1.2
[1.1]: https://github.com/NITR098/ci-annotator/releases/tag/v1.1
[1.0]: https://github.com/NITR098/ci-annotator/releases/tag/v1.0
