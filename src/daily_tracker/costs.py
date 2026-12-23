"""What the model calls cost: prices, ledger lines and reports (plan §8.3).

Every device writes its own ledger file, so a report is a sum over all of them.
"""

from __future__ import annotations

import datetime as dt
import functools

from . import discovery, ledger, resources, yamlio
from .ctx import Ctx

# Copilot adds about this much to every call, tools off included (docs/findings.md).
OVERHEAD_TOKENS = 4100
USD_PER_NANO_AIU = 0.01 / 1e9
STALE_DAYS = 60
# Attempts that get a line of their own in reports.
EXTRA_ATTEMPTS = ("retry", "repair", "escalated", "regenerate")
_TOKENS = ("input_tokens", "cached_tokens", "cache_write_tokens", "output_tokens")


@functools.cache
def table() -> dict:
    return yamlio.plain(yamlio.load(resources.folder("pricing.yaml").read_text(encoding="utf-8")))


def label(model: str) -> str:
    return table()["models"].get(model, {}).get("label", model)


def price(model: str, *, input: int = 0, cached: int = 0, cache_write: int = 0,
          output: int = 0) -> float | None:
    """USD for one call, or None for a model that has no price here."""
    known = table()["models"].get(model)
    if not known:
        return None
    whole = input + cached + cache_write
    tier = next(t for t in known["tiers"]
                if whole <= t.get("up_to_input_tokens", float("inf")))
    return (input * tier["input"] + cached * tier["cached_input"]
            + cache_write * tier["cache_write"] + output * tier["output"]) / 1e6


def tokens(text: str) -> int:
    """A rough count, a little on the high side for English."""
    return len(text) // 4 + 1


def estimate(model: str, input_tokens: int, output_tokens: int = 800) -> float | None:
    """A fresh call: what it sends is written to the cache."""
    return price(model, cache_write=input_tokens + OVERHEAD_TOKENS, output=output_tokens)


def stale(today: dt.date) -> int | None:
    """Days since the prices were checked, if that is too long ago."""
    checked = table()["last_verified"]
    checked = dt.date.fromisoformat(str(checked))
    age = (today - checked).days
    return age if age > STALE_DAYS else None


def record(ctx: Ctx, *, category: str, model: str, usage: dict, usd: float | None,
           source: str, attempt: str, issue_id: str | None = None) -> None:
    line = {"kind": "tracker", "category": category, "model": model,
            **{name: int(usage.get(name, 0)) for name in _TOKENS},
            "est_usd": None if usd is None else round(usd, 8), "usage_source": source,
            "attempt": attempt}
    if issue_id:
        line["issue_id"] = issue_id
    ledger.append(ctx, "costs", line)


def lines(ctx: Ctx, first: dt.date, last: dt.date) -> tuple[list[dict], int]:
    """Cost ledger lines of all devices between two days, both included."""
    found, bad = [], 0
    month = first.replace(day=1)
    while month <= last:
        records, unreadable = ledger.read(ctx, "costs", f"{month:%Y-%m}")
        found += [r for r in records
                  if first.isoformat() <= str(r.get("ts", ""))[:10] <= last.isoformat()]
        bad += unreadable
        month = (month + dt.timedelta(days=32)).replace(day=1)
    return found, bad


def _usd(line: dict) -> float:
    value = line.get("est_usd")
    return value if isinstance(value, (int, float)) and not isinstance(value, bool) else 0.0


def _add(groups: dict, key: str, line: dict) -> None:
    group = groups.setdefault(key, {"calls": 0, "usd": 0.0, **dict.fromkeys(_TOKENS, 0)})
    group["calls"] += 1
    group["usd"] += _usd(line)
    for name in _TOKENS:
        value = line.get(name)
        group[name] += value if isinstance(value, int) else 0


def _add_agent(agents: dict, line: dict) -> None:
    """Agent usage, by agent and by device. A cost that is unknown is counted as such."""
    empty = {"sessions": 0, "usd": 0.0, "unpriced_tokens": 0, **dict.fromkeys(_TOKENS, 0)}
    agent = agents.setdefault(str(line.get("adapter", "unknown")),
                              {**empty, "by_device": {}})
    device = agent["by_device"].setdefault(str(line.get("device", "unknown")), dict(empty))
    tokens = {name: line[name] if isinstance(line.get(name), int) else 0 for name in _TOKENS}
    for total in (agent, device):
        sessions = line.get("sessions")
        total["sessions"] += sessions if isinstance(sessions, int) else 0
        total["usd"] += _usd(line)
        if line.get("est_usd") is None:
            total["unpriced_tokens"] += sum(tokens.values())
        for name, value in tokens.items():
            total[name] += value


def report(ctx: Ctx, first: dt.date, last: dt.date, device: str = "all") -> dict:
    """dt's own cost by category and device; the agents' usage apart from it."""
    found, unreadable = lines(ctx, first, last)
    if device != "all":
        found = [line for line in found if line.get("device") == device]
    categories: dict[str, dict] = {}
    devices: dict[str, dict] = {}
    days: dict[str, dict] = {}
    extra: dict[str, dict] = {}
    agents: dict[str, dict] = {}
    total = {"calls": 0, "usd": 0.0}
    unpriced = 0
    for line in found:
        kind = line.get("kind", "tracker")
        if kind == "harness":
            _add_agent(agents, line)
            continue
        if kind != "tracker":
            continue
        total["calls"] += 1
        total["usd"] += _usd(line)
        unpriced += line.get("est_usd") is None
        _add(categories, str(line.get("category", "other")), line)
        _add(devices, str(line.get("device", "unknown")), line)
        _add(days, str(line.get("ts", ""))[:10], line)
        if line.get("attempt") in EXTRA_ATTEMPTS:
            _add(extra, f"{line['attempt']} {line.get('model', '')}", line)
    names = {d["device_id"]: d.get("name") for d in discovery.list_devices(ctx.vault.root)}
    for agent in agents.values():
        agent["by_device"] = {key: {"name": names.get(key) or key, **value}
                              for key, value in agent["by_device"].items()}
    return {
        "from": first.isoformat(), "to": last.isoformat(), "device": device, **total,
        "unpriced": unpriced, "unreadable": unreadable,
        "by_category": categories,
        "by_day": days,
        "by_device": {key: {"name": names.get(key) or key, **value}
                      for key, value in devices.items()},
        "extra": [{"attempt": key.split(" ", 1)[0], "model": key.split(" ", 1)[1], **value}
                  for key, value in sorted(extra.items())],
        "agents": agents,
    }


def spent(ctx: Ctx) -> dict:
    """Today, this week, and what escalation has cost today."""
    today = ctx.calendar().today()
    found, _ = lines(ctx, today - dt.timedelta(days=today.weekday()), today)
    own = [line for line in found if line.get("kind", "tracker") == "tracker"]
    now = [line for line in own if str(line.get("ts", ""))[:10] == today.isoformat()]
    return {"today": sum(map(_usd, now)), "week": sum(map(_usd, own)),
            "escalated_today": sum(_usd(x) for x in now if x.get("attempt") == "escalated")}
