"""What the bundled adapters share."""

from __future__ import annotations

import itertools
import re
from collections.abc import Iterator
from pathlib import Path

from .. import files
from ..adapter import Detection, FormatError, Place, Session, Window, parse_time

_PROBE_LINES = 50
_RECENT = 8
_PATCHED = re.compile(r"^\*\*\* (?:Add|Update|Delete) File: (.+)$", re.MULTILINE)


class Base:
    id = ""
    name = ""
    surfaces: frozenset[str] = frozenset()
    platforms: frozenset[str] = frozenset({"darwin", "linux", "win32"})
    suffixes: tuple[str, ...] = (".jsonl",)
    usage_available = True

    def default_paths(self, os_name: str) -> list[Path]:
        raise NotImplementedError

    def log_roots(self, root: Path) -> list[Path]:
        """The folders that hold session files, under one data folder."""
        return [root]

    def probe(self, path: Path) -> tuple[str | None, str | None]:
        """(surface, version) from the start of one file; `FormatError` if it is not ours."""
        return None, None

    def is_log(self, path: Path) -> bool:
        return True

    def _logs(self, place: Place) -> Iterator[Path]:
        for root in place.paths:
            for folder in self.log_roots(root):
                for path in files.walk(folder, self.suffixes):
                    if self.is_log(path):
                        yield path

    def _recent(self, place: Place, window: Window) -> list[Path]:
        """Session files written since the window began, oldest first."""
        found = []
        for root in place.paths:
            for folder in self.log_roots(root):
                for path in files.walk(folder, self.suffixes, window):
                    if self.is_log(path):
                        found.append((path.stat().st_mtime, str(path), path))
        return [path for _, _, path in sorted(found)]

    def detect(self, place: Place) -> Detection:
        paths = [str(p) for p in place.paths]
        dated = []
        for path in self._logs(place):
            try:
                dated.append((path.stat().st_mtime, path))
            except OSError:
                continue
        if not dated:
            present = any(files.usable(p) for root in place.paths for p in self.log_roots(root))
            return Detection(present, paths, usage_available=self.usage_available)
        dated.sort(reverse=True)
        surfaces, version, problem = [], None, None
        for index, (_, path) in enumerate(dated[:_RECENT]):
            try:
                surface, found = self.probe(path)
            except (FormatError, OSError) as error:
                if index == 0:
                    problem = str(error)
                continue
            version = version or found
            if surface and surface not in surfaces:
                surfaces.append(surface)
        return Detection(True, paths, parse_time(dated[0][0]), surfaces, version,
                         self.usage_available, problem)

    def iter_sessions(self, place: Place, window: Window) -> Iterator[Session]:
        raise NotImplementedError


def first_records(path: Path, count: int = _PROBE_LINES) -> list[dict]:
    """The first objects of a log, for a format check. A new, empty file passes."""
    records = files.Records(path)
    found = list(itertools.islice(records, count))
    if not found and records.bad:
        raise FormatError(f"{path.name}: not JSON lines")
    return found


def text_of(content, *kinds: str) -> str:
    """The text in a string, or in a list of `{type, text}` blocks."""
    if isinstance(content, str):
        return content
    if isinstance(content, dict):
        content = [content]
    if not isinstance(content, list):
        return ""
    parts = []
    for block in content:
        if isinstance(block, str):
            parts.append(block)
        elif isinstance(block, dict) and isinstance(block.get("text"), str):
            if not kinds or str(block.get("type", "text")).lower() in kinds:
                parts.append(block["text"])
    return "\n".join(parts)


def patched(text) -> list[str]:
    """The files a patch, or a script holding one, says it changes."""
    return [path.strip() for path in _PATCHED.findall(str(text or ""))]


def number(value) -> int:
    return value if isinstance(value, int) and not isinstance(value, bool) and value > 0 else 0


def mapping(value) -> dict:
    return value if isinstance(value, dict) else {}
