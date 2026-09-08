"""Labels… dialog: define the phases (name + colour) for an annotations folder."""
from __future__ import annotations

from PySide6 import QtGui, QtWidgets
from PySide6.QtCore import Qt
from ..taxonomy import PALETTE, Taxonomy


class LabelEditor(QtWidgets.QDialog):
    """Modal table of the taxonomy -- colour swatch, name, and how much of the folder
    uses it -- with Add / Remove / move up-down. Edits a COPY; the caller reads
    `result_taxonomy()` only after Save.

    Deliberately no rename: to rename a phase, add the new one and fold the old one into
    it with Merge labels…. One code path for "these spans now carry that name", and no
    cross-file surprise from a table edit that looked like a typo fix."""

    def __init__(self, tax, usage=None, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Phase labels")
        self.setMinimumSize(540, 400)
        self.usage = dict(usage or {})            # {name: (videos, frames)} across the folder

        v = QtWidgets.QVBoxLayout(self)
        info = QtWidgets.QLabel(
            "The phases this annotations folder offers, in button / hotkey order. Click a "
            "swatch to recolour. Removing a phase keeps its spans (shown grey, still editable) "
            "— fold them into another phase with Merge labels…. To rename, add the new phase "
            "and merge the old one into it.")
        info.setWordWrap(True)
        info.setStyleSheet("color:#55666d;")
        v.addWidget(info)

        self.table = QtWidgets.QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(["", "Phase", "Used in this folder"])
        self.table.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QtWidgets.QAbstractItemView.SingleSelection)
        self.table.verticalHeader().setVisible(False)
        hdr = self.table.horizontalHeader()
        hdr.setSectionResizeMode(0, QtWidgets.QHeaderView.ResizeToContents)
        hdr.setSectionResizeMode(1, QtWidgets.QHeaderView.Stretch)
        hdr.setSectionResizeMode(2, QtWidgets.QHeaderView.ResizeToContents)
        v.addWidget(self.table, 1)
        self._rebuild(list(tax.labels))

        row_btns = QtWidgets.QHBoxLayout()
        add_btn = QtWidgets.QPushButton("Add")
        del_btn = QtWidgets.QPushButton("Remove")
        up_btn = QtWidgets.QPushButton("▲")
        dn_btn = QtWidgets.QPushButton("▼")
        add_btn.setToolTip("Add a phase (next unused colour)")
        del_btn.setToolTip("Remove the selected phase from the list (its spans are kept)")
        up_btn.setToolTip("Move the selected phase up (earlier button / lower hotkey)")
        dn_btn.setToolTip("Move the selected phase down")
        add_btn.clicked.connect(lambda: self.add_label())
        del_btn.clicked.connect(lambda: self.remove_row())
        up_btn.clicked.connect(lambda: self.move_row(self.table.currentRow(), -1))
        dn_btn.clicked.connect(lambda: self.move_row(self.table.currentRow(), +1))
        self.status_lbl = QtWidgets.QLabel("")
        for b in (add_btn, del_btn, up_btn, dn_btn):
            row_btns.addWidget(b)
        row_btns.addStretch(1)
        row_btns.addWidget(self.status_lbl)
        v.addLayout(row_btns)

        bb = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.Save | QtWidgets.QDialogButtonBox.Cancel)
        bb.accepted.connect(self._try_accept)
        bb.rejected.connect(self.reject)
        v.addWidget(bb)
        self._refresh_status()

    # ---- table <-> rows ----
    def _rows(self) -> list[tuple[str, str]]:
        out = []
        for r in range(self.table.rowCount()):
            sw, ed = self.table.cellWidget(r, 0), self.table.cellWidget(r, 1)
            if sw is None or ed is None:
                continue
            out.append((ed.text().strip(), sw.property("hex")))
        return out

    def _rebuild(self, rows, select=None):
        """Rebuild the whole table from `rows` -- cell widgets do not survive row moves,
        so a reorder is a rebuild."""
        self.table.setRowCount(0)
        for name, color in rows:
            self._add_row(name, color)
        if select is not None and 0 <= select < self.table.rowCount():
            self.table.selectRow(select)
            self.table.setCurrentCell(select, 1)

    def _add_row(self, name, color):
        r = self.table.rowCount()
        self.table.insertRow(r)
        sw = QtWidgets.QPushButton()
        sw.setFixedSize(30, 22)
        sw.setToolTip("Click to recolour")
        sw.setCursor(Qt.PointingHandCursor)
        self._set_swatch(sw, color)
        sw.clicked.connect(lambda _=False, b=sw: self._pick_color(b))
        self.table.setCellWidget(r, 0, sw)
        ed = QtWidgets.QLineEdit(name)
        ed.setPlaceholderText("phase name")
        ed.textChanged.connect(lambda _="": self._refresh_status())
        self.table.setCellWidget(r, 1, ed)
        use = self.usage.get(name)
        item = QtWidgets.QTableWidgetItem(
            f"{use[0]} video{'s' if use[0] != 1 else ''} · {use[1]} frames" if use else "—")
        item.setFlags(Qt.ItemIsEnabled)          # read-only
        self.table.setItem(r, 2, item)

    @staticmethod
    def _set_swatch(btn, hex_color):
        btn.setProperty("hex", hex_color)
        btn.setStyleSheet(f"background:{hex_color};border:1px solid #666;border-radius:3px;")

    def _pick_color(self, btn):
        c = QtWidgets.QColorDialog.getColor(QtGui.QColor(btn.property("hex")), self, "Phase colour")
        if c.isValid():
            self._set_swatch(btn, c.name())

    # ---- non-modal API (the buttons, and the tests) ----
    def add_label(self, name="", color=None):
        self._add_row(name, color or self._next_color())
        r = self.table.rowCount() - 1
        self.table.selectRow(r)
        self.table.scrollToBottom()
        self.table.cellWidget(r, 1).setFocus()
        self._refresh_status()

    def set_name(self, row, name):
        self.table.cellWidget(row, 1).setText(name)

    def set_color(self, row, hex_color):
        self._set_swatch(self.table.cellWidget(row, 0), hex_color)

    def remove_row(self, row=None):
        if row is None:
            row = self.table.currentRow()
        if not (0 <= row < self.table.rowCount()):
            return
        name = self.table.cellWidget(row, 1).text().strip()
        use = self.usage.get(name)
        if use and use[0]:
            resp = QtWidgets.QMessageBox.question(
                self, "Phase in use",
                f"'{name}' is used in {use[0]} video(s), {use[1]} frames.\n\n"
                "Those spans keep the name and show as a legacy phase (grey) until you fold "
                "them into another phase with Merge labels…. Remove it from the button list "
                "anyway?",
                QtWidgets.QMessageBox.StandardButton.Yes
                | QtWidgets.QMessageBox.StandardButton.Cancel)
            if resp != QtWidgets.QMessageBox.StandardButton.Yes:
                return
        rows = self._rows()
        del rows[row]
        self._rebuild(rows, select=min(row, len(rows) - 1))
        self._refresh_status()

    def move_row(self, row, d):
        rows = self._rows()
        j = row + d
        if not (0 <= row < len(rows) and 0 <= j < len(rows)):
            return
        rows[row], rows[j] = rows[j], rows[row]
        self._rebuild(rows, select=j)
        self._refresh_status()

    def _next_color(self):
        used = {c for _, c in self._rows()}
        return next((c for c in PALETTE if c not in used), PALETTE[len(used) % len(PALETTE)])

    # ---- validation ----
    def _validate(self) -> str:
        names = [n for n, _ in self._rows()]
        if not names:
            return "at least one phase is needed"
        if any(not n for n in names):
            return "every phase needs a name"
        dup = next((n for i, n in enumerate(names) if n in names[:i]), None)
        return f"duplicate phase name: '{dup}'" if dup else ""

    def _refresh_status(self):
        err = self._validate()
        n = self.table.rowCount()
        if err:
            self.status_lbl.setText(err)
            self.status_lbl.setStyleSheet("color:#b23b3b;font-weight:bold;")
        else:
            self.status_lbl.setText(f"{n} phase{'s' if n != 1 else ''}"
                                    + ("  · hotkeys 1–" + str(min(9, n)) if n else ""))
            self.status_lbl.setStyleSheet("color:#2c7a2c;")

    def _try_accept(self):
        err = self._validate()
        if err:
            self._refresh_status()
            return                           # keep the dialog open until it is fixable
        self.accept()

    def result_taxonomy(self) -> Taxonomy:
        return Taxonomy(self._rows())
