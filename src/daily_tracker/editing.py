"""What the app's editor needs to know about a note (plan §11).

The app has no rules of its own: which part of a file is frontmatter, which keys
you may change, which sections `dt` writes and how to write them again, what a
failed step offers, and what a paste has to lose all come from here.
"""

from __future__ import annotations

import datetime as dt
import statistics
from pathlib import Path

from . import costs, issues, llm, markdown, redact, registry, tagging
from .capture import _LANG
from .ctx import Ctx
from .errors import DtError
from .platform import fs

_BOM = "\ufeff"
# Which flow writes each model-written section, per note type: the command that
# writes it again, the cost category, and every section that command replaces.
_WRITERS = {
    "daily": {
        "Morning Briefing": ("plan", "plan", ("Morning Briefing", "Standup")),
        "Standup": ("plan", "plan", ("Morning Briefing", "Standup")),
        "Agent Chat Summary": ("chat_summary", "chat_summary", ("Agent Chat Summary",)),
        "Wrap-Up": ("wrap", "wrapup", ("Agent Chat Summary", "Wrap-Up", "Tags", "Cost")),
    },
    "weekly": {name: ("week", "weekly", ("Highlights", "Accomplishments", "Meetings",
                                         "Open Todos", "Agent Work", "Tags", "Cost",
                                         "Brag Bullets"))
               for name in ("Highlights", "Accomplishments", "Brag Bullets")},
}
# What a section is guessed to send when there is no earlier call to go by.
_TYPICAL_TOKENS = 3000


def _split(content: str) -> tuple[str, str]:
    """The byte order mark and frontmatter, and the rest.

    A closing "---" with nothing after it stays in the text: typing after the
    frontmatter would otherwise join it.
    """
    bom = _BOM if content.startswith(_BOM) else ""
    lines = markdown.split_lines(content[len(bom):])
    end = markdown.frontmatter_end(lines)
    if end and not lines[end - 1].endswith("\n"):
        end = 0
    front = bom + "".join(lines[:end])
    return front, content[len(front):]


def _shown(value) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, list):
        return " ".join(_shown(item) for item in value)
    return str(value)


def properties(data: dict) -> list[dict]:
    """Frontmatter as the Properties header lists it. Code owns all but these."""
    mine = {"tags", "lang"} if data.get("type") == "snippet" else {"tags"}
    return [{"key": str(key), "value": _shown(value), "owned": key not in mine}
            for key, value in data.items()]


def _typical(ctx: Ctx, category: str) -> int:
    """What this step has been sending lately."""
    today = ctx.calendar().today()
    found, _ = costs.lines(ctx, today - dt.timedelta(days=30), today)
    sent = [sum(line.get(k, 0) for k in ("input_tokens", "cached_tokens",
                                         "cache_write_tokens"))
            for line in found if line.get("category") == category]
    if not sent:
        return _TYPICAL_TOKENS
    return max(int(statistics.median(sent)) - costs.OVERHEAD_TOKENS, 1000)


def _models(ctx: Ctx, category: str) -> list[dict]:
    values = ctx.settings()
    usual = llm.model_for(values, category)
    size = _typical(ctx, category)
    return [{"model": model, "label": costs.label(model), "usd": costs.estimate(model, size)}
            for model in dict.fromkeys((usual, values["llm.escalation_model"]))]


def _command(flow: str, front: dict) -> list[str]:
    """The `dt` arguments that write a flow's sections again, or none."""
    if flow == "week":
        week = str(front.get("week") or "")
        return ["week", "--headless", "--refresh", "--week", week] if week else []
    day = str(front.get("date") or "")[:10]
    if not day:
        return []
    if flow == "plan":
        return ["plan", "--headless", "--refresh", "--date", day]
    only = ["--only", "chat_summary"] if flow == "chat_summary" else ["--refresh"]
    return ["wrap", "--headless", *only, "--date", day]


def _generated(ctx: Ctx, note: registry.NoteType, front: dict) -> list[dict]:
    found = []
    for section in note.generated_sections:
        writer = _WRITERS.get(note.name, {}).get(section)
        run = _command(writer[0], front) if writer else []
        found.append({"section": section, "run": run,
                      "rewrites": list(writer[2]) if run else [],
                      "regenerate": _models(ctx, writer[1]) if run else []})
    return found


def describe(ctx: Ctx, read: dict) -> dict:
    """What `dt read --json` adds. A broken note still opens, with a warning."""
    content = read["content"]
    front_text, _ = _split(content)
    found = {"file": str(ctx.vault.root / read["path"]), "vault": ctx.vault.marker().name,
             "body_start": len(front_text.encode("utf-8")), "type": "", "properties": [],
             "generated": [], "issues": [], "tags": [], "warnings": list(read["warnings"])}
    try:
        found["tags"] = [str(t).lstrip("#") for t in ctx.settings()["tags.vocabulary"]]
        front = markdown.read_frontmatter(content)
        found["type"] = str(front.get("type") or "")
        found["properties"] = properties(front)
        note = registry.load(ctx.vault.root).note_types.get(found["type"])
        if note:
            found["generated"] = _generated(ctx, note, front)
            found["issues"] = [
                {"id": issue.id, **issues.estimates(issue, ctx.settings())}
                for issue in issues.in_text(note, content, read["path"])]
    except DtError as error:
        found["warnings"].append(error.message)
    return found


def _tags(value: str, held: list) -> list[str]:
    """The tags typed into the Properties header; ones already there stay as they were."""
    old = {str(tag).lstrip("#").casefold(): str(tag) for tag in held}
    found = {}
    for word in value.replace(",", " ").split():
        name = word.lstrip("#")
        tag = old.get(name.casefold()) or tagging.sanitize(name)
        if not tag:
            raise DtError("bad_value",
                          f"{word!r} cannot be a tag: use letters, digits, - and /")
        found.setdefault(tag.casefold(), tag)
    return list(found.values())


def set_property(front: str, key: str, value: str) -> dict:
    """Change one of your keys in a note's frontmatter. The caller saves it."""
    bom = _BOM if front.startswith(_BOM) else ""
    text = front[len(bom):]
    current = markdown.read_frontmatter(text)
    if key == "tags":
        held = current.get("tags") or []
        new = _tags(value, held if isinstance(held, list) else [held])
    elif key == "lang" and current.get("type") == "snippet":
        new = value.strip()
        if not _LANG.match(new):
            raise DtError("bad_value", "lang is a short language name such as python")
        new = new or None
    else:
        raise DtError("read_only_property", f"{key} is written by dt")
    changed = markdown.update_frontmatter(text, {key: new}, fs.detect_eol(text), union=())
    return {"front": bom + changed,
            "properties": properties(markdown.read_frontmatter(changed))}


def clean_paste(ctx: Ctx, text: str) -> dict:
    """What a paste should be once secrets are out of it."""
    if not ctx.settings()["capture.redact_on_save"]:
        return {"text": text, "redactions": {}}
    text, found = redact.redact(text)
    return {"text": text, "redactions": found}


def copy_name(folder: Path, name: str) -> str:
    """A free name beside `name`, for saving your text next to a changed file."""
    stem = fs.safe_name(name.removesuffix(".md"), max_chars=100, max_bytes=180)
    for number in range(1, 1000):
        tried = f"{stem} (copy{'' if number == 1 else f' {number}'}).md"
        if not fs.taken(folder, tried):
            return tried
    raise DtError("bad_path", f"there are too many copies of {name}")
