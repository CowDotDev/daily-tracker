"""One day's agent sessions, as this vault sees them (plan §10.4, §10.7).

Every enabled source is read. A source that cannot be read is left out with a
warning, and never stops the others. Sessions marked private, dt's own model
calls and folders the vault leaves out are dropped, and subagents are folded into
the session that started them.
"""

from __future__ import annotations

import datetime as dt
import os
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

from .. import capture_log
from ..ctx import Ctx
from ..platform import paths
from . import registry
from .adapter import FormatError, Session, Usage, Window

_WORKTREE = "/.claude/worktrees/"
_ID_NAME = re.compile(r"[0-9a-f]{8}(-?[0-9a-f]{4}){3}-?[0-9a-f]{12}", re.IGNORECASE)


@dataclass(frozen=True)
class Used:
    """Tokens of one kind of work. `sessions` counts those that had any."""

    adapter: str
    surface: str | None
    model: str
    usage: Usage
    sessions: int
    last: dt.datetime


@dataclass
class Collected:
    day: dt.date
    sessions: list[Session] = field(default_factory=list)  # to summarize, oldest first
    warnings: list[str] = field(default_factory=list)  # as the note shows them
    problems: dict[str, str] = field(default_factory=dict)  # adapter -> what went wrong
    used: list[Used] = field(default_factory=list)
    names: dict[str, str] = field(default_factory=dict)  # adapter -> name
    read: list[str] = field(default_factory=list)  # adapters that were read without error
    left_out: int = 0  # private, or filtered by folder


def window_for(ctx: Ctx, day: dt.date) -> Window:
    calendar = ctx.calendar()
    return Window(calendar.at(day, "00:00"), calendar.at(day + dt.timedelta(days=1), "00:00"))


def _normal(folder: str) -> str:
    """One spelling of a folder, so that it can be compared."""
    folder = os.path.expanduser(folder.strip()).replace("\\", "/")
    folder = folder.rstrip("/") or "/"
    return folder.casefold() if sys.platform in ("darwin", "win32") else folder


def _spellings(folder: str) -> set[str]:
    """The folder as written and, for one of this machine's, with its links followed.

    A path from another platform is relative here: following it would resolve it
    against whatever folder dt runs in.
    """
    found = {_normal(folder)}
    expanded = os.path.expanduser(folder.strip())
    if os.path.isabs(expanded):
        try:
            found.add(_normal(os.path.realpath(expanded)))
        except (OSError, ValueError):
            pass
    return found


def under(cwd: str, folders: list[str]) -> bool:
    """Whether `cwd` is one of these folders, or inside one."""
    if not cwd:
        return False
    spellings = _spellings(cwd)
    for folder in folders:
        if not folder.strip():
            continue
        for base in _spellings(folder):
            prefix = base if base.endswith("/") else base + "/"
            if any(s == base or s.startswith(prefix) for s in spellings):
                return True
    return False


class Filter:
    def __init__(self, ctx: Ctx):
        values = ctx.settings()
        self.include = [f for f in values["harness.include_paths"] if f.strip()]
        self.exclude = values["harness.exclude_paths"]
        # dt's own model calls run under its state folder, whichever vault they are for.
        self.sandbox = [str(paths.state_dir())]

    def allows(self, session: Session) -> bool:
        if session.private or under(session.cwd, self.sandbox):
            return False
        if under(session.cwd, self.exclude):
            return False
        return not self.include or under(session.cwd, self.include)


def repo_of(cwd: str) -> str:
    """The repository a session worked in, or the folder's name.

    Empty when neither would say anything: the home folder is named after the
    person, and a tool names the folder of a chat with no project by a random ID.
    """
    if not cwd:
        return ""
    plain = cwd.replace("\\", "/").rstrip("/")
    worktree = _WORKTREE in plain
    if worktree:
        plain = plain.split(_WORKTREE)[0]
    name = plain.rsplit("/", 1)[-1]
    if not worktree and os.path.isabs(cwd):
        if Path(cwd) == Path.home():
            return ""
        try:
            name = capture_log.repo_name(Path(cwd)) or name
        except OSError:
            pass
    return "" if _ID_NAME.fullmatch(name) else name


def fold(found: list[Session], allows) -> tuple[list[Session], list[Session], int]:
    """(sessions to summarize, everything that counts for usage, how many were left out).

    A subagent goes into the session at the top of its chain. When that one is
    private or filtered out, so is the subagent. One whose parent cannot be found
    is counted but not summarized.
    """
    by_id: dict[str, Session] = {}
    for session in found:
        if session.id in by_id:
            _merge(by_id[session.id], session, label=None)
        else:
            by_id[session.id] = session

    def root(session: Session) -> Session | None:
        seen = {session.id}
        while session.parent:
            session = by_id.get(session.parent)
            if session is None or session.id in seen:
                return None
            seen.add(session.id)
        return session

    tops: dict[str, Session] = {}
    orphans: list[Session] = []
    children: list[tuple[Session, Session]] = []
    left_out = 0
    for session in by_id.values():
        if not session.parent:
            if allows(session):
                tops[session.id] = session
            else:
                left_out += session.active
            continue
        top = root(session)
        if not allows(session):
            continue
        if top is None:
            orphans.append(session)
        elif allows(top):
            children.append((top, session))
    for top, child in children:
        _merge(tops[top.id], child, label="subagent")
    summarized = [s for s in tops.values() if s.active]
    summarized.sort(key=lambda s: (s.started, s.id))
    return summarized, [*summarized, *(s for s in orphans if s.active)], left_out


def _merge(into: Session, other: Session, *, label: str | None) -> None:
    into.saw(other.started)
    into.saw(other.ended)
    for turn in other.turns:
        into.say(turn.role, turn.text, turn.time, label or turn.agent)
    for path in other.files:
        into.edited(path)
    for command in other.commands:
        into.ran(command)
    for artifact in other.artifacts_md:
        into.add_artifact(artifact)
    for model in other.models:
        into.model(model)
    for model, usage in (other.usage_by_model or {}).items():
        into.used(model, usage)
    into.private |= other.private and label is None
    into.cwd = into.cwd or other.cwd


def collect(ctx: Ctx, day: dt.date, only: str | None = None) -> Collected:
    """Read every enabled source for one day of the vault's time zone."""
    window = window_for(ctx, day)
    zone = window.start.tzinfo
    keep = Filter(ctx)
    result = Collected(day)
    totals: dict[tuple, list] = {}
    for source in registry.sources(ctx):
        if (only and source.id != only) or not (source.enabled or only):
            continue
        result.names[source.id] = source.name
        if source.adapter is None:
            if source.problem:
                _warn(result, source.id, source.name, source.problem)
            continue
        if sys.platform not in source.adapter.platforms:
            continue
        try:
            found = list(source.adapter.iter_sessions(source.place(), window))
            for session in found:
                session.started = session.started and session.started.astimezone(zone)
                session.ended = session.ended and session.ended.astimezone(zone)
            summarized, counted, left_out = fold(found, keep.allows)
        except Exception as error:  # a format we do not know must never stop a wrap-up
            said = str(error) if isinstance(error, FormatError) else type(error).__name__
            _warn(result, source.id, source.name, said)
            continue
        result.read.append(source.id)
        result.left_out += left_out
        for session in summarized:
            session.repo = repo_of(session.cwd)
        result.sessions += summarized
        for session in counted:
            _count(totals, source.id, session)
    result.sessions.sort(key=lambda s: (s.started, s.adapter, s.id))
    result.used = [Used(adapter, surface, model, *values) for (adapter, surface, model), values
                   in sorted(totals.items(), key=lambda item: str(item[0]))]
    return result


def _count(totals: dict, adapter: str, session: Session) -> None:
    """Add its tokens by model. The session is counted once, under the model it used most."""
    usage = session.usage_by_model or {}
    main = max(usage, key=lambda model: usage[model].total, default="")
    for model in usage or [""]:
        total = totals.setdefault((adapter, session.surface, model), [Usage(), 0, session.ended])
        total[0] += usage.get(model, Usage())
        total[1] += model == main
        total[2] = max(total[2], session.ended)


def _warn(result: Collected, ident: str, name: str, said: str) -> None:
    result.problems[ident] = said[:200]
    result.warnings.append(f"{name} logs couldn't be read; run `dt harness test {ident}`")
