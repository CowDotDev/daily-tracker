"""Files shipped with dt: inside the wheel, or at the repository root in a checkout."""

from __future__ import annotations

from pathlib import Path


def folder(name: str) -> Path:
    """A shipped folder or file."""
    packaged = Path(__file__).parent / "_data" / name
    return packaged if packaged.exists() else Path(__file__).resolve().parents[2] / name
