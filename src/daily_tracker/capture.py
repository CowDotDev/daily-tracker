"""Turning input into notes (plan §5.3). No model is involved (§20 rule 1).

What goes where comes from the vault's registry, so a new kind of entry or note
needs no code here.
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from pathlib import PurePosixPath

from . import capture_log, capture_queue, markdown, redact, registry, vault
from .capture_log import Origin
from .ctx import Ctx
from .dateparse import due_date
from .errors import DtError

MAX_INPUT = 1024 * 1024  # characters; anything bigger is a file, not a note
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_LANG = re.compile(r"^[A-Za-z0-9_+#.-]{0,20}$")
_TITLE_FROM_TEXT = 60
PLAN = ("daily", "Plan")  # where the answer to "What's the plan today?" goes
_PLAN_ITEM = re.compile(r"^(?:(?:[-*+]|\d{1,9}[.)])(?:[ \t]+|$))?(?:\[[ xX]?\](?:[ \t]+|$))?")


@dataclass
class Captured:
    kind: str
    path: str
    section: str | None = None
    linked_in: str | None = None
    time: str = ""
    redactions: list[dict] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    queued: int = 0  # read-only vault: how many captures are waiting, this one included

    def as_json(self) -> dict:
        return asdict(self)


class _Scrubber:
    """Cleans every piece of input and counts what was taken out."""

    def __init__(self, enabled: bool):
        self.enabled = enabled
        self.found: dict[str, int] = {}

    def __call__(self, text: str) -> str:
        if len(text) > MAX_INPUT:
            raise DtError("too_large", "that is more than 1 MB; keep it as a file instead")
        text = _CONTROL.sub("", text.replace("\r\n", "\n").replace("\r", "\n"))
        text = text.removeprefix("\ufeff")
        if self.enabled:
            text, found = redact.redact(text)
            for kind, count in found.items():
                self.found[kind] = self.found.get(kind, 0) + count
        return text

    def report(self) -> list[dict]:
        return [{"kind": kind, "count": count} for kind, count in sorted(self.found.items())]


def split_prefix(types: registry.Registry, text: str) -> tuple[str | None, str]:
    """`t: buy milk` -> ("todo", "buy milk"). No prefix: (None, text)."""
    items = [*types.entry_kinds.values(), *types.note_types.values()]
    for item in sorted((i for i in items if i.prefix), key=lambda i: -len(i.prefix)):
        head, rest = text[:len(item.prefix)], text[len(item.prefix):]
        if head.lower() == item.prefix.lower() and (not rest or rest[0].isspace()):
            return item.name, rest.strip()
    return None, text


def default_kind(types: registry.Registry) -> str:
    for kind in types.entry_kinds.values():
        if kind.default:
            return kind.name
    raise DtError("bad_registry", "no default entry kind")


def _title_from(text: str) -> str:
    """A short title for an entry that became a note."""
    first = next((line for line in text.split("\n") if line.strip()), "")
    first = first.strip().lstrip("#>*-+ ").strip()
    if len(first) > _TITLE_FROM_TEXT:
        cut = first[:_TITLE_FROM_TEXT].rsplit(" ", 1)[0]
        first = cut or first[:_TITLE_FROM_TEXT]
    return first or "Long entry"


def _wikilink(path: str, title: str) -> str:
    # Path-qualified, so another note with the same file name cannot steal it.
    shown = " ".join(re.sub(r"[\[\]|#^]", " ", title).split()) or "note"
    return f"[[{path.removesuffix('.md')}|{shown}]]"


def _now(ctx: Ctx) -> str:
    return ctx.calendar().now().strftime("%H:%M")


def _fill(pattern: str, **values: str) -> str:
    if not values.get("lang"):
        pattern = pattern.replace(" ({lang})", "")  # before filling in: "()" may be your text
    return re.sub(r"\{([a-z]+)\}", lambda m: values.get(m.group(1), ""), pattern)


def _append_line(ctx: Ctx, types: registry.Registry, note_name: str, section: str,
                 block: str) -> vault.Written:
    note = types.note_type(note_name)
    path = vault.ensure_note(ctx, note_name).path
    return vault.append_entry(ctx, path, section, block, list(note.sections))


def _record(ctx: Ctx, result: Captured, origin: Origin, text: str) -> None:
    """A ledger problem is reported, but the entry is already safe."""
    try:
        capture_log.record(ctx, origin, kind=result.kind, note=result.path,
                           section=result.section, text=text)
    except (DtError, OSError) as error:
        result.warnings.append(f"saved, but the capture ledger was not updated: {error}")


def _queue(ctx: Ctx, kind: str, scrub: _Scrubber, origin: Origin, item: dict) -> Captured:
    waiting = capture_queue.hold(ctx, item, origin)
    return Captured(kind, "", time=_now(ctx), redactions=scrub.report(), queued=waiting)


def capture_entry(ctx: Ctx, kind_name: str, text: str, *, due: str | None = None,
                  origin: Origin = Origin(), flush: bool = True) -> Captured:
    """A line in a section of the daily note: log, todo, thought and the like."""
    types = registry.load(ctx.vault.root)
    kind = types.entry_kinds.get(kind_name)
    if kind is None:
        raise DtError("unknown_kind", f"no entry kind called {kind_name!r}")
    values = ctx.settings()
    scrub = _Scrubber(values["capture.redact_on_save"])
    text = scrub(text).strip("\n").strip()
    if not text:
        raise DtError("empty", "nothing to capture: give the text, or pipe it in with --stdin")
    checkbox = "[ ]" in kind.format
    if due:
        if not checkbox:
            raise DtError("bad_option", "--due only applies to todos")
        day = due_date(due, ctx.calendar().today())
    if ctx.vault.marker().read_only:
        return _queue(ctx, kind.name, scrub, origin, {
            "op": "entry", "kind": kind.name, "text": text,
            "due": day.isoformat() if due else None})
    if flush:
        capture_queue.flush(ctx)  # older captures go in first
    if due:
        first, newline, rest = text.partition("\n")
        text = f"{first.rstrip()} 📅 {day.isoformat()}{newline}{rest}"

    lines = text.split("\n")
    too_long = len(lines) > values["capture.inline_max_lines"]
    if too_long and not checkbox and "note" in types.note_types:
        promoted = _write_note(ctx, types, "note", _title_from(text), scrub,
                               body=text, origin=origin, log_text=text)
        promoted.warnings.append("long entry: saved as a note and linked")
        return promoted

    time = _now(ctx)
    block = _fill(kind.format, time=time, text=lines[0].rstrip())
    block = "\n".join([block, *(f"  {line.rstrip()}" if line.strip() else "" for line in lines[1:])])
    with vault.write_lock(ctx):
        written = _append_line(ctx, types, kind.note, kind.section, markdown.contain(block))
        result = Captured(kind.name, written.path, kind.section, None, time,
                          scrub.report(), written.warnings)
        _record(ctx, result, origin, text)
    return result


def plan_items(text: str) -> list[str]:
    """What a plan lists: one thing per line, or separated by ";"."""
    parts = (_PLAN_ITEM.sub("", part.strip()).strip() for part in re.split(r"[;\n]", text))
    return [part for part in parts if part]


def capture_plan(ctx: Ctx, text: str, *, origin: Origin = Origin(),
                 flush: bool = True) -> tuple[Captured, int]:
    """Today's plan: each item under Plan, and as a todo. (What was saved, how many)."""
    types = registry.load(ctx.vault.root)
    scrub = _Scrubber(ctx.settings()["capture.redact_on_save"])
    items = plan_items(scrub(text))
    if not items:
        raise DtError("empty", "nothing to save: say what the plan is")
    if ctx.vault.marker().read_only:
        return _queue(ctx, "plan", scrub, origin,
                      {"op": "plan", "text": "\n".join(items)}), len(items)
    if flush:
        capture_queue.flush(ctx)
    note_name, section = PLAN
    block = markdown.contain("\n".join(f"- {item}" for item in items))
    with vault.write_lock(ctx):
        written = _append_line(ctx, types, note_name, section, block)
        result = Captured("plan", written.path, section, None, _now(ctx), [], written.warnings)
        _record(ctx, result, origin, "\n".join(items))
        for item in items:
            todo = capture_entry(ctx, "todo", item, origin=origin, flush=False)
            result.warnings += [w for w in todo.warnings if w not in result.warnings]
    result.redactions = scrub.report()
    return result, len(items)


def capture_note(ctx: Ctx, type_name: str, title: str, *, body: str = "", lang: str = "",
                 source: str = "", section: str | None = None,
                 origin: Origin = Origin(), flush: bool = True) -> Captured:
    """A note of its own, linked from the daily note.

    `section` puts the body under that heading instead of at the end.
    """
    types = registry.load(ctx.vault.root)
    note = types.note_type(type_name)
    if not note.uses_title:
        raise DtError("unknown_kind", f"{type_name} notes are not created by title")
    scrub = _Scrubber(ctx.settings()["capture.redact_on_save"])
    if ctx.vault.marker().read_only:
        title = " ".join(scrub(title).split())
        if not title:
            raise DtError("no_title", f"a {type_name} note needs a title")
        return _queue(ctx, type_name, scrub, origin, {
            "op": "note", "type": type_name, "title": title, "body": scrub(body),
            "lang": lang, "source": scrub(source), "section": section})
    if flush:
        capture_queue.flush(ctx)
    return _write_note(ctx, types, type_name, title, scrub, body=body, lang=lang,
                       source=source, section=section, origin=origin)


def _write_note(ctx: Ctx, types: registry.Registry, type_name: str, title: str,
                scrub: _Scrubber, *, body: str = "", lang: str = "", source: str = "",
                section: str | None = None, origin: Origin,
                log_text: str | None = None) -> Captured:
    note = types.note_type(type_name)
    title = " ".join(scrub(title).split())
    if not title:
        raise DtError("no_title", f"a {type_name} note needs a title")
    if not _LANG.match(lang):
        raise DtError("bad_option", "--lang is a short language name such as python")
    body = scrub(body).strip("\n")
    source = " ".join(scrub(source).split())

    front = {}
    if note.body == "code":
        repo = capture_log.project(ctx, origin)[1]
        front = {"lang": lang or None, "source": source or None, "repo": repo}

    def finish(text: str, eol: str) -> str:
        if front:
            text = markdown.update_frontmatter(text, front, eol, union=())
        if note.body == "code":
            return markdown.append_to_section(
                text, "Code", markdown.fenced(body, lang), list(note.sections), eol)
        if not body:
            return text
        if section:
            return markdown.append_to_section(
                text, section, markdown.contain(body), list(note.sections), eol)
        return text.rstrip("\r\n") + eol * 2 + eol.join(body.split("\n")) + eol

    time = _now(ctx)
    with vault.write_lock(ctx):
        created = vault.create_note(ctx, type_name, title, finish=finish)
        result = Captured(type_name, created.path, None, None, time, scrub.report(),
                          created.warnings)
        link = note.link_from
        if link:
            line = _fill(link["format"], time=time, text=title, lang=lang,
                         link=_wikilink(created.path, title))
            try:
                linked = _append_line(ctx, types, link["note"], link["section"],
                                      markdown.contain(line))
                result.linked_in = linked.path
                result.warnings += linked.warnings
            except (DtError, OSError) as error:
                result.warnings.append(f"note saved, but not linked: {error}")
        _record(ctx, result, origin, log_text if log_text is not None else title)
    return result


def language_of(filename: str) -> str:
    """The code-fence language for a file, from its extension."""
    suffix = PurePosixPath(filename).suffix.lstrip(".").lower()
    names = {"py": "python", "rs": "rust", "js": "javascript", "ts": "typescript",
             "sh": "bash", "yml": "yaml", "md": "markdown", "rb": "ruby", "kt": "kotlin",
             "cs": "csharp", "ps1": "powershell", "h": "c", "hpp": "cpp", "cc": "cpp",
             "txt": ""}
    lang = names.get(suffix, suffix)
    return lang if _LANG.match(lang) else ""
