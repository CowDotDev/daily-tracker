"""Claude Code: the CLI, the IDE extensions and the desktop app's Code tab.

`~/.claude/projects/<folder>/<session>.jsonl`, with subagents in
`<session>/subagents/*.jsonl`. Every assistant line repeats its message's usage,
and a resumed session copies earlier lines, so both are counted once by id.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterator
from pathlib import Path

from .. import files
from ..adapter import (FormatError, Place, Session, Usage, Window, app_support, env_path, home,
                       parse_time)
from .base import Base, first_records, mapping, number, text_of

_EDITS = ("Edit", "Write", "MultiEdit", "NotebookEdit")
_SHELLS = ("Bash", "PowerShell")
_REMINDER = re.compile(r"<system-reminder[^>]*>.*?</system-reminder[^>]*>", re.DOTALL)
_COMMAND = re.compile(r"<command-name>(.*?)</command-name>.*?"
                      r"(?:<command-args>(.*?)</command-args>|$)", re.DOTALL)
_NOT_TYPED = re.compile(r"^\s*(?:<local-command-|<bash-(?:input|stdout|stderr)>|<task-notification>"
                        r"|\[Request interrupted|Caveat: )")
_TITLES = ("custom-title", "ai-title", "agent-name", "summary")


class ClaudeCode(Base):
    id = "claude-code"
    name = "Claude Code"
    surfaces = frozenset({"cli", "desktop", "ide"})

    def __init__(self):
        self._desktop: dict[str, str] | None = None

    def default_paths(self, os_name: str) -> list[Path]:
        return [env_path("CLAUDE_CONFIG_DIR", home() / ".claude")]

    def log_roots(self, root: Path) -> list[Path]:
        if files.usable(root / "projects"):
            return [root / "projects"]
        return [root] if root.name == "projects" else []

    def probe(self, path: Path) -> tuple[str | None, str | None]:
        found = first_records(path)
        if found and not any(isinstance(r.get("type"), str) for r in found):
            raise FormatError(f"{path.name}: lines have no type")
        surface = next((_surface(r.get("entrypoint")) for r in found if r.get("entrypoint")), None)
        version = next((r.get("version") for r in found if r.get("version")), None)
        return surface, version

    def iter_sessions(self, place: Place, window: Window) -> Iterator[Session]:
        titles = self._desktop_titles()
        seen_lines: set[str] = set()
        seen_messages: set[str] = set()
        found: set[str] = set()
        wanted: dict[str, Path] = {}
        for path in self._recent(place, window):
            session = self._read(path, window, titles, seen_lines, seen_messages)
            if not session.active:
                continue
            if session.parent:
                wanted[session.parent] = _parent_file(path)
            else:
                found.add(session.id)
            yield session
        for parent, path in sorted(wanted.items()):
            if parent not in found and files.usable(path):
                yield self._read(path, window, titles, set(), set())

    def _read(self, path: Path, window: Window, titles: dict[str, str], seen_lines: set[str],
              seen_messages: set[str]) -> Session:
        parts = path.parts
        parent = None
        if "subagents" in parts:
            parent = parts[len(parts) - 2 - parts[::-1].index("subagents")]
        session = Session(path.stem, self.id, parent=parent)
        usage: dict[str, tuple[str, Usage]] = {}
        named, past = {}, False
        good = bad = untyped = 0
        for line in files.lines(path):
            # After the window only a title can still matter: you may mark a session private.
            if past and b'-title"' not in line:
                continue
            if not line.strip():
                continue
            try:
                record = json.loads(line.removeprefix(b"\xef\xbb\xbf"))
                kind = record["type"]
            except (ValueError, TypeError, KeyError, RecursionError):
                bad += 1
                continue
            good += 1
            if kind in _TITLES:
                title = (record.get("customTitle") or record.get("aiTitle")
                         or record.get("agentName") or record.get("summary"))
                if title:
                    named[kind] = str(title)
                    if kind == "custom-title":
                        session.note_title(title)  # any earlier name of yours may have said it
                continue
            if kind == "relocated":
                session.cwd = record.get("relocatedCwd") or session.cwd
                continue
            if kind not in ("user", "assistant") or past:
                continue
            when = parse_time(record.get("timestamp"))
            message = record.get("message")
            if when is None or not isinstance(message, dict):
                untyped += 1
                continue
            if when >= window.end:
                past = True
                continue
            session.cwd = session.cwd or str(record.get("cwd") or "")
            session.surface = session.surface or _surface(record.get("entrypoint"))
            inside = when in window
            line_id = record.get("uuid")
            if line_id and inside:
                if line_id in seen_lines:
                    continue
                seen_lines.add(line_id)
            if kind == "user":
                self._yours(session, record, message, when, inside)
            elif inside:
                self._answer(session, record, message, when, usage, seen_messages)
        if bad > good or untyped > good / 2:
            raise FormatError(f"{path.name}: not the lines Claude Code writes")
        for model, one in usage.values():
            session.used(model, one)
        seen_messages.update(usage)
        if "custom-title" not in named:
            title = titles.get(session.id) or next(
                (named[k] for k in ("ai-title", "agent-name", "summary") if k in named), "")
            if title:
                session.note_title(title)
        return session

    def _yours(self, session: Session, record: dict, message: dict, when, inside: bool) -> None:
        if record.get("isMeta") or record.get("isCompactSummary"):
            return
        text = _typed(text_of(message.get("content"), "text"))
        if not text:
            return
        session.note_first(text)
        if inside:
            session.saw(when)
            # In a subagent's file the "user" is the agent that started it.
            if not session.parent:
                session.say("user", text, when)

    def _answer(self, session: Session, record: dict, message: dict, when,
                usage: dict, seen_messages: set[str]) -> None:
        model = message.get("model")
        if model == "<synthetic>" or record.get("isApiErrorMessage"):
            return
        session.saw(when)
        session.model(model)
        content = message.get("content")
        session.say("assistant", text_of(content, "text"), when)
        for block in content if isinstance(content, list) else []:
            if mapping(block).get("type") != "tool_use":
                continue
            given = mapping(block.get("input"))
            if block.get("name") in _EDITS:
                session.edited(given.get("file_path") or given.get("notebook_path"))
            elif block.get("name") in _SHELLS:
                session.ran(given.get("command"))
        raw = mapping(message.get("usage"))
        ident = str(message.get("id") or record.get("uuid") or "")
        if not raw or not ident or ident in seen_messages:
            return
        one = Usage(number(raw.get("input_tokens")), number(raw.get("cache_read_input_tokens")),
                    number(raw.get("cache_creation_input_tokens")),
                    number(raw.get("output_tokens")), long_write=number(
                        mapping(raw.get("cache_creation")).get("ephemeral_1h_input_tokens")))
        # The lines of one message repeat it, the last ones most completely.
        if ident not in usage or one.total >= usage[ident][1].total:
            usage[ident] = (model, one)

    def _desktop_titles(self) -> dict[str, str]:
        """Names the desktop app gave sessions. Optional: unreadable files are left out."""
        if self._desktop is None:
            self._desktop = {}
            import sys

            root = app_support(sys.platform) / "Claude" / "claude-code-sessions"
            for path in files.walk(root, (".json",)):
                try:
                    record = mapping(files.read_json(path))
                except (FormatError, OSError):
                    continue
                if record.get("cliSessionId") and record.get("title"):
                    self._desktop[str(record["cliSessionId"])] = str(record["title"])
        return self._desktop


def _parent_file(path: Path) -> Path:
    parts = path.parts
    index = len(parts) - 1 - parts[::-1].index("subagents")
    folder = Path(*parts[:index])
    return folder.with_name(folder.name + ".jsonl")


def _typed(text: str) -> str:
    """What you typed, without what the program adds around it."""
    text = _REMINDER.sub("", text).strip()
    command = _COMMAND.search(text)
    if command:
        return f"{command[1].strip()} {(command[2] or '').strip()}".strip()
    return "" if _NOT_TYPED.match(text) else text


def _surface(entrypoint) -> str | None:
    said = str(entrypoint or "").lower()
    if "desktop" in said:
        return "desktop"
    if any(word in said for word in ("vscode", "jetbrains", "ide")):
        return "ide"
    if "cli" in said:
        return "cli"
    return None
