"""Ledgers: one Markdown file per device per month (plan §14.3).

Only the owning device writes its file, so sync never has to merge one.
"""

from __future__ import annotations

import datetime as dt
import json
import re

from . import markdown, vault, yamlio
from .ctx import Ctx
from .errors import DtError
from .platform import fs

KINDS = ("costs", "capture")
_INFO = "jsonl"
_MONTH = re.compile(r"^\d{4}-\d{2}$")


def folder(kind: str, month: str) -> str:
    if kind not in KINDS or not _MONTH.match(month):
        raise DtError("bad_ledger", f"no such ledger: {kind} {month}")
    return f"daily-tracker/ledgers/{kind}/{month}"


def _new_file(ctx: Ctx, kind: str, month: str) -> str:
    front = yamlio.dump({"type": "daily-tracker-ledger", "kind": kind,
                         "vault_id": ctx.vault.vault_id, "device": ctx.device.device_id,
                         "month": month})
    return f"---\n{front}---\n```{_INFO}\n```\n"


def _add_line(text: str, line: str, eol: str) -> str:
    lines = markdown.split_lines(text)
    span = markdown.find_block(lines, _INFO)
    if span:
        lines.insert(span[1], line + eol)
        return "".join(lines)
    # The block is damaged (by hand or a merge). Keep it all and start a new one.
    if text and not text.endswith("\n"):
        text += eol
    return f"{text}{eol}```{_INFO}{eol}{line}{eol}```{eol}"


def append(ctx: Ctx, kind: str, record: dict) -> vault.Written:
    """Add one line. `ts`, `vault_id` and `device` are filled in here."""
    stamp = ctx.calendar().now().isoformat(timespec="seconds")
    month = stamp[:7]
    entry = {"ts": stamp, "vault_id": ctx.vault.vault_id}
    entry.update((k, v) for k, v in record.items() if k not in ("ts", "vault_id", "device"))
    entry["device"] = ctx.device.device_id
    line = json.dumps(entry, ensure_ascii=False, separators=(",", ":"))
    path = f"{folder(kind, month)}/{ctx.device.device_id}.md"
    return vault.edit(ctx, path, lambda text, eol: _add_line(text, line, eol),
                      lambda: _new_file(ctx, kind, month))


def _harness_line(raw: str, day: str, adapters: set[str]) -> bool:
    try:
        record = json.loads(raw)
        return (record.get("kind") == "harness" and record.get("day") == day
                and record.get("adapter") in adapters)
    except (ValueError, AttributeError, TypeError):
        return False


def replace_harness(ctx: Ctx, day: dt.date, adapters: set[str],
                    records: list[tuple[dict, dt.datetime]]) -> vault.Written:
    """Write this device's agent-usage lines for one day again, for these adapters.

    Each record comes with the time of its last activity, which becomes its `ts`.
    Every other line of the file is kept as it is.
    """
    month = f"{day:%Y-%m}"
    lines = []
    for record, when in records:
        entry = {"ts": when.isoformat(timespec="seconds"), "vault_id": ctx.vault.vault_id,
                 **record, "device": ctx.device.device_id}
        lines.append(json.dumps(entry, ensure_ascii=False, separators=(",", ":")))

    def rewrite(text: str, eol: str) -> str:
        kept = [raw for raw in markdown.split_lines(text)
                if not _harness_line(raw.strip(), day.isoformat(), adapters)]
        text = "".join(kept)
        for line in lines:
            text = _add_line(text, line, eol)
        return text

    path = f"{folder('costs', month)}/{ctx.device.device_id}.md"
    return vault.edit(ctx, path, rewrite, lambda: _new_file(ctx, "costs", month))


def read(ctx: Ctx, kind: str, month: str) -> tuple[list[dict], int]:
    """Lines of all devices, oldest first, and how many lines were unreadable."""
    records, bad = [], 0
    for path in sorted((ctx.vault.root / folder(kind, month)).glob("*.md")):
        if fs.is_conflict_copy(path.name):  # would count every line twice
            continue
        lines = markdown.split_lines(fs.decode(path.read_bytes()))
        start = markdown.frontmatter_end(lines)
        inside = False
        for raw in lines[start:]:
            text = raw.strip()
            if text.startswith("```"):
                # Only a bare fence closes; "```jsonl" inside a damaged block does not.
                if not inside:
                    inside = text[3:].strip() == _INFO
                elif not text.strip("`"):
                    inside = False
            elif inside and text:
                try:
                    record = json.loads(text)
                    records.append(record if isinstance(record, dict) else {})
                    bad += not isinstance(record, dict)
                except json.JSONDecodeError:
                    bad += 1
    records = [r for r in records if r.get("vault_id") == ctx.vault.vault_id]
    return sorted(records, key=lambda r: str(r.get("ts", ""))), bad
