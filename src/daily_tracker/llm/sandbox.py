"""Where Copilot runs for dt: an empty working folder and a state folder of its own.

Its own `COPILOT_HOME` keeps these calls out of your session history and out of
the agent chat summary.
"""

from __future__ import annotations

import shutil
import time
from pathlib import Path

from ..ctx import Ctx

_KEEP_SECONDS = 7 * 24 * 3600


def folders(ctx: Ctx) -> tuple[Path, Path]:
    """(working folder, COPILOT_HOME), both created."""
    work, home = ctx.state_dir / "llm-sandbox", ctx.state_dir / "copilot-home"
    for folder in (work, home):
        folder.mkdir(parents=True, exist_ok=True)
    return work, home


def prune(home: Path) -> None:
    """Forget what Copilot kept of calls older than a week: it holds your prompts."""
    limit = time.time() - _KEEP_SECONDS
    for name in ("session-state", "logs"):
        try:
            entries = list((home / name).iterdir())
        except OSError:
            continue
        for entry in entries:
            try:
                if entry.lstat().st_mtime >= limit:
                    continue
                if entry.is_dir() and not entry.is_symlink():
                    shutil.rmtree(entry, ignore_errors=True)
                else:
                    entry.unlink()
            except OSError:
                continue
