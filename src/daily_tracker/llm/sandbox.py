"""Where Copilot runs for dt: an empty working folder and a state folder of its own.

Its own `COPILOT_HOME` keeps these calls out of your session history and out of
the agent chat summary. That folder also has to know which account you are signed
in to, or Copilot may not find your token; `share_account` tells it.
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import shutil
import time
from pathlib import Path

from ..ctx import Ctx
from ..platform import fs

_KEEP_SECONDS = 7 * 24 * 3600
# What Copilot's `config.json` calls who is signed in (older versions in snake case),
# and the tokens it keeps there on a computer without a keychain.
_ACCOUNT_KEYS = ("lastLoggedInUser", "loggedInUsers", "last_logged_in_user", "logged_in_users")
_TOKEN_KEYS = ("copilotTokens", "copilot_tokens")
_COMMENT_LINES = re.compile(r"^\s*//.*$", re.MULTILINE)


def folders(ctx: Ctx) -> tuple[Path, Path]:
    """(working folder, COPILOT_HOME), both created."""
    work, home = ctx.state_dir / "llm-sandbox", ctx.state_dir / "copilot-home"
    for folder in (work, home):
        folder.mkdir(parents=True, exist_ok=True)
    return work, home


def _config(folder: Path) -> dict | None:
    """Copilot's `config.json`: empty if there is none, None if it cannot be understood."""
    try:
        text = (folder / "config.json").read_text(encoding="utf-8-sig")
        data = json.loads(_COMMENT_LINES.sub("", text))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _user(value) -> dict | None:
    """The host and login of one account, and nothing else that may be beside them."""
    if not isinstance(value, dict):
        return None
    user = {key: value.get(key) for key in ("host", "login")}
    return user if all(isinstance(part, str) for part in user.values()) else None


def share_account(home: Path) -> None:
    """Sign dt's Copilot folder in to the account yours is signed in to.

    Only the host and login are copied; the token stays where Copilot put it.
    """
    configured = os.environ.get("COPILOT_HOME")
    yours = _config(Path(configured).expanduser() if configured else Path.home() / ".copilot")
    ours = _config(home)
    # A token in our folder is from signing in there, which must keep its own account.
    if not yours or ours is None or any(ours.get(key) for key in _TOKEN_KEYS):
        return
    account = {}
    for key in _ACCOUNT_KEYS:
        value = yours.get(key)
        found = [user for user in map(_user, value) if user] if isinstance(value, list) \
            else _user(value)
        if found:
            account[key] = found
    updated = ours | account
    if updated != ours:
        with contextlib.suppress(OSError):  # the call will say if it is signed out
            fs.atomic_write(home / "config.json", json.dumps(updated, indent=2).encode("utf-8"))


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
