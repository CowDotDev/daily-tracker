"""Every write into a vault goes through here (plan §6.2).

One lock per vault, a fresh read, an atomic swap. Nothing is ever deleted.
Paths are vault-relative POSIX strings.
"""

from __future__ import annotations

import contextlib
import datetime as dt
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from . import clock, discovery, markdown, registry, templates
from .ctx import Ctx
from .errors import DtError
from .platform import fs

_ATTEMPTS = 5


@dataclass
class Written:
    path: str
    changed: bool
    warnings: list[str] = field(default_factory=list)


@contextlib.contextmanager
def write_lock(ctx: Ctx):
    """The vault's lock, after checking that this dt may write to it at all."""
    with fs.locked(ctx.state_dir / "vault.lock"):
        marker = ctx.vault.marker()
        if marker.read_only:
            raise discovery.too_new(marker)
        yield marker


def locate(ctx: Ctx, path: str) -> str:
    """The path as it is spelled on disk."""
    return fs.resolve_case(ctx.vault.root, path)


def read(ctx: Ctx, path: str) -> str | None:
    raw = fs.read_bytes(ctx.vault.root / locate(ctx, path))
    return None if raw is None else fs.decode(raw)


def conflict_warnings(target: Path) -> list[str]:
    return [f"a sync conflict copy exists: {copy.name}" for copy in fs.conflict_copies(target)]


def edit(ctx: Ctx, path: str, change: Callable[[str, str], str],
         initial: Callable[[], str] | None = None) -> Written:
    """Apply `change(text, eol)` to a file, creating it from `initial` if missing.

    If something else writes the file between our read and our swap, we read it
    again and redo the change, so that its edit survives.
    """
    with write_lock(ctx):
        path = locate(ctx, path)
        target = ctx.vault.root / path
        for _ in range(_ATTEMPTS):
            raw = fs.read_bytes(target)
            if raw is None:
                if initial is None:
                    raise DtError("no_such_note", f"{path} does not exist")
                text = initial()
            else:
                text = fs.decode(raw)
            updated = change(text, fs.detect_eol(text))
            if raw is not None and updated == text:
                return Written(path, False, conflict_warnings(target))
            try:
                fs.atomic_write(target, updated.encode("utf-8"),
                                expect=None if raw is None else fs.digest(raw), new=raw is None)
            except fs.Changed:
                continue
            return Written(path, True, conflict_warnings(target))
        raise DtError("busy", f"{path} keeps changing; nothing was written")


def append_entry(ctx: Ctx, path: str, section: str, entry: str, order: list[str] = (),
                 initial: Callable[[], str] | None = None) -> Written:
    """Append to a user section."""
    return edit(ctx, path, lambda text, eol: markdown.append_to_section(
        text, section, entry, list(order), eol), initial)


def replace_generated(ctx: Ctx, path: str, note_type: registry.NoteType, section: str,
                      content: str) -> Written:
    """Replace a generated section. User sections are append-only and refused."""
    if section not in note_type.generated_sections:
        raise DtError("not_generated", f"{section!r} is yours; code only appends to it")
    return edit(ctx, path, lambda text, eol: markdown.replace_section(
        text, section, content, list(note_type.sections or note_type.generated_sections), eol))


def set_frontmatter(ctx: Ctx, path: str, values: dict) -> Written:
    return edit(ctx, path, lambda text, eol: markdown.update_frontmatter(text, values, eol))


# --- creating notes ----------------------------------------------------------------


def _scaffold(ctx: Ctx, note: registry.NoteType, moment: dt.datetime, title: str) -> str:
    template = read(ctx, f"{discovery.TEMPLATES}/{note.template}")
    if template is None:
        raise DtError("no_template", f"template {note.template} is missing")
    text = templates.render(template, moment, title)
    current = markdown.read_frontmatter(text)
    code_owned = {"type": note.name, "date": moment.date(), "week": clock.iso_week(moment.date())}
    missing = {key: value for key, value in code_owned.items() if not current.get(key)}
    missing["tags"] = [note.name]
    return markdown.update_frontmatter(text, missing, fs.detect_eol(text))


def _moment(ctx: Ctx, day: dt.date | None) -> dt.datetime:
    moment = ctx.calendar().now()
    if day and day != moment.date():
        moment = moment.replace(year=day.year, month=day.month, day=day.day)
    return moment


def ensure_note(ctx: Ctx, type_name: str, day: dt.date | None = None) -> Written:
    """The one note of a type without a title (daily, weekly): create it if missing."""
    types = registry.load(ctx.vault.root)
    note = types.note_type(type_name)
    moment = _moment(ctx, day)
    path = registry.note_path(types, type_name, moment.date())
    return edit(ctx, path, lambda text, eol: text, lambda: _scaffold(ctx, note, moment, ""))


def create_note(ctx: Ctx, type_name: str, title: str, day: dt.date | None = None,
                body: str = "", finish: Callable[[str, str], str] | None = None) -> Written:
    """A new titled note. An equal title gets " 2", " 3" and so on.

    `finish(text, eol)` fills in the note before it is written, so that it
    appears on disk complete.
    """
    types = registry.load(ctx.vault.root)
    note = types.note_type(type_name)
    moment = _moment(ctx, day)
    with write_lock(ctx):
        number = 1
        while True:
            suffix = "" if number == 1 else f" {number}"
            path = locate(ctx, registry.note_path(types, type_name, moment.date(), title, suffix))
            target = ctx.vault.root / path
            number += 1
            if fs.taken(target.parent, target.name):
                continue
            text = _scaffold(ctx, note, moment, " ".join(title.split()))
            if body:
                eol = fs.detect_eol(text)
                text = text.rstrip("\r\n") + eol * 2 + eol.join(body.rstrip("\n").split("\n")) + eol
            if finish:
                text = finish(text, fs.detect_eol(text))
            try:
                fs.atomic_write(target, text.encode("utf-8"), new=True)
            except fs.Changed:
                continue
            return Written(path, True, conflict_warnings(target))


def note_files(ctx: Ctx) -> list[str]:
    """Every note in the folders of the registry's note types, conflict copies aside."""
    root = ctx.vault.root
    bases = set()
    for note in registry.load(root).note_types.values():
        base = note.folder.split("{")[0].rstrip("/")
        bases.add(fs.resolve_case(root, base) if base else "")
    found = set()
    for base in bases:
        for path in (root / base).rglob("*.md"):
            parts = path.relative_to(root).parts
            if (not fs.is_conflict_copy(path.name) and parts[0] != discovery.FOLDER
                    and not any(part.startswith(".") for part in parts)):
                found.add("/".join(parts))
    return sorted(found)


def conflict_files(ctx: Ctx) -> list[str]:
    """Every sync conflict copy in the vault, hidden folders aside."""
    root = ctx.vault.root
    found = (path.relative_to(root) for path in root.rglob("*")
             if fs.is_conflict_copy(path.name))
    return sorted(relative.as_posix() for relative in found
                  if not any(part.startswith(".") for part in relative.parts))
