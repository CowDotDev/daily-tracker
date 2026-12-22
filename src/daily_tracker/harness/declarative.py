"""An adapter written as YAML, for agents that log JSON or JSONL (plan §10.3).

The spec names the folders, the files and, with dotted paths, where each thing is
in a record. See docs/harness-specs.md. `dt harness add-spec` checks it and keeps
a copy on this device.
"""

from __future__ import annotations

import fnmatch
import os
from collections.abc import Iterator
from pathlib import Path

from .. import yamlio
from ..errors import DtError
from ..platform import fs
from . import files
from .adapter import FormatError, Place, Session, Usage, Window, parse_time
from .adapters.base import Base, first_records, mapping, number, text_of

_PATH = {"type": "string", "minLength": 1}
_PATHS = {"type": "array", "items": _PATH, "minItems": 1}
_WORDS = {"type": "array", "items": {"type": "string"}, "minItems": 1}


def _object(required: list[str], properties: dict) -> dict:
    return {"type": "object", "additionalProperties": False, "required": required,
            "properties": properties}


SCHEMA = _object(["id", "name", "paths", "time", "role", "text"], {
    "id": {"type": "string", "pattern": "^[a-z][a-z0-9_-]{0,39}$"},
    "name": _PATH,
    "format": {"enum": ["jsonl", "json"]},
    "files": _PATH,
    "records": {"type": "string"},
    "surface": {"enum": ["cli", "desktop", "ide"]},
    "paths": {"oneOf": [_PATHS, _object([], {"linux": _PATHS, "darwin": _PATHS,
                                             "win32": _PATHS})]},
    "session": _object([], {key: _PATH for key in ("id", "title", "cwd", "parent")}),
    "time": _PATH,
    "role": _object(["field", "user", "assistant"],
                    {"field": _PATH, "user": _WORDS, "assistant": _WORDS}),
    "text": _PATH,
    "tool": _object(["field", "is"], {"field": _PATH, "is": _WORDS, "name": _PATH,
                                      "path": _PATH, "command": _PATH, "edit": _WORDS,
                                      "shell": _WORDS}),
    "usage": _object(["input", "output"], {
        **{key: _PATH for key in ("id", "model", "input", "cached", "cache_write", "output")},
        "input_includes_cached": {"type": "boolean"}}),
})


def parse(text: str) -> dict:
    import jsonschema

    spec = yamlio.load(text)
    error = next(iter(jsonschema.Draft202012Validator(SCHEMA).iter_errors(spec)), None)
    if error:
        where = ".".join(str(part) for part in error.absolute_path) or "the spec"
        raise DtError("bad_spec", f"{where}: {error.message[:200]}")
    return spec


def load(path: Path) -> Declarative:
    spec = parse(fs.decode(path.read_bytes()))
    if spec["id"] != path.stem:
        raise DtError("bad_spec", f"its id is {spec['id']!r}, not the file's name")
    return Declarative(spec)


def add(source: Path, folder: Path, taken: set[str]) -> tuple[dict, Path]:
    """Check a spec and keep a copy of it in `folder`."""
    try:
        text = fs.decode(source.read_bytes())
    except OSError as error:
        raise DtError("no_file", f"cannot read {source}: {error.strerror}") from None
    spec = parse(text)
    if spec["id"] in taken:
        raise DtError("taken", f"there is already an agent source called {spec['id']!r}")
    target = folder / f"{spec['id']}.yaml"
    fs.atomic_write(target, text.encode("utf-8"))
    return spec, target


def get(record, path: str | None):
    """`a.b.0.c` in a record, or None."""
    if not path:
        return None
    for part in path.split("."):
        if isinstance(record, dict):
            record = record.get(part)
        elif isinstance(record, list) and part.isdigit() and int(part) < len(record):
            record = record[int(part)]
        else:
            return None
    return record


class Declarative(Base):
    def __init__(self, spec: dict):
        self.spec = spec
        self.id = spec["id"]
        self.name = spec["name"]
        self.surfaces = frozenset({spec["surface"]} if spec.get("surface") else ())
        self.format = spec.get("format", "jsonl")
        self.pattern = spec.get("files", f"*.{self.format}")
        self.suffixes = ("",)  # every file, then `pattern`
        self.usage_available = "usage" in spec

    def default_paths(self, os_name: str) -> list[Path]:
        given = self.spec["paths"]
        if isinstance(given, dict):
            given = given.get(os_name, [])
        return [Path(os.path.expanduser(os.path.expandvars(path))) for path in given]

    def is_log(self, path: Path) -> bool:
        return fnmatch.fnmatch(path.name, self.pattern)

    def probe(self, path: Path) -> tuple[str | None, str | None]:
        found = first_records(path) if self.format == "jsonl" else list(self._records(path))[:50]
        if found and not any(parse_time(get(r, self.spec["time"])) for r in found):
            raise FormatError(f"{path.name}: no record has a time at {self.spec['time']!r}")
        return self.spec.get("surface"), None

    def _records(self, path: Path) -> Iterator[dict]:
        if self.format == "jsonl":
            records = files.Records(path)
            yield from records
            records.check()
            return
        data = files.read_json(path)
        found = get(data, self.spec.get("records")) if self.spec.get("records") else data
        if isinstance(found, dict):
            found = [found]
        if not isinstance(found, list):
            raise FormatError(f"{path.name}: no list of records")
        yield from (mapping(record) for record in found)

    def iter_sessions(self, place: Place, window: Window) -> Iterator[Session]:
        sessions: dict[str, Session] = {}
        seen: set[str] = set()
        for path in self._recent(place, window):
            self._read(path, window, sessions, seen)
        missing = {s.parent for s in sessions.values() if s.active and s.parent} - {
            s.id for s in sessions.values()}
        if missing:  # a parent in a file that has not changed, found by its name
            for root in place.paths:
                for path in files.walk(root, self.suffixes):
                    if self.is_log(path) and path.stem in missing:
                        self._read(path, window, sessions, seen)
        yield from (s for s in sessions.values() if s.active or s.id in {
            child.parent for child in sessions.values() if child.active})

    def _read(self, path: Path, window: Window, sessions: dict[str, Session],
              seen: set[str]) -> None:
        spec = self.spec
        names = spec.get("session", {})
        role_of = spec["role"]
        total = read = 0
        current = None
        for record in self._records(path):
            total += 1
            ident = names.get("id", "$file")
            found = None if ident == "$file" else get(record, ident)
            ident = str(found) if found else (current.id if current else path.stem)
            if current is None or current.id != ident:
                current = sessions.get(ident)
                if current is None:
                    current = sessions[ident] = Session(ident, self.id, spec.get("surface"))
            session = current
            title, cwd, parent = (get(record, names.get(key)) for key in ("title", "cwd",
                                                                          "parent"))
            if title:
                session.note_title(title)
            session.cwd = session.cwd or str(cwd or "")
            session.parent = session.parent or (str(parent) if parent else None)
            when = parse_time(get(record, spec["time"]))
            if when is None:
                continue
            read += 1
            if when >= window.end:
                continue
            role = str(get(record, role_of["field"]))
            text = text_of(get(record, spec["text"]))
            if role in role_of["user"]:
                session.note_first(text)
            if when not in window:
                continue
            if role in role_of["user"]:
                session.saw(when)
                session.say("user", text, when)
            elif role in role_of["assistant"]:
                session.saw(when)
                session.say("assistant", text, when)
            self._tool(session, record, when)
            self._usage(session, record, when, seen)
        if total and not read:
            raise FormatError(f"{path.name}: no record has a time at {spec['time']!r}")

    def _tool(self, session: Session, record: dict, when) -> None:
        tool = self.spec.get("tool")
        if not tool or str(get(record, tool["field"])) not in tool["is"]:
            return
        session.saw(when)
        name = str(get(record, tool.get("name")) or "")
        command, path = get(record, tool.get("command")), get(record, tool.get("path"))
        if command and ("shell" not in tool or name in tool["shell"]):
            session.ran(command)
        if path and ("edit" not in tool or name in tool["edit"]):
            session.edited(path)

    def _usage(self, session: Session, record: dict, when, seen: set[str]) -> None:
        usage = self.spec.get("usage")
        if not usage:
            return
        values = {key: number(get(record, usage.get(key)))
                  for key in ("input", "cached", "cache_write", "output")}
        if not any(values.values()):
            return
        once = get(record, usage.get("id"))
        if once:
            if str(once) in seen:
                return
            seen.add(str(once))
        if usage.get("input_includes_cached"):
            values["input"] = max(values["input"] - values["cached"] - values["cache_write"], 0)
        session.saw(when)
        session.used(get(record, usage.get("model")), Usage(**values))
