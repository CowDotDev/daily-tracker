"""The Agent Chat Summary (plan §10.6): one call over the day's condensed sessions.

Code reads the logs, writes the agent and session names and the warnings; the model
only says goal, outcome and what is left for each. It is a step of the wrap-up,
not a flow of its own.
"""

from __future__ import annotations

import datetime as dt
import re

from .. import resources
from ..harness import collect, condense, usage
from ..llm import guard
from . import Session

SECTION = "Agent Chat Summary"
STEP = "chat_summary"
NONE = "- No agent sessions."
_THEMES = 4
_LINE = 200
_BOX = re.compile(r"^(?:\[[ xX]?\]\s*)+")

SCHEMA = {
    "type": "object",
    "required": ["sessions", "themes"],
    "properties": {
        "sessions": {"type": "array", "items": {
            "type": "object", "required": ["id", "goal", "outcome", "open"],
            "properties": {key: {"type": "string"}
                           for key in ("id", "goal", "outcome", "open")}}},
        "themes": {"type": "array", "items": {"type": "string"}},
    },
}


def prompt_for(digests: list[condense.Digest]) -> str:
    template = (resources.folder("prompts") / "chat_summary.md").read_text(encoding="utf-8")
    values = {"count": str(len(digests)), "sessions": "\n\n".join(d.text for d in digests)}
    # One pass, so a session that says "{count}" is just text.
    return re.sub(r"\{(count|sessions)\}", lambda m: values[m[1]], template)


def step_for(digests: list[condense.Digest]) -> guard.Step:
    wanted = sorted(d.ref for d in digests)

    def each_once(answer: guard.Answer) -> bool:
        return sorted(item["id"] for item in answer.data["sessions"]) == wanted

    def each_said(answer: guard.Answer) -> bool:
        return all(item["goal"].strip() and item["outcome"].strip()
                   for item in answer.data["sessions"])

    checks = (guard.Check("One entry for each session, none added", each_once),
              guard.Check("A goal and an outcome for each", each_said))
    return guard.Step(STEP, prompt_for(digests), checks, schema=SCHEMA,
                      max_words=min(2200, 150 + 70 * len(digests)))


def _one_line(text: str, chars: int = _LINE) -> str:
    """Text from the model or a log, made safe to put in a bullet."""
    text = " ".join(str(text).split()).replace("<!--", "").replace("-->", "")
    text = _BOX.sub("", text)  # never a checkbox: it would be a todo
    return text if len(text) <= chars else text[:chars - 1].rstrip() + "…"


def render(found: collect.Collected, digests: list[condense.Digest], answer: dict,
           left: list) -> str:
    said = {item["id"]: item for item in answer["sessions"]}
    by_agent: dict[str, list[str]] = {}
    for digest in digests:
        session, item = digest.session, said[digest.ref]
        facts = ", ".join(part for part in
                          (session.repo, condense.surface_of(session), condense.span(session))
                          if part)
        lines = by_agent.setdefault(found.names.get(session.adapter, session.adapter), [])
        lines.append(f"- **{_one_line(condense.title_of(session)).replace('*', '')}**"
                     + f" ({facts}): {_one_line(item['goal'])} → {_one_line(item['outcome'])}")
        if item["open"].strip():
            lines.append(f"  - Open: {_one_line(item['open'])}")
    blocks = [f"### {name}\n" + "\n".join(lines) for name, lines in by_agent.items()]
    if left:
        titles = "; ".join(_one_line(condense.title_of(s), 60) for s in left[:10])
        blocks.append(f"Not summarized: {len(left)} more session{'s' * (len(left) > 1)} "
                      f"({titles}{'; …' if len(left) > 10 else ''}).")
    themes = [_one_line(t, 40) for t in answer["themes"] if t.strip()][:_THEMES]
    if themes:
        blocks.append(f"Themes: {', '.join(themes)}")
    blocks += _warnings(found)
    return "\n\n".join(blocks)


def _warnings(found: collect.Collected) -> list[str]:
    return ["\n".join(f"> {warning}" for warning in found.warnings)] if found.warnings else []


def gather(session: Session) -> collect.Collected:
    """The day's sessions, with their usage written to the ledger."""
    found = collect.collect(session.ctx, session.day)
    usage.record(session.ctx, found)  # known whatever the model then does
    return found


def summarize(session: Session) -> tuple[str, collect.Collected]:
    """The section's text and the sessions behind it.

    Raises `guard.StepFailed` if the call does not come off.
    """
    found = gather(session)
    if not found.sessions:
        return "\n\n".join([NONE, *_warnings(found)]), found
    digests, left = condense.digests(found.sessions, found.names)
    answer = session.step(step_for(digests))
    return render(found, digests, answer.data, left), found


def section(session: Session) -> str:
    return summarize(session)[0]
