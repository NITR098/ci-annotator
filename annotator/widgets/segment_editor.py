"""Numeric span table editor (Edit spans… dialog)."""
from __future__ import annotations

from PySide6 import QtWidgets
from PySide6.QtCore import Qt
from ..core import detect_overlaps, merge_adjacent
from ..taxonomy import DEFAULT as DEFAULT_TAXONOMY

# ------------------------------------------------- numeric span table editor
class SegmentEditor(QtWidgets.QDialog):
    """Modal table for editing phase spans by number: one row per segment with a
    phase dropdown and typed start/end frames — precise fixes when dragging on the
    timeline is too fiddly (e.g. trimming a few-frame overlap). Edits a COPY; the
    caller reads `result_segments()` only after the dialog is accepted."""

    def __init__(self, segments, nframes, fps, parent=None, default_start=0, label_names=None):
        super().__init__(parent)
        self.setWindowTitle("Edit phase spans")
        self.nframes = max(1, int(nframes))
        self.fps = fps
        # the phase dropdown follows the canvas's taxonomy (a redirected annotations
        # folder can carry its own); the built-in default when none is given
        self.label_names = list(label_names) if label_names else DEFAULT_TAXONOMY.names
        self._default_start = max(0, min(self.nframes - 1, int(default_start)))
        self.setMinimumSize(580, 420)

        v = QtWidgets.QVBoxLayout(self)
        info = QtWidgets.QLabel(
            f"Type exact start/end frames per phase (frames clamp to 0–{self.nframes - 1}). "
            "On Save, rows are sorted and same-label touching spans are merged.")
        info.setWordWrap(True)
        info.setStyleSheet("color:#55666d;")
        v.addWidget(info)

        self.table = QtWidgets.QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(
            ["Phase", "Start frame", "End frame", "Start–End (s)", "Note"])
        self.table.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QtWidgets.QAbstractItemView.ExtendedSelection)
        self.table.verticalHeader().setVisible(False)
        hdr = self.table.horizontalHeader()
        for c in (0, 1, 2, 3):
            hdr.setSectionResizeMode(c, QtWidgets.QHeaderView.ResizeToContents)
        hdr.setSectionResizeMode(4, QtWidgets.QHeaderView.Stretch)
        v.addWidget(self.table, 1)

        for seg in sorted(segments, key=lambda x: int(x[0])):
            self._add_row(int(seg[0]), int(seg[1]), seg[2], seg[3] if len(seg) > 3 else "")

        row_btns = QtWidgets.QHBoxLayout()
        add_btn = QtWidgets.QPushButton("Add row")
        del_btn = QtWidgets.QPushButton("Delete row")
        add_btn.setToolTip("Add a new span at the current playhead frame")
        del_btn.setToolTip("Delete the selected row(s)")
        add_btn.clicked.connect(self._add_blank_row)
        del_btn.clicked.connect(self._delete_selected)
        self.status_lbl = QtWidgets.QLabel("")
        row_btns.addWidget(add_btn)
        row_btns.addWidget(del_btn)
        row_btns.addStretch(1)
        row_btns.addWidget(self.status_lbl)
        v.addLayout(row_btns)

        bb = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.Save | QtWidgets.QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        v.addWidget(bb)
        self._refresh_status()

    def _add_row(self, s, e, label, note):
        r = self.table.rowCount()
        self.table.insertRow(r)
        combo = QtWidgets.QComboBox()
        combo.addItems(self.label_names)
        if label not in self.label_names:
            combo.insertItem(0, label)      # keep a legacy/unknown label rather than silently rebrand it
        combo.setCurrentText(label)
        self.table.setCellWidget(r, 0, combo)
        s_spin = QtWidgets.QSpinBox(); s_spin.setRange(0, self.nframes - 1)
        s_spin.setValue(max(0, min(self.nframes - 1, s)))
        e_spin = QtWidgets.QSpinBox(); e_spin.setRange(0, self.nframes - 1)
        e_spin.setValue(max(0, min(self.nframes - 1, e)))
        self.table.setCellWidget(r, 1, s_spin)
        self.table.setCellWidget(r, 2, e_spin)
        sec_item = QtWidgets.QTableWidgetItem("")
        sec_item.setFlags(Qt.ItemIsEnabled)          # read-only, computed from the frames
        self.table.setItem(r, 3, sec_item)
        self.table.setItem(r, 4, QtWidgets.QTableWidgetItem(note or ""))

        def upd_sec():
            lo, hi = sorted((s_spin.value(), e_spin.value()))
            sec_item.setText(f"{lo / self.fps:.1f}–{hi / self.fps:.1f}s" if self.fps else "")
        s_spin.valueChanged.connect(lambda _=0: (upd_sec(), self._refresh_status()))
        e_spin.valueChanged.connect(lambda _=0: (upd_sec(), self._refresh_status()))
        combo.currentIndexChanged.connect(lambda _=0: self._refresh_status())
        upd_sec()

    def _add_blank_row(self):
        self._add_row(self._default_start, self._default_start, self.label_names[0], "")
        self.table.scrollToBottom()
        self._refresh_status()

    def _widget_row(self, w):
        """Row whose Phase/Start/End cell widget is `w` (or an ancestor of it), else -1.
        Lets Delete target the row the user is editing even though the combo/spin cell
        widgets swallow the click and never set a table selection."""
        while w is not None:
            for r in range(self.table.rowCount()):
                if w in (self.table.cellWidget(r, 0), self.table.cellWidget(r, 1),
                         self.table.cellWidget(r, 2)):
                    return r
            w = w.parentWidget()
        return -1

    def _delete_selected(self):
        rows = sorted({ix.row() for ix in self.table.selectedIndexes()}, reverse=True)
        if not rows:
            r = self._widget_row(QtWidgets.QApplication.focusWidget())
            if r < 0:
                r = self.table.currentRow()
            if r >= 0:
                rows = [r]
        for r in rows:
            self.table.removeRow(r)
        self._refresh_status()

    def _current_segments(self):
        """Read the table into [[start, end, label, note], ...] (start<=end enforced)."""
        out = []
        for r in range(self.table.rowCount()):
            combo = self.table.cellWidget(r, 0)
            s_spin = self.table.cellWidget(r, 1)
            e_spin = self.table.cellWidget(r, 2)
            if combo is None or s_spin is None or e_spin is None:
                continue
            note_item = self.table.item(r, 4)
            note = note_item.text().strip() if note_item else ""
            s, e = sorted((s_spin.value(), e_spin.value()))
            out.append([s, e, combo.currentText(), note])
        return out

    def _refresh_status(self):
        segs = self._current_segments()
        n_ov = len(detect_overlaps(segs))
        if n_ov:
            self.status_lbl.setText(f"{len(segs)} span(s) · {n_ov} cross-phase overlap(s)")
            self.status_lbl.setStyleSheet("color:#b23b3b;font-weight:bold;")
        else:
            self.status_lbl.setText(f"{len(segs)} span(s) · no overlaps")
            self.status_lbl.setStyleSheet("color:#2c7a2c;")

    def result_segments(self):
        """The edited spans, sorted with same-label touching/overlapping spans merged."""
        return merge_adjacent(self._current_segments())
