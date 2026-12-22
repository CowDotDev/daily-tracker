"""`dt migrate`: bring an older vault up to the current format.

Version 1 is the first format, so there is nothing to upgrade yet. Migrations
added here must be forward-only and idempotent, with a fixture test each
(plan §16.8).
"""

from __future__ import annotations

from . import SCHEMA_VERSION, vault
from .ctx import Ctx


def migrate(ctx: Ctx) -> dict:
    with vault.write_lock(ctx) as marker:  # refuses a newer vault
        return {"from": marker.schema_version, "to": SCHEMA_VERSION, "applied": []}
