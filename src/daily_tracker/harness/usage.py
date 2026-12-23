"""What your agents used, priced at list prices and written to the ledger (plan §10.8).

These lines say `kind: harness` and never mix with what dt itself spent. A day is
written again as a whole, so reading it twice never counts it twice.
"""

from __future__ import annotations

import datetime as dt
import re

from .. import costs, ledger
from ..ctx import Ctx
from .adapter import Usage
from .collect import Collected, Used

_PREFIXES = re.compile(r"^(?:[a-z]{2}\.anthropic\.|anthropic[./]|openai/|google/|models/|"
                       r"github-copilot/)")
_SUFFIXES = re.compile(r"(?:\[1m\]|-\d{8}|-latest)+$")


def canonical(model: str) -> str:
    """One name for a model, however the agent spells it."""
    name = _SUFFIXES.sub("", _PREFIXES.sub("", model.strip().lower()))
    if name.startswith("claude-"):
        name = name.replace(".", "-")
    return name


def rates(model: str, day: dt.date) -> dict | None:
    found = costs.table()["agent_models"].get(canonical(model))
    if not found:
        return None
    for change in found.get("changes", []):
        if day.isoformat() >= str(change["from"]):
            found = change
    return found


def price(model: str, usage: Usage, day: dt.date) -> float | None:
    """USD: what the agent recorded, else the list price, else unknown."""
    if usage.usd is not None:
        return usage.usd
    rate = rates(model, day)
    if rate is None:
        return None
    long = min(usage.long_write, usage.cache_write)
    return (usage.input * rate["input"] + usage.cached * rate["cached_input"]
            + (usage.cache_write - long) * rate["cache_write"]
            + long * rate.get("cache_write_long", rate["cache_write"])
            + usage.output * rate["output"]) / 1e6


def line(used: Used, day: dt.date) -> dict:
    usage = used.usage
    usd = price(used.model, usage, day) if usage.total or usage.usd is not None else None
    source = ("none" if not usage.total else "reported" if usage.usd is not None
              else "estimated")
    return {"kind": "harness", "day": day.isoformat(), "adapter": used.adapter,
            "surface": used.surface, "model": used.model or None, "sessions": used.sessions,
            "input_tokens": usage.input, "cached_tokens": usage.cached,
            "cache_write_tokens": usage.cache_write, "output_tokens": usage.output,
            "est_usd": None if usd is None else round(usd, 8), "usage_source": source}


def record(ctx: Ctx, found: Collected) -> None:
    """Replace this device's lines for the day, for the agents that have something.

    An agent that now shows nothing keeps its old lines: logs get pruned.
    """
    new = [(line(used, found.day), used.last) for used in found.used]
    if not new:
        return
    ledger.replace_harness(ctx, found.day, {entry["adapter"] for entry, _ in new}, new)


def totals(found: Collected) -> dict[str, dict]:
    """By adapter, for a report that is not saved (`dt harness test`)."""
    result: dict[str, dict] = {}
    for used in found.used:
        entry = line(used, found.day)
        total = result.setdefault(used.adapter, {
            "sessions": 0, "input_tokens": 0, "cached_tokens": 0, "cache_write_tokens": 0,
            "output_tokens": 0, "usd": 0.0, "unpriced": [], "recorded": False})
        total["sessions"] += entry["sessions"]
        for key in ("input_tokens", "cached_tokens", "cache_write_tokens", "output_tokens"):
            total[key] += entry[key]
        total["recorded"] |= entry["usage_source"] != "none"
        if entry["est_usd"] is not None:
            total["usd"] += entry["est_usd"]
        elif entry["usage_source"] != "none" and entry["model"] not in total["unpriced"]:
            total["unpriced"].append(entry["model"])
    return result
