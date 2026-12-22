"""The morning flow: Morning Briefing and Standup (plan §9.3).

Code gathers what the last working day left behind. One call writes the prose.
Todos, meeting action items and follow-ups are listed by code, word for word, as
plain bullets: a checkbox here would make each of them a second todo.
"""

from __future__ import annotations

import datetime as dt
import re
from dataclasses import dataclass, field

from .. import issues, markdown, registry, resources, todos, vault
from ..ctx import Ctx
from ..errors import DtError
from ..llm import guard
from . import Flow, Session, register

BRIEFING, STANDUP = "Morning Briefing", "Standup"
PARTS = ("yesterday", "today", "blockers")
# A #followup or #remind entry comes back each morning for this long, unless
# you tick it or strike it through.
FOLLOW_DAYS = 14
_LAST_DAY = ("Wrap-Up", "Agent Chat Summary", "Thoughts", "Tags")
_BLOCK_CHARS = 6000
_LISTED = 30
_FOLLOW_TAG = re.compile(r"(?<![\w#/&])#(?:followup|remind)(?![\w-])", re.IGNORECASE)
_MARKER = re.compile(r"^\s*(?:[-*+]|\d{1,9}[.)])[ \t]+(?:\[[ xX]\][ \t]+)?")
_CHECKBOX = re.compile(r"^(\s*(?:[-*+]|\d{1,9}[.)])[ \t]+)\[[ xX]\][ \t]+")
_TICKED = re.compile(r"^\s*(?:[-*+]|\d{1,9}[.)])[ \t]+\[[xX]\]")
_COMMENT = re.compile(r"<!--.*?-->", re.DOTALL)
_DATE = re.compile(r"(\d{4}-\d{2}-\d{2})[ _-]*(.*)")
_PART_HEADING = re.compile(
    r"^\s*#{1,6}[ \t]+(morning briefing|standup|yesterday|today|blockers)\b", re.IGNORECASE)


@dataclass
class Gathered:
    day: dt.date
    last: dt.date | None
    notes: dict[str, str] = field(default_factory=dict)  # the last working day, by section
    planned: str = ""  # what today's Plan already says
    todos: list[todos.Todo] = field(default_factory=list)
    actions: list[todos.Todo] = field(default_factory=list)
    follows: list[tuple[dt.date, str]] = field(default_factory=list)

    @property
    def empty(self) -> bool:
        return not (self.notes or self.planned or self.todos or self.actions or self.follows)


def short_day(day: dt.date) -> str:
    return f"{day:%a} {day.day} {day:%b}"


# --- gathering ---------------------------------------------------------------------


def _text(ctx: Ctx, path: str) -> str:
    try:
        return vault.read(ctx, path) or ""
    except (DtError, OSError):
        return ""  # not text: nothing of ours to read


def _daily(ctx: Ctx, types: registry.Registry, day: dt.date) -> list[str]:
    path = registry.note_path(types, "daily", day)
    return markdown.split_lines(_text(ctx, vault.locate(ctx, path)))


def _section(lines: list[str], name: str) -> str:
    """What is in a section, without issue placeholders and comments."""
    span = markdown.find_section(lines, name)
    if not span:
        return ""
    body = "".join(lines[span[0] + 1:span[1]]).replace("\r\n", "\n")
    body = _COMMENT.sub("", issues.without_blocks(body))
    kept = [line.rstrip() for line in body.split("\n")]
    return "\n".join(line for line in kept if line.strip() not in ("", "-"))


def _newest(text: str, chars: int = _BLOCK_CHARS) -> str:
    """Leave out the oldest lines (the first) until it fits."""
    if len(text) <= chars:
        return text
    cut = text[-chars:]
    return cut.partition("\n")[2] or cut


def _follow_ups(ctx: Ctx, types: registry.Registry, day: dt.date,
                listed: set[tuple[str, int]]) -> list[tuple[dt.date, str]]:
    """#followup and #remind lines of your own sections, oldest first."""
    found = []
    oldest = day - dt.timedelta(days=FOLLOW_DAYS)
    for path in vault.note_files(ctx):
        name = _DATE.search(path.rsplit("/", 1)[-1])
        try:
            when = dt.date.fromisoformat(name[1]) if name else None
        except ValueError:
            continue
        if when is None or not oldest <= when <= day:
            continue
        text = _text(ctx, path)
        if not _FOLLOW_TAG.search(text):
            continue
        lines = markdown.split_lines(text)
        try:
            kind = types.note_types.get(markdown.read_frontmatter(text).get("type"))
        except (DtError, TypeError):
            kind = None
        generated = {s.casefold() for s in kind.generated_sections} if kind else set()
        hidden = set(range(markdown.frontmatter_end(lines)))
        for first, end, _ in markdown.code_blocks(lines):
            hidden.update(range(first, end + 1))
        headings = {index: (level, title) for index, level, title in markdown.headings(lines)}
        section = ""
        for index, line in enumerate(lines):
            if index in headings:
                level, title = headings[index]
                if level <= 2:
                    section = title.casefold()
                continue
            if index in hidden or section in generated or (path, index + 1) in listed:
                continue
            line = line.rstrip("\r\n")
            if _FOLLOW_TAG.search(line) and not _TICKED.match(line) and "~~" not in line:
                found.append((when, _MARKER.sub("", line).strip()))
    return sorted(found, key=lambda item: item[0])


def gather(ctx: Ctx, day: dt.date) -> Gathered:
    types = registry.load(ctx.vault.root)
    last = ctx.calendar().last_workday(day)
    found = Gathered(day, last)
    if last:
        lines = _daily(ctx, types, last)
        for name in _LAST_DAY:
            found.notes[name] = _section(lines, name)
        if not found.notes["Wrap-Up"]:
            found.notes["Log"] = _section(lines, "Log")
        found.notes = {name: _newest(text) for name, text in found.notes.items() if text}
    found.planned = _newest(_section(_daily(ctx, types, day), "Plan"))

    meetings = types.note_types.get("meeting")
    meetings = meetings.folder.split("{")[0] if meetings else None
    open_todos = todos.scan(ctx)
    for todo in open_todos:
        where = found.actions if meetings and todo.path.startswith(meetings) else found.todos
        where.append(todo)
    found.follows = _follow_ups(ctx, types, day, {(t.path, t.line) for t in open_todos})
    return found


# --- what code writes itself ---------------------------------------------------------


def _age(todo: todos.Todo, day: dt.date) -> str:
    said = []  # a date still ahead is already in the text
    if todo.due and todo.due <= day.isoformat():
        said.append("overdue" if todo.due < day.isoformat() else "due today")
    if todo.date:
        try:
            days = (day - dt.date.fromisoformat(todo.date)).days
        except ValueError:
            days = -1
        if days >= 0:
            said.append("from today" if days == 0 else f"{days} day{'s' * (days > 1)} old")
    return ", ".join(said)


def listed(todo: todos.Todo, day: dt.date, action: bool) -> str:
    said = _age(todo, day)
    if action:
        name = _DATE.search(todo.path.rsplit("/", 1)[-1].removesuffix(".md"))
        title = name[2].strip() if name else ""
        said = ", ".join(part for part in (title, said) if part)
    return f"- {todo.text}" + (f" ({said})" if said else "")


def _capped(lines: list[str]) -> list[str]:
    more = len(lines) - _LISTED
    return lines if more <= 0 else [*lines[:_LISTED], f"- and {more} more (`dt todo list`)"]


def groups(found: Gathered) -> list[tuple[str, list[str]]]:
    """(heading, bullets) of everything that is listed word for word."""
    every = (
        ("Open todos", _capped([listed(t, found.day, False) for t in found.todos])),
        ("Meeting action items", _capped([listed(t, found.day, True) for t in found.actions])),
        ("Follow-ups",
         [f"- {short_day(when)}: {text}" for when, text in found.follows[-_LISTED:]]),
    )
    return [(title, lines) for title, lines in every if lines]


# --- the call ------------------------------------------------------------------------


def prompt_for(found: Gathered) -> str:
    last = short_day(found.last) if found.last else "unknown"
    parts = [f"### {name} of {last}\n{text}" for name, text in found.notes.items()]
    if found.planned:
        parts.append(f"### Plan already written for today\n{found.planned}")
    parts += [f"### {title}\n" + "\n".join(lines) for title, lines in groups(found)]
    template = (resources.folder("prompts") / "briefing.md").read_text(encoding="utf-8")
    values = {"today": short_day(found.day), "last": last, "notes": "\n\n".join(parts)}
    # One pass, so a note that says "{notes}" is just text.
    return re.sub(r"\{(today|last|notes)\}", lambda m: values[m[1]], template)


def parse(text: str) -> dict[str, list[str]]:
    """The bullet lines under each heading of an answer or a Standup section."""
    found: dict[str, list[str]] = {}
    current = None
    for line in text.replace("\r\n", "\n").split("\n"):
        heading = _PART_HEADING.match(line)
        if heading:
            current = found.setdefault(heading[1].lower(), [])
            continue
        line = line.rstrip()
        if current is None or not line.strip() or line.strip().startswith(("```", "~~~")):
            continue
        line = _CHECKBOX.sub(r"\1", line)
        if not _MARKER.match(line):
            line = line if line[0].isspace() else f"- {line}"
        current.append(line)
    return found


def standup_text(parts: dict[str, list[str]]) -> str:
    return "\n".join(f"### {name.title()}\n" + "\n".join(parts.get(name) or ["- none"])
                     for name in PARTS)


def _each_part(answer: guard.Answer) -> bool:
    parts = parse(answer.text)
    return all(parts.get(name) for name in ("morning briefing", *PARTS))


CHECKS = (*(guard.heading(title) for title in (BRIEFING, STANDUP, "Yesterday", "Today",
                                               "Blockers")),
          guard.Check("Something under every heading", _each_part))


def step_for(found: Gathered) -> guard.Step:
    return guard.Step("plan", prompt_for(found), CHECKS, max_words=350)


def sections(found: Gathered, parts: dict[str, list[str]]) -> dict[str, str]:
    """The two generated sections, from what was gathered and what was answered."""
    blocks = []
    if parts.get("morning briefing"):
        blocks.append(("Heads-up", parts["morning briefing"]))
    blocks += groups(found)
    briefing = "\n\n".join(f"### {title}\n" + "\n".join(lines) for title, lines in blocks)
    since = f" from {short_day(found.last)}" if found.last else ""
    return {BRIEFING: briefing or f"- Nothing carried over{since}.",
            STANDUP: standup_text(parts)}


def write(session: Session) -> dict[str, str]:
    found = gather(session.ctx, session.day)
    if found.empty:  # nothing to summarize, so nothing to pay for or make up
        parts = {"yesterday": ["- nothing noted"], "today": ["- nothing noted"]}
    else:
        parts = parse(session.step(step_for(found)).text)
    return sections(found, parts)


# --- reading it back -----------------------------------------------------------------


def briefing(ctx: Ctx, day: dt.date) -> str:
    return _section(_daily(ctx, registry.load(ctx.vault.root), day), BRIEFING)


def standup(ctx: Ctx, day: dt.date) -> tuple[str, str, dict[str, str] | None]:
    """(note path, Standup section, its three parts on one line each) for a day."""
    types = registry.load(ctx.vault.root)
    path = vault.locate(ctx, registry.note_path(types, "daily", day))
    body = _section(_daily(ctx, types, day), STANDUP)
    parts = parse(body)
    if not any(parts.get(name) for name in PARTS):
        return path, body, None
    short = {name: ", ".join(_MARKER.sub("", line).strip() for line in parts.get(name, []))
             for name in PARTS}
    return path, body, short


register(Flow("plan", "Briefing", BRIEFING, write, "plan_done", steps=("plan",)))
