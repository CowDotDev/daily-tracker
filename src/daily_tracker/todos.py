"""Open todos: every unchecked `- [ ]` of yours in the tracker's notes (plan §5.7).

Ticking one is the only change code ever makes to a line you wrote.
"""

from __future__ import annotations

import datetime as dt
import json
import re
from dataclasses import asdict, dataclass
from pathlib import Path

from . import capture_log, markdown, vault
from .ctx import Ctx
from .errors import DtError
from .platform import fs

_TODO = re.compile(r"^(?P<head>\s*(?:[-*+]|\d{1,9}[.)])[ \t]+\[) (?P<tail>\][ \t]+(?P<text>\S.*))$")
_LEADING_MENTIONS = re.compile(r"^(?:@[\w][\w.-]*[\s,:&]*)+")
_MENTION = re.compile(r"@[\w][\w.-]*")
_DUE = re.compile(r"📅[ \t]*(\d{4}-\d{2}-\d{2})")
_NOTE_DATE = re.compile(r"(\d{4}-\d{2}-\d{2})")


@dataclass
class Todo:
    number: int
    id: str
    text: str
    path: str
    line: int  # 1-based
    date: str | None
    due: str | None
    overdue: bool

    def as_json(self) -> dict:
        return asdict(self)


def is_mine(text: str, handles: list[str]) -> bool:
    """A todo that starts by naming other people is theirs."""
    leading = _LEADING_MENTIONS.match(text)
    if not leading:
        return True
    mine = {handle.casefold() for handle in handles}
    return any(m.rstrip(".").casefold() in mine for m in _MENTION.findall(leading.group()))


def _open_lines(lines: list[str]) -> list[tuple[int, re.Match]]:
    """(index, match) of each unchecked box outside code and frontmatter."""
    hidden = set(range(markdown.frontmatter_end(lines)))
    for first, last, _ in markdown.code_blocks(lines):
        hidden.update(range(first, last + 1))
    found = []
    for index, line in enumerate(lines):
        if index not in hidden:
            match = _TODO.match(line.rstrip("\r\n"))
            if match:
                found.append((index, match))
    return found


def _identify(path: str, text: str) -> str:
    return capture_log.entry_hash(f"{path}\0{text.rstrip()}")


def scan(ctx: Ctx) -> list[Todo]:
    """Overdue and dated first (by due date), then the rest, oldest note first."""
    handles = ctx.settings()["me.handles"]
    today = ctx.calendar().today().isoformat()
    todos = []
    for path in vault.note_files(ctx):
        try:
            text = vault.read(ctx, path)
        except (DtError, OSError):
            continue  # not text: nothing of ours to list
        if text is None:
            continue
        date = _NOTE_DATE.search(Path(path).name)
        for index, match in _open_lines(markdown.split_lines(text)):
            body = match["text"].rstrip()
            if not is_mine(body, handles):
                continue
            due = _DUE.search(body)
            due = due.group(1) if due else None
            todos.append(Todo(0, _identify(path, body), body, path, index + 1,
                              date.group(1) if date else None, due,
                              bool(due) and due < today))
    todos.sort(key=lambda t: (t.due or "9999", t.date or "9999", t.path, t.line))
    for number, todo in enumerate(todos, 1):
        todo.number = number
    return todos


def _listing(ctx: Ctx) -> Path:
    return ctx.state_dir / "todos.json"


def list_todos(ctx: Ctx) -> list[Todo]:
    """Scan, and remember the numbering so that `done 2` means what you saw."""
    todos = scan(ctx)
    data = [{"id": t.id, "path": t.path, "line": t.line} for t in todos]
    fs.atomic_write(_listing(ctx), json.dumps(data).encode("utf-8"))
    return todos


def _wanted(ctx: Ctx, ref: str) -> tuple[str, str, int]:
    """(id, path, last seen line) for a list number or an id."""
    if ref.isdigit() and len(ref) < 8:
        try:
            listed = json.loads(_listing(ctx).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            listed = [{"id": t.id, "path": t.path, "line": t.line} for t in scan(ctx)]
        if not 1 <= int(ref) <= len(listed):
            raise DtError("no_such_todo", f"there is no todo number {ref}; see `dt todo list`")
        entry = listed[int(ref) - 1]
        return entry["id"], entry["path"], entry["line"]
    for todo in scan(ctx):
        if todo.id == ref:
            return todo.id, todo.path, todo.line
    raise DtError("no_such_todo", f"no open todo with id {ref}; see `dt todo list`")


def done(ctx: Ctx, ref: str) -> dict:
    """Tick one box. The line is found by its contents, wherever it moved to."""
    wanted, path, seen = _wanted(ctx, ref)
    ticked: list[str] = []

    def tick(text: str, eol: str) -> str:
        lines = markdown.split_lines(text)
        matches = [(i, m) for i, m in _open_lines(lines)
                   if _identify(path, m["text"]) == wanted]
        if not matches:
            raise DtError("todo_changed",
                          "that todo changed or is already done; see `dt todo list`")
        index, match = min(matches, key=lambda item: abs(item[0] + 1 - seen))
        raw = lines[index]
        box = match.start("tail") - 1  # the space between the brackets
        lines[index] = raw[:box] + "x" + raw[box + 1:]
        ticked[:] = [match["text"].rstrip()]
        return "".join(lines)

    written = vault.edit(ctx, path, tick)
    return {"path": written.path, "text": ticked[0], "warnings": written.warnings}
