"""Google Antigravity: the desktop app, the IDE and the CLI. No real log has been read yet.

Under `~/.gemini/antigravity`, `antigravity-ide` and `antigravity-cli`:
`brain/<conversation>/*.md` are the agent's own task, plan and walkthrough,
`annotations/<conversation>.pbtxt` holds the title, and `history.jsonl` lists what
you asked, when and where. The conversations themselves are binary and are not
decoded. Token usage is not kept locally.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from pathlib import Path

from .. import files
from ..adapter import (Detection, FormatError, Place, Session, Window, home, marked_private,
                       parse_time)
from .base import Base, first_records

_FOLDERS = {"antigravity": "desktop", "antigravity-ide": "ide", "antigravity-cli": "cli"}
_TITLE = re.compile(r'(?m)^\s*title\s*:\s*"((?:[^"\\\n]|\\.)*)"')
# The walkthrough says what was done, so it goes first.
_ARTIFACTS = ("walkthrough.md", "implementation_plan.md", "task.md")


class Antigravity(Base):
    id = "antigravity"
    name = "Antigravity"
    surfaces = frozenset({"cli", "desktop", "ide"})
    usage_available = False

    def default_paths(self, os_name: str) -> list[Path]:
        return [home() / ".gemini" / name for name in _FOLDERS]

    def detect(self, place: Place) -> Detection:
        latest, surfaces, problem, present = None, [], None, False
        for root in place.paths:
            if not files.usable(root):
                continue
            history = root / "history.jsonl"
            found = [when for folder, suffix in (("brain", ".md"), ("conversations", ".pb"),
                                                 ("conversations", ".db"),
                                                 ("annotations", ".pbtxt"))
                     if (newest := files.newest(root / folder, (suffix,)))
                     for when in [newest[1]]]
            if files.usable(history):
                found.append(history.stat().st_mtime)
                try:
                    _check_history(history, first_records(history))
                except (FormatError, OSError) as error:
                    problem = str(error)
            if not found:
                continue
            present = True
            when = parse_time(max(found))
            latest = when if latest is None else max(latest, when)
            surfaces.append(_FOLDERS.get(root.name, "desktop"))
        return Detection(present, [str(p) for p in place.paths], latest, surfaces,
                         usage_available=False, problem=problem)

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

        self._history(root, window, session)
        brain = root / "brain"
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
                    # With no history, these are all there is to mark a session with.
                    found.private |= not found.first_message and marked_private(text)
                    found.add_artifact(text)
            yield found

    def _history(self, root: Path, window: Window, session) -> None:
        history = root / "history.jsonl"
        if not files.usable(history) or not window.may_hold(history):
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
            ident = record.get("conversationId")
            if not ident:
                unclaimed.setdefault(workspace, []).append((when, text))
                continue
            found = session(str(ident))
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


def _check_history(path: Path, records: list[dict]) -> None:
    if records and not any("display" in r and parse_time(r.get("timestamp")) for r in records):
        raise FormatError(f"{path.name}: not the history Antigravity writes")
