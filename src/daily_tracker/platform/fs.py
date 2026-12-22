"""Locks, atomic writes, line endings and file names that are safe on every OS."""

from __future__ import annotations

import contextlib
import hashlib
import os
import re
import secrets
import stat
import time
import unicodedata
from pathlib import Path, PurePosixPath

import filelock

from ..errors import DtError
from .paths import guard

MAX_TITLE_CHARS = 80
MAX_TITLE_BYTES = 180  # file systems limit names to 255 bytes; leaves room for a date
MAX_REL_PATH = 200

_FORBIDDEN = '<>:"/\\|?*' + "[]#^"  # the last four break Obsidian wikilinks
_RESERVED = {"CON", "PRN", "AUX", "NUL", "CONIN$", "CONOUT$"} | {
    f"{device}{number}" for device in ("COM", "LPT") for number in "0123456789¹²³"
}
_CONFLICT = re.compile(
    r"\s*\([^/]*conflicted copy[^/]*\)|\.sync-conflict-[0-9]{8}-[0-9]{6}(-[A-Z0-9]+)?",
    re.IGNORECASE,
)
_RETRY_DELAYS = (0.05, 0.1, 0.2, 0.4, 0.8)


# --- locks ---------------------------------------------------------------


@contextlib.contextmanager
def locked(path: Path, timeout: float = 30.0):
    """Hold an inter-process lock. Re-entrant within one thread."""
    guard(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    lock = filelock.FileLock(str(path), is_singleton=True)
    try:
        lock.acquire(timeout=timeout)
    except filelock.Timeout:
        raise DtError("locked", "another dt process is still writing; try again") from None
    try:
        yield
    finally:
        lock.release()


# --- reading and writing --------------------------------------------------


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def read_bytes(path: Path) -> bytes | None:
    try:
        return path.read_bytes()
    except FileNotFoundError:
        return None


def decode(data: bytes) -> str:
    """UTF-8 text without a BOM. Refuses anything else rather than lose bytes."""
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise DtError("not_utf8", "file is not UTF-8; leaving it alone") from None


def detect_eol(text: str) -> str:
    crlf = text.count("\r\n")
    return "\r\n" if crlf and crlf * 2 >= text.count("\n") else "\n"


def _temp_file(folder: Path) -> tuple[int, Path]:
    # A dot name is never synced by Obsidian Sync. 0o666 lets the umask apply.
    path = folder / f".dt-{secrets.token_hex(8)}.tmp"
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0)
    return os.open(path, flags, 0o666), path


def _replace(source: Path, target: Path) -> None:
    for delay in (*_RETRY_DELAYS, None):
        try:
            os.replace(source, target)
            return
        except PermissionError:
            # Windows: antivirus, Obsidian or sync can hold the file briefly.
            if delay is None:
                raise
            time.sleep(delay)


def _sync_folder(folder: Path) -> None:
    if os.name == "nt":
        return
    with contextlib.suppress(OSError):
        fd = os.open(folder, os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


class Changed(DtError):
    """The file changed between reading it and replacing it."""

    def __init__(self, path: Path):
        super().__init__("changed", f"{path.name} changed while it was being written")


def atomic_write(path: Path, data: bytes, *, expect: str | None = None,
                 new: bool = False) -> None:
    """Write through a temporary file in the same folder, then swap it in.

    `expect` is the digest the current file must still have. `new` requires that
    no file exists yet. Both raise `Changed` instead of overwriting.
    """
    target = Path(os.path.realpath(path))  # write through a symlinked note
    guard(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, temp = _temp_file(target.parent)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        with contextlib.suppress(FileNotFoundError):
            os.chmod(temp, stat.S_IMODE(os.stat(target).st_mode))
        if expect is not None:
            current = read_bytes(target)
            if current is None or digest(current) != expect:
                raise Changed(target)
        if new:
            try:
                os.link(temp, target)  # fails if the file appeared meanwhile
            except FileExistsError:
                raise Changed(target) from None
            except OSError:  # no hard links on this file system
                if target.exists():
                    raise Changed(target) from None
                _replace(temp, target)
        else:
            _replace(temp, target)
        _sync_folder(target.parent)
    finally:
        with contextlib.suppress(OSError):
            temp.unlink()


# --- names ----------------------------------------------------------------


def fold(name: str) -> str:
    """Key under which two names collide on a case-insensitive file system."""
    return unicodedata.normalize("NFC", name).casefold()


def path_length(path: str) -> int:
    """Length as Windows counts it (UTF-16 units)."""
    return len(path.encode("utf-16-le", "surrogatepass")) // 2


def _trim(name: str) -> str:
    # A leading dot or underscore would hide the file from some sync tools.
    return name.lstrip(". _").rstrip(". ")


def safe_name(title: str, max_chars: int = MAX_TITLE_CHARS,
              max_bytes: int = MAX_TITLE_BYTES) -> str:
    """Turn any title into a file name that works on macOS, Linux and Windows."""
    name = unicodedata.normalize("NFC", title)
    name = re.sub(r"\s", " ", name)
    name = "".join(
        " " if char in _FORBIDDEN else char
        for char in name
        if unicodedata.category(char) not in ("Cc", "Cs")
    )
    name = _trim(re.sub(r" {2,}", " ", name))
    name = name[:max_chars]
    while len(name.encode("utf-8")) > max_bytes:
        name = name[:-1]
    name = _trim(name)
    if not name:
        return "Untitled"
    stem, dot, rest = name.partition(".")
    if stem.rstrip().upper() in _RESERVED:
        name = f"{stem.rstrip()}_{dot}{rest}"
    return name


def check_relative(path: str) -> PurePosixPath:
    """Accept only a plain vault-relative POSIX path to a visible file."""
    parts = path.split("/")
    if (
        not path
        or "\\" in path
        or "\0" in path
        or ":" in parts[0]
        or any(part in ("", ".", "..") or part.startswith(".") for part in parts)
    ):
        raise DtError("bad_path", f"not a vault-relative path: {path!r}")
    return PurePosixPath(path)


def _entries(folder: Path) -> list[str]:
    try:
        return sorted(os.listdir(folder))
    except (FileNotFoundError, NotADirectoryError):
        return []


def resolve_case(root: Path, relative: str) -> str:
    """Reuse the spelling of anything that already exists, ignoring case.

    `daily/2026` next to `Daily/2026` would be one folder on macOS and Windows.
    """
    parts = list(check_relative(relative).parts)
    folder = root
    for index, part in enumerate(parts):
        names = _entries(folder)
        if part not in names:
            matches = [name for name in names if fold(name) == fold(part)]
            if matches:
                parts[index] = matches[0]
        folder = folder / parts[index]
    return "/".join(parts)


def taken(folder: Path, name: str) -> bool:
    return fold(name) in {fold(entry) for entry in _entries(folder)}


# --- sync conflict copies ---------------------------------------------------


def is_conflict_copy(name: str) -> bool:
    return bool(_CONFLICT.search(name))


def conflict_copies(path: Path) -> list[Path]:
    """Sibling files that a sync tool made out of `path`."""
    wanted = fold(path.name)
    return [
        path.parent / name
        for name in _entries(path.parent)
        if is_conflict_copy(name) and fold(_CONFLICT.sub("", name)) == wanted
    ]
