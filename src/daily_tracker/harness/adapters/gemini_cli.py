"""Gemini CLI. Built from its source; no real log has been read yet.

`~/.gemini/tmp/<project>/chats/session-*.jsonl` is a header line, then messages
and the updates to them (`$set`, `$patch`, `$rewindTo`). Older versions wrote one
JSON object per session (`.json`). Subagents sit in `chats/<parent id>/`.
`.project_root` in the project folder, or `projects.json`, says where it ran.
"""

from __future__ import annotations

import hashlib
import os
import re
from collections.abc import Iterator
from pathlib import Path

from .. import files
from ..adapter import FormatError, Place, Session, Usage, Window, clip, home, parse_time
from .base import Base, first_records, mapping, number, text_of

_INJECTED = re.compile(r"^\s*(?:<session_context>|<environment_context>|This is the Gemini CLI\.)")
_EDITS = ("write_file", "replace", "edit")
_SHELLS = ("run_shell_command",)
_KEEP = 2000  # characters of one message held while its updates are read


class GeminiCli(Base):
    id = "gemini-cli"
    name = "Gemini CLI"
    surfaces = frozenset({"cli"})
    suffixes = (".jsonl", ".json")

    def default_paths(self, os_name: str) -> list[Path]:
        base = os.environ.get("GEMINI_CLI_HOME")
        return [(Path(base).expanduser() if base else home()) / ".gemini"]

    def log_roots(self, root: Path) -> list[Path]:
        return [root / "tmp"] if files.usable(root / "tmp") else []

    def is_log(self, path: Path) -> bool:
        parts = path.parts
        if "chats" not in parts[-3:-1]:
            return False
        if path.parent.name == "chats":
            if not path.name.startswith("session-"):
                return False
            # A resumed old session goes on in a .jsonl of the same name.
            return path.suffix == ".jsonl" or not path.with_suffix(".jsonl").exists()
        return True

    def probe(self, path: Path) -> tuple[str | None, str | None]:
        if path.suffix == ".json":
            if "messages" not in mapping(files.read_json(path)):
                raise FormatError(f"{path.name}: not a Gemini CLI session")
        else:
            found = first_records(path, 1)
            if found and "sessionId" not in found[0]:
                raise FormatError(f"{path.name}: the first line is not a session header")
        return "cli", None

    def iter_sessions(self, place: Place, window: Window) -> Iterator[Session]:
        folders = _Folders(place)
        found: set[str] = set()
        wanted: dict[str, Path] = {}
        for path in self._recent(place, window):
            session = self._read(path, window, folders)
            if not session.active:
                continue
            if session.parent:
                wanted[session.parent] = path.parent.parent
            else:
                found.add(session.id)
            yield session
        for parent, chats in sorted(wanted.items()):
            if parent in found:
                continue
            for path in sorted(chats.glob(f"session-*{parent[:8]}.json*")):
                if self.is_log(path):
                    session = self._read(path, window, folders)
                    if session.id == parent:
                        yield session
                        break

    def _read(self, path: Path, window: Window, folders: _Folders) -> Session:
        subagent = path.parent.name != "chats"
        session = Session(path.stem, self.id, "cli",
                          parent=path.parent.name if subagent else None)
        messages: dict[str, dict] = {}  # by id, in the order first seen
        spent: dict[str, tuple[str | None, Usage, object]] = {}
        header: dict = {}
        title = ""
        for record in _records(path):
            if "$rewindTo" in record:
                ids = list(messages)
                if record["$rewindTo"] in ids:
                    for ident in ids[ids.index(record["$rewindTo"]):]:
                        del messages[ident]
            elif "$patch" in record:
                patch = mapping(record["$patch"])
                for update in patch.get("updates") or []:
                    update = mapping(update)
                    if update.get("id") in messages and "content" in update:
                        messages[update["id"]]["text"] = text_of(update["content"])[:_KEEP]
                for ident in patch.get("removeIds") or []:
                    messages.pop(ident, None)
            elif "$set" in record:
                title = mapping(record["$set"]).get("summary") or title
            elif isinstance(record.get("id"), str):
                _keep(record, messages, spent)
            elif "sessionId" in record:
                header = record
                title = record.get("summary") or title
        if not header:
            raise FormatError(f"{path.name}: no session header")
        session.id = str(header["sessionId"])
        session.cwd = folders.cwd(path, header.get("projectHash"))
        if title:
            session.note_title(title)
        dated = 0
        for message in messages.values():
            when = parse_time(message["when"])
            if when is None:
                continue
            dated += 1
            if message["role"] == "user":
                session.note_first(message["text"])
            if when not in window:
                continue
            session.saw(when)
            if message["role"] == "user" and not subagent:
                session.say("user", message["text"], when)
            elif message["role"] == "assistant":
                session.say("assistant", message["text"], when)
                for name, args in message["tools"]:
                    if name in _SHELLS:
                        session.ran(args.get("command"))
                    elif name in _EDITS:
                        session.edited(args.get("file_path") or args.get("path"))
        if messages and not dated:
            raise FormatError(f"{path.name}: messages have no timestamp")
        for model, usage, stamp in spent.values():
            # Rewound messages were still paid for.
            if parse_time(stamp) in window:
                session.saw(parse_time(stamp))
                session.used(model, usage)
        return session


def _records(path: Path) -> Iterator[dict]:
    if path.suffix == ".json":
        data = mapping(files.read_json(path))
        if "sessionId" not in data or not isinstance(data.get("messages"), list):
            raise FormatError(f"{path.name}: not a Gemini CLI session")
        yield {key: value for key, value in data.items() if key != "messages"}
        yield from (mapping(message) for message in data["messages"])
        return
    records = files.Records(path)
    yield from records
    records.check()


def _keep(record: dict, messages: dict, spent: dict) -> None:
    """One message, cut down to what the summary needs."""
    ident, kind = record["id"], record.get("type")
    if kind not in ("user", "gemini"):
        return
    text = text_of(record.get("displayContent") or record.get("content"))
    if kind == "user" and _INJECTED.match(text):
        return
    tools = []
    for call in record.get("toolCalls") or []:
        call = mapping(call)
        args = mapping(call.get("args"))
        tools.append((str(call.get("name") or ""),
                      {key: clip(args[key], 300) for key in ("command", "file_path", "path")
                       if isinstance(args.get(key), str)}))
    before = messages.get(ident)
    messages[ident] = {"role": "user" if kind == "user" else "assistant", "text": text[:_KEEP],
                       "when": record.get("timestamp"),
                       "tools": tools or (before["tools"] if before else [])}
    tokens = mapping(record.get("tokens"))
    if tokens:
        # input counts the cached ones too; thoughts are billed as output.
        cached = number(tokens.get("cached"))
        spent[ident] = (record.get("model"), Usage(
            max(number(tokens.get("input")) - cached, 0) + number(tokens.get("tool")), cached, 0,
            number(tokens.get("output")) + number(tokens.get("thoughts"))),
            record.get("timestamp"))


class _Folders:
    """Which working folder a project folder under `tmp` stands for."""

    def __init__(self, place: Place):
        self.roots: dict[str, str] = {}  # slug or hash -> path
        for root in place.paths:
            index = root / "projects.json"
            if not files.usable(index):
                continue
            try:
                projects = mapping(mapping(files.read_json(index)).get("projects"))
            except (FormatError, OSError):
                continue
            for folder, slug in projects.items():
                self.roots[str(slug)] = str(folder)
                self.roots[hashlib.sha256(str(folder).encode("utf-8")).hexdigest()] = str(folder)

    def cwd(self, path: Path, project_hash) -> str:
        chats = path.parent if path.parent.name == "chats" else path.parent.parent
        project = chats.parent
        marker = files.read_text(project / ".project_root").strip()
        return marker or self.roots.get(project.name) or self.roots.get(str(project_hash), "")
