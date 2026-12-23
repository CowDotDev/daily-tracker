"""Whole notes: what `dt read`, `dt write` and `dt edit` work on."""

from __future__ import annotations

import datetime as dt

from . import editing, registry, vault
from .ctx import Ctx
from .errors import DtError
from .platform import fs

NEW = "new"  # base hash for a file that must not exist yet


def _path(ctx: Ctx, path: str) -> str:
    if not path.lower().endswith(".md"):
        raise DtError("bad_path", "only Markdown notes can be read or written")
    return vault.locate(ctx, path)


def read(ctx: Ctx, path: str) -> dict:
    """The file exactly as it is, and the hash to save it back with."""
    path = _path(ctx, path)
    target = ctx.vault.root / path
    raw = fs.read_bytes(target)
    if raw is None:
        raise DtError("no_such_note", f"{path} does not exist")
    try:
        content = raw.decode("utf-8")  # a BOM stays, so saving gives the same bytes
    except UnicodeDecodeError:
        raise DtError("not_utf8", f"{path} is not UTF-8") from None
    return {"path": path, "content": content, "base_hash": fs.digest(raw),
            "read_only": ctx.vault.marker().read_only,
            "warnings": vault.conflict_warnings(target)}


def write(ctx: Ctx, path: str, data: bytes, base_hash: str) -> dict:
    """Save a whole file from the editor, only if nobody else changed it (§6.2 rule 5)."""
    try:
        data.decode("utf-8")
    except UnicodeDecodeError:
        raise DtError("not_utf8", "the new contents are not UTF-8") from None
    conflict = DtError("conflict", f"{path} changed since you read it; nothing was written")
    with vault.write_lock(ctx):
        path = _path(ctx, path)
        target = ctx.vault.root / path
        try:
            if base_hash == NEW:
                fs.atomic_write(target, data, new=True)
            else:
                fs.atomic_write(target, data, expect=base_hash)
        except fs.Changed:
            raise conflict from None
        return {"path": path, "base_hash": fs.digest(data),
                "warnings": vault.conflict_warnings(target)}


def write_copy(ctx: Ctx, path: str, data: bytes) -> dict:
    """Save a whole file beside `path`, under a name that is free."""
    with vault.write_lock(ctx):
        path = _path(ctx, path)
        folder, _, name = path.rpartition("/")
        name = editing.copy_name(ctx.vault.root / folder, name)
        copy = f"{folder}/{name}" if folder else name
        return write(ctx, copy, data, NEW)


def find(ctx: Ctx, what: str) -> str:
    """today, yesterday, a vault-relative path, or words from a note's file name.

    "yesterday" is the last working day, so on Monday it is Friday.
    """
    word = what.strip()
    if word.lower() == "today":
        types = registry.load(ctx.vault.root)
        day = ctx.calendar().today()
        path = vault.locate(ctx, registry.note_path(types, "daily", day))
        if (ctx.vault.root / path).is_file():  # opening it needs no write access
            return path
        return vault.ensure_note(ctx, "daily").path
    if word.lower() == "yesterday":
        day = ctx.calendar().last_workday()
        if day is None:
            raise DtError("no_such_note", "there is no working day to look back to")
        return _existing(ctx, registry.note_path(registry.load(ctx.vault.root), "daily", day), day)
    if "/" in word or word.lower().endswith(".md"):
        return _existing(ctx, word, None)
    return _by_title(ctx, word)


def _existing(ctx: Ctx, path: str, day: dt.date | None) -> str:
    path = vault.locate(ctx, path)
    if not (ctx.vault.root / path).is_file():
        what = f"there is no note for {day}" if day else f"{path} does not exist"
        raise DtError("no_such_note", what)
    return path


def _by_title(ctx: Ctx, words: str) -> str:
    wanted = fs.fold(words)
    matches = [path for path in vault.note_files(ctx)
               if wanted and wanted in fs.fold(path.rsplit("/", 1)[-1].removesuffix(".md"))]
    exact = [p for p in matches if fs.fold(p.rsplit("/", 1)[-1].removesuffix(".md")) == wanted]
    matches = exact or matches
    if not matches:
        raise DtError("no_such_note", f"no note with {words!r} in its name")
    if len(matches) > 1:
        shown = "\n  ".join(matches[-10:])
        raise DtError("ambiguous", f"{len(matches)} notes match {words!r}:\n  {shown}")
    return matches[0]
