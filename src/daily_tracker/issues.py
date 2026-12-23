"""Flows that ended without a result (plan §8.4).

The note itself carries the issue: a callout you can read in Obsidian and a hidden
marker that any device can find, so there is no other synced state. What the model
answered, and what it was sent, stay on the device that ran it.

A transient failure is not an issue yet: it is tried again for two hours first.
"""

from __future__ import annotations

import datetime as dt
import json
import re
import secrets
from dataclasses import asdict, dataclass

from . import costs, device_state, discovery, ledger, llm, markdown, registry, vault
from .ctx import Ctx
from .errors import DtError
from .platform import fs

BACKOFF_SECONDS = (30, 120, 600)
BACKOFF_THEN = 1800
BACKOFF_WINDOW = dt.timedelta(hours=2)
SCAN_DAYS = 45
_MARKER = re.compile(r"^<!-- dt:issue (?P<attrs>[^>]*?) *-->\s*$")
_ATTRIBUTE = re.compile(r"([a-z]+)=(\S+)")
_LABELS = {"plan": "Briefing", "wrapup": "Wrap-up", "weekly": "Weekly rollup",
           "chat_summary": "Agent Chat Summary"}


@dataclass(frozen=True)
class Issue:
    id: str
    flow: str
    klass: str  # transient, account or quality
    step: str
    attempts: int
    device: str
    cost: float
    input: int  # tokens the step sends, for estimates on any device
    model: str
    date: str
    path: str = ""
    section: str = ""
    message: str = ""

    def as_json(self) -> dict:
        data = asdict(self)
        data["class"] = data.pop("klass")
        data["label"] = title(self.flow, self.step)
        return data


def title(flow: str, step: str) -> str:
    """What an issue is about, as the app and notifications name it."""
    return _LABELS.get(step) or _LABELS.get(flow, flow)


def note_type_of(flow: str) -> str:
    return "weekly" if flow == "weekly" else "daily"


def new_id(flow: str, day: dt.date) -> str:
    return f"{day.isoformat()}-{flow}-{secrets.token_hex(2)}"


def _one_line(text: str) -> str:
    return " ".join(text.replace("<!--", "").replace("-->", "").split())


def block(issue: Issue, label: str) -> str:
    spent = f" Cost so far: ${issue.cost:.4f}." if issue.cost else ""
    marker = (f"<!-- dt:issue id={issue.id} flow={issue.flow} class={issue.klass} "
              f"step={issue.step} attempts={issue.attempts} device={issue.device} "
              f"cost={issue.cost:.6f} input={issue.input} model={issue.model} -->")
    return "\n".join([
        f"> [!warning] {label} needs attention",
        f"> {_one_line(issue.message)}{spent}",
        f"> Run `dt issues retry {issue.id}`, or `dt issues dismiss {issue.id}` to write it "
        "yourself.",
        marker,
    ])


def _spans(lines: list[str], first: int, end: int):
    """(start, stop, attributes) of every issue block between two lines."""
    for index in range(first, end):
        found = _MARKER.match(lines[index].rstrip("\r\n"))
        if not found:
            continue
        start = index
        while start > first and lines[start - 1].startswith(">"):
            start -= 1
        yield start, index + 1, dict(_ATTRIBUTE.findall(found.group("attrs")))


def _number(value: str, kind):
    try:
        return kind(value)
    except (TypeError, ValueError):
        return kind(0)


def _parse(lines: list[str], start: int, stop: int, attrs: dict, path: str,
           section: str) -> Issue | None:
    if not all(attrs.get(key) for key in ("id", "flow", "class")):
        return None
    quoted = [line.rstrip("\r\n").removeprefix(">").strip() for line in lines[start:stop - 1]]
    message = quoted[1] if len(quoted) > 1 else ""
    return Issue(
        attrs["id"], attrs["flow"], attrs["class"], attrs.get("step", attrs["flow"]),
        _number(attrs.get("attempts"), int), attrs.get("device", ""),
        _number(attrs.get("cost"), float), _number(attrs.get("input"), int),
        attrs.get("model", ""), attrs["id"][:10], path, section,
        re.sub(r" Cost so far: \$[0-9.]+\.$", "", message))


def in_text(note: registry.NoteType, text: str, path: str) -> list[Issue]:
    """The open issues written into one note."""
    if "dt:issue" not in text:
        return []
    lines = markdown.split_lines(text)
    found = []
    # Only generated sections: your own lines may quote a marker.
    for section in note.generated_sections:
        span = markdown.find_section(lines, section)
        if span:
            for start, stop, attrs in _spans(lines, span[0] + 1, span[1]):
                issue = _parse(lines, start, stop, attrs, path, section)
                if issue:
                    found.append(issue)
    return found


def estimates(issue: Issue, values) -> dict:
    """What a retry would cost, on the usual model and on the escalation model."""
    normal = llm.model_for(values, issue.step)
    offer = issue.klass == "quality" and values["llm.escalation"] != "never"
    pricier = values["llm.escalation_model"]
    return {name: None if model is None else
            {"model": model, "label": costs.label(model), "usd": costs.estimate(model, issue.input)}
            for name, model in (("retry", normal),
                                ("escalate", pricier if offer and pricier != normal else None))}


def _in_note(ctx: Ctx, types: registry.Registry, type_name: str, day: dt.date) -> list[Issue]:
    path = vault.locate(ctx, registry.note_path(types, type_name, day))
    text = vault.read(ctx, path)
    return [] if text is None else in_text(types.note_type(type_name), text, path)


def scan(ctx: Ctx, days: int = SCAN_DAYS) -> list[Issue]:
    """Open issues in the recent daily and weekly notes, newest first."""
    types = registry.load(ctx.vault.root)
    today = ctx.calendar().today()
    found: dict[str, Issue] = {}
    for back in range(days):
        day = today - dt.timedelta(days=back)
        for type_name in ("daily", "weekly"):
            if type_name in types.note_types:
                found.update((i.id, i) for i in _in_note(ctx, types, type_name, day))
    return sorted(found.values(), key=lambda i: (i.date, i.id), reverse=True)


def for_flow(ctx: Ctx, flow: str, day: dt.date) -> Issue | None:
    types = registry.load(ctx.vault.root)
    type_name = note_type_of(flow)
    if type_name not in types.note_types:
        return None
    return next((i for i in _in_note(ctx, types, type_name, day) if i.flow == flow), None)


def get(ctx: Ctx, issue_id: str) -> Issue:
    for issue in scan(ctx):
        if issue.id == issue_id:
            return issue
    raise gone(ctx, issue_id)


def without_blocks(body: str) -> str:
    """A section's text with no issue placeholder in it: that is not content."""
    lines = markdown.split_lines(body)
    for start, stop, _ in reversed(list(_spans(lines, 0, len(lines)))):
        del lines[start:stop]
    return "".join(lines)


# --- writing the note ------------------------------------------------------------


def _drop(lines: list[str], section: str, flow: str) -> bool:
    """Remove this flow's block from the section. True if there was one."""
    span = markdown.find_section(lines, section)
    if not span:
        return False
    found = [(start, stop) for start, stop, attrs in _spans(lines, span[0] + 1, span[1])
             if attrs.get("flow") == flow]
    for start, stop in reversed(found):
        if stop < len(lines) and not lines[stop].strip():
            stop += 1  # the blank line that set it apart
        del lines[start:stop]
    return bool(found)


def put(ctx: Ctx, issue: Issue, *, label: str, section: str, day: dt.date) -> Issue:
    """Write the placeholder above whatever the section already holds."""
    types = registry.load(ctx.vault.root)
    type_name = note_type_of(issue.flow)
    note = types.note_type(type_name)
    path = vault.ensure_note(ctx, type_name, day).path

    def change(text: str, eol: str) -> str:
        lines = markdown.split_lines(text)
        _drop(lines, section, issue.flow)
        span = markdown.find_section(lines, section)
        body = "".join(lines[span[0] + 1:span[1]]).replace("\r\n", "\n").strip("\n") if span else ""
        content = block(issue, label) + (f"\n\n{body}" if body else "")
        return markdown.replace_section("".join(lines), section, content,
                                        list(note.sections or note.generated_sections), eol)

    if section not in note.generated_sections:
        raise DtError("not_generated", f"{section!r} is yours; code only appends to it")
    vault.edit(ctx, path, change)
    return Issue(**{**asdict(issue), "path": path, "section": section})


def clear(ctx: Ctx, issue: Issue) -> None:
    def change(text: str, eol: str) -> str:
        lines = markdown.split_lines(text)
        return "".join(lines) if _drop(lines, issue.section, issue.flow) else text

    vault.edit(ctx, issue.path, change)


# --- what stays on this device ------------------------------------------------------


def _details_path(ctx: Ctx, issue_id: str):
    if not re.fullmatch(r"[A-Za-z0-9_-]+", issue_id):
        raise DtError("no_such_issue", "not an issue id")
    return ctx.state_dir / "issues" / f"{issue_id}.json"


def save_details(ctx: Ctx, issue_id: str, details: dict) -> None:
    fs.atomic_write(_details_path(ctx, issue_id), json.dumps(details).encode("utf-8"))


def details(ctx: Ctx, issue_id: str) -> dict | None:
    try:
        return json.loads(_details_path(ctx, issue_id).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


# --- resolving ------------------------------------------------------------------


def resolved(ctx: Ctx, issue_id: str, how: str) -> None:
    """Note on this device's ledger that the issue is closed, and forget its details."""
    ledger.append(ctx, "costs", {"kind": "resolved", "issue_id": issue_id, "resolution": how})
    _details_path(ctx, issue_id).unlink(missing_ok=True)


def gone(ctx: Ctx, issue_id: str) -> DtError:
    """Why an issue is not open: resolved, and where, or never seen."""
    today = ctx.calendar().today()
    months = {f"{today:%Y-%m}", f"{today.replace(day=1) - dt.timedelta(days=1):%Y-%m}"}
    for month in sorted(months, reverse=True):
        for line in ledger.read(ctx, "costs", month)[0]:
            if line.get("kind") == "resolved" and line.get("issue_id") == issue_id:
                names = {d["device_id"]: d.get("name")
                         for d in discovery.list_devices(ctx.vault.root)}
                device = line.get("device")
                return DtError("already_resolved",
                               f"already resolved on {names.get(device) or device}")
    return DtError("no_such_issue", f"no open issue {issue_id}")


# --- transient failures ------------------------------------------------------------


def _utc(ctx: Ctx) -> dt.datetime:
    return ctx.clock.now().astimezone(dt.timezone.utc)


def _key(flow: str, day: dt.date) -> str:
    return f"{flow} {day.isoformat()}"


def back_off(ctx: Ctx, flow: str, day: dt.date) -> dt.datetime | None:
    """Count a transient failure: when to try again, or None to give up."""
    now = _utc(ctx)
    with device_state.editing(ctx, "retries") as state:
        entry = state.get(_key(flow, day)) or {"first": now.isoformat(), "failures": 0}
        if now - dt.datetime.fromisoformat(entry["first"]) >= BACKOFF_WINDOW:
            state.pop(_key(flow, day), None)
            return None
        entry["failures"] += 1
        count = entry["failures"]
        wait = BACKOFF_SECONDS[count - 1] if count <= len(BACKOFF_SECONDS) else BACKOFF_THEN
        at = now + dt.timedelta(seconds=wait)
        state[_key(flow, day)] = entry | {"next": at.isoformat()}
    return at


def retries(ctx: Ctx) -> list[tuple[str, dt.date, dt.datetime]]:
    """(flow, day, not before) of everything that waits to be tried again."""
    found = []
    for key, entry in device_state.load(ctx, "retries").items():
        try:
            flow, day = key.split(" ")
            found.append((flow, dt.date.fromisoformat(day),
                          dt.datetime.fromisoformat(entry["next"])))
        except (ValueError, KeyError, TypeError):
            continue
    return found


def stop_retrying(ctx: Ctx, flow: str, day: dt.date) -> None:
    with device_state.editing(ctx, "retries") as state:
        state.pop(_key(flow, day), None)
