# Changelog

All notable changes to the CI Phase Annotator. Versions are git tags on `main`.

---

## [1.6.1] — 2026-10-09

The open folders on screen, a clean-build procedure for the standalone app, and the
report brought up to date.

### Added

- **The open folders stay on screen**, in two lines under the timeline, on both tabs,
  the paths starting in one column. *Phase Annotation* shows the video folder with the
  annotations folder under it (following *Folder…* and *Annotations…*); *Review* shows
  the reviewed video's folder with its labels CSV under it (following *Save as…*).
  Before, the annotations folder appeared only as a status message right after it was
  chosen, gone with the next message, and the video folder appeared nowhere. A path too
  long for the window is shortened in the middle, keeping the drive and the folder's
  own name; hover for the full path. The status bar sits directly under the two lines,
  so the window still fits the laptop height budget.

### Changed

- **Choosing an annotations folder no longer echoes its path in the status bar** — the
  folder lines show it. The action log still records the switch and how many CSVs were
  copied in.
- **A clean build of the standalone app is documented** (README §4, the report, and the
  head of `ci-annotator.spec`): build in the pip-only `ci-annot` env, activated, with
  `pyinstaller --clean`, the app closed — plus what each failure looks like. Two of those
  failures were real: an exe built from a `torch` env died with `No module named
  'PySide6'` (a `build/` cache from before PySide6 was installed) and, behind it, `DLL
  load failed while importing _multiarray_umath` (conda's MKL numpy cannot be bundled).
- **The report covers every release through 1.6.1**, with new screenshots taken from a
  synthetic demo video and a version-by-version history.

### Fixed

- **Merge labels… no longer grows wider than the screen.** Its status line lists every
  change and did not wrap, so folding a whole 13-label pass widened the dialog to about
  1,700 px; the line now wraps.

---

## [1.6.0] — 2026-08-27

An app-level label library, so label definitions are remembered across annotations
folders, and a Review pane that can show any CSV under any label set.

### Added

- **Label library** (`annotator/library.py`) — plain JSON in **`library/` beside the
  app**: next to `app.py` in a checkout, next to the `.exe` / the `.app` bundle in a
  build (never *inside* the bundle — a one-file build extracts to a temp folder on every
  launch). Easy to find on any platform, and it travels with the app folder or the repo.
  Falls back to the OS app-data folder (`~/Library/Application Support/BAGL/CI Phase
  Annotator/`) only when the app sits somewhere read-only (`/Applications`, `Program
  Files`); `CI_ANNOTATOR_DATA_DIR` overrides both. *Labels…* shows the folder in use and
  has an *Open folder* button:
  - a **registry** of every label ever saved, name → colour. It fills itself: saving in
    *Labels…* or opening any folder that has a `taxonomy.json` records its labels. So the
    same phase name gets the same colour in every folder, and *Labels…* autocompletes
    names and brings their colour along (never over a colour you picked yourself);
  - named **presets**, each stored as a `taxonomy.json` with a display name. *Labels…*
    gains **Load preset ▾** (presets · *Import taxonomy.json…* · *Delete preset*) and
    **Save as preset…**. Because a preset *is* a `taxonomy.json`, moving one to another
    machine is copying one file, and any folder's file can be imported.

  The folder's own `taxonomy.json` stays authoritative for that folder; the library is
  memory and reuse, never a silent override. It never blocks annotation: an unwritable
  or missing app-data folder degrades to an in-memory library with one warning at
  launch. Constructing the app never touches the disk; the folder is created on the
  first save.

- **Review resolves what to show a CSV under**, in order: the `taxonomy.json` beside it;
  else a set **derived from the CSV's own labels** in first-appearance order, coloured
  from the registry — a name the registry has never seen gets its own palette colour,
  never grey, because in Review every phase must be visible (a model's `0/1/2` too);
  else the built-in phases. Before, anything without a `taxonomy.json` beside it fell
  back to the built-in 13, which mislabelled a 3-phase CSV and greyed out a model's.

- **Review "show under" picker** — *Beside the CSV* · *From the CSV's own labels* ·
  *Built-in 13* · each preset. Under a set the CSV does not fully match, every straggler
  paints grey, is marked *(not in taxonomy)* in the stats and gets its own Tracks row, and
  the status bar names them — the QC view for "is this video fully folded into the new
  phases?". The list refreshes when opened, so a preset saved on the Phase Annotation tab
  is there at once (both tabs share one library).

- **Labels… in editable review** stamps the reviewed CSV's folder with a `taxonomy.json`
  (off while read-only; nothing is ever written in read-only review).

---

## [1.5.0] — 2026-08-27

An editable phase taxonomy, so a label set can be defined in the GUI and an existing
annotation pass folded into it. Prompted by a request to collapse the 13 labels to 3
coarse phases (pre + Cochleostomy / Electrode Loading + Insertion / post + Packing).

### Added

- **Labels…** — define the phases for the current annotations folder: add, remove,
  reorder, recolour (colour picker; button text flips black/white by luminance). Saved
  to `<annotations folder>/taxonomy.json`; a folder without one uses the built-in 13,
  so nothing changes for existing folders. The taxonomy is **per folder**, which is
  how one video folder carries a 13-label pass in `annotations/` and a 3-phase pass in
  a redirected folder side by side — *Annotations…* now copies `taxonomy.json` along
  with the CSVs (never over a target's own). Hotkeys `1`–`9` follow the order.

  There is deliberately **no rename**: add the new phase and fold the old one into it
  with *Merge labels…*. One code path for "these spans now carry that name", and no
  cross-file surprise from a table edit that looked like a typo fix. Removing a phase
  that is in use asks first and keeps its spans.

- **Merge labels…** — per video, a mapping table: every phase present → the phase it
  becomes. One Apply relabels all rows and folds touching same-phase spans; **one
  Ctrl+Z undoes it**. The mapping is remembered, so the next video's table opens
  pre-filled. This is the intended way to move a folder from one label set to another,
  one deliberate Apply per video. Works under the lock; blocked in read-only review.

- **Labels outside the taxonomy never disappear.** A video mid-way through a merge
  holds old and new labels at once. The stats panel lists both (legacy ones marked
  *not in taxonomy*), the Tracks page gives each its row, the timeline paints legacy
  spans grey, and the relabel / split menus still offer any label present in the file.

### Changed

- The taxonomy is per **canvas**, not a module constant — the Review tab shows a CSV
  under the `taxonomy.json` beside it (else the built-in 13) independently of what the
  Phase Annotation tab is using.

---

## [1.4.0] — 2026-08-27

Splitting a phase from the timeline, without *Edit spans…*. Prompted by long spans
(a real Mastoidectomy runs 8360–25104, ~16,700 frames) where the annotator realises
mid-review that the tail belongs to a different phase, or that a short interruption
sits inside it — and today has to leave the video to retype frame numbers.

### Added

- **Split at the playhead (`X`, `Shift+X`, or the right-click menu).** `X` gives the
  tail to another phase, `Shift+X` the head; both pick from the same colour-chipped
  phase list, preselected on the active label, so the whole gesture is `X`, `Return`.
  The right-click menu on either timeline gains the same entries under a header naming
  the span and its size.

  The cut lands on the **playhead**, not the click: a 30,000-frame video maps ~21
  frames to one timeline pixel, and this boundary *is* the annotation product.

  There is deliberately **no bare split**. `merge_adjacent` folds same-phase spans
  that touch, so cutting one span into two same-label halves is an exact no-op — the
  cut and the new phase are one atomic commit, and a same-phase split is refused with
  an explanation rather than silently doing nothing.

- **Carve a phase out of the middle (`S` … `X`).** With a Mark start open inside the
  span, `X` retags the marked range and leaves the host phase on both sides. `S` … `E`
  appends an *overlapping* span here, which trips the overlap banner and leaves the
  export to resolve it by paint order; the carve leaves no overlap and identical frame
  coverage.

- **One-level undo (`Ctrl+Z`)** covering split, relabel, drag-edit, Mark end, Delete
  and Edit spans — including any open Mark start. This is not a convenience: a split
  whose new piece touches a same-label neighbour *merges into it*, so "just relabel it
  back" does not undo the split, it swallows the neighbour whole
  (`[0-1000 A][1001-1100 B]` → split at 800 → relabel back → `[0-1100 A]`, B gone),
  and every edit autosaves straight to the CSV.

### Fixed

- **Edits made in the Review tab are logged again.** `_log` keys on the folder video
  list, which a Review canvas never populates, so relabel / Edit spans / split there
  wrote no record at all. The log now falls back to the reviewed video's own name.
- **A legacy phase can be restored.** A span whose label came from an old CSV and is
  no longer in the taxonomy could be relabeled away but never back, because the target
  had to be in `LABEL_NAMES`; any label already present in the file is now a valid
  target (matching what *Edit spans…* has always allowed).
- **The relabel menu no longer opens over a running video.** It never stopped playback,
  so the playhead kept moving behind the modal — harmless for a whole-span relabel,
  but a wrong-frame cut for anything anchored on the playhead.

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
- **The version moved off the video** to the window's bottom-right corner, in the status
  bar, where it no longer overlays the frame and status messages cannot displace it.
  *(Recorded in 1.6.1; shipped in 1.3.0.)*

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
