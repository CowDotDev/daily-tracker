"""OpenCode: the TUI, the CLI, the desktop app and the web are clients of one service.

Its store is `opencode.db` (SQLite, opened read-only) under its data folder; older
versions kept JSON files under `storage/`. Both are read. From 2.6 the parts of an
answer (its text and tool calls) are rows of `session_part`, not inside the message.
"""

from __future__ import annotations

import contextlib
import json
import os
import sqlite3
from collections.abc import Iterator
from pathlib import Path

from .. import files
from ..adapter import (Detection, FormatError, Place, Session, Usage, Window, env_path, home,
                       parse_time)
from .base import Base, mapping, number, patched, text_of

DB = "opencode.db"
_SHELLS = ("bash", "shell")
_EDITS = ("edit", "write", "patch", "apply_patch", "multiedit")
_SESSION_PARTS = "SELECT data FROM session_part WHERE message_id = ? ORDER BY ordinal"


class OpenCode(Base):
    id = "opencode"
    name = "OpenCode"
    surfaces = frozenset({"cli", "desktop"})

    def default_paths(self, os_name: str) -> list[Path]:
        if os.environ.get("OPENCODE_DATA_DIR"):
            return [Path(os.environ["OPENCODE_DATA_DIR"]).expanduser()]
        found = [env_path("XDG_DATA_HOME", home() / ".local" / "share") / "opencode"]
        if os_name == "win32" and os.environ.get("LOCALAPPDATA"):
            found.append(Path(os.environ["LOCALAPPDATA"]) / "opencode")
        return found

    def detect(self, place: Place) -> Detection:
        paths = [str(p) for p in place.paths]
        latest, problem, version, present = None, None, None, False
        for root in place.paths:
            if files.usable(root / DB):
                present = True
                try:
                    with _database(root / DB) as db:
                        layout = _layout(db)
                        row = db.execute(layout.latest).fetchone()
                        if row and row[0]:
                            latest = max(filter(None, (latest, parse_time(row[0]))))
                            version = row[1]
                except (sqlite3.Error, FormatError) as error:
                    problem = str(error)
            elif files.usable(root / "storage" / "session"):
                present = True
                found = files.newest(root / "storage" / "message", (".json",))
                if found:
                    latest = max(filter(None, (latest, parse_time(found[1]))))
        return Detection(present, paths, latest, version=version, problem=problem)

    def iter_sessions(self, place: Place, window: Window) -> Iterator[Session]:
        for root in place.paths:
            if files.usable(root / DB):
                # Recent writes may still be in the write-ahead log beside it.
                if not any(files.usable(p) and window.may_hold(p)
                           for p in (root / DB, root / f"{DB}-wal")):
                    continue
                try:
                    with _database(root / DB) as db:
                        yield from self._from_database(db, window)
                except sqlite3.Error as error:
                    raise FormatError(f"{DB}: {error}") from None
            elif files.usable(root / "storage" / "session"):
                yield from self._from_files(root / "storage", window)

    # --- the database ----------------------------------------------------------------

    def _from_database(self, db: sqlite3.Connection, window: Window) -> Iterator[Session]:
        layout = _layout(db)
        newest = db.execute(f"SELECT max(time_updated) FROM {layout.sessions}").fetchone()[0]
        unit = 1000 if (newest or 0) > 1e11 else 1
        since, until = int(window.start.timestamp() * unit), int(window.end.timestamp() * unit)
        rows = db.execute(f"{layout.select} WHERE time_updated >= ?", (since,)).fetchall()
        found: set[str] = set()
        wanted: set[str] = set()
        for row in rows:
            session = self._row(db, layout, row, since, until, window)
            if session.active:
                found.add(session.id)
                if session.parent:
                    wanted.add(session.parent)
                yield session
        for parent in sorted(wanted - found):
            row = db.execute(f"{layout.select} WHERE id = ?", (parent,)).fetchone()
            if row:
                yield self._row(db, layout, row, since, until, window)

    def _row(self, db, layout: _Layout, row, since: int, until: int, window: Window) -> Session:
        ident, parent, directory, title = row
        session = Session(str(ident), self.id, parent=parent, cwd=str(directory or ""))
        if title:
            session.note_title(title)
        for (data,) in db.execute(layout.first, (ident,)):
            session.note_first(layout.text(db, data))
        seen = bad = 0
        for message_id, kind, created, data in db.execute(layout.messages, (ident, since, until)):
            try:
                record = json.loads(data)
                role = kind or record["role"]
            except (ValueError, TypeError, KeyError):
                bad += 1
                continue
            seen += 1
            parts = layout.parts(db, message_id, record)
            _message(session, role, record, parts, parse_time(created), window)
        if bad > seen:
            raise FormatError(f"{DB}: messages are not what OpenCode writes")
        return session

    # --- the older files -------------------------------------------------------------

    def _from_files(self, storage: Path, window: Window) -> Iterator[Session]:
        known: dict[str, dict] = {}
        for path in files.walk(storage / "session", (".json",)):
            record = mapping(files.read_json(path))
            if not record.get("id"):
                raise FormatError(f"{path.name}: not an OpenCode session")
            known[str(record["id"])] = record
        active = [ident for ident, record in known.items()
                  if (parse_time(mapping(record.get("time")).get("updated")) or window.start)
                  >= window.start]
        wanted: set[str] = set()
        done: set[str] = set()
        for ident in sorted(active):
            session = self._file_session(storage, known[ident], window)
            if session.active:
                done.add(ident)
                if session.parent:
                    wanted.add(session.parent)
                yield session
        for parent in sorted(wanted - done):
            if parent in known:
                yield self._file_session(storage, known[parent], window)

    def _file_session(self, storage: Path, record: dict, window: Window) -> Session:
        ident = str(record["id"])
        session = Session(ident, self.id, parent=record.get("parentID"),
                          cwd=str(record.get("directory") or ""))
        if record.get("title"):
            session.note_title(record["title"])
        messages = []
        for path in files.walk(storage / "message" / ident, (".json",)):
            message = mapping(files.read_json(path))
            when = parse_time(mapping(message.get("time")).get("created"))
            if when is None or not message.get("role"):
                raise FormatError(f"{path.name}: not an OpenCode message")
            messages.append((when, str(message.get("id") or path.stem), message))
        for when, message_id, message in sorted(messages, key=lambda m: (m[0], m[1])):
            needed = when in window or (message["role"] == "user" and not session.first_message)
            if not needed or when >= window.end and session.first_message:
                continue
            parts = [mapping(files.read_json(p)) for p in
                     sorted(files.walk(storage / "part" / message_id, (".json",)))]
            if message["role"] == "user":
                session.note_first(text_of(parts, "text"))
            _message(session, message["role"], message, parts, when, window)
        return session


def _message(session: Session, role: str, record: dict, parts: list, when, window: Window) -> None:
    if when not in window or role not in ("user", "assistant"):
        return
    session.saw(when)
    if role == "user":
        session.say("user", record.get("text") or text_of(parts, "text"), when)
        return
    model = record.get("model")
    model = mapping(model).get("id") or record.get("modelID") or (
        model if isinstance(model, str) else None)
    session.model(model)
    content = record.get("content") or parts
    session.say("assistant", text_of(content, "text"), when)
    for part in content if isinstance(content, list) else []:
        part = mapping(part)
        if part.get("type") != "tool":
            continue
        name = str(part.get("name") or part.get("tool") or "").lower()
        given = mapping(mapping(part.get("state")).get("input"))
        if name in _SHELLS:
            session.ran(given.get("command"))
        elif name in _EDITS:
            for path in patched(given.get("patchText")) or [
                    given.get("filePath") or given.get("path") or given.get("file_path")]:
                session.edited(path)
    tokens = mapping(record.get("tokens"))
    cache = mapping(tokens.get("cache"))
    cost = record.get("cost")
    session.used(model, Usage(
        number(tokens.get("input")), number(cache.get("read")), number(cache.get("write")),
        number(tokens.get("output")) + number(tokens.get("reasoning")),
        cost if isinstance(cost, (int, float)) and cost > 0 else None))


# --- layouts of the database ---------------------------------------------------------


class _Layout:
    """The queries for one version of the schema."""

    def __init__(self, sessions: str, messages: str, kind: str, *, separate_parts: bool,
                 session_parts: bool):
        self.sessions = sessions
        self.separate_parts = separate_parts
        self.session_parts = session_parts
        self.select = f"SELECT id, parent_id, directory, title FROM {sessions}"
        self.latest = (f"SELECT time_updated, version FROM {sessions} "
                       "ORDER BY time_updated DESC LIMIT 1")
        self.messages = (f"SELECT id, {kind}, time_created, data FROM {messages} "
                         "WHERE session_id = ? AND time_created >= ? AND time_created < ? "
                         "ORDER BY time_created, id")
        user = (f"{kind} = 'user'" if kind != "NULL"
                else "json_extract(data, '$.role') = 'user'")
        self.first = (f"SELECT {'id' if separate_parts else 'data'} FROM {messages} "
                      f"WHERE session_id = ? AND {user} ORDER BY time_created, id LIMIT 1")

    def parts(self, db, message_id: str, record: dict) -> list:
        if self.separate_parts:
            query = "SELECT data FROM part WHERE message_id = ? ORDER BY id"
        elif self.session_parts and not record.get("content"):
            query = _SESSION_PARTS
        else:
            return []
        found = []
        for (data,) in db.execute(query, (message_id,)):
            with contextlib.suppress(ValueError, TypeError):
                found.append(json.loads(data))
        return found

    def text(self, db, value: str) -> str:
        """The text of a user message, given what `first` selected."""
        if self.separate_parts:
            return text_of(self.parts(db, value, {}), "text")
        try:
            record = mapping(json.loads(value))
        except (ValueError, TypeError):
            return ""
        return str(record.get("text") or text_of(record.get("content"), "text"))


def _layout(db: sqlite3.Connection) -> _Layout:
    tables = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    for layout, needed in (
            (("session_v2", "session_message", "type", False), {"session_v2", "session_message"}),
            (("session", "message", "NULL", True), {"session", "message", "part"})):
        if needed <= tables:
            name, messages, kind, separate = layout
            found = _Layout(name, messages, kind, separate_parts=separate,
                            session_parts=not separate and "session_part" in tables)
            try:  # the columns we rely on must still be there
                db.execute(f"{found.select} LIMIT 0")
                db.execute(found.messages, ("", 0, 0))
                db.execute(found.latest)
                if found.session_parts:
                    db.execute(_SESSION_PARTS, ("",))
            except sqlite3.Error as error:
                raise FormatError(f"{DB}: {error}") from None
            return found
    raise FormatError(f"{DB}: no session tables dt knows")


@contextlib.contextmanager
def _database(path: Path):
    db = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True, timeout=5)
    try:
        yield db
    finally:
        db.close()
