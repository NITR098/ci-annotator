"""Merge labels… dialog: map each phase present in a video to the phase it becomes."""
from __future__ import annotations

from PySide6 import QtWidgets
from PySide6.QtCore import Qt


class MergeDialog(QtWidgets.QDialog):
    """A mapping table, one row per phase present in THIS video: `phase · frames · becomes`.
    Every row is applied at once, so folding an old label set into a new one is one
    dialog and one Apply per video (and one Ctrl+Z). The caller passes the mapping it
    remembers from the previous video, so the table opens pre-filled."""

    def __init__(self, present, tax_names, remembered=None, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Merge labels")
        self.setMinimumSize(560, 340)
        remembered = dict(remembered or {})
        present = dict(present)                   # {label: frames}, in display order
        # targets: the taxonomy, then anything in this video that is outside it (so a
        # legacy phase can also be a target, e.g. to put a wrong merge back)
        targets = list(tax_names) + [l for l in present if l not in tax_names]

        v = QtWidgets.QVBoxLayout(self)
        info = QtWidgets.QLabel(
            "Each phase in this video → the phase it becomes. Touching spans of the same "
            "phase merge into one. Applies to this video only; the mapping is remembered "
            "for the next video. Ctrl+Z undoes the whole merge.")
        info.setWordWrap(True)
        info.setStyleSheet("color:#55666d;")
        v.addWidget(info)

        self.table = QtWidgets.QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(["Phase in this video", "Frames", "Becomes"])
        self.table.setSelectionMode(QtWidgets.QAbstractItemView.NoSelection)
        self.table.verticalHeader().setVisible(False)
        hdr = self.table.horizontalHeader()
        hdr.setSectionResizeMode(0, QtWidgets.QHeaderView.Stretch)
        hdr.setSectionResizeMode(1, QtWidgets.QHeaderView.ResizeToContents)
        hdr.setSectionResizeMode(2, QtWidgets.QHeaderView.Stretch)
        v.addWidget(self.table, 1)

        self._combos: dict[str, QtWidgets.QComboBox] = {}
        for label, n in present.items():
            r = self.table.rowCount()
            self.table.insertRow(r)
            name_item = QtWidgets.QTableWidgetItem(label + ("" if label in tax_names else "  (not in taxonomy)"))
            name_item.setFlags(Qt.ItemIsEnabled)
            self.table.setItem(r, 0, name_item)
            n_item = QtWidgets.QTableWidgetItem(str(n))
            n_item.setFlags(Qt.ItemIsEnabled)
            n_item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
            self.table.setItem(r, 1, n_item)
            combo = QtWidgets.QComboBox()
            combo.addItems(targets)
            want = remembered.get(label, label)
            combo.setCurrentText(want if want in targets else label)
            combo.currentIndexChanged.connect(lambda _=0: self._refresh_status())
            self.table.setCellWidget(r, 2, combo)
            self._combos[label] = combo

        self.status_lbl = QtWidgets.QLabel("")
        self.status_lbl.setWordWrap(True)         # folding a whole pass lists every change
        v.addWidget(self.status_lbl)
        bb = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.Apply | QtWidgets.QDialogButtonBox.Cancel)
        bb.button(QtWidgets.QDialogButtonBox.Apply).clicked.connect(self.accept)
        bb.rejected.connect(self.reject)
        v.addWidget(bb)
        self._refresh_status()

    def set_target(self, label, target):
        """Programmatic row edit (the tests)."""
        self._combos[label].setCurrentText(target)

    def mapping(self) -> dict:
        """{phase: target} for every row whose target differs from the phase."""
        out = {}
        for label, combo in self._combos.items():
            t = combo.currentText()
            if t and t != label:
                out[label] = t
        return out

    def _refresh_status(self):
        m = self.mapping()
        if not m:
            self.status_lbl.setText("no changes")
            self.status_lbl.setStyleSheet("color:#7a8a91;")
        else:
            self.status_lbl.setText(
                f"{len(m)} phase{'s' if len(m) != 1 else ''} change: "
                + ",  ".join(f"{k} → {v}" for k, v in m.items()))
            self.status_lbl.setStyleSheet("color:#2c7a2c;")
