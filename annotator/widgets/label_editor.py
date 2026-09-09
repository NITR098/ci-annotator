"""Labels… dialog: define the phases (name + colour) for an annotations folder."""
from __future__ import annotations

from pathlib import Path

from PySide6 import QtCore, QtGui, QtWidgets
from PySide6.QtCore import Qt
from ..taxonomy import PALETTE, Taxonomy


class LabelEditor(QtWidgets.QDialog):
    """Modal table of the taxonomy -- colour swatch, name, and how much of the folder
    uses it -- with Add / Remove / move up-down. Edits a COPY; the caller reads
    `result_taxonomy()` only after Save.

    With a `library`, names autocomplete from the registry (and take their remembered
    colour), and the toolbar gains Load preset ▾ / Save as preset… / Import taxonomy.json….

    Deliberately no rename: to rename a phase, add the new one and fold the old one into
    it with Merge labels…. One code path for "these spans now carry that name", and no
    cross-file surprise from a table edit that looked like a typo fix."""

    def __init__(self, tax, usage=None, parent=None, library=None):
        super().__init__(parent)
        self.setWindowTitle("Phase labels")
        self.setMinimumSize(560, 420)
        self.usage = dict(usage or {})            # {name: (videos, frames)} across the folder
        self.library = library
        self.loaded_preset = None                 # display name of the preset last loaded, if any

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
        add_btn.setToolTip("Add a phase (next unused colour; a known name brings its colour)")
        del_btn.setToolTip("Remove the selected phase from the list (its spans are kept)")
        up_btn.setToolTip("Move the selected phase up (earlier button / lower hotkey)")
        dn_btn.setToolTip("Move the selected phase down")
        add_btn.clicked.connect(lambda: self.add_label())
        del_btn.clicked.connect(lambda: self.remove_row())
        up_btn.clicked.connect(lambda: self.move_row(self.table.currentRow(), -1))
        dn_btn.clicked.connect(lambda: self.move_row(self.table.currentRow(), +1))
        for b in (add_btn, del_btn, up_btn, dn_btn):
            row_btns.addWidget(b)
        self.status_lbl = QtWidgets.QLabel("")
        row_btns.addStretch(1)
        row_btns.addWidget(self.status_lbl)
        v.addLayout(row_btns)
        if self.library is not None:           # presets get their own row: the button row is full
            preset_row = QtWidgets.QHBoxLayout()
            loc = (str(self.library.root) if self.library.root is not None
                   else "kept in memory only — no writable folder")
            where = QtWidgets.QLabel("Presets (app-wide):")
            where.setToolTip(f"Stored in:\n{loc}")
            preset_row.addWidget(where)
            self.preset_btn = QtWidgets.QPushButton("Load preset ▾")
            self.preset_btn.setToolTip("Replace the table with a saved phase set, import a folder's "
                                       "taxonomy.json as a preset, or delete a preset")
            self.preset_menu = QtWidgets.QMenu(self.preset_btn)
            self.preset_menu.aboutToShow.connect(self._fill_preset_menu)
            self.preset_btn.setMenu(self.preset_menu)
            self.save_preset_btn = QtWidgets.QPushButton("Save as preset…")
            self.save_preset_btn.setToolTip("Save this table as a named phase set, reusable in any folder")
            self.save_preset_btn.clicked.connect(lambda: self.save_as_preset())
            self.open_folder_btn = QtWidgets.QPushButton("Open folder")
            self.open_folder_btn.setToolTip(f"Reveal the library folder in Finder / Explorer:\n{loc}")
            self.open_folder_btn.setEnabled(self.library.root is not None)
            self.open_folder_btn.clicked.connect(lambda: self.open_folder())
            preset_row.addWidget(self.preset_btn)
            preset_row.addWidget(self.save_preset_btn)
            preset_row.addWidget(self.open_folder_btn)
            preset_row.addStretch(1)
            v.addLayout(preset_row)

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

    def _add_row(self, name, color, auto=False):
        r = self.table.rowCount()
        self.table.insertRow(r)
        sw = QtWidgets.QPushButton()
        sw.setFixedSize(30, 22)
        sw.setToolTip("Click to recolour")
        sw.setCursor(Qt.PointingHandCursor)
        self._set_swatch(sw, color, auto=auto)
        sw.clicked.connect(lambda _=False, b=sw: self._pick_color(b))
        self.table.setCellWidget(r, 0, sw)
        ed = QtWidgets.QLineEdit(name)
        ed.setPlaceholderText("phase name")
        if self.library is not None and self.library.registry:
            comp = QtWidgets.QCompleter(sorted(self.library.registry, key=str.lower), ed)
            comp.setCaseSensitivity(Qt.CaseInsensitive)
            comp.setFilterMode(Qt.MatchContains)
            ed.setCompleter(comp)
        ed.textChanged.connect(lambda text, b=sw: self._on_name_changed(b, text))
        self.table.setCellWidget(r, 1, ed)
        use = self.usage.get(name)
        item = QtWidgets.QTableWidgetItem(
            f"{use[0]} video{'s' if use[0] != 1 else ''} · {use[1]} frames" if use else "—")
        item.setFlags(Qt.ItemIsEnabled)          # read-only
        self.table.setItem(r, 2, item)

    @staticmethod
    def _set_swatch(btn, hex_color, auto=False):
        """`auto` marks a colour the dialog chose (palette / registry), as opposed to one the
        user picked -- only an auto colour is replaced when a typed name turns out known."""
        btn.setProperty("hex", hex_color)
        btn.setProperty("auto", bool(auto))
        btn.setStyleSheet(f"background:{hex_color};border:1px solid #666;border-radius:3px;")

    def _pick_color(self, btn):
        c = QtWidgets.QColorDialog.getColor(QtGui.QColor(btn.property("hex")), self, "Phase colour")
        if c.isValid():
            self._set_swatch(btn, c.name(), auto=False)

    def _on_name_changed(self, swatch, text):
        """A name the library remembers brings its colour along -- unless the user already
        picked one for this row."""
        if self.library is not None and swatch.property("auto"):
            known = self.library.color_for(text.strip())
            if known:
                self._set_swatch(swatch, known, auto=True)
        self._refresh_status()

    # ---- non-modal API (the buttons, and the tests) ----
    def add_label(self, name="", color=None):
        self._add_row(name, color or self._next_color(name), auto=color is None)
        r = self.table.rowCount() - 1
        self.table.selectRow(r)
        self.table.scrollToBottom()
        self.table.cellWidget(r, 1).setFocus()
        self._refresh_status()

    def set_name(self, row, name):
        self.table.cellWidget(row, 1).setText(name)

    def set_color(self, row, hex_color):
        self._set_swatch(self.table.cellWidget(row, 0), hex_color, auto=False)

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

    def _next_color(self, name=""):
        """A remembered colour for `name` when the library knows it, else the next palette
        colour not already in the table."""
        if self.library is not None:
            known = self.library.color_for(name.strip())
            if known:
                return known
        used = {c for _, c in self._rows()}
        return next((c for c in PALETTE if c not in used), PALETTE[len(used) % len(PALETTE)])

    # ---- presets ----
    def _fill_preset_menu(self):
        m = self.preset_menu
        m.clear()
        names = self.library.presets()
        for n in names:
            m.addAction(n, lambda n=n: self.load_preset_named(n))
        if not names:
            m.addAction("(no presets yet)").setEnabled(False)
        m.addSeparator()
        m.addAction("Import taxonomy.json…", self._import_dialog)
        if names:
            sub = m.addMenu("Delete preset")
            for n in names:
                sub.addAction(n, lambda n=n: self.delete_preset_named(n))

    def load_preset_named(self, name) -> bool:
        tax = self.library.load_preset(name)
        if tax is None:
            self._say(f"preset '{name}' not found", err=True)
            return False
        self._rebuild(list(tax.labels))
        self.loaded_preset = name
        self._refresh_status(f"loaded preset '{name}'")
        return True

    def save_as_preset(self, name=None) -> bool:
        """Save the table as a preset. With no name, ask for one; ask again before
        overwriting a preset that already exists (a different name with the same file
        slug counts as one)."""
        err = self._validate()
        if err:
            self._refresh_status()
            return False
        if name is None:
            name, ok = QtWidgets.QInputDialog.getText(
                self, "Save as preset", "Preset name:", text=self.loaded_preset or "")
            if not ok:
                return False
        name = name.strip()
        if not name:
            self._say("a preset needs a name", err=True)
            return False
        existing = self.library.existing_name_at(name)
        if existing is not None:
            resp = QtWidgets.QMessageBox.question(
                self, "Overwrite preset",
                f"A preset '{existing}' already exists" + ("" if existing == name else
                                                          f" (same file as '{name}')")
                + ".\n\nOverwrite it?",
                QtWidgets.QMessageBox.StandardButton.Yes
                | QtWidgets.QMessageBox.StandardButton.Cancel)
            if resp != QtWidgets.QMessageBox.StandardButton.Yes:
                return False
        path = self.library.save_preset(name, self.result_taxonomy())
        if path is None:
            self._say(self.library.warning or "could not save the preset", err=True)
            return False
        self.loaded_preset = name
        self._refresh_status(f"saved preset '{name}'")
        return True

    def delete_preset_named(self, name) -> bool:
        resp = QtWidgets.QMessageBox.question(
            self, "Delete preset", f"Delete the preset '{name}'?\n\n(Folders that use it keep "
            "their own taxonomy.json; only the saved preset goes.)",
            QtWidgets.QMessageBox.StandardButton.Yes | QtWidgets.QMessageBox.StandardButton.Cancel)
        if resp != QtWidgets.QMessageBox.StandardButton.Yes:
            return False
        ok = self.library.delete_preset(name)
        self._refresh_status(f"deleted preset '{name}'" if ok else f"preset '{name}' not found")
        return ok

    def open_folder(self) -> bool:
        """Reveal the library folder (creating it first, so there is something to show)."""
        if self.library is None or self.library.root is None or not self.library.ensure_folder():
            self._say(self.library.warning if self.library else "no library", err=True)
            return False
        QtGui.QDesktopServices.openUrl(QtCore.QUrl.fromLocalFile(str(self.library.root)))
        return True

    def _import_dialog(self):
        path, _ = QtWidgets.QFileDialog.getOpenFileName(
            self, "Import a taxonomy.json as a preset", "", "taxonomy.json (*.json);;All files (*)")
        if path:
            self.import_file(path)

    def import_file(self, path, name=None) -> bool:
        """Copy a folder's taxonomy.json into the library as a preset (named after its
        folder unless given), and load it into the table."""
        saved = self.library.import_taxonomy(path, name)
        if saved is None:
            self._say(f"could not read a taxonomy from {Path(path).name}", err=True)
            return False
        tax = Taxonomy.load(saved)
        self._rebuild(list(tax.labels))
        self.loaded_preset = name or Path(path).parent.name
        self._refresh_status(f"imported preset '{self.loaded_preset}'")
        return True

    # ---- validation ----
    def _validate(self) -> str:
        names = [n for n, _ in self._rows()]
        if not names:
            return "at least one phase is needed"
        if any(not n for n in names):
            return "every phase needs a name"
        dup = next((n for i, n in enumerate(names) if n in names[:i]), None)
        return f"duplicate phase name: '{dup}'" if dup else ""

    def _say(self, text, err=False):
        self.status_lbl.setText(text)
        self.status_lbl.setStyleSheet("color:#b23b3b;font-weight:bold;" if err else "color:#2c7a2c;")

    def _refresh_status(self, note=""):
        err = self._validate()
        n = self.table.rowCount()
        if err:
            self._say(err, err=True)
        else:
            self._say(f"{n} phase{'s' if n != 1 else ''}"
                      + ("  · hotkeys 1–" + str(min(9, n)) if n else "")
                      + (f"  · {note}" if note else ""))

    def _try_accept(self):
        err = self._validate()
        if err:
            self._refresh_status()
            return                           # keep the dialog open until it is fixable
        self.accept()

    def result_taxonomy(self) -> Taxonomy:
        return Taxonomy(self._rows())
