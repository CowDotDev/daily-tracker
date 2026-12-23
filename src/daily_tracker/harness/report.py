"""What `dt harness`, `dt doctor` and Settings › Agents show about the sources."""

from __future__ import annotations

import datetime as dt
import sys

from ..ctx import Ctx
from . import collect, condense, registry, usage


def listing(ctx: Ctx) -> list[dict]:
    """Every source and where it looks. Reads no logs."""
    result = []
    for source in registry.sources(ctx):
        entry = {"id": source.id, "name": source.name, "origin": source.origin,
                 "enabled": source.enabled, "path": source.path, "problem": source.problem}
        if source.adapter:
            entry["paths"] = [str(path) for path in source.place().paths]
        result.append(entry)
    return result


def detect(ctx: Ctx) -> list[dict]:
    """Every source, with what is there: found, last activity, surfaces, format."""
    zone = ctx.calendar().now().tzinfo
    result = []
    for source, entry in zip(registry.sources(ctx), listing(ctx)):
        entry |= {"found": False, "last_activity": None, "surfaces": [], "version": None,
                  "usage_available": None, "supported": True}
        result.append(entry)
        if source.adapter is None:
            continue
        entry["supported"] = sys.platform in source.adapter.platforms
        if not entry["supported"]:
            continue
        try:
            found = source.adapter.detect(source.place())
        except Exception as error:  # one broken source must not hide the others
            entry["problem"] = f"{type(error).__name__}"
            continue
        last = found.last_activity
        entry.update(found=found.found, surfaces=found.surfaces, version=found.version,
                     usage_available=found.usage_available,
                     last_activity=last and last.astimezone(zone).isoformat(timespec="seconds"),
                     problem=found.problem)
    return result


def test(ctx: Ctx, ident: str, day: dt.date) -> dict:
    """What one source gives for one day, after the vault's filters. Writes nothing."""
    source = registry.source(ctx, ident)
    found = collect.collect(ctx, day, only=ident)
    totals = usage.totals(found).get(ident)
    sessions = [{"id": s.id, "title": condense.title_of(s), "repo": s.repo,
                 "surface": s.surface, "started": s.started.isoformat(timespec="seconds"),
                 "minutes": condense.minutes(s), "models": s.models,
                 "messages": len(s.turns) + s.skipped_turns, "files": len(s.files),
                 "tokens": s.usage.total}
                for s in found.sessions]
    return {"adapter": ident, "name": source.name, "enabled": source.enabled,
            "day": day.isoformat(), "sessions": sessions, "left_out": found.left_out,
            "usage": totals, "problem": found.problems.get(ident) or source.problem}
