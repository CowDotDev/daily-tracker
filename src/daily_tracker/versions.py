"""Which version this is, and how versions compare (plan §16.2).

A release is `X.Y.Z`; an edge build is `X.Y.Z-dev.N+sha` and comes before the
release of the same number. `_release.json` is written into the wheel by the
release build; a checkout has none.
"""

from __future__ import annotations

import functools
import json
import re
from pathlib import Path

from . import __version__

_FORM = re.compile(r"^(\d{1,6})\.(\d{1,6})\.(\d{1,6})(?:(?:-dev\.|\.dev)(\d{1,9}))?"
                   r"(?:\+[0-9A-Za-z.]{1,40})?$")
_BUILD = Path(__file__).with_name("_release.json")


def key(version: str) -> tuple[int, int, int, int, int]:
    """Sorts versions. The commit after `+` does not count."""
    found = _FORM.match(version or "")
    if not found:
        raise ValueError(f"not a version: {version!r}")
    major, minor, patch, dev = found.groups()
    return int(major), int(minor), int(patch), int(dev is None), int(dev or 0)


def newer(candidate: str, than: str) -> bool:
    return key(candidate) > key(than)


@functools.cache
def build_info() -> dict:
    """What the release build recorded: version, repo, channel, commit."""
    try:
        data = json.loads(_BUILD.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def current() -> str:
    return str(build_info().get("version") or __version__)
