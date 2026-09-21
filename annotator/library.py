"""The app-level label library: what the annotator remembers ACROSS annotations folders.

Two things live here, both plain JSON in the OS app-data folder:

  registry   every label ever saved, name -> colour, so the same phase name gets the same
             colour in every folder, Labels… can autocomplete it, and Review can colour a
             CSV that has no taxonomy.json beside it;
  presets    named taxonomies ("CI 3-phase"), each stored as a taxonomy.json -- the same
             file the annotations folder uses -- so a preset moves between machines as one
             file and any folder's taxonomy.json can be imported as a preset.

The folder's own taxonomy.json stays authoritative for that folder; the library is memory
and reuse, never a silent override. It must never block annotation: an unwritable or
missing app-data folder degrades to an in-memory library with one warning.
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path

from .paths import LIBRARY_DIRNAME, PORTABLE_DIR
from .taxonomy import DEFAULT, PALETTE, Taxonomy, _HEX

ENV_DIR = "CI_ANNOTATOR_DATA_DIR"        # override the app-data folder (tests, portable use)
REGISTRY_FILENAME = "labels.json"
PRESETS_DIRNAME = "presets"


def _slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.strip().lower()).strip("-") or "preset"


def _nearest_existing(p: Path) -> Path:
    while not p.exists() and p.parent != p:
        p = p.parent
    return p


def _writable_location(p) -> bool:
    """Could a file be written under `p`, WITHOUT creating anything: is the nearest
    existing ancestor a writable directory?"""
    q = _nearest_existing(Path(p))
    return q.is_dir() and os.access(q, os.W_OK)


def _write_atomic(path: Path, text: str) -> None:
    """Write via a .part file + os.replace, so an interrupted write never leaves a torn
    JSON behind (the pattern the annotations-folder copy uses for CSVs)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".part")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


class Library:
    def __init__(self, root=None):
        """`root=None` is an in-memory library (standalone canvases, tests). Constructing
        one never writes: the folder is created on the first save."""
        self.root = Path(root) if root else None
        self.registry: dict[str, str] = {}
        self.warning = ""
        if self.root is not None:
            self._load_registry()

    @classmethod
    def default(cls) -> "Library":
        """Where the library lives -- first match wins:
          1. $CI_ANNOTATOR_DATA_DIR
          2. <the folder the app is in>/library/  -- portable: beside app.py in a checkout,
             beside the .exe / the .app bundle in a build. Easy to find on any platform,
             and it travels with the app folder (or the repo) between machines.
          3. Qt's AppDataLocation (~/Library/Application Support/<org>/<app>) -- only when
             the app sits somewhere read-only (/Applications, Program Files).
        Never creates anything; the folder appears on the first save."""
        env = os.environ.get(ENV_DIR)
        if env:
            return cls(env)
        beside = PORTABLE_DIR / LIBRARY_DIRNAME
        if _writable_location(beside):
            return cls(beside)
        try:
            from PySide6 import QtCore
            loc = QtCore.QStandardPaths.writableLocation(
                QtCore.QStandardPaths.StandardLocation.AppDataLocation)
        except Exception:                          # no Qt (pure use) -> in-memory
            loc = ""
        return cls(loc or None)

    # ---- the folder ----
    def _ensure_dir(self) -> bool:
        if self.root is None:
            return False
        try:
            (self.root / PRESETS_DIRNAME).mkdir(parents=True, exist_ok=True)
            if not os.access(self.root, os.W_OK):
                raise PermissionError(f"not writable: {self.root}")
            return True
        except OSError as exc:
            if not self.warning:
                self.warning = (f"Label library is not writable ({exc}) — presets and colours "
                                "will not be remembered this session")
            return False

    def probe(self) -> str:
        """Report -- without creating anything -- whether the library can be written: the
        nearest existing ancestor of the folder must be writable. Called once at app
        launch for the warning; the folder itself is created on the first save, so
        merely constructing the app never touches the disk."""
        if self.root is None:
            return ""
        if not _writable_location(self.root):
            self.warning = self.warning or (f"Label library folder is not writable ({self.root}) "
                                            "— presets and colours will not be remembered")
        return self.warning

    def ensure_folder(self) -> bool:
        """Create the folder now (e.g. to reveal it in Finder / Explorer)."""
        return self._ensure_dir()

    # ---- registry ----
    def _load_registry(self):
        p = self.root / REGISTRY_FILENAME
        if not p.exists():
            return
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
            rows = data.get("labels", {}) if isinstance(data, dict) else {}
            self.registry = {str(k): str(v) for k, v in rows.items() if _HEX.match(str(v))}
        except (OSError, ValueError, AttributeError):
            self.registry = {}                     # a broken file is an empty memory, not a crash

    def _save_registry(self) -> bool:
        if not self._ensure_dir():
            return False
        try:
            _write_atomic(self.root / REGISTRY_FILENAME,
                          json.dumps({"version": 1, "labels": self.registry}, indent=2) + "\n")
            return True
        except OSError as exc:
            self.warning = self.warning or f"Label library write failed ({exc})"
            return False

    def remember(self, tax: Taxonomy) -> bool:
        """Upsert every (name, colour) of `tax`. Returns True when something new was
        recorded (and saved, if there is a folder to save to)."""
        changed = False
        for name, color in tax.labels:
            if self.registry.get(name) != color:
                self.registry[name] = color
                changed = True
        if changed:
            self._save_registry()
        return changed

    def color_for(self, name):
        return self.registry.get(name)

    # ---- presets ----
    def _preset_files(self) -> list[Path]:
        d = self.root / PRESETS_DIRNAME if self.root is not None else None
        return sorted(d.glob("*.json")) if d is not None and d.is_dir() else []

    @staticmethod
    def _parse_preset(f: Path):
        """(display name, Taxonomy) or None for an unreadable / empty file."""
        try:
            data = json.loads(f.read_text(encoding="utf-8"))
            rows = data.get("labels", []) if isinstance(data, dict) else []
            tax = Taxonomy((r["name"], r.get("color", "")) for r in rows if isinstance(r, dict))
            name = (data.get("name") if isinstance(data, dict) else None) or f.stem
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            return None
        return (str(name), tax) if len(tax) else None

    def presets(self) -> list[str]:
        out = []
        for f in self._preset_files():
            r = self._parse_preset(f)
            if r:
                out.append(r[0])
        return sorted(set(out), key=str.lower)

    def _preset_file(self, name: str):
        """The file holding the preset DISPLAY-named `name`, or None."""
        for f in self._preset_files():
            r = self._parse_preset(f)
            if r and r[0] == name:
                return f
        return None

    def load_preset(self, name: str):
        f = self._preset_file(name)
        return self._parse_preset(f)[1] if f else None

    def existing_name_at(self, name: str):
        """The display name already stored at the file `name` would be saved to, or None.
        Two names with the same slug ("CI 3-phase" / "CI 3 phase") share a file, so the
        caller can ask before one overwrites the other."""
        if self.root is None:
            return None
        f = self.root / PRESETS_DIRNAME / f"{_slug(name)}.json"
        r = self._parse_preset(f) if f.exists() else None
        return r[0] if r else None

    def save_preset(self, name: str, tax: Taxonomy):
        """Write `tax` as presets/<slug>.json (a taxonomy.json with a display name).
        Returns the path, or None when the library has no folder / is unwritable."""
        name = name.strip()
        if not name or not len(tax) or not self._ensure_dir():
            return None
        path = self.root / PRESETS_DIRNAME / f"{_slug(name)}.json"
        data = {"version": 1, "name": name, "labels": tax.to_json()["labels"]}
        try:
            _write_atomic(path, json.dumps(data, indent=2) + "\n")
        except OSError as exc:
            self.warning = self.warning or f"Label library write failed ({exc})"
            return None
        self.remember(tax)                         # a preset's colours are worth remembering too
        return path

    def delete_preset(self, name: str) -> bool:
        f = self._preset_file(name)
        if f is None:
            return False
        try:
            f.unlink()
            return True
        except OSError:
            return False

    def import_taxonomy(self, path, name=None):
        """Copy a folder's taxonomy.json in as a preset (named after its folder by default)."""
        path = Path(path)
        tax = Taxonomy.load(path)
        if tax is DEFAULT:                         # missing / broken / empty file
            return None
        return self.save_preset(name or path.parent.name, tax)

    # ---- Review: a taxonomy for a CSV that has none beside it ----
    def derive(self, labels_in_order) -> Taxonomy:
        """One entry per distinct label, in the order given: a name the registry knows
        takes its registry colour; any other takes the next PALETTE colour not already in
        use -- distinct and NEVER grey, because in Review every phase must be visible,
        including a model's '0', '1', '2'. Deterministic for a given input."""
        names = list(dict.fromkeys(str(l) for l in labels_in_order if str(l)))
        known = {n: self.registry[n] for n in names if n in self.registry}
        used = set(known.values())
        rows = []
        for n in names:
            if n in known:
                rows.append((n, known[n]))
                continue
            c = next((c for c in PALETTE if c not in used), PALETTE[len(used) % len(PALETTE)])
            used.add(c)
            rows.append((n, c))
        return Taxonomy(rows)
