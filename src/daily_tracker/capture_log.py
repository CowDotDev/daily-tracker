"""The capture ledger: one line per capture (plan §5.4)."""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from pathlib import Path

from . import ledger
from .ctx import Ctx
from .errors import DtError

_VIA = re.compile(r"^(app|cli|prompt|harness:[a-z0-9_-]{1,40})$")


@dataclass(frozen=True)
class Origin:
    """Who is capturing, and from which folder."""

    via: str = "cli"
    cwd: Path | None = None

    def __post_init__(self):
        if not _VIA.match(self.via):
            raise DtError("bad_via", "--via must be app, cli, prompt or harness:<name>")


def entry_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:12]


def repo_name(cwd: Path | None) -> str | None:
    """Name of the git repository around `cwd`, also from a linked worktree."""
    if cwd is None:
        return None
    for folder in (cwd, *cwd.parents):
        marker = folder / ".git"
        if marker.is_dir():
            return folder.name
        if marker.is_file():  # worktree or submodule: "gitdir: <path>"
            try:
                target = marker.read_text(encoding="utf-8").removeprefix("gitdir:").strip()
            except (OSError, UnicodeDecodeError):
                return folder.name
            parts = Path(target).parts
            if len(parts) >= 4 and parts[-2] == "worktrees" and parts[-3] == ".git":
                return parts[-4]
            return folder.name
    return None


def project(ctx: Ctx, origin: Origin) -> tuple[Path | None, str | None]:
    """The folder and repository a capture came from, where that means something."""
    # A folder only tells us something when a person or an agent ran dt in it.
    cwd = origin.cwd if origin.via not in ("app", "prompt") else None
    repo = repo_name(cwd)
    if cwd is not None and cwd.is_relative_to(ctx.vault.root):
        repo = None  # the vault's own backup repository is not a project
    return cwd, repo


def record(ctx: Ctx, origin: Origin, *, kind: str, note: str, section: str | None,
           text: str) -> None:
    cwd, repo = project(ctx, origin)
    ledger.append(ctx, "capture", {
        "kind": kind, "note": note, "section": section, "entry_hash": entry_hash(text),
        "source": origin.via, "cwd": str(cwd) if cwd else None, "repo": repo,
    })
