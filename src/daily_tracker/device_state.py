"""Small JSON files in this device's state folder: acks, pause, last backup.

They never sync (plan §14.1 rule 2). A damaged one is treated as empty: the
worst outcome is one prompt too many.
"""

from __future__ import annotations

import contextlib
import copy
import json

from .ctx import Ctx
from .platform import fs


def load(ctx: Ctx, name: str) -> dict:
    raw = fs.read_bytes(ctx.state_dir / f"{name}.json")
    if raw is None:
        return {}
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


@contextlib.contextmanager
def editing(ctx: Ctx, name: str):
    """Lock, load, and save if the block changed it."""
    with fs.locked(ctx.state_dir / f"{name}.lock"):
        before = load(ctx, name)
        data = copy.deepcopy(before)
        yield data
        if data != before:
            fs.atomic_write(ctx.state_dir / f"{name}.json", json.dumps(data).encode("utf-8"))
