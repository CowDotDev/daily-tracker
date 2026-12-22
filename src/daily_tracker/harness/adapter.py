"""What an agent source is, and what it hands over (plan §10.3).

An adapter reads one agent's local session logs, read-only, and yields the
sessions that were active in a time window. It never decides what counts for a
vault: that is `collect`. Adapters read as little as they can: files not touched
since the window began are not opened, and logs are streamed line by line, so
size does not matter.
"""

from __future__ import annotations

import datetime as dt
import os
import re
import sys
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol, runtime_checkable

# What is kept of a session, whatever the size of its log.
USER_CHARS = 300
ASSISTANT_CHARS = 500
TITLE_CHARS = 120
ARTIFACT_CHARS = 2000
MAX_TURNS = 80  # the first ones and the latest ones
MAX_ARTIFACTS = 8
MAX_FILES = 40
MAX_COMMANDS = 25
COMMAND_CHARS = 100
# Words that keep a session out of your notes (plan §10.4).
_PRIVATE = re.compile(r"(?<![\w&])#private(?![\w-])|(?<![\w-])nolog(?![\w-])", re.IGNORECASE)


class FormatError(Exception):
    """The logs are not in the shape this adapter knows. The message holds no log content."""


def marked_private(text: str | None) -> bool:
    return bool(text) and bool(_PRIVATE.search(text))


def clip(text: str, chars: int) -> str:
    """One line, no longer than `chars`."""
    text = " ".join(str(text)[:chars * 4].split())
    return text if len(text) <= chars else text[:chars - 1].rstrip() + "…"


@dataclass(frozen=True)
class Usage:
    """Tokens, each counted once: `input` is what was neither read from nor written to a cache.

    `output` includes reasoning, which is billed as output.
    """

    input: int = 0
    cached: int = 0
    cache_write: int = 0
    output: int = 0
    usd: float | None = None  # only what the agent itself recorded
    long_write: int = 0  # the part of cache_write kept for longer, which costs more

    @property
    def total(self) -> int:
        return self.input + self.cached + self.cache_write + self.output

    def __add__(self, other: Usage) -> Usage:
        # A recorded cost counts only if it covers every token; else all are estimated.
        if not self.total and self.usd is None:
            usd = other.usd
        elif not other.total and other.usd is None:
            usd = self.usd
        else:
            usd = None if self.usd is None or other.usd is None else self.usd + other.usd
        return Usage(self.input + other.input, self.cached + other.cached,
                     self.cache_write + other.cache_write, self.output + other.output, usd,
                     self.long_write + other.long_write)


@dataclass(frozen=True)
class Turn:
    role: str  # user or assistant
    text: str
    time: dt.datetime | None = None
    agent: str | None = None  # set for a subagent's turn


@dataclass
class Session:
    """One session, or the part of it that fell in the window.

    Build it up with the methods below, which keep it small however long the log is.
    """

    id: str
    adapter: str
    surface: str | None = None  # cli, desktop or ide, when the log says
    title: str = ""
    cwd: str = ""
    repo: str = ""
    parent: str | None = None  # the session this is a subagent of
    started: dt.datetime | None = None  # first and last activity in the window
    ended: dt.datetime | None = None
    first_message: str = ""  # your first one, whenever it was
    turns: list[Turn] = field(default_factory=list)
    files: list[str] = field(default_factory=list)  # edited
    commands: list[str] = field(default_factory=list)
    artifacts_md: list[str] = field(default_factory=list)
    usage_by_model: dict[str, Usage] | None = None  # None: this source records none
    models: list[str] = field(default_factory=list)
    skipped_turns: int = 0
    private: bool = False

    def saw(self, when: dt.datetime | None) -> None:
        if when is None:
            return
        self.started = when if self.started is None else min(self.started, when)
        self.ended = when if self.ended is None else max(self.ended, when)

    @property
    def active(self) -> bool:
        """Whether anything happened in the window."""
        return self.started is not None

    def note_title(self, text: str) -> None:
        text = str(text or "")
        if marked_private(text):
            self.private = True
        self.title = clip(text, TITLE_CHARS)

    def note_first(self, text: str) -> None:
        """Call for every message of yours, in the window or before it: the first one counts."""
        if self.first_message or not text or not str(text).strip():
            return
        if marked_private(str(text)):
            self.private = True
        self.first_message = clip(text, USER_CHARS)

    def say(self, role: str, text: str, when: dt.datetime | None = None,
            agent: str | None = None) -> None:
        if not text or not str(text).strip():
            return
        chars = USER_CHARS if role == "user" else ASSISTANT_CHARS
        turn = Turn(role, clip(text, chars), when, agent)
        # Only the last answer before you speak again is kept.
        if (role == "assistant" and self.turns and self.turns[-1].role == "assistant"
                and self.turns[-1].agent == agent):
            self.turns[-1] = turn
        else:
            self.turns.append(turn)
        if len(self.turns) > MAX_TURNS:
            del self.turns[MAX_TURNS // 4]
            self.skipped_turns += 1

    def edited(self, path: str) -> None:
        path = str(path or "").strip()
        if path and path not in self.files and len(self.files) < MAX_FILES:
            self.files.append(path[:300])

    def ran(self, command) -> None:
        if isinstance(command, (list, tuple)):
            command = _shell_words([str(part) for part in command])
        command = clip(str(command or ""), COMMAND_CHARS)
        if command and command not in self.commands and len(self.commands) < MAX_COMMANDS:
            self.commands.append(command)

    def add_artifact(self, text: str) -> None:
        text = str(text or "").strip()
        if text and len(self.artifacts_md) < MAX_ARTIFACTS:
            self.artifacts_md.append(text[:ARTIFACT_CHARS])

    def model(self, name: str | None) -> None:
        if name and name not in self.models and len(self.models) < 8:
            self.models.append(str(name))

    def used(self, model: str | None, usage: Usage) -> None:
        if not usage.total and usage.usd is None:
            return
        model = str(model or "unknown")
        self.model(model if model != "unknown" else None)
        if self.usage_by_model is None:
            self.usage_by_model = {}
        self.usage_by_model[model] = self.usage_by_model.get(model, Usage()) + usage

    @property
    def usage(self) -> Usage:
        return sum((self.usage_by_model or {}).values(), Usage())


def _shell_words(parts: list[str]) -> str:
    """`["bash", "-lc", "ls"]` is `ls`."""
    if len(parts) >= 3 and Path(parts[0]).name in ("bash", "sh", "zsh", "pwsh", "powershell",
                                                   "powershell.exe", "cmd", "cmd.exe") \
            and parts[1].lower() in ("-c", "-lc", "/c", "-command", "-noprofile"):
        return parts[-1]
    return " ".join(parts)


@dataclass(frozen=True)
class Window:
    """[start, end), aware, in the vault's time zone."""

    start: dt.datetime
    end: dt.datetime

    def __contains__(self, when: dt.datetime | None) -> bool:
        return when is not None and self.start <= when < self.end

    def may_hold(self, path: Path) -> bool:
        """Whether a file can have lines from the window: it was written to since it began."""
        try:
            return path.stat().st_mtime >= self.start.timestamp()
        except OSError:
            return False


def parse_time(value) -> dt.datetime | None:
    """An ISO-8601 string, or seconds or milliseconds since 1970. Naive times are UTC."""
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        seconds = value / 1000 if value > 1e11 else value
        try:
            return dt.datetime.fromtimestamp(seconds, dt.timezone.utc)
        except (OverflowError, OSError, ValueError):
            return None
    if not isinstance(value, str):
        return None
    try:
        when = dt.datetime.fromisoformat(value)
    except ValueError:
        return None
    return when if when.tzinfo else when.replace(tzinfo=dt.timezone.utc)


@dataclass(frozen=True)
class Place:
    """Where one adapter looks."""

    paths: list[Path]
    os: str = sys.platform  # darwin, linux or win32


@dataclass(frozen=True)
class Detection:
    found: bool
    paths: list[str]
    last_activity: dt.datetime | None = None
    surfaces: list[str] = field(default_factory=list)  # that wrote lately, when known
    version: str | None = None
    usage_available: bool = True
    problem: str | None = None  # the format check failed


@runtime_checkable
class HarnessAdapter(Protocol):
    id: str  # "codex"
    name: str  # "Codex"
    surfaces: frozenset[str]  # cli, desktop, ide
    platforms: frozenset[str]  # darwin, linux, win32

    def default_paths(self, os_name: str) -> list[Path]:
        """Where the agent keeps its sessions, its own environment variables honoured."""

    def detect(self, place: Place) -> Detection: ...

    def iter_sessions(self, place: Place, window: Window) -> Iterator[Session]:
        """Sessions with activity in the window, subagents as sessions with a `parent`.

        A parent of an active subagent is yielded too, even with no activity of its own.
        Raises `FormatError` when the logs are not what this adapter knows.
        """


def home() -> Path:
    return Path.home()


def env_path(name: str, default: Path) -> Path:
    value = os.environ.get(name)
    return Path(value).expanduser() if value else default


def app_support(os_name: str) -> Path:
    """Where desktop apps keep their data."""
    if os_name == "darwin":
        return home() / "Library" / "Application Support"
    if os_name == "win32":
        return env_path("APPDATA", home() / "AppData" / "Roaming")
    return env_path("XDG_CONFIG_HOME", home() / ".config")
