"""Window layout, timeline pages, shortcuts, and the stats refresh."""
from __future__ import annotations

from pathlib import Path

from PySide6 import QtGui, QtWidgets
from PySide6.QtCore import QSize, Qt
from ..core import expand_segments
from ..paths import asset, LEFT_LOGO, RIGHT_LOGO
from ..taxonomy import DEFAULT as DEFAULT_TAXONOMY, TAXONOMY_FILENAME, Taxonomy, text_color_for
from ..version import version_label
from ..widgets import Timeline, TrackTimeline


class _RefreshingCombo(QtWidgets.QComboBox):
    """A combo that rebuilds its items right before the popup opens -- so presets saved on
    the other tab (same Library) appear without a signal round-trip between canvases."""

    def __init__(self, before_popup):
        super().__init__()
        self._before_popup = before_popup

    def showPopup(self):
        self._before_popup()
        super().showPopup()


class _PathLabel(QtWidgets.QLabel):
    """A one-line path that elides in the MIDDLE when its row runs out of room, so the
    drive and the folder's own name stay readable; the full path is in the tooltip.
    Sized by the full path but able to shrink to nothing, so a long path never widens
    the window."""

    def __init__(self):
        super().__init__()
        self._full = ""

    def set_path(self, text: str):
        self._full = text
        self.setToolTip(text)
        self.updateGeometry()          # the size hint follows the full path
        self._elide()

    def path(self) -> str:
        return self._full

    def sizeHint(self):
        fm = self.fontMetrics()
        return QSize(fm.horizontalAdvance(self._full) + 2, fm.height())

    def minimumSizeHint(self):
        return QSize(0, self.fontMetrics().height())

    def resizeEvent(self, ev):
        super().resizeEvent(ev)
        self._elide()

    def _elide(self):
        self.setText(self.fontMetrics().elidedText(self._full, Qt.ElideMiddle, self.width()))


class UiMixin:
    """Window layout, timeline pages, shortcuts, and the stats refresh. (Annotator mixin.)"""

    # ---------- UI ----------
    def _build_ui(self):
        root = QtWidgets.QVBoxLayout(self)     # the canvas IS a QWidget; lay out directly on it
        root.setContentsMargins(8, 6, 8, 6)   # tighter than macOS defaults, so it fits on a laptop
        root.setSpacing(5)

        # top bar: folder + video picker
        top = QtWidgets.QHBoxLayout()
        # top-left logo (Vanderbilt) — loaded from assets/
        self.logo_left = QtWidgets.QLabel()
        if asset(LEFT_LOGO).exists():
            self.logo_left.setPixmap(QtGui.QPixmap(str(asset(LEFT_LOGO))).scaledToHeight(40, Qt.SmoothTransformation))
        top.addWidget(self.logo_left)
        self.folder_btn = QtWidgets.QPushButton("Folder…")
        self.folder_btn.clicked.connect(self._choose_folder)
        # where the annotation CSVs are read from / saved to (redirectable, so an earlier
        # annotation pass can be corrected or redone without touching the originals)
        self.annot_btn = QtWidgets.QPushButton("Annotations…")
        self.annot_btn.clicked.connect(self._choose_annot_dir)
        # the label set for THIS annotations folder (name + colour), saved beside its CSVs
        self.labels_btn = QtWidgets.QPushButton("Labels…")
        self.labels_btn.setToolTip("Define the phases for this annotations folder — add, remove, "
                                   "reorder, recolour. Saved to <annotations folder>/taxonomy.json; "
                                   "a folder without one uses the built-in phases.")
        self.labels_btn.clicked.connect(self._edit_labels)
        # Review only: which label set to show the open CSV under (beside-the-CSV / derived
        # from it / built-in / a preset). Under a set the CSV does not fully match, the
        # stragglers paint grey and are marked -- the migration QC view.
        self.review_tax_lbl = QtWidgets.QLabel("show under:")
        self.review_tax_box = _RefreshingCombo(lambda: self._populate_review_picker())
        self.review_tax_box.setMinimumWidth(220)
        self.review_tax_box.setToolTip("Which phase set to show this CSV under. Labels the CSV "
                                       "carries that are not in the chosen set show grey and are "
                                       "marked '(not in taxonomy)' in the stats.")
        self.review_tax_box.currentIndexChanged.connect(self._on_review_tax_changed)
        self.review_tax_lbl.hide(); self.review_tax_box.hide()   # shown while reviewing
        self.video_box = QtWidgets.QComboBox()
        self.video_box.setMinimumWidth(420)
        self.video_box.currentIndexChanged.connect(self.open_video)
        self.video_box.activated.connect(self._on_video_activated)
        self.prev_vid = QtWidgets.QPushButton("◀ vid")
        self.next_vid = QtWidgets.QPushButton("vid ▶")
        self.prev_vid.clicked.connect(lambda: self._step_video(-1))
        self.next_vid.clicked.connect(lambda: self._step_video(+1))
        self.done_lbl = QtWidgets.QLabel("")
        self._videos_lbl = QtWidgets.QLabel("videos:")
        top.addWidget(self.folder_btn)
        top.addWidget(self.annot_btn)
        top.addWidget(self.labels_btn)
        top.addWidget(self.review_tax_lbl)
        top.addWidget(self.review_tax_box)
        top.addWidget(self._videos_lbl)
        top.addWidget(self.video_box, 1)
        top.addWidget(self.prev_vid)
        top.addWidget(self.next_vid)
        top.addWidget(self.done_lbl)
        # invisible filler that takes over the videos-dropdown's stretch when the
        # picker is hidden (review tab), so the right logo stays flush right
        self._top_spacer = QtWidgets.QWidget()
        self._top_spacer.setSizePolicy(QtWidgets.QSizePolicy.Expanding, QtWidgets.QSizePolicy.Minimum)
        self._top_spacer.hide()
        top.addWidget(self._top_spacer, 1)
        # top-right logo (BAGL lab) — loaded from assets/
        self.logo_right = QtWidgets.QLabel()
        if asset(RIGHT_LOGO).exists():
            self.logo_right.setPixmap(QtGui.QPixmap(str(asset(RIGHT_LOGO))).scaledToHeight(40, Qt.SmoothTransformation))
        top.addWidget(self.logo_right)
        root.addLayout(top)

        # middle: video (left) + labels (right)
        mid = QtWidgets.QHBoxLayout()

        left = QtWidgets.QVBoxLayout()
        left.setSpacing(4)
        self.name_lbl = QtWidgets.QLabel("—")
        self.name_lbl.setStyleSheet("font-weight:bold;")
        self.view = QtWidgets.QLabel("Open a video + labels CSV to review."
                                     if self.mode == "review" else "Open a folder of videos to begin.")
        self.view.setAlignment(Qt.AlignCenter)
        self.view.setMinimumSize(440, 240)   # can shrink so the window fits a laptop; it still expands
        self.view.setStyleSheet("background:#10242b;color:#ccd;border:1px solid #b8c4ca;")
        self.view.setSizePolicy(QtWidgets.QSizePolicy.Expanding, QtWidgets.QSizePolicy.Expanding)
        # QC phase banner overlaid on the top of the video (shows the phase at the playhead)
        self.banner = QtWidgets.QLabel(self.view)
        self.banner.setAlignment(Qt.AlignCenter)
        self.banner.hide()
        # standing warning: this video still has cross-phase overlaps. Unlike the export
        # dialog (one modal, then forgotten) it stays up until the overlaps are resolved,
        # and it is NOT tied to the phase-banner checkbox.
        self.overlap_banner = QtWidgets.QLabel(self.view)
        self.overlap_banner.setAlignment(Qt.AlignCenter)
        self.overlap_banner.setWordWrap(True)
        self.overlap_banner.hide()
        # running version — parked in the bottom-right corner of the window (see _build_ui's
        # status bar): which build is in front of you should never be a guess, and a
        # screenshot alone should answer it
        self.version_lbl = QtWidgets.QLabel(version_label())
        self.version_lbl.setStyleSheet("color:#6b7c84;font-size:11px;padding:0 6px;")
        self.version_lbl.setToolTip("CI Phase Annotator version · build date")
        # playback controls: a 2x2 pad — Play row on top, single-frame steps below.
        # Frame steps use a triangle-against-bar glyph so they read differently
        # from the plain solid triangles on the continuous Play buttons.
        ctr = QtWidgets.QHBoxLayout()
        self.b_prev = QtWidgets.QPushButton("|◀ frame")
        self.b_rev = QtWidgets.QPushButton("◀ Play")
        self.b_play = QtWidgets.QPushButton("Play ▶")
        self.b_next = QtWidgets.QPushButton("frame ▶|")
        self.b_prev.setToolTip("Step one frame back")
        self.b_next.setToolTip("Step one frame forward")
        self.b_rev.setToolTip("Play in reverse (step size at video fps)")
        self.b_play.setToolTip("Play forward (step size at video fps)")
        self.b_prev.clicked.connect(lambda: self.seek(self.cur - 1))
        self.b_next.clicked.connect(lambda: self.seek(self.cur + 1))
        self.b_play.clicked.connect(self.toggle_play)
        self.b_rev.clicked.connect(self.toggle_play_reverse)
        self.step_box = QtWidgets.QSpinBox(); self.step_box.setRange(1, 60); self.step_box.setValue(5)
        self.step_box.setPrefix("step ")
        self.banner_chk = QtWidgets.QCheckBox("phase banner"); self.banner_chk.setChecked(True)
        self.banner_chk.toggled.connect(self._toggle_banner)
        pad = QtWidgets.QGridLayout()
        pad.setContentsMargins(0, 0, 0, 0)
        pad.setHorizontalSpacing(4); pad.setVerticalSpacing(3)
        pad.addWidget(self.b_rev, 0, 0); pad.addWidget(self.b_play, 0, 1)
        pad.addWidget(self.b_prev, 1, 0); pad.addWidget(self.b_next, 1, 1)
        ctr.addLayout(pad)
        # resume jump: back to where annotation left off (pending mark, else after the last phase)
        self.b_resume = QtWidgets.QPushButton("⟲ Resume")
        self.b_resume.setToolTip("Jump to where annotation left off (R): the pending Mark start "
                                 "if one is open, else right after the last annotated phase")
        self.b_resume.clicked.connect(self.jump_to_resume)
        ctr.addWidget(self.b_resume)
        ctr.addWidget(self.step_box); ctr.addWidget(self.banner_chk); ctr.addStretch(1)
        self.frame_lbl = QtWidgets.QLabel("0 / 0")
        ctr.addWidget(self.frame_lbl)
        # frame slider
        self.slider = QtWidgets.QSlider(Qt.Horizontal)
        self.slider.valueChanged.connect(self.seek)   # covers drag + keyboard + wheel (no double-decode)
        left.addWidget(self.name_lbl)
        left.addWidget(self.view, 1)
        left.addLayout(ctr)
        left.addWidget(self.slider)
        mid.addLayout(left, 3)

        # right: labeling
        right = QtWidgets.QVBoxLayout()
        right.setSpacing(5)
        right.addWidget(QtWidgets.QLabel("labeling"))
        self.label_grid = QtWidgets.QGridLayout()
        self.label_grid.setContentsMargins(0, 0, 0, 0)
        self.label_grid.setHorizontalSpacing(6); self.label_grid.setVerticalSpacing(5)
        self.label_btns = []
        self.btn_group = QtWidgets.QButtonGroup(self); self.btn_group.setExclusive(True)
        self._rebuild_label_buttons()      # from self.tax; rebuilt whenever the taxonomy changes
        right.addLayout(self.label_grid)
        # segment controls
        seg = QtWidgets.QHBoxLayout()
        self.b_start = QtWidgets.QPushButton("Mark start (S)")
        self.b_end = QtWidgets.QPushButton("Mark end (E)")
        self.b_del = QtWidgets.QPushButton("Delete (Del)")
        self.b_start.clicked.connect(self.mark_start)
        self.b_end.clicked.connect(self.mark_end)
        self.b_del.clicked.connect(self.delete_at_playhead)
        seg.addWidget(self.b_start); seg.addWidget(self.b_end); seg.addWidget(self.b_del)
        right.addLayout(seg)
        # provenance written into the phase CSV (annotator = whole file; note = next segment)
        meta = QtWidgets.QFormLayout()
        self.annotator_edit = QtWidgets.QLineEdit()
        self.annotator_edit.setText("EKA")     # default annotator (editable per session)
        self.annotator_edit.setPlaceholderText("initials, e.g. EKA")
        # in editable review a re-stamped annotator must count as a savable change
        self.annotator_edit.textChanged.connect(lambda _="": self._mark_review_dirty())
        self.note_edit = QtWidgets.QPlainTextEdit()
        self.note_edit.setPlaceholderText("note for the phase at the playhead (empty space stages the next mark)")
        self.note_edit.setFixedHeight(58)      # a few lines tall; scrolls when longer, like the log box
        self.note_edit.setStyleSheet("font-size:11px;")
        self.note_edit.textChanged.connect(self._on_note_changed)
        meta.addRow("annotator:", self.annotator_edit)
        meta.addRow("note:", self.note_edit)
        right.addLayout(meta)
        self.stats = QtWidgets.QPlainTextEdit()     # scrollable, so a long per-label list fits
        self.stats.setReadOnly(True)
        self.stats.setStyleSheet("font-family:monospace;font-size:11px;")
        self.stats.setFixedHeight(84)
        right.addWidget(self.stats)
        # action log (this video) — saved to logs/<video>.log
        right.addWidget(QtWidgets.QLabel("log (this video):"))
        self.log_view = QtWidgets.QPlainTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.setStyleSheet("font-family:monospace;font-size:10px;")
        self.log_view.setMaximumBlockCount(2000)
        right.addWidget(self.log_view, 1)
        # export / review controls — side by side (short labels; tooltips give the detail)
        self.export_btn = QtWidgets.QPushButton("Export (this)")
        self.export_btn.setToolTip("Export per-frame CSV for this video")
        self.export_all_btn = QtWidgets.QPushButton("Export (all)")
        self.export_all_btn.setToolTip("Export per-frame CSV for every video in the folder")
        self.review_btn = QtWidgets.QPushButton("Review…")
        self.review_btn.setToolTip("Open any video + labels CSV read-only for quality checking")
        self.export_btn.clicked.connect(lambda: self.export_current())
        self.export_all_btn.clicked.connect(self.export_all)
        self.review_btn.clicked.connect(self._choose_review)
        # In-review editing controls share the SAME row as Export (shown in their place during
        # review) so unlocking review editing adds no vertical height (keeps the window laptop-fit).
        self.review_edit_chk = QtWidgets.QCheckBox("Edit labels")
        self.review_edit_chk.setToolTip("Unlock editing of the reviewed labels (Review is read-only by default)")
        self.review_edit_chk.toggled.connect(self._toggle_review_edit)
        self.review_save_btn = QtWidgets.QPushButton("Save to CSV")
        self.review_save_btn.clicked.connect(self._save_review)
        self.review_saveas_btn = QtWidgets.QPushButton("Save as…")
        self.review_saveas_btn.clicked.connect(self._save_review_as)
        for wdg in (self.review_edit_chk, self.review_save_btn, self.review_saveas_btn):
            wdg.hide()                   # shown only in review mode (see _update_review_ui)
        exp = QtWidgets.QHBoxLayout()
        exp.addWidget(self.export_btn); exp.addWidget(self.export_all_btn)
        exp.addWidget(self.review_edit_chk); exp.addWidget(self.review_save_btn)
        exp.addWidget(self.review_saveas_btn); exp.addWidget(self.review_btn)
        right.addLayout(exp)
        mid.addLayout(right, 1)
        root.addLayout(mid, 1)

        # bottom: timeline (with a lock to prevent accidental drag-edits)
        tl_head = QtWidgets.QHBoxLayout()
        tl_head.addWidget(QtWidgets.QLabel("phase annotations (colored = labeled, gray = remaining):"))
        # view switch: Overview (single combined bar) | Tracks (one row per phase in use)
        self.view_overview_btn = QtWidgets.QPushButton("Overview")
        self.view_tracks_btn = QtWidgets.QPushButton("Tracks")
        # custom style (not the native platform button): keeps the pair compact
        # without macOS clipping the text at small fixed heights
        # constant font metrics in both states (bold throughout) so the text never
        # reflows/clips when the checked state switches — only the colours change
        seg_css = ("QPushButton{border:1px solid #9fb0b8;background:#f2f5f6;color:#22333a;"
                   "padding:3px 12px;border-radius:4px;font-weight:bold;}"
                   "QPushButton:checked{background:#1c7293;color:white;border-color:#0e4a57;}")
        for b in (self.view_overview_btn, self.view_tracks_btn):
            b.setCheckable(True)
            b.setStyleSheet(seg_css)
        self.view_overview_btn.setChecked(True)      # default page: Overview
        self._tl_group = QtWidgets.QButtonGroup(self)
        self._tl_group.setExclusive(True)
        self._tl_group.addButton(self.view_overview_btn, 0)
        self._tl_group.addButton(self.view_tracks_btn, 1)
        self._tl_group.idClicked.connect(self._switch_timeline_page)
        tl_head.addSpacing(10)
        tl_head.addWidget(self.view_overview_btn)
        tl_head.addWidget(self.view_tracks_btn)
        tl_head.addStretch(1)
        # Per-video bulk relabel: every span of one phase becomes another phase, all rows at
        # once, one undo. The way an old label set is folded into a new one, video by video.
        self.merge_btn = QtWidgets.QPushButton("Merge labels…")
        self.merge_btn.setToolTip("Map each phase in this video to another phase (e.g. fold "
                                  "Mastoidectomy + Cochleostomy into one). Applies to this video "
                                  "only; remembers the mapping for the next one. Ctrl+Z undoes.")
        self.merge_btn.clicked.connect(self._merge_labels)
        tl_head.addWidget(self.merge_btn)
        # Split lives in this HORIZONTAL row, next to the modal it replaces — the labeling
        # column's button rows are already against the laptop-height budget (tracks_test).
        self.split_btn = QtWidgets.QPushButton("Split / Retag (X)")
        self.split_btn.setToolTip("Split the phase at the playhead and give one side to another "
                                  "phase (X = from here on, Shift+X = up to here).\n"
                                  "With a Mark start open inside the phase, carves out that range "
                                  "instead. Ctrl+Z undoes the last edit.")
        self.split_btn.clicked.connect(lambda: self.retag_at_playhead())
        tl_head.addWidget(self.split_btn)
        self.edit_spans_btn = QtWidgets.QPushButton("Edit spans…")
        self.edit_spans_btn.setToolTip("Edit phase spans in a table — type exact start/end frames")
        self.edit_spans_btn.clicked.connect(self._edit_spans)
        tl_head.addWidget(self.edit_spans_btn)
        self.lock_chk = QtWidgets.QCheckBox("lock annotations")
        self.lock_chk.setToolTip("Prevent dragging phases on the timeline (clicking still seeks)")
        self.lock_chk.setChecked(True)     # default: locked, so phases can't be nudged by accident
        self.lock_chk.toggled.connect(self._toggle_lock)   # connect after setChecked -> no startup toggle
        tl_head.addWidget(self.lock_chk)
        root.addLayout(tl_head)
        self.timeline = Timeline()
        self.timeline.seeked.connect(self.seek)
        self.timeline.edited.connect(self._on_segment_edited)
        self.timeline.relabelRequested.connect(self._relabel_segment)
        self.timeline.setFixedHeight(self.OVERVIEW_VIEW_H)
        self.tracks = TrackTimeline()
        self.tracks.seeked.connect(self.seek)
        self.tracks.edited.connect(self._on_segment_edited)
        self.tracks.relabelRequested.connect(self._relabel_segment)
        self._tracks_scroll = QtWidgets.QScrollArea()
        self._tracks_scroll.setWidget(self.tracks)
        self._tracks_scroll.setWidgetResizable(True)   # width follows; height scrolls past the viewport
        self._tracks_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self._tracks_scroll.setFrameShape(QtWidgets.QFrame.NoFrame)
        self.tl_stack = QtWidgets.QStackedWidget()
        self.tl_stack.addWidget(self.timeline)         # page 0: Overview
        self.tl_stack.addWidget(self._tracks_scroll)   # page 1: Tracks
        self.tl_stack.setFixedHeight(self.OVERVIEW_VIEW_H)   # grows on the Tracks page
        self._apply_timeline_editable()    # sync both views to the default lock state
        root.addWidget(self.tl_stack)
        # where this canvas reads from and saves to, kept on screen: status messages come
        # and go, so the open folder used to be visible only right after picking it.
        # Two lines, the paths starting in one column; filled by _update_folder_bar
        # (annotate: video + annotations folder; review: the reviewed video's folder + its
        # labels CSV).
        folders = QtWidgets.QGridLayout()
        folders.setContentsMargins(6, 0, 2, 0)    # 6 = where QStatusBar starts its message text
        folders.setHorizontalSpacing(6)
        folders.setVerticalSpacing(0)
        self.video_dir_cap = QtWidgets.QLabel("Video folder:")
        self.video_dir_path = _PathLabel()
        self.annot_dir_cap = QtWidgets.QLabel("Annotations folder:")
        self.annot_dir_path = _PathLabel()
        for cap in (self.video_dir_cap, self.annot_dir_cap):
            cap.setStyleSheet("color:#6b7c84;")
        folders.addWidget(self.video_dir_cap, 0, 0)
        folders.addWidget(self.video_dir_path, 0, 1)
        folders.addWidget(self.annot_dir_cap, 1, 0)
        folders.addWidget(self.annot_dir_path, 1, 1)
        folders.setColumnStretch(1, 1)
        # a standalone status bar (the canvas is a plain QWidget, not a QMainWindow)
        self.status = QtWidgets.QStatusBar()
        self.status.setSizeGripEnabled(False)
        # permanent widgets sit at the RIGHT end, so the version parks in the window's
        # bottom-right corner and status messages never push it around
        self.status.addPermanentWidget(self.version_lbl)
        # folder lines + status bar as one gap-free block: the second folder line then
        # still fits the laptop height budget (tracks_test)
        bottom = QtWidgets.QVBoxLayout()
        bottom.setSpacing(0)
        bottom.addLayout(folders)
        bottom.addWidget(self.status)
        root.addLayout(bottom)
        self.set_active_label(0)
        self._apply_mode()
        self._update_annot_ui()    # initial annotations-folder tooltip + folder line

    OVERVIEW_VIEW_H = 46               # Overview bar height
    TRACKS_VIEW_H = 110                # Tracks page viewport (~4 rows); scrolls beyond that

    def _apply_mode(self):
        """Show only the controls that belong to this canvas's tab. The Phase Annotation
        tab hides the Review opener (Review is its own tab); the Review tab hides the
        folder/videos picker and the folder-export buttons and turns Review… into its
        'Open video + labels…' entry point."""
        if self.mode == "review":
            for wdg in (self.folder_btn, self.annot_btn, self._videos_lbl, self.video_box,
                        self.prev_vid, self.next_vid, self.done_lbl,
                        self.export_btn, self.export_all_btn):
                wdg.hide()
            # Labels… stays on the Review tab: with "Edit labels" on it stamps the reviewed
            # CSV's folder with a taxonomy.json (off until then -- nothing is open yet)
            self.labels_btn.setEnabled(False)
            self.labels_btn.setToolTip("Define the phases for the reviewed CSV's folder — saved "
                                       "beside it as taxonomy.json. Tick 'Edit labels' first.")
            self._top_spacer.show()    # keep the right logo flush right without the videos dropdown
            self.review_btn.setText("Open video + labels…")
            self.review_btn.setToolTip("Open a video + labels CSV to review (and optionally edit)")
        else:
            self.review_btn.hide()             # Review is its own tab in the windowed app

    def _update_folder_bar(self):
        """Fill the folder lines under the timeline: the video folder, with the annotations
        folder under it, when annotating; the reviewed video's folder and its labels CSV
        in review (dashes until something is open)."""
        if not hasattr(self, "video_dir_path"):
            return
        if self.review_mode:
            video, labels = self.review_video_path.parent, self.review_csv_path
        elif self.mode == "review":            # the Review tab before anything is opened
            video = labels = None
        else:
            video, labels = self.video_dir, self.annot_dir
        reviewing = self.review_mode or self.mode == "review"
        self.annot_dir_cap.setText("Labels CSV:" if reviewing else "Annotations folder:")
        self.video_dir_path.set_path(str(video) if video else "—")
        self.annot_dir_path.set_path(str(labels) if labels else "—")

    def _switch_timeline_page(self, idx):
        self.tl_stack.setCurrentIndex(idx)
        self.tl_stack.setFixedHeight(self.OVERVIEW_VIEW_H if idx == 0 else self.TRACKS_VIEW_H)
        self._set_tl_state()           # repaint the newly shown page with the current state

    def _set_tl_state(self):
        self.timeline.set_state(self.nframes, self.segments, self.cur, self.pending, self.tax)
        self.tracks.set_state(self.nframes, self.segments, self.cur, self.pending, self.tax)

    # ---------- taxonomy -> label buttons ----------
    def _rebuild_label_buttons(self):
        """(Re)build the label buttons from self.tax. Called whenever the taxonomy changes:
        a folder with its own taxonomy.json, a redirected annotations folder, a Labels…
        save, or a reviewed CSV with a taxonomy beside it. Keeps the active label valid
        (a 13 -> 3 shrink must not leave active_idx pointing past the end)."""
        for b in self.label_btns:
            self.btn_group.removeButton(b)
            self.label_grid.removeWidget(b)
            b.hide()
            b.setParent(None)          # detach NOW: deleteLater is deferred, and a removed-but-
            b.deleteLater()            # still-parented button paints over the video meanwhile
        self.label_btns = []
        for i, (name, color) in enumerate(self.tax.labels):
            b = QtWidgets.QPushButton(f"{i + 1}. {name}")
            b.setCheckable(True)
            b.setMinimumHeight(30)     # keep text from clipping when the column is crowded
            b.setStyleSheet(self._btn_css(color, False))
            b.clicked.connect(lambda _=False, idx=i: self.set_active_label(idx))
            self.btn_group.addButton(b, i)
            self.label_btns.append(b)
            self.label_grid.addWidget(b, i // 2, i % 2)
        self.active_idx = max(0, min(self.active_idx, len(self.label_btns) - 1))
        self._style_label_buttons()
        on = self._can_edit()
        for b in self.label_btns:
            b.setEnabled(on)

    def _apply_taxonomy(self, tax):
        """Switch this canvas to `tax`: buttons, chip menus, timeline colours, stats."""
        self.tax = tax
        self._rebuild_label_buttons()
        self._set_tl_state()

    def _load_folder_taxonomy(self, folder):
        """Adopt <folder>/taxonomy.json (the built-in phases when there is none), and let
        the library remember any label set found, so its colours are known everywhere."""
        tax = Taxonomy.load(Path(folder) / TAXONOMY_FILENAME)
        if tax is not DEFAULT_TAXONOMY:
            self.library.remember(tax)
        self._apply_taxonomy(tax)

    def _style_label_buttons(self):
        for i, b in enumerate(self.label_btns):
            on = i == self.active_idx
            b.setChecked(on)
            b.setStyleSheet(self._btn_css(self.tax.labels[i][1], on))

    def _scroll_to_label(self, label):
        """Bring a phase's row into view on the Tracks page (no-op if it has no row)."""
        y = self.tracks.row_y(label)
        if y is not None:
            self._tracks_scroll.ensureVisible(0, y + TrackTimeline.ROW_H // 2,
                                              0, TrackTimeline.ROW_H)

    def _btn_css(self, color, on):
        # constant border WIDTH (colour changes on select) so the text never reflows/clips;
        # text black or white by luminance, since a user-picked colour can be pale
        border = "2px solid #111" if on else "2px solid #cccccc"
        return (f"QPushButton{{background:{color};color:{text_color_for(color)};font-weight:bold;"
                f"border:{border};border-radius:6px;padding:5px 8px;text-align:left;}}")

    def _shortcuts(self):
        def sc(key, fn):
            s = QtGui.QShortcut(QtGui.QKeySequence(key), self)
            s.setContext(Qt.WidgetWithChildrenShortcut)   # per-tab: only the focused canvas reacts
            s.activated.connect(lambda fn=fn: self._fire_shortcut(fn))
            return s
        sc(Qt.Key_Space, self.play_pause)   # unconditional pause while playing (either direction)
        sc(Qt.Key_Left, lambda: self.seek(self.cur - 1))
        sc(Qt.Key_Right, lambda: self.seek(self.cur + 1))
        sc("Shift+Left", lambda: self.seek(self.cur - 10))
        sc("Shift+Right", lambda: self.seek(self.cur + 10))
        sc("S", self.mark_start)
        sc("E", self.mark_end)
        sc("R", self.jump_to_resume)
        sc("G", self.jump_to_gap)
        sc("X", self.retag_at_playhead)                                  # split: tail becomes…
        sc("Shift+X", lambda: self.retag_at_playhead(direction="head"))  # split: head becomes…
        sc("Ctrl+Z", self.undo_last)
        sc(Qt.Key_Delete, self.delete_at_playhead)
        sc(Qt.Key_Backspace, self.delete_at_playhead)
        # 1..9 always: the taxonomy can change at runtime but shortcuts are bound once, so
        # set_active_label ignores a digit past the current label count
        for i in range(9):
            sc(str(i + 1), lambda idx=i: self.set_active_label(idx))

    def _fire_shortcut(self, fn):
        # Don't let single-key shortcuts (S/E/digits/space/arrows) steal keystrokes
        # while the user is typing in the annotator (QLineEdit) or note (QPlainTextEdit) fields.
        w = self.focusWidget()
        if isinstance(w, QtWidgets.QLineEdit):
            return
        if isinstance(w, QtWidgets.QPlainTextEdit) and not w.isReadOnly():
            return
        # ...and don't let them mutate the segments list while a timeline drag is live
        if self.timeline._press is not None or self.tracks._press is not None:
            return
        fn()

    # ---------- derived data / stats ----------
    def frame_labels(self) -> list[str]:
        return expand_segments(self.segments, self.nframes)

    def refresh(self):
        self._set_tl_state()
        # stats — count unique painted frames (matches the exported per-frame labels,
        # so overlapping segments can't inflate the totals past 100%)
        counts = {n: 0 for n in self.tax.names}
        for lab in expand_segments(self.segments, self.nframes):
            if lab:
                counts[lab] = counts.get(lab, 0) + 1
        labeled = sum(counts.values())
        # Coverage must never round up: 30329/30330 used to print "100.0%" and 16
        # incomplete videos looked finished. Print the exact shortfall instead, and
        # say "complete" only when it IS complete.
        missing = self.nframes - labeled
        if not self.nframes:
            head = f"labeled: {labeled}/0"
        elif missing == 0:
            head = f"labeled: {labeled}/{self.nframes}  (complete)"
        else:
            head = (f"labeled: {labeled}/{self.nframes}  "
                    f"({missing} frame{'s' if missing != 1 else ''} unlabeled — G jumps there)")
        lines = [head, ""]
        # taxonomy order first, then whatever the file holds OUTSIDE the taxonomy (an old
        # CSV, or a pass mid-way through folding one label set into another) -- a labeled
        # frame must never vanish from the stats just because its phase has no button
        for n in self.tax.names + [n for n in counts if n not in self.tax]:
            c = counts[n]
            if c:
                mark = "" if n in self.tax else "  (not in taxonomy)"
                lines.append(f"{n:<18} {c:>6}  {100*c/self.nframes:4.1f}%{mark}")
        self.stats.setPlainText("\n".join(lines))
        # done indicator on the current combo entry (skip in review mode: the combo still
        # points at a folder video that this review data does not belong to)
        idx = self.video_box.currentIndex()
        if not self.review_mode and 0 <= idx < len(self.videos):
            mark = "● " if self.segments else "○ "
            self.video_box.blockSignals(True)
            self.video_box.setItemText(idx, mark + self.videos[idx].name)
            self.video_box.blockSignals(False)
        done = sum(1 for p in self.videos if self._has_annot(p))
        self.done_lbl.setText(f"{done}/{len(self.videos)} videos started")
        self._update_banner()
        self._sync_note_field()    # rebind after any segment-list mutation (merge/relabel/edit replace objects)
