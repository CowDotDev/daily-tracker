"""Read logs of any size, a line at a time, and find the files worth opening (plan §10.4)."""

from __future__ import annotations

import json
import os
from collections.abc import Iterator
from pathlib import Path

from ..errors import DtError
from ..platform import paths
from .adapter import FormatError, Window

# A longer line is left out: it is a tool's output or a pasted file, and we drop those.
MAX_LINE = 4 * 1024 * 1024
MAX_FILE = 4 * 1024 * 1024  # for files that are read whole
_CHUNK = 64 * 1024
_MAX_FILES = 50_000


def usable(path: Path) -> bool:
    """A folder or file we may look at: it exists, and the test guard allows it."""
    try:
        paths.guard(path)
        return path.exists()
    except (OSError, RuntimeError, DtError):
        return False


def lines(path: Path, limit: int = MAX_LINE) -> Iterator[bytes]:
    """Complete lines, without their ends. Oversized ones are skipped.

    A last line with no newline is left out: the agent is still writing it.
    """
    with path.open("rb") as handle:
        while True:
            line = handle.readline(limit)
            if not line:
                return
            if line.endswith(b"\n"):
                yield line.rstrip(b"\r\n")
                continue
            if len(line) < limit:
                return  # unfinished
            while line and not line.endswith(b"\n"):
                line = handle.readline(_CHUNK)


class Records:
    """The objects of a JSONL log, counting what could not be read."""

    def __init__(self, path: Path):
        self.path = path
        self.good = 0
        self.bad = 0

    def __iter__(self) -> Iterator[dict]:
        first = True
        for line in lines(self.path):
            if first:
                line, first = line.removeprefix(b"\xef\xbb\xbf"), False
            if not line.strip():
                continue
            try:
                record = json.loads(line)
            except (ValueError, RecursionError):
                record = None
            if isinstance(record, dict):
                self.good += 1
                yield record
            else:
                self.bad += 1

    def check(self) -> None:
        """Raise if this does not look like JSON lines at all. A stray bad line is fine."""
        if self.bad > self.good:
            raise FormatError(f"{self.path.name}: most lines are not JSON objects")


def read_json(path: Path):
    """A whole small JSON file."""
    try:
        if path.stat().st_size > MAX_FILE * 8:
            raise FormatError(f"{path.name}: too large to read")
        return json.loads(path.read_bytes().decode("utf-8-sig"))
    except (ValueError, RecursionError):
        raise FormatError(f"{path.name}: not valid JSON") from None


def read_text(path: Path, chars: int = 4000) -> str:
    """The start of a text file, or nothing."""
    try:
        with path.open("rb") as handle:
            return handle.read(chars * 4).decode("utf-8", "replace")[:chars]
    except OSError:
        return ""


def walk(root: Path, suffixes: tuple[str, ...], window: Window | None = None) -> Iterator[Path]:
    """Files under `root`, newest folders first; with a window, only those written since it.

    Links are not followed, so a log folder cannot lead elsewhere.
    """
    if not usable(root):
        return
    since = window.start.timestamp() if window else None
    seen = 0
    pending = [root]
    while pending and seen < _MAX_FILES:
        folder = pending.pop()
        try:
            entries = sorted(os.scandir(folder), key=lambda e: e.name)
        except OSError:
            continue
        for entry in entries:
            try:
                if entry.is_dir(follow_symlinks=False):
                    pending.append(Path(entry.path))
                elif (entry.name.endswith(suffixes) and entry.is_file(follow_symlinks=False)
                      and (since is None or entry.stat().st_mtime >= since)):
                    seen += 1
                    yield Path(entry.path)
            except OSError:
                continue


def newest(root: Path, suffixes: tuple[str, ...]) -> tuple[Path, float] | None:
    """The most recently written file under `root`."""
    found = None
    for path in walk(root, suffixes):
        try:
            when = path.stat().st_mtime
        except OSError:
            continue
        if found is None or when > found[1]:
            found = (path, when)
    return found
