"""Google Antigravity: the desktop app, the IDE and the CLI. Only the CLI's logs have been seen.

Under `~/.gemini/antigravity`, `antigravity-ide` and `antigravity-cli`,
`brain/<conversation>/.system_generated/logs/` holds the transcript: one object per
line with `step_index`, `type`, `created_at` and, for the agent's own steps, its
words, tool calls and token counts. `brain/<conversation>/*.md` are its task, plan
and walkthrough, `annotations/<conversation>.pbtxt` holds the title, and
`history.jsonl` says where you were working. The conversation databases are not read.
"""

from __future__ import annotations

import contextlib
import json
import re
from collections.abc import Iterator
from pathlib import Path

from .. import files
from ..adapter import (Detection, FormatError, Place, Session, Usage, Window, home,
                       marked_private, parse_time)
from .base import Base, first_records, mapping, number

_FOLDERS = {"antigravity": "desktop", "antigravity-ide": "ide", "antigravity-cli": "cli"}
_TITLE = re.compile(r'(?m)^\s*title\s*:\s*"((?:[^"\\\n]|\\.)*)"')
# The walkthrough says what was done, so it goes first.
_ARTIFACTS = ("walkthrough.md", "implementation_plan.md", "task.md")
# What you typed, among what Antigravity sends along with it.
_REQUEST = re.compile(r"<USER_REQUEST>(.*?)(?:</USER_REQUEST>|\Z)", re.DOTALL)
_EDITS = ("write_file", "write_to_file", "replace_file_content", "multi_replace_file_content")


class Antigravity(Base):
    id = "antigravity"
    name = "Antigravity"
    surfaces = frozenset({"cli", "desktop", "ide"})

    def default_paths(self, os_name: str) -> list[Path]:
        return [home() / ".gemini" / name for name in _FOLDERS]

    def detect(self, place: Place) -> Detection:
        latest, surfaces, problem, present = None, [], None, False
        for root in place.paths:
            if not files.usable(root):
                continue
            history = root / "history.jsonl"
            found = [newest[1] for folder, suffixes in (("brain", (".md", ".jsonl")),
                                                        ("conversations", (".pb", ".db")),
                                                        ("annotations", (".pbtxt",)))
                     if (newest := files.newest(root / folder, suffixes))]
            try:
                if files.usable(history):
                    found.append(history.stat().st_mtime)
                    _check_history(history, first_records(history))
                _check_transcript(root / "brain")
            except (FormatError, OSError) as error:
                problem = str(error)
            if not found:
                continue
            present = True
            when = parse_time(max(found))
            latest = when if latest is None else max(latest, when)
            surfaces.append(_FOLDERS.get(root.name, "desktop"))
        return Detection(present, [str(p) for p in place.paths], latest, surfaces,
                         problem=problem)

    def iter_sessions(self, place: Place, window: Window) -> Iterator[Session]:
        for root in place.paths:
            if files.usable(root):
                yield from self._folder(root, window)

    def _folder(self, root: Path, window: Window) -> Iterator[Session]:
        surface = _FOLDERS.get(root.name, "desktop")
        sessions: dict[str, Session] = {}

        def session(ident: str) -> Session:
            if ident not in sessions:
                sessions[ident] = Session(ident, self.id, surface)
            return sessions[ident]

        brain = root / "brain"
        transcribed = set()
        for ident in sorted({p.relative_to(brain).parts[0]
                             for p in files.walk(brain, (".jsonl",), window)}):
            logs = _transcript(brain / ident)
            if logs:
                _read(session(ident), logs, window)
                transcribed.add(ident)
        self._history(root, window, session, transcribed)
        for path in files.walk(brain, (".md",), window):
            parts = path.relative_to(brain).parts
            if len(parts) != 2:  # only what sits directly in a conversation's folder
                continue
            when = parse_time(path.stat().st_mtime)
            if when in window:
                session(parts[0]).saw(when)
        for ident, found in sessions.items():
            if not found.active:
                continue
            note = files.read_text(root / "annotations" / f"{ident}.pbtxt")
            title = _TITLE.search(note)
            if title:
                found.note_title(title[1].replace('\\"', '"').replace("\\\\", "\\"))
            folder = brain / ident
            names = sorted(files.walk(folder, (".md",), window),
                           key=lambda p: (_ARTIFACTS.index(p.name) if p.name in _ARTIFACTS
                                          else len(_ARTIFACTS), p.name))
            for path in names:
                if path.parent == folder:
                    text = files.read_text(path)
                    # With no first message, these are all there is to mark a session with.
                    found.private |= not found.first_message and marked_private(text)
                    found.add_artifact(text)
            yield found

    def _history(self, root: Path, window: Window, session, transcribed: set[str]) -> None:
        """Where each conversation was, and what you asked in one with no transcript."""
        history = root / "history.jsonl"
        if not files.usable(history):
            return
        fresh = window.may_hold(history)
        if not fresh and not transcribed:
            return
        records = files.Records(history)
        unclaimed: dict[str, list] = {}  # a first prompt may come with no conversation
        checked = []
        for record in records:
            if len(checked) < 20:
                checked.append(record)
            when = parse_time(record.get("timestamp"))
            text = record.get("display")
            if when is None or not isinstance(text, str):
                continue
            workspace = str(record.get("workspace") or "")
            ident = str(record.get("conversationId") or "")
            if ident in transcribed:  # the transcript has what was said
                found = session(ident)
                found.cwd = found.cwd or workspace
                unclaimed.pop(workspace, None)
                continue
            if not fresh or record.get("type") == "slash_command":
                continue
            if not ident:
                unclaimed.setdefault(workspace, []).append((when, text))
                continue
            found = session(ident)
            found.cwd = found.cwd or workspace
            for earlier_when, earlier in [*unclaimed.pop(workspace, []), (when, text)]:
                found.note_first(earlier)
                if earlier_when in window:
                    found.saw(earlier_when)
                    found.say("user", earlier, earlier_when)
        records.check()
        _check_history(history, checked)
        for workspace, prompts in unclaimed.items():
            found = session(f"history:{workspace}")
            found.cwd = workspace
            for when, text in prompts:
                found.note_first(text)
                if when in window:
                    found.saw(when)
                    found.say("user", text, when)


def _transcript(folder: Path) -> list[Path]:
    """One conversation's transcript: its chunks, then the file beside them.

    Both can hold the same steps. `transcript.jsonl` shortens long values, so it
    is read only when there is no full one.
    """
    logs = folder / ".system_generated" / "logs"
    for name in ("transcript_full", "transcript"):
        found = sorted(files.walk(logs / "chunks" / name, (".jsonl",)))
        whole = logs / f"{name}.jsonl"
        if files.usable(whole):
            found.append(whole)
        if found:
            return found
    return []


def _step(record: dict) -> tuple:
    return (record.get("step_index"), record.get("type"), parse_time(record.get("created_at")))


def _read(session: Session, logs: list[Path], window: Window) -> None:
    seen: set[int] = set()
    good = strange = 0
    for path in logs:
        records = files.Records(path)
        for record in records:
            step, kind, when = _step(record)
            if not isinstance(step, int) or not isinstance(kind, str) or when is None:
                strange += 1
                continue
            good += 1
            if step in seen:
                continue
            seen.add(step)
            if kind == "USER_INPUT" and record.get("source") == "USER_EXPLICIT":
                text = _asked(record.get("content"))
                session.note_first(text)
                if when in window:
                    session.saw(when)
                    session.say("user", text, when)
            elif when in window:
                session.saw(when)
                if kind == "PLANNER_RESPONSE":
                    _answer(session, record, when)
        records.check()
    if strange > good:
        raise FormatError(f"{logs[-1].name}: not the transcript Antigravity writes")


def _asked(content) -> str:
    text = str(content or "")
    found = _REQUEST.findall(text)
    if found:
        return "\n".join(part.strip() for part in found)
    return "" if text.lstrip().startswith("<") else text


def _answer(session: Session, record: dict, when) -> None:
    model = record.get("model")
    model = model if isinstance(model, str) else None
    session.model(model)
    session.say("assistant", str(record.get("content") or ""), when)
    calls = record.get("tool_calls")
    for call in calls if isinstance(calls, list) else []:
        name = str(mapping(call).get("name") or "")
        given = mapping(mapping(call).get("args"))
        if name == "run_command":
            session.ran(_value(given, "CommandLine"))
        elif name in _EDITS:
            session.edited(_value(given, "Path", "TargetFile"))
    # input_tokens leaves out what came from the cache.
    session.used(model, Usage(number(record.get("input_tokens")),
                              number(record.get("cache_read_tokens")), 0,
                              number(record.get("output_tokens"))))


def _value(given: dict, *names: str) -> str:
    for name in names:
        value = given.get(name)
        if isinstance(value, str) and value:
            if len(value) > 1 and value[0] == value[-1] == '"':  # the short log encodes them
                with contextlib.suppress(ValueError):
                    value = str(json.loads(value))
            return value
    return ""


def _check_history(path: Path, records: list[dict]) -> None:
    if records and not any("display" in r and parse_time(r.get("timestamp")) for r in records):
        raise FormatError(f"{path.name}: not the history Antigravity writes")


def _check_transcript(brain: Path) -> None:
    """The newest conversation's transcript still looks like one."""
    dated = [(p.stat().st_mtime, p) for p in files.walk(brain, (".jsonl",))
             if ".system_generated" in p.parts]
    if not dated:
        return
    newest = max(dated)[1]
    records = first_records(newest)
    if records and not any(isinstance(step, int) and kind and when
                           for step, kind, when in map(_step, records)):
        raise FormatError(f"{newest.name}: not the transcript Antigravity writes")
