"""Single source of truth for the app version, shown on the canvas and in the title.

Kept in its own module so any part of the package can import it without pulling in
the Qt widgets (annotator/__init__ imports those, which would be circular)."""

__version__ = "1.3.0"
BUILD_DATE = "2026-08-12"


def version_label() -> str:
    return f"v{__version__} · {BUILD_DATE}"
