"""The phase taxonomy: which labels the annotator offers, in what order, in what colour.

Lives as data, per annotations folder, so an annotation *pass* carries its own label
set: `<annot_dir>/taxonomy.json`. No file means the built-in default (core.LABELS),
so an existing 13-label folder keeps working unchanged while a redirected folder can
hold a different taxonomy -- e.g. the same videos collapsed to three coarse phases.

Kept free of Qt so the load/save logic is unit-testable on its own; the built-in
default stays in core.py because the pure helpers there never need anything else.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from .core import LABELS

TAXONOMY_FILENAME = "taxonomy.json"
FALLBACK_COLOR = "#888888"          # what a label outside the taxonomy is painted in
_HEX = re.compile(r"^#[0-9a-fA-F]{6}$")


def text_color_for(hex_color: str) -> str:
    """Black or white text for a filled button/banner of `hex_color`, by luminance --
    a user-picked pale yellow with white text is unreadable."""
    m = _HEX.match(hex_color or "")
    if not m:
        return "#ffffff"
    r, g, b = (int(hex_color[i:i + 2], 16) for i in (1, 3, 5))
    return "#000000" if (0.299 * r + 0.587 * g + 0.114 * b) > 150 else "#ffffff"


class Taxonomy:
    """An ordered list of (name, colour). Order is display order and hotkey order."""

    def __init__(self, labels):
        seen = set()
        self.labels: list[tuple[str, str]] = []
        for name, color in labels:
            name, color = str(name).strip(), str(color).strip()
            if not name or name in seen:
                continue                            # blank / duplicate rows are dropped
            if not _HEX.match(color):
                color = FALLBACK_COLOR
            seen.add(name)
            self.labels.append((name, color))
        self._color = dict(self.labels)

    # ---- queries ----
    @property
    def names(self) -> list[str]:
        return [n for n, _ in self.labels]

    def color(self, name) -> str:
        return self._color.get(name, FALLBACK_COLOR)

    def text_color(self, name) -> str:
        return text_color_for(self.color(name))

    def index(self, name) -> int:
        """Position of `name`, or -1 when it is not in the taxonomy."""
        try:
            return self.names.index(name)
        except ValueError:
            return -1

    def __len__(self):
        return len(self.labels)

    def __contains__(self, name):
        return name in self._color

    def __eq__(self, other):
        return isinstance(other, Taxonomy) and self.labels == other.labels

    def __repr__(self):
        return f"Taxonomy({self.labels!r})"

    # ---- persistence ----
    @classmethod
    def load(cls, path) -> "Taxonomy":
        """The taxonomy in `path`, or DEFAULT when the file is missing, unreadable,
        malformed, or holds no usable label -- a broken file must never leave the
        annotator with zero buttons."""
        path = Path(path)
        if not path.exists():
            return DEFAULT
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            rows = data["labels"] if isinstance(data, dict) else data
            tax = cls((r["name"], r.get("color", "")) for r in rows if isinstance(r, dict))
        except (OSError, ValueError, KeyError, TypeError):
            return DEFAULT
        return tax if len(tax) else DEFAULT

    def save(self, path) -> None:
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(self.to_json(), indent=2) + "\n", encoding="utf-8")

    def to_json(self) -> dict:
        return {"version": 1, "labels": [{"name": n, "color": c} for n, c in self.labels]}


DEFAULT = Taxonomy(LABELS)
# colours offered to a new label, in order, skipping any already in use
PALETTE = [c for _, c in DEFAULT.labels] + [
    "#e6550d", "#31a354", "#756bb1", "#636363", "#6baed6", "#fd8d3c", "#74c476", "#9e9ac8",
]
