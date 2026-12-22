"""`dt migrate`: bring an older vault up to the current format.

Version 1 is the first format, so there is nothing to upgrade yet. Migrations
added here must be forward-only and idempotent, with a fixture test each
(plan §16.8).
"""

from __future__ import annotations

from typing import Callable

from . import SCHEMA_VERSION, discovery, markdown, vault
from .ctx import Ctx
from .errors import DtError

# From format N to N+1. Each may be run again on a vault it has already changed.
MIGRATIONS: dict[int, Callable[[Ctx], None]] = {}


def migrate(ctx: Ctx) -> dict:
    with vault.write_lock(ctx) as marker:  # refuses a newer vault
        applied = []
        for version in range(marker.schema_version, SCHEMA_VERSION):
            step = MIGRATIONS.get(version)
            if step is None:
                raise DtError("no_migration", f"there is no way from format {version}")
            step(ctx)
            # Marked at once, so an interrupted run carries on where it stopped.
            vault.edit(ctx, discovery.MARKER, lambda text, eol: markdown.update_frontmatter(
                text, {"schema_version": version + 1, "upgraded_by": ctx.device.name},
                eol, union=()))
            applied.append(version + 1)
        return {"from": marker.schema_version, "to": SCHEMA_VERSION, "applied": applied}
