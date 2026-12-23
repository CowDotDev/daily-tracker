"""Captures made while the vault is read-only, kept until they can be written (§16.8).

A vault upgraded by another device cannot be written by this dt. What you capture
meanwhile stays in device state, already redacted, and is written after the
update at the time you captured it.
"""

from __future__ import annotations

import dataclasses
import datetime as dt
from pathlib import Path

from . import device_state
from .capture_log import Origin
from .clock import FixedClock
from .ctx import Ctx
from .errors import DtError
from .platform import fs

_NAME = "queued-captures"


def items(ctx: Ctx) -> list[dict]:
    return list(device_state.load(ctx, _NAME).get("items") or [])


def hold(ctx: Ctx, item: dict, origin: Origin) -> int:
    """Add one capture; returns how many are now waiting."""
    item = item | {"at": ctx.clock.now().isoformat(), "via": origin.via,
                   "cwd": str(origin.cwd) if origin.cwd else None}
    with device_state.editing(ctx, _NAME) as data:
        data.setdefault("items", []).append(item)
        return len(data["items"])


def _write(ctx: Ctx, item: dict) -> None:
    from . import capture

    then = dataclasses.replace(ctx, clock=FixedClock(dt.datetime.fromisoformat(item["at"])))
    origin = Origin(item.get("via") or "cli", Path(item["cwd"]) if item.get("cwd") else None)
    if item["op"] == "plan":
        capture.capture_plan(then, item["text"], origin=origin, flush=False)
    elif item["op"] == "entry":
        capture.capture_entry(then, item["kind"], item["text"], due=item.get("due"),
                              origin=origin, flush=False)
    else:
        capture.capture_note(then, item["type"], item["title"], body=item.get("body", ""),
                             lang=item.get("lang", ""), source=item.get("source", ""),
                             section=item.get("section"), origin=origin, flush=False)


def flush(ctx: Ctx) -> list[str]:
    """Write what is waiting, oldest first. Returns warnings; nothing is dropped."""
    if not items(ctx) or ctx.vault.marker().read_only:
        return []
    with fs.locked(ctx.state_dir / f"{_NAME}-flush.lock"):
        written = 0
        for item in items(ctx):
            try:
                _write(ctx, item)
            except (DtError, OSError, KeyError, ValueError) as error:
                return [f"a queued capture is still waiting: {error}"]
            with device_state.editing(ctx, _NAME) as data:
                data["items"] = data["items"][1:]
            written += 1
    return []
