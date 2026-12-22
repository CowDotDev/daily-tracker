"""Codex: the CLI, the IDE extension and the desktop app write the same rollout files.

`~/.codex/sessions/YYYY/MM/DD/rollout-<time>-<id>.jsonl`, one object per line with
`timestamp`, `type` and `payload`. The first line is `session_meta`. Files get very
large, so they are streamed and left as soon as the window has passed.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterator
from pathlib import Path

from .. import files
from ..adapter import FormatError, Place, Session, Usage, Window, env_path, home, parse_time
from .base import Base, first_records, mapping, number, text_of

_ID = re.compile(r"([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})$", re.IGNORECASE)
_PATCHED = re.compile(r"^\*\*\* (?:Add|Update|Delete) File: (.+)$", re.MULTILINE)
# What Codex adds to the conversation in your name.
_INJECTED = re.compile(r"^\s*(?:<[a-z_ -]+>|# AGENTS\.md instructions)", re.IGNORECASE)
_SHELL_TOOLS = ("shell", "shell_command", "exec_command", "local_shell")


class Codex(Base):
    id = "codex"
    name = "Codex"
    surfaces = frozenset({"cli", "desktop", "ide"})

    def default_paths(self, os_name: str) -> list[Path]:
        return [env_path("CODEX_HOME", home() / ".codex")]

    def log_roots(self, root: Path) -> list[Path]:
        found = [root / name for name in ("sessions", "archived_sessions")]
        found = [folder for folder in found if files.usable(folder)]
        return found or ([root] if root.name in ("sessions", "archived_sessions") else [])

    def is_log(self, path: Path) -> bool:
        return path.name.startswith("rollout-")

    def probe(self, path: Path) -> tuple[str | None, str | None]:
        found = first_records(path, 1)
        if not found:
            return None, None
        meta = _meta(path, found[0])
        return _surface(meta.get("originator")), meta.get("cli_version")

    def iter_sessions(self, place: Place, window: Window) -> Iterator[Session]:
        titles = _titles(place)
        seen: set[str] = set()
        wanted: set[str] = set()
        for path in self._recent(place, window):
            session = self._read(path, window, titles)
            if session is None:
                continue
            if session.active:
                seen.add(session.id)
                if session.parent:
                    wanted.add(session.parent)
                yield session
        for parent in sorted(wanted - seen):
            for root in place.paths:
                found = next((p for folder in self.log_roots(root)
                              for p in files.walk(folder, self.suffixes)
                              if p.stem.endswith(parent)), None)
                session = found and self._read(found, window, titles)
                if session:
                    yield session
                    break

    def _read(self, path: Path, window: Window, titles: dict[str, str]) -> Session | None:
        records = files.Records(path)
        session = None
        model = None
        dated = undated = 0
        counted = False  # whether token_usage_record has been seen
        totals = [None, None]  # token_count's running total: before the window, at its end
        for record in records:
            if session is None:
                session = _session(path, record, titles)
                continue
            when = parse_time(record.get("timestamp"))
            if when is None:
                undated += 1
                continue
            dated += 1
            if when >= window.end:
                break
            inside = when in window
            kind = record.get("type")
            payload = mapping(record.get("payload"))
            if kind == "turn_context":
                model = (payload.get("model") or mapping(mapping(payload.get(
                    "collaboration_mode")).get("settings")).get("model") or model)
                session.cwd = payload.get("cwd") or session.cwd
            elif kind == "response_item" and payload.get("type") == "message":
                role = payload.get("role")
                text = text_of(payload.get("content"))
                if role == "user" and not _INJECTED.match(text):
                    session.note_first(text)
                    if inside:
                        session.saw(when)
                        session.say("user", text, when)
                elif role == "assistant" and inside:
                    session.saw(when)
                    session.model(model)
                    session.say("assistant", text, when)
            elif not inside:
                if kind == "event_msg" and payload.get("type") == "token_count":
                    totals[0] = _running(payload) or totals[0]
                continue
            elif kind == "response_item":
                session.saw(when)
                _tool(session, payload)
            elif kind == "event_msg":
                session.saw(when)
                event = payload.get("type")
                if event == "item_completed":
                    _item(session, mapping(payload.get("item")))
                elif event == "task_complete":
                    session.say("assistant", str(payload.get("last_agent_message") or ""), when)
                elif event == "token_count":
                    totals[1] = _running(payload) or totals[1]
            elif kind == "token_usage_record":
                session.saw(when)
                counted = True
                session.used(model, _usage(mapping(payload.get("usage"))))
        records.check()
        if session is None:
            return None
        if undated > dated:
            raise FormatError(f"{path.name}: lines have no timestamp")
        if not counted and totals[1]:
            # Older versions record only a running total: take what the window added.
            before = totals[0] or {}
            added = {key: number(value - before.get(key, 0))
                     for key, value in totals[1].items() if isinstance(value, int)}
            session.used(model, _usage(added))
        return session


def _meta(path: Path, record: dict) -> dict:
    payload = mapping(record.get("payload"))
    if record.get("type") != "session_meta" or not (payload.get("id")
                                                    or payload.get("session_id")):
        raise FormatError(f"{path.name}: the first line is not session_meta")
    return payload


def _surface(originator) -> str | None:
    said = str(originator or "").lower()
    if any(word in said for word in ("vscode", "jetbrains", "xcode", "cursor", "_ide")):
        return "ide"
    if "desktop" in said or "app" in said:
        return "desktop"
    if any(word in said for word in ("tui", "cli", "exec")):
        return "cli"
    return None


def _session(path: Path, record: dict, titles: dict[str, str]) -> Session:
    meta = _meta(path, record)
    named = _ID.search(path.stem)
    ident = str(meta.get("id") or (named and named[1]) or meta.get("session_id"))
    parent = meta.get("parent_thread_id")
    source = meta.get("source")
    if not parent and isinstance(source, dict) and "subagent" in source:
        # A subagent with no parent named: its session id is the parent's.
        parent = meta.get("session_id") if meta.get("session_id") != ident else "unknown"
    session = Session(ident, "codex", _surface(meta.get("originator")),
                      cwd=str(meta.get("cwd") or ""), parent=str(parent) if parent else None)
    if ident in titles:
        session.note_title(titles[ident])
    return session


def _titles(place: Place) -> dict[str, str]:
    """Thread names, where Codex keeps an index of them."""
    found = {}
    for root in place.paths:
        index = root / "session_index.jsonl"
        if files.usable(index):
            for record in files.Records(index):
                if record.get("id") and record.get("thread_name"):
                    found[str(record["id"])] = str(record["thread_name"])
    return found


def _tool(session: Session, payload: dict) -> None:
    kind, name = payload.get("type"), str(payload.get("name") or "")
    if kind == "custom_tool_call":
        for path in _PATCHED.findall(str(payload.get("input") or "")):
            session.edited(path.strip())
    elif kind == "function_call":
        try:
            arguments = json.loads(payload.get("arguments") or "{}")
        except (ValueError, TypeError):
            return
        arguments = mapping(arguments)
        command = arguments.get("command") or arguments.get("cmd")
        if name == "apply_patch":
            for path in _PATCHED.findall(str(arguments.get("input") or arguments.get("patch"))):
                session.edited(path.strip())
        elif name in _SHELL_TOOLS and command:
            session.ran(command)


def _item(session: Session, item: dict) -> None:
    if item.get("command"):
        session.ran(item["command"])
    changes = item.get("changes")
    if isinstance(changes, dict):
        for path in changes:
            session.edited(path)
    elif isinstance(changes, list):
        for change in changes:
            session.edited(mapping(change).get("path"))


def _running(payload: dict) -> dict | None:
    return mapping(mapping(payload.get("info")).get("total_token_usage")) or None


def _usage(raw: dict) -> Usage:
    # input_tokens counts the cached ones too; output_tokens counts the reasoning.
    cached = number(raw.get("cached_input_tokens"))
    written = number(raw.get("cache_write_input_tokens"))
    return Usage(max(number(raw.get("input_tokens")) - cached - written, 0), cached, written,
                 number(raw.get("output_tokens")))
