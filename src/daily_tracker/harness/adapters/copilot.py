"""GitHub Copilot: the CLI, the Copilot app and the agent in VS Code.

`~/.copilot/session-state/<id>/` holds `workspace.yaml` and `events.jsonl`, one
event per line with `type`, `timestamp` and `data`. dt's own calls run in a
`COPILOT_HOME` of their own and are never here.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

from ... import yamlio
from ...costs import USD_PER_NANO_AIU
from ...errors import DtError
from .. import files
from ..adapter import FormatError, Place, Session, Usage, Window, env_path, home, parse_time
from .base import Base, first_records, mapping, number, patched, text_of

_SHELLS = ("bash", "shell", "powershell")
_EDITS = ("edit", "create", "write", "str_replace_editor", "apply_patch")
_KINDS = {"input": "input", "cache_read": "cached", "cache_write": "cache_write",
          "output": "output"}


class Copilot(Base):
    id = "copilot"
    name = "Copilot"
    surfaces = frozenset({"cli", "desktop", "ide"})

    def default_paths(self, os_name: str) -> list[Path]:
        return [env_path("COPILOT_HOME", home() / ".copilot")]

    def log_roots(self, root: Path) -> list[Path]:
        if files.usable(root / "session-state"):
            return [root / "session-state"]
        return [root] if root.name == "session-state" else []

    def probe(self, path: Path) -> tuple[str | None, str | None]:
        found = first_records(path)
        if found and not any(isinstance(r.get("type"), str) and "data" in r for r in found):
            raise FormatError(f"{path.name}: not the events Copilot writes")
        start = next((mapping(r.get("data")) for r in found
                      if r.get("type") == "session.start"), {})
        return _surface(_workspace(path).get("client_name")), start.get("copilotVersion")

    def iter_sessions(self, place: Place, window: Window) -> Iterator[Session]:
        for path in self._recent(place, window):
            session = self._read(path, window)
            if session.active:
                yield session

    def _read(self, path: Path, window: Window) -> Session:
        workspace = _workspace(path)
        ident = str(workspace.get("id")
                    or (path.parent.name if path.name == "events.jsonl" else path.stem))
        session = Session(ident, self.id, _surface(workspace.get("client_name")),
                          cwd=str(workspace.get("cwd") or ""))
        if workspace.get("name") or workspace.get("summary"):
            session.note_title(workspace.get("name") or workspace.get("summary"))
        records = files.Records(path)
        model, dated, undated = None, 0, 0
        spoken: list[tuple[str | None, int]] = []  # output tokens, when nothing better is kept
        counted = False
        for record in records:
            kind, data = record.get("type"), mapping(record.get("data"))
            when = parse_time(record.get("timestamp"))
            if when is None or not isinstance(kind, str):
                undated += 1
                continue
            dated += 1
            if when >= window.end:
                break
            inside = when in window
            if kind == "session.start":
                session.cwd = session.cwd or str(mapping(data.get("context")).get("cwd") or "")
                model = data.get("selectedModel") or model
            elif kind == "session.model_change":
                model = data.get("newModel") or model
            elif kind == "user.message":
                text = text_of(data.get("content"))
                session.note_first(text)
                if inside:
                    session.saw(when)
                    session.say("user", text, when)
            elif not inside:
                continue
            elif kind == "assistant.message":
                session.saw(when)
                model = data.get("model") or model
                session.model(model)
                session.say("assistant", text_of(data.get("content")), when)
                spoken.append((model, number(data.get("outputTokens"))))
            elif kind == "tool.execution_start":
                session.saw(when)
                _tool(session, data)
            elif kind == "session.usage_record":
                session.saw(when)
                counted = True
                raw = mapping(data.get("usage"))
                session.used(raw.get("model") or data.get("model") or model, _usage(raw))
        records.check()
        if undated > dated:
            raise FormatError(f"{path.name}: not the events Copilot writes")
        if not counted:
            for name, output in spoken:
                session.used(name, Usage(output=output))
        return session


def _workspace(events: Path) -> dict:
    if events.name != "events.jsonl":
        return {}
    text = files.read_text(events.with_name("workspace.yaml"))
    if not text:
        return {}
    try:
        return mapping(yamlio.load(text))
    except DtError:
        return {}


def _surface(client) -> str | None:
    said = str(client or "").lower()
    if any(word in said for word in ("vscode", "jetbrains", "xcode")):
        return "ide"
    if "cli" in said:
        return "cli"
    if any(word in said for word in ("app", "desktop", "autopilot")):
        return "desktop"
    return None


def _tool(session: Session, data: dict) -> None:
    name = str(data.get("toolName") or "").lower()
    raw = data.get("arguments")
    given = mapping(raw)
    if name in _SHELLS:
        session.ran(given.get("command"))
    elif name in _EDITS:
        # apply_patch is given the patch itself, not a path.
        patch = raw if isinstance(raw, str) else given.get("input") or given.get("patch")
        for path in patched(patch) or [given.get("path") or given.get("file_path")]:
            session.edited(path)


def _usage(raw: dict) -> Usage:
    detail = mapping(raw.get("copilotUsage"))
    cached = number(raw.get("cacheReadTokens"))
    written = number(raw.get("cacheWriteTokens"))
    output = number(raw.get("outputTokens"))
    if "inputTokens" in raw:  # counts the cached ones too
        fresh = max(number(raw.get("inputTokens")) - cached - written, 0)
    else:
        found = dict.fromkeys(_KINDS.values(), 0)
        for entry in detail.get("tokenDetails") or []:
            entry = mapping(entry)
            kind = _KINDS.get(str(entry.get("tokenType")))
            if kind:
                found[kind] += number(entry.get("tokenCount"))
        fresh = found["input"]
        cached, written = cached or found["cached"], written or found["cache_write"]
        output = output or found["output"]
    nano = detail.get("totalNanoAiu")
    usd = nano * USD_PER_NANO_AIU if isinstance(nano, (int, float)) and nano > 0 else None
    return Usage(fresh, cached, written, output, usd)
