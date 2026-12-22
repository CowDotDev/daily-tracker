"""Note types and entry kinds, as the vault defines them (plan §4.4).

Adding one is an edit to `note-types.md` plus a template; no code changes.
"""

from __future__ import annotations

import datetime as dt
import re
from dataclasses import asdict, dataclass
from pathlib import Path

from . import clock, discovery, markdown, yamlio
from .errors import DtError
from .platform import fs

_FIELD = re.compile(r"\{([a-z_]+)\}")
_PATH_FIELDS = {"yyyy", "mm", "dd", "date", "iso_week", "title"}
_LINE_FIELDS = {"time", "text", "link", "lang"}
_NAME = re.compile(r"^[a-z][a-z0-9_-]{0,31}$")
_PREFIX = re.compile(r"^[^\s:]{1,8}:$")
BODIES = ("text", "code")


@dataclass(frozen=True)
class NoteType:
    name: str
    folder: str
    filename: str
    template: str
    sections: tuple[str, ...] = ()
    generated_sections: tuple[str, ...] = ()
    link_from: dict | None = None
    prefix: str | None = None
    body: str = "text"  # "code": the body goes into a fenced block under ## Code
    clipboard: bool = False  # the prefix takes the body from the clipboard

    @property
    def uses_title(self) -> bool:
        return "{title}" in self.filename


@dataclass(frozen=True)
class EntryKind:
    name: str
    note: str
    section: str
    format: str
    prefix: str | None = None
    default: bool = False


@dataclass(frozen=True)
class Registry:
    note_types: dict[str, NoteType]
    entry_kinds: dict[str, EntryKind]

    def note_type(self, name: str) -> NoteType:
        if name not in self.note_types:
            raise DtError("unknown_type", f"no note type called {name!r}")
        return self.note_types[name]

    def as_json(self) -> dict:
        return {"note_types": {n: asdict(t) for n, t in self.note_types.items()},
                "entry_kinds": {n: asdict(k) for n, k in self.entry_kinds.items()}}


def _bad(why: str):
    raise DtError("bad_registry", f"{discovery.REGISTRY}: {why}")


def _text(entry: dict, key: str, where: str) -> str:
    value = entry.get(key)
    if not isinstance(value, str) or not value.strip():
        _bad(f"{where}.{key} must be text")
    return value


def _names(entry: dict, key: str, where: str) -> tuple[str, ...]:
    value = entry.get(key) or []
    if not isinstance(value, list) or not all(isinstance(v, str) and v.strip() for v in value):
        _bad(f"{where}.{key} must be a list of section names")
    return tuple(value)


def _fields(pattern: str, allowed: set[str], where: str) -> None:
    unknown = set(_FIELD.findall(pattern)) - allowed
    if unknown:
        _bad(f"{where} has unknown placeholders: {', '.join(sorted(unknown))}")


def _note_type(name: str, entry: dict) -> NoteType:
    where = f"note_types.{name}"
    note = NoteType(
        name,
        _text(entry, "folder", where),
        _text(entry, "filename", where),
        _text(entry, "template", where),
        _names(entry, "sections", where),
        _names(entry, "generated_sections", where),
        entry.get("link_from"),
        entry.get("prefix"),
        entry.get("body", "text"),
        entry.get("clipboard") is True,
    )
    if note.body not in BODIES:
        _bad(f"{where}.body must be one of: {', '.join(BODIES)}")
    _fields(note.folder, _PATH_FIELDS - {"title"}, f"{where}.folder")
    _fields(note.filename, _PATH_FIELDS, f"{where}.filename")
    for value, key in ((note.folder, "folder"), (note.template, "template")):
        try:
            fs.check_relative(_FIELD.sub("x", value))
        except DtError:
            _bad(f"{where}.{key} must be a path inside the vault, without dot folders")
    if "/" in note.filename or "\\" in note.filename:
        _bad(f"{where}.filename may not contain folders")
    return note


def parse(text: str) -> Registry:
    block = markdown.read_block(text)
    if block is None:
        _bad("no ```yaml daily-tracker block")
    data = yamlio.load(block)
    if not isinstance(data, dict):
        _bad("the block is empty")
    raw_types, raw_kinds = data.get("note_types"), data.get("entry_kinds") or {}
    if not isinstance(raw_types, dict) or not raw_types or not isinstance(raw_kinds, dict):
        _bad("note_types and entry_kinds must be mappings")
    for name, entry in [*raw_types.items(), *raw_kinds.items()]:
        if not _NAME.match(name) or not isinstance(entry, dict):
            _bad(f"{name!r} is not a usable name or has no settings")

    types = {name: _note_type(name, entry) for name, entry in raw_types.items()}
    def target(note_name, section, where: str) -> None:
        """Code appends here, so it must be a section of yours."""
        if note_name not in types:
            _bad(f"{where}.note must be a note type")
        if types[note_name].uses_title:
            _bad(f"{where}.note must be a note type without a title, such as daily")
        sections = types[note_name].sections
        if sections and section not in sections:
            _bad(f"{where}.section is not a section of {note_name}")
        if section in types[note_name].generated_sections:
            _bad(f"{where}.section is generated; what is written there would be overwritten")

    for note in types.values():
        link = note.link_from
        if link is None:
            continue
        where = f"note_types.{note.name}.link_from"
        if not isinstance(link, dict):
            _bad(f"{where} must be a mapping")
        target(_text(link, "note", where), _text(link, "section", where), where)
        _fields(_text(link, "format", where), _LINE_FIELDS, f"{where}.format")

    kinds = {}
    for name, entry in raw_kinds.items():
        where = f"entry_kinds.{name}"
        kind = EntryKind(name, _text(entry, "note", where), _text(entry, "section", where),
                         _text(entry, "format", where), entry.get("prefix"),
                         entry.get("default") is True)
        target(kind.note, kind.section, where)
        _fields(kind.format, _LINE_FIELDS, f"{where}.format")
        kinds[name] = kind
    both = set(kinds) & set(types)
    if both:
        _bad(f"names used both as note type and entry kind: {', '.join(sorted(both))}")
    prefixes = [item.prefix for item in [*types.values(), *kinds.values()]
                if item.prefix is not None]
    if not all(isinstance(prefix, str) and _PREFIX.match(prefix) for prefix in prefixes):
        _bad('a prefix is up to 8 characters ending in ":", for example "t:"')
    if len(prefixes) != len({prefix.lower() for prefix in prefixes}):
        _bad("two kinds use the same prefix")
    if kinds and sum(k.default for k in kinds.values()) != 1:
        _bad("exactly one entry kind must be the default")
    return Registry(types, kinds)


def load(root: Path) -> Registry:
    raw = fs.read_bytes(root / discovery.REGISTRY)
    if raw is None:
        _bad("missing. If the vault is still syncing, wait for it to finish")
    return parse(fs.decode(raw))


# --- where a note goes ---------------------------------------------------------


def _fill(pattern: str, day: dt.date, year: int, title: str) -> str:
    values = {"yyyy": f"{year:04d}", "mm": f"{day.month:02d}", "dd": f"{day.day:02d}",
              "date": day.isoformat(), "iso_week": clock.iso_week(day), "title": title}
    return _FIELD.sub(lambda m: values[m.group(1)], pattern)


def note_path(registry: Registry, type_name: str, day: dt.date,
              title: str | None = None, suffix: str = "") -> str:
    """Vault-relative path of a note. `suffix` tells apart two equal titles."""
    note = registry.note_type(type_name)
    if note.uses_title and not (title or "").strip():
        raise DtError("no_title", f"a {type_name} note needs a title")
    # A weekly note's folder follows the year its week belongs to, not the date's.
    weekly = "{iso_week}" in note.folder + note.filename
    year = day.isocalendar().year if weekly else day.year
    folder = _fill(note.folder, day, year, "")
    clean = fs.safe_name(title) if note.uses_title else ""
    while True:
        name = fs.safe_name(_fill(note.filename, day, year, clean),
                            max_chars=fs.MAX_REL_PATH, max_bytes=250 - len(suffix) - 3)
        path = f"{folder}/{name}{suffix}.md"
        extra = fs.path_length(path) - fs.MAX_REL_PATH
        if extra <= 0:
            return path
        if len(clean) <= 1:
            raise DtError("path_too_long", f"the folder for {type_name} notes is too long")
        clean = fs.safe_name(clean[:max(1, len(clean) - extra)])
