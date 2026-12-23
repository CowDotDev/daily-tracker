"""The evening flow: Agent Chat Summary, Wrap-Up, Tags and Cost (plan §9.4).

Two model calls, each kept once it passes, so that a rerun pays only for what
failed. Code finds the entries, applies your tag rules and writes the cost; the
second call writes the wrap-up and picks topic tags from your vocabulary.
"""

from __future__ import annotations

import datetime as dt
import re

from .. import costs, issues, markdown, resources, tagging, todos, vault
from ..ctx import Ctx
from ..harness import registry as agents
from ..llm import guard
from . import Flow, Options, Session, chat_summary, register

SECTION = "Wrap-Up"
COST = "Cost"
STEP = "wrapup"
PARTS = ("Accomplishments", "In progress", "Candidates for tomorrow")
NOTHING = "- Nothing noted today."
_ENTRIES, _ENTRY_CHARS = 250, 300
_NOTES, _NOTE_CHARS = 20, 600
_SUMMARY_CHARS = 9000
_TODOS = 30
_POINT = re.compile(r"^\s*(?:(?:[-*+]|\d{1,9}[.)])[ \t]+(?:\[[ xX]?\][ \t]*)?)?")
_HEADING = re.compile(r"^\s*#{1,6}[ \t]+(.*?)[ \t:]*$")
_TASKS = {"plan": "briefing", "chat_summary": "agent summary", "wrapup": "wrap-up",
          "weekly": "weekly rollup", "meeting_tidy": "meeting tidy", "test": "connection test"}

_TAGGED = {"type": "array", "items": {
    "type": "object", "required": ["id", "tags"],
    "properties": {"id": {"type": "string"},
                   "tags": {"type": "array", "items": {"type": "string"}}}}}
SCHEMA = {
    "type": "object",
    "required": ["wrapup_md", "entry_tags", "note_tags", "day_topics", "suggested_new_tags"],
    "properties": {
        "wrapup_md": {"type": "string"},
        "entry_tags": _TAGGED,
        "note_tags": _TAGGED,
        "day_topics": {"type": "array", "items": {"type": "string"}},
        "suggested_new_tags": {"type": "array", "items": {
            "type": "object", "required": ["tag"],
            "properties": {"tag": {"type": "string"},
                           "ids": {"type": "array", "items": {"type": "string"}}}}},
    },
}


# --- the call ------------------------------------------------------------------------


def _squashed(text: str, chars: int) -> str:
    text = " ".join(text.split())
    return text if len(text) <= chars else text[:chars - 1].rstrip() + "…"


def prompt_for(found: tagging.Day, rule: tagging.Rules, summary: str,
               open_todos: list[str]) -> str:
    parts = []
    if found.entries:
        lines = [f"[{e.id}] ({' '.join(filter(None, (e.section, e.time)))}) "
                 f"{_squashed(e.text, _ENTRY_CHARS)}" for e in found.entries[-_ENTRIES:]]
        parts.append("### Your entries\n" + "\n".join(lines))
    if found.notes:
        blocks = [f"[{n.id}] {n.type} “{n.title}”: {_squashed(n.text, _NOTE_CHARS)}"
                  for n in found.notes[:_NOTES]]
        parts.append("### Notes made today\n" + "\n".join(blocks))
    if summary:
        parts.append("### Sessions with coding agents today\n" + summary[:_SUMMARY_CHARS])
    if open_todos:
        parts.append("### Todos still open\n" + "\n".join(open_todos[:_TODOS]))
    template = (resources.folder("prompts") / "wrapup.md").read_text(encoding="utf-8")
    values = {"today": f"{found.day:%a} {found.day.day} {found.day:%b %Y}",
              "vocabulary": ", ".join(rule.vocabulary) or "(empty)",
              "notes": "\n\n".join(parts)}
    # One pass, so a note that says "{notes}" is just text.
    return re.sub(r"\{(today|vocabulary|notes)\}", lambda m: values[m[1]], template)


def step_for(found: tagging.Day, rule: tagging.Rules, summary: str,
             open_todos: list[str]) -> guard.Step:
    entries = {e.id for e in found.entries}
    notes = {n.id for n in found.notes}

    def in_vocabulary(answer: guard.Answer) -> bool:
        data = answer.data
        used = [*data["day_topics"], *(t for key in ("entry_tags", "note_tags")
                                       for item in data[key] for t in item["tags"])]
        return all(rule.topic(tag) for tag in used)

    def ids_exist(answer: guard.Answer) -> bool:
        return ({item["id"] for item in answer.data["entry_tags"]} <= entries
                and {item["id"] for item in answer.data["note_tags"]} <= notes)

    checks = (*(guard.heading(title, "wrapup_md") for title in PARTS),
              guard.Check("Only tags from your vocabulary", in_vocabulary),
              guard.Check("Only entries and notes that exist are tagged", ids_exist))
    return guard.Step(STEP, prompt_for(found, rule, summary, open_todos), checks, schema=SCHEMA,
                      max_words=min(2000, 450 + 6 * (len(entries) + len(notes))))


def tidy(text: str) -> str:
    """The three headings and their points, whatever else came with them."""
    points: dict[str, list[str]] = {title.casefold(): [] for title in PARTS}
    current = None
    for line in text.replace("\r\n", "\n").split("\n"):
        heading = _HEADING.match(line)
        if heading:
            current = points.get(heading[1].strip().casefold())
            continue
        said = " ".join(_POINT.sub("", line).replace("<!--", "").replace("-->", "").split())
        if current is not None and said and not said.startswith(("```", "~~~")):
            current.append(f"- {said}")  # never a checkbox: it would be a todo
    return "\n".join(f"### {title}\n" + "\n".join(points[title.casefold()] or ["- nothing noted"])
                     for title in PARTS)


# --- what code writes itself ---------------------------------------------------------


def usd(value: float) -> str:
    return f"${value:.4f}"


def _many(count: int, word: str) -> str:
    return f"{count} {word}{'s' * (count != 1)}"


def _tokens(value: int) -> str:
    if value < 1000:
        return str(value)
    return f"{value / 1000:.1f}k" if value < 1_000_000 else f"{value / 1_000_000:.1f}M"


def cost_section(ctx: Ctx, day: dt.date) -> str:
    """The day's cost over all devices: dt's own, then your agents' apart from it."""
    return "\n".join(cost_lines(ctx, costs.report(ctx, day, day)))


def cost_lines(ctx: Ctx, data: dict, by_day: bool = False) -> list[str]:
    """A cost report as the notes write it."""
    lines = [f"- dt: {usd(data['usd'])} ({_many(data['calls'], 'call')})"]
    if data["by_category"]:
        lines.append("  - by task: " + " · ".join(
            f"{_TASKS.get(key, key)} {usd(group['usd'])}"
            for key, group in data["by_category"].items()))
        if by_day:
            lines.append("  - by day: " + " · ".join(
                f"{dt.date.fromisoformat(key):%a} {usd(group['usd'])}"
                for key, group in sorted(data["by_day"].items())))
        lines.append("  - by device: " + " · ".join(
            f"{group['name']} {usd(group['usd'])}" for group in data["by_device"].values()))
    lines += [f"- {x['attempt']}: {_many(x['calls'], 'call')} · {x['model']} · {usd(x['usd'])}"
              for x in data["extra"]]
    if data["unpriced"]:
        lines.append(f"- {_many(data['unpriced'], 'call')} on a model with no known price")
    if data["agents"]:
        lines.append("- Your agents, at list prices (not part of dt's total)")
        names = {source.id: source.name for source in agents.sources(ctx)}
        for key, total in data["agents"].items():
            lines.append(f"  - {names.get(key, key)}: {_agent(total)}")
    return lines


def _agent(total: dict) -> str:
    tokens = sum(total[key] for key in
                 ("input_tokens", "cached_tokens", "cache_write_tokens", "output_tokens"))
    said = _many(total["sessions"], "session")
    if not tokens:
        return f"{said}, usage not recorded"
    said += f", {_tokens(tokens)} tokens, {usd(total['usd'])}"
    if total["unpriced_tokens"]:
        said += f" ({_tokens(total['unpriced_tokens'])} tokens with no known price)"
    devices = total["by_device"].values()
    if len(devices) > 1:
        said += " (" + " · ".join(f"{d['name']} {usd(d['usd'])}" for d in devices) + ")"
    return said


# --- the flow ------------------------------------------------------------------------


def _summary(session: Session, found: tagging.Day):
    text, collected = chat_summary.summarize(session)
    old = issues.without_blocks(found.sections.get(chat_summary.SECTION, "")).strip()
    # Another device's sessions are not visible here: with none of its own, this one
    # leaves what is written.
    if not collected.sessions and old and not old.startswith(chat_summary.NONE):
        text = old
    return text, collected


def write(session: Session) -> dict[str, str]:
    ctx, day = session.ctx, session.day
    rule = tagging.rules(ctx.settings())
    found = tagging.read_day(ctx, day)
    session.progress("chat_summary")
    summary, collected = _summary(session, found)
    if session.options.only == chat_summary.STEP:
        session.info.update(sessions=len(collected.sessions), warnings=collected.warnings)
        return {chat_summary.SECTION: summary, COST: cost_section(ctx, day)}
    session.keep(chat_summary.SECTION, summary)

    repos = tagging.session_repos(collected.sessions, rule)
    old = found.sections.get(tagging.SECTION, "")

    def tags_without_the_model() -> str:
        tagged = tagging.build(rule, found, repos)
        tagging.merge_earlier(rule, tagged, old)
        return tagging.render(tagged)

    session.keep(tagging.SECTION, tags_without_the_model)
    session.keep(COST, lambda: cost_section(ctx, day))
    session.progress("wrapup", sessions=len(collected.sessions))

    answer = None
    if found.entries or found.notes or collected.sessions:
        mine = [f"- {t.text}" for t in todos.scan(ctx)]
        said = summary if summary.strip() and not summary.startswith(chat_summary.NONE) else ""
        answer = session.step(step_for(found, rule, said, mine)).data
    tagged = tagging.build(rule, found, repos, answer)
    session.progress("cost")

    warnings = list(collected.warnings)
    session.info.update(sessions=len(collected.sessions), entries=len(found.entries),
                        warnings=warnings)

    def tag(path: str) -> None:
        vault.set_frontmatter(ctx, path, tagging.daily_frontmatter(tagged))
        for note, tags in tagged.note_tags.items():
            warnings.extend(tagging.tag_note(ctx, note, tags))

    session.after.append(tag)
    return {chat_summary.SECTION: summary,
            SECTION: tidy(answer["wrapup_md"]) if answer else NOTHING,
            tagging.SECTION: tagging.render(tagged),
            COST: cost_section(ctx, day)}


# --- reading it back -----------------------------------------------------------------


def written(ctx: Ctx, day: dt.date) -> str:
    """The Wrap-Up section of a day, without any issue placeholder."""
    lines = markdown.split_lines(vault.read(ctx, tagging.daily_path(ctx, day)) or "")
    span = markdown.find_section(lines, SECTION)
    if not span:
        return ""
    body = "".join(lines[span[0] + 1:span[1]]).replace("\r\n", "\n")
    return issues.without_blocks(body).strip()


def _then(ctx: Ctx, day: dt.date, options: Options) -> dict | None:
    from . import weekly

    return weekly.after_wrapup(ctx, day, options)


register(Flow("wrapup", "Wrap-up", SECTION, write, "wrapup_done",
              steps=(chat_summary.STEP, STEP), then=_then,
              places={chat_summary.STEP: ("Agent Chat Summary", chat_summary.SECTION)}))
