"""The weekly rollup: one note for an ISO week (plan §9.5).

Code gathers the week's daily summaries, tag indexes, meetings and open todos, and
writes the lists and the cost itself. One call writes the prose.

A week is known by one day of it, its *anchor*: the week's last working day. The
wrap-up of that day writes the rollup; the schedule catches up where no wrap-up
ran. A rollup written before then is a preview, and does not count as the week's.
A week that ends with neither is `missed`: dt says so, and you write or dismiss it.
"""

from __future__ import annotations

import datetime as dt
import re
from dataclasses import dataclass, field

from .. import (costs, discovery, issues, ledger, markdown, registry, resources, schedule,
                tagging, todos, vault)
from ..ctx import Ctx
from ..errors import DtError
from ..llm import guard
from . import Flow, Options, Session, chat_summary, execute, plan, register
from .wrapup import cost_lines, usd

SECTION = "Highlights"
STEP = "weekly"
DONE = "weekly_done"  # the whole week is in it
WRAPPED = "weekly_wrapped"  # ... with the last day's wrap-up
OTHER = "Other"
NOTHING = "- nothing noted"
_DAY_CHARS = 3000
_PART_CHARS = {"Wrap-Up": 1500, "Agent Chat Summary": 1500, "Log": 1500, "Thoughts": 600}
_MEETINGS, _MEETING_CHARS = 30, 400
_TODOS = 30
_NOT_PROJECTS = ("pr/", "ticket/")
MISSED_WEEKS = 4  # how far back a week without a rollup is pointed out
_DISMISSED = "missed-weekly-"
_YOURS = ("Plan", "Todos", "Log", "Thoughts", "Meetings")
_BOX = re.compile(r"^(?:(?:[-*+]|\d{1,9}[.)])[ \t]+)?(?:\[[ xX]?\][ \t]*)?|^#{1,6}[ \t]+")

_LINES = {"type": "array", "items": {"type": "string"}}
SCHEMA = {
    "type": "object",
    "required": ["highlights", "accomplishments", "agent_work", "brag_bullets"],
    "properties": {
        "highlights": _LINES,
        "accomplishments": {"type": "array", "items": {
            "type": "object", "required": ["project", "points"],
            "properties": {"project": {"type": "string"}, "points": _LINES}}},
        "agent_work": _LINES,
        "brag_bullets": _LINES,
    },
}


# --- which week ----------------------------------------------------------------------


def bounds(day: dt.date) -> tuple[dt.date, dt.date]:
    """Monday and Sunday of the day's ISO week."""
    monday = day - dt.timedelta(days=day.weekday())
    return monday, monday + dt.timedelta(days=6)


def anchor(ctx: Ctx, day: dt.date) -> dt.date:
    """The day a week's rollup goes by: its last working day, or its Friday if none."""
    calendar = ctx.calendar()
    monday, sunday = bounds(day)
    for back in range(7):
        found = sunday - dt.timedelta(days=back)
        if calendar.is_workday(found):
            return found
    return monday + dt.timedelta(days=4)


def week_name(day: dt.date) -> str:
    year, week, _ = day.isocalendar()
    return f"{year:04d}-W{week:02d}"


def _front(ctx: Ctx, day: dt.date) -> dict:
    types = registry.load(ctx.vault.root)
    if "weekly" not in types.note_types:
        return {}
    path = vault.locate(ctx, registry.note_path(types, "weekly", day))
    try:
        text = vault.read(ctx, path)
        return markdown.read_frontmatter(text) if text else {}
    except DtError:
        return {}


def latest(ctx: Ctx) -> dt.date:
    """The newest week that has a rollup: this one or the last; else this one."""
    today = ctx.calendar().today()
    types = registry.load(ctx.vault.root)
    if "weekly" not in types.note_types:
        return today
    for day in (today, today - dt.timedelta(days=7)):
        if (ctx.vault.root / vault.locate(ctx, registry.note_path(types, "weekly", day))).exists():
            return day
    return today


def complete(ctx: Ctx, day: dt.date) -> bool:
    """Whether a rollup written now has the whole week in it."""
    calendar = ctx.calendar()
    today, last = calendar.today(), anchor(ctx, day)
    if today != last:
        return today > last
    wrap = schedule.prompt_time(ctx.settings(), "wrapup")
    return (schedule.day_flags(ctx, last)[0]["wrapup_done"]
            or schedule.utc_now(calendar) >= schedule.moment(calendar, last, wrap))


# --- gathering -----------------------------------------------------------------------


@dataclass
class DayNotes:
    day: dt.date
    path: str
    parts: dict[str, str] = field(default_factory=dict)  # section -> what it says
    tags: list[str] = field(default_factory=list)
    projects: list[str] = field(default_factory=list)


@dataclass
class Week:
    day: dt.date  # the anchor
    first: dt.date
    last: dt.date
    days: list[DayNotes] = field(default_factory=list)  # those with something to say
    meetings: list[tuple[dt.date, tagging.Note]] = field(default_factory=list)
    todos: list[todos.Todo] = field(default_factory=list)
    today: dt.date | None = None  # for the age of the todos

    @property
    def empty(self) -> bool:
        return not (self.days or self.meetings)

    @property
    def projects(self) -> list[str]:
        """What accomplishments may be grouped by: repositories and your tags."""
        found = [name for day in self.days for name in day.projects]
        found += [tag for day in self.days for tag in day.tags
                  if not tag.casefold().startswith(_NOT_PROJECTS)]
        first: dict[str, str] = {}
        for name in found:
            first.setdefault(name.casefold(), name)  # the spelling met first, as in Tags
        return list(first.values())

    @property
    def summarized(self) -> bool:
        return any(chat_summary.SECTION in day.parts for day in self.days)


def _day(ctx: Ctx, types: registry.Registry, day: dt.date) -> DayNotes | None:
    path = vault.locate(ctx, registry.note_path(types, "daily", day))
    try:
        text = vault.read(ctx, path)
        front = markdown.read_frontmatter(text) if text else {}
    except (DtError, OSError):
        return None
    if not text:
        return None
    lines = markdown.split_lines(text)
    found = DayNotes(day, path)
    wrapped = plan._section(lines, "Wrap-Up")
    if wrapped.startswith("- Nothing noted today."):
        wrapped = ""
    # A day nobody wrapped up is told by what you wrote.
    for name in ("Wrap-Up", "Agent Chat Summary", *(() if wrapped else ("Log", "Thoughts"))):
        body = wrapped if name == "Wrap-Up" else plan._section(lines, name)
        if body and not body.startswith(chat_summary.NONE):
            found.parts[name] = plan._newest(body, _PART_CHARS[name])
    found.tags = list(tagging.parse(plan._section(lines, tagging.SECTION))[0])
    projects = front.get("projects")
    found.projects = [str(p) for p in projects] if isinstance(projects, list) else []
    return found if found.parts or found.tags else None


def gather(ctx: Ctx, day: dt.date) -> Week:
    types = registry.load(ctx.vault.root)
    first, last = bounds(day)
    week = Week(anchor(ctx, day), first, last, today=ctx.calendar().today())
    for offset in range(7):
        date = first + dt.timedelta(days=offset)
        found = _day(ctx, types, date)
        if found:
            week.days.append(found)
        week.meetings += [(date, note) for note in tagging.day_notes(ctx, types, date)
                          if note.type == "meeting"]
    week.todos = todos.scan(ctx)
    return week


# --- the call ------------------------------------------------------------------------


def _day_block(day: DayNotes) -> str:
    said = [f"{name}:\n{text}" for name, text in day.parts.items()]
    if day.tags:
        said.append("Tags: " + ", ".join(day.tags))
    if day.projects:
        said.append("Repositories: " + ", ".join(day.projects))
    return f"### {plan.short_day(day.day)}\n" + plan._newest("\n".join(said), _DAY_CHARS)


def prompt_for(week: Week) -> str:
    parts = [_day_block(day) for day in week.days]
    if week.meetings:
        lines = [f"- {plan.short_day(date)} “{note.title}”: "
                 f"{' '.join(note.text.split())[:_MEETING_CHARS]}"
                 for date, note in week.meetings[:_MEETINGS]]
        parts.append("### Meetings\n" + "\n".join(lines))
    if week.todos:
        parts.append("### Todos still open\n"
                     + "\n".join(f"- {t.text}" for t in week.todos[:_TODOS]))
    template = (resources.folder("prompts") / "weekly.md").read_text(encoding="utf-8")
    values = {"week": f"{plan.short_day(week.first)} to {plan.short_day(week.last)} "
                      f"{week.last.year}",
              "projects": ", ".join(week.projects) or "(none)",
              "notes": "\n\n".join(parts)}
    # One pass, so a note that says "{notes}" is just text.
    return re.sub(r"\{(week|projects|notes)\}", lambda m: values[m[1]], template)


def _said(items: list[str]) -> list[str]:
    """Each string as one point: no bullet, box, heading or marker of its own."""
    found = []
    for item in items:
        text = " ".join(str(item).split()).replace("<!--", "").replace("-->", "")
        while (stripped := _BOX.sub("", text, count=1)) != text:
            text = stripped
        if text and not text.startswith(("```", "~~~")):
            found.append(text)
    return found


def _project(name: str, known: list[str]) -> str | None:
    name = str(name).strip().lstrip("#").casefold()
    return next((k for k in [*known, OTHER] if k.casefold() == name), None)


def step_for(week: Week) -> guard.Step:
    known = week.projects

    def highlights(answer: guard.Answer) -> bool:
        return bool(_said(answer.data["highlights"]))

    def accomplishments(answer: guard.Answer) -> bool:
        return not week.days or any(_said(g["points"]) for g in answer.data["accomplishments"])

    def grouped(answer: guard.Answer) -> bool:
        return all(_project(g["project"], known) for g in answer.data["accomplishments"])

    def agents(answer: guard.Answer) -> bool:
        return not week.summarized or bool(_said(answer.data["agent_work"]))

    checks = (guard.Check("Highlights are written", highlights),
              guard.Check("Accomplishments are written", accomplishments),
              guard.Check("Grouped only by this week's projects, or Other", grouped),
              guard.Check("Agent work is written when agents were used", agents))
    return guard.Step(STEP, prompt_for(week), checks, schema=SCHEMA, max_words=700)


# --- the sections --------------------------------------------------------------------


def _bullets(items: list[str], otherwise: str = NOTHING) -> str:
    return "\n".join(f"- {text}" for text in _said(items)) or otherwise


def _accomplishments(groups: list[dict], known: list[str]) -> str:
    found: dict[str, list[str]] = {}
    for group in groups:
        name = _project(group["project"], known) or OTHER
        found.setdefault(name, []).extend(_said(group["points"]))
    named = sorted(found, key=lambda name: name == OTHER)  # Other goes last
    return "\n\n".join(f"### {name}\n" + "\n".join(f"- {p}" for p in found[name])
                       for name in named if found[name]) or NOTHING


def _day_link(path: str, day: dt.date) -> str:
    return f"[[{path.removesuffix('.md')}|{day:%a}]]"


def meetings_section(week: Week) -> str:
    lines = [f"- {plan.short_day(date)} {note.ref}" for date, note in week.meetings]
    return "\n".join(lines) or "- No meetings."


def todos_section(week: Week) -> str:
    """Listed word for word, with no checkbox: that would make each a second todo."""
    lines = [plan.listed(todo, week.today, False) for todo in week.todos[:_TODOS]]
    if len(week.todos) > _TODOS:
        lines.append(f"- and {len(week.todos) - _TODOS} more (`dt todo list`)")
    return "\n".join(lines) or "- Nothing open."


def _tags(week: Week) -> dict[str, list[DayNotes]]:
    found: dict[str, tuple[str, list[DayNotes]]] = {}
    for day in week.days:
        for tag in day.tags:
            found.setdefault(tag.casefold(), (tag, []))[1].append(day)
    return {tag: days for _, (tag, days) in sorted(found.items())}


def tags_section(week: Week) -> str:
    return "\n".join(f"- #{tag} → " + ", ".join(_day_link(d.path, d.day) for d in days)
                     for tag, days in _tags(week).items()) or "- no tags"


def _agent_usd(data: dict) -> float:
    return sum(total["usd"] for total in data["agents"].values())


def cost_section(ctx: Ctx, week: Week) -> str:
    """The week's cost by category, day and device, the agents', and the week before."""
    data = costs.report(ctx, week.first, week.last)
    before = costs.report(ctx, week.first - dt.timedelta(days=7),
                          week.last - dt.timedelta(days=7))
    lines = cost_lines(ctx, data, by_day=True)
    if not (before["calls"] or before["agents"]):
        lines.append("- The week before: nothing recorded")
        return "\n".join(lines)

    def against(now: float, then: float) -> str:
        more = "more" if now >= then else "less"
        return f"{usd(then)} (this week {usd(abs(now - then))} {more})"

    said = f"- The week before: dt {against(data['usd'], before['usd'])}"
    if before["agents"] or data["agents"]:
        said += f" · your agents {against(_agent_usd(data), _agent_usd(before))}"
    return "\n".join([*lines, said])


# --- the flow ------------------------------------------------------------------------


def write(session: Session) -> dict[str, str]:
    ctx = session.ctx
    week = gather(ctx, session.day)
    answer = None
    if not week.empty:  # otherwise there is nothing to pay for or make up
        session.progress(STEP)
        answer = session.step(step_for(week)).data
    whole = complete(ctx, week.day)
    wrapped = whole and schedule.day_flags(ctx, week.day)[0]["wrapup_done"]
    session.info.update(week=week_name(week.first), partial=not whole)

    def front(path: str) -> None:
        values: dict = {"tags": list(_tags(week)),
                        "projects": sorted({p for d in week.days for p in d.projects},
                                           key=str.casefold)}
        if whole:
            values[WRAPPED] = wrapped
        vault.set_frontmatter(ctx, path, values)

    session.after.append(front)
    if answer:
        highlights = _bullets(answer["highlights"])
        accomplishments = _accomplishments(answer["accomplishments"], week.projects)
        agent_work = _bullets(answer["agent_work"], chat_summary.NONE)
        brag = _bullets(answer["brag_bullets"])
    else:
        highlights = "- Nothing noted this week."
        accomplishments, agent_work, brag = NOTHING, chat_summary.NONE, NOTHING
    return {SECTION: highlights, "Accomplishments": accomplishments,
            "Meetings": meetings_section(week), "Open Todos": todos_section(week),
            "Agent Work": agent_work, "Tags": tags_section(week),
            "Cost": cost_section(ctx, week), "Brag Bullets": brag}


def done(ctx: Ctx, day: dt.date) -> bool:
    return _front(ctx, day).get(DONE) is True


# --- weeks that ended without one ---------------------------------------------------


def _worked(ctx: Ctx, types: registry.Registry, first: dt.date) -> bool:
    """Whether there is anything of yours to roll up. An empty week is not missed."""
    for offset in range(7):
        path = registry.note_path(types, "daily", first + dt.timedelta(days=offset))
        try:
            text = vault.read(ctx, vault.locate(ctx, path))
        except (DtError, OSError):
            continue
        lines = markdown.split_lines(text or "")
        wrapped = plan._section(lines, "Wrap-Up")
        if wrapped and not wrapped.startswith("- Nothing noted today."):
            return True
        if any(plan._section(lines, name) for name in _YOURS):
            return True
    return False


def _since(ctx: Ctx) -> dt.date | None:
    """When the vault was set up: notes from before then were never dt's to roll up."""
    try:
        text = vault.read(ctx, discovery.MARKER)
        return dt.date.fromisoformat(str(markdown.read_frontmatter(text or "")["created"])[:10])
    except (DtError, OSError, KeyError, ValueError):
        return None


def _dismissed(ctx: Ctx, today: dt.date) -> set[str]:
    """Weeks you said to leave, on any device."""
    found = set()
    month = (today - dt.timedelta(weeks=MISSED_WEEKS + 2)).replace(day=1)
    while month <= today:
        for line in ledger.read(ctx, "costs", f"{month:%Y-%m}")[0]:
            ident = str(line.get("issue_id", ""))
            if line.get("kind") == "resolved" and ident.startswith(_DISMISSED):
                found.add(ident.removeprefix(_DISMISSED))
        month = (month + dt.timedelta(days=32)).replace(day=1)
    return found


def dismiss_week(ctx: Ctx, day: dt.date) -> str:
    """Stop pointing out that a week has no rollup. Returns the week's name."""
    name = week_name(day)
    issues.resolved(ctx, _DISMISSED + name, "dismissed")
    return name


def missed(ctx: Ctx) -> list[dict]:
    """Weeks that are over and have no rollup, newest first.

    One with an open issue, or waiting to be tried again, is already being dealt with.
    `early` means a rollup was written before the week ended and never brought up to date.
    """
    if not ctx.settings()["flows.weekly_rollup"] or ctx.vault.marker().read_only:
        return []
    types = registry.load(ctx.vault.root)
    if not {"daily", "weekly"} <= set(types.note_types):
        return []
    today = ctx.calendar().today()
    since, dismissed = _since(ctx), _dismissed(ctx, today)
    waiting = {day for flow, day, _ in issues.retries(ctx) if flow == STEP}
    found = []
    for back in range(MISSED_WEEKS + 1):
        first, sunday = bounds(today - dt.timedelta(weeks=back))
        last = anchor(ctx, first)
        if last >= today:  # the schedule still has its turn
            continue
        if since and last < since:
            break
        name = week_name(first)
        if (name in dismissed or last in waiting or done(ctx, first)
                or issues.for_flow(ctx, STEP, last) or not _worked(ctx, types, first)):
            continue
        path = vault.locate(ctx, registry.note_path(types, "weekly", first))
        lines = markdown.split_lines(vault.read(ctx, path) or "")
        found.append({"week": name, "from": first.isoformat(), "to": sunday.isoformat(),
                      "early": bool(plan._section(lines, SECTION))})
    return found


def after_wrapup(ctx: Ctx, day: dt.date, options: Options) -> dict | None:
    """The rollup that a week's last wrap-up writes (plan §9.4), if it is to be written."""
    if not ctx.settings()["flows.weekly_rollup"] or day != anchor(ctx, day):
        return None
    if not ctx.calendar().is_workday(day):
        return None
    front = _front(ctx, day)
    # One written without that day's wrap-up is written again, with it.
    if front.get(DONE) is True and front.get(WRAPPED) is not False:
        return None
    if issues.for_flow(ctx, STEP, day):
        return None
    try:
        return execute(ctx, STEP, day, Options(progress=options.progress))
    except (DtError, OSError) as error:
        return {"status": "failed", "message": str(error)}


register(Flow(STEP, "Weekly rollup", SECTION, write, DONE, steps=(STEP,), anchor=anchor,
              done=done, finished=complete))
