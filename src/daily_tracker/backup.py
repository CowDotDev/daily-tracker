"""Git backups of the vault (plan §14.2). A device setting chooses the mode.

git-local commits on this device; git-remote also pushes. Nothing is ever
pulled, merged, rebased or forced: if a push does not fit, you are told.

Only one device may push a vault that Obsidian Sync also carries, or two
histories would meet in one remote. Each device says in its registry file that
it pushes and since when; the oldest claim wins, so two devices that switch on
before they have synced still end up with one.
"""

from __future__ import annotations

import datetime as dt
import json
import os
import subprocess
from pathlib import Path

from . import device_state, discovery, redact
from .ctx import Ctx
from .errors import DtError
from .platform import fs, paths

_TIMEOUT = 120
# Set by git for its hooks. Left in place they would aim us at another repository.
_REDIRECTS = ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_OBJECT_DIRECTORY",
              "GIT_COMMON_DIR", "GIT_NAMESPACE")
_UNFINISHED = ("MERGE_HEAD", "CHERRY_PICK_HEAD", "REVERT_HEAD", "rebase-merge", "rebase-apply")


def _environment() -> dict:
    environment = {k: v for k, v in os.environ.items() if k not in _REDIRECTS}
    # A scheduled job has nobody to type a password.
    environment |= {"GIT_TERMINAL_PROMPT": "0", "GCM_INTERACTIVE": "never"}
    return environment


def _git(root: Path, *args: str, check: bool = True,
         environment: dict | None = None) -> subprocess.CompletedProcess:
    command = ["git", *args]
    try:
        result = subprocess.run(
            command, cwd=paths.guard(root), env=environment or _environment(),
            stdin=subprocess.DEVNULL, capture_output=True, encoding="utf-8",
            errors="replace", timeout=_TIMEOUT)
    except FileNotFoundError:
        raise DtError("no_git", "git is not installed; install it or set backup.mode "
                      "to none") from None
    except subprocess.TimeoutExpired:
        raise DtError("git_failed", f"git {_name(args)} did not finish") from None
    if check and result.returncode != 0:
        raise DtError("git_failed", f"git {_name(args)} failed: {_complaint(result)}")
    return result


def _name(args) -> str:
    return next((a for a in args if not a.startswith("-") and "=" not in a), args[0])


def _complaint(result: subprocess.CompletedProcess) -> str:
    """git's own words, without any password that was part of a remote's address."""
    text = (result.stderr or result.stdout or "").strip()
    return redact.redact("\n".join(text.splitlines()[-4:]))[0]


def _config(root: Path, key: str) -> str:
    return _git(root, "config", "--get", key, check=False).stdout.strip()


# --- who may push -------------------------------------------------------------------


def uses_obsidian_sync(root: Path) -> bool:
    """Whether this vault looks synced by Obsidian. Errs towards yes."""
    folder = root / ".obsidian"
    if (folder / "sync.json").is_file():
        return True
    try:
        core = json.loads((folder / "core-plugins.json").read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return False
    if isinstance(core, dict):
        return core.get("sync") is True
    return isinstance(core, list) and "sync" in core


def _claim(entry: dict) -> tuple[str, str]:
    return str(entry.get("git_remote_since") or "9999"), str(entry.get("device_id"))


def pusher_ahead_of_us(ctx: Ctx) -> dict | None:
    """Another device whose claim to push is older than ours, if that matters here."""
    if not uses_obsidian_sync(ctx.vault.root):
        return None
    devices = discovery.list_devices(ctx.vault.root)
    mine = next((d for d in devices if d.get("device_id") == ctx.device.device_id
                 and d.get("backup_mode") == "git-remote"), None)
    ours = _claim(mine or {"device_id": ctx.device.device_id})
    ahead = [d for d in devices if d.get("device_id") != ctx.device.device_id
             and d.get("backup_mode") == "git-remote" and _claim(d) < ours]
    return min(ahead, key=_claim, default=None)


def refuse_second_pusher(ctx: Ctx) -> None:
    other = pusher_ahead_of_us(ctx)
    if other:
        name = other.get("name") or other["device_id"]
        raise DtError(
            "one_remote_device",
            f"{name} already pushes this vault, and Obsidian Sync carries it too, so only "
            "one device may use git-remote. Use git-local here, or change backup.mode "
            f"there first (registry: {discovery.device_file(other['device_id'])})")


# --- the backup ------------------------------------------------------------------------


def _prepare(root: Path) -> None:
    """The vault is its own repository, in a state that may be committed."""
    if not (root / ".git").exists():
        _git(root, "init", "--quiet")
    folder = root / _git(root, "rev-parse", "--git-dir").stdout.strip()
    if any((folder / name).exists() for name in _UNFINISHED) or \
            _git(root, "ls-files", "--unmerged").stdout.strip():
        raise DtError("unfinished_git", "the vault's git repository is in the middle of a "
                      "merge or rebase; finish it, then back up again")
    if _git(root, "symbolic-ref", "--quiet", "HEAD", check=False).returncode != 0:
        raise DtError("unfinished_git", "the vault's git repository is not on a branch; "
                      "check out a branch, then back up again")


def _commit(ctx: Ctx) -> int:
    """How many files went into the commit; 0 if there was nothing to commit."""
    root = ctx.vault.root
    _git(root, "add", "--all")
    staged = _git(root, "diff", "--cached", "--name-only", "-z").stdout
    if not staged:
        return 0
    options = ["-c", "commit.gpgsign=false"]  # signing may ask for a passphrase
    for key, fallback in (("user.name", "daily-tracker"),
                          ("user.email", "daily-tracker@localhost")):
        if not _config(root, key):
            options += ["-c", f"{key}={fallback}"]
    stamp = ctx.calendar().now().strftime("%Y-%m-%d %H:%M")
    _git(root, *options, "commit", "--quiet", "-m", f"backup {stamp} ({ctx.device.device_id})")
    return staged.count("\0")


def _push(root: Path) -> None:
    environment = _environment()
    if "GIT_SSH_COMMAND" not in environment and not _config(root, "core.sshCommand"):
        environment["GIT_SSH_COMMAND"] = "ssh -oBatchMode=yes"
    if _git(root, "rev-parse", "--verify", "--quiet", "HEAD", check=False).returncode != 0:
        return  # an empty vault: nothing to push yet
    remotes = _git(root, "remote").stdout.split()
    if not remotes:
        raise DtError("no_remote", "backup.mode is git-remote but the vault has no remote; "
                      "add one with: git remote add origin <address>")
    upstream = _git(root, "rev-parse", "--abbrev-ref", "@{upstream}", check=False)
    args = ["push", "--quiet"]
    if upstream.returncode != 0:
        remote = "origin" if "origin" in remotes else remotes[0] if len(remotes) == 1 else None
        if remote is None:
            raise DtError("no_remote", "the vault has several remotes and no default; "
                          "run git push -u <remote> <branch> once")
        args += ["--set-upstream", remote, "HEAD"]
    result = _git(root, *args, check=False, environment=environment)
    if result.returncode != 0:
        raise DtError("push_failed",
                      f"committed on this device, but the push failed: {_complaint(result)}")


def has_remote(root: Path) -> bool:
    return bool(_git(root, "remote").stdout.strip())


def last_success(ctx: Ctx) -> dt.datetime | None:
    try:
        return dt.datetime.fromisoformat(device_state.load(ctx, "backup")["succeeded"])
    except (KeyError, TypeError, ValueError):
        return None


def state(ctx: Ctx) -> dict:
    found = device_state.load(ctx, "backup")
    other = pusher_ahead_of_us(ctx)
    return {"mode": ctx.settings()["backup.mode"], "last_success": found.get("succeeded"),
            "last_error": found.get("error"), "files": found.get("files"),
            # Set when git-remote is not open to this device, and why.
            "other_pusher": other and (other.get("name") or other["device_id"])}


def _remember(ctx: Ctx, **values) -> None:
    with device_state.editing(ctx, "backup") as data:
        data.pop("error", None)
        data.update(values)


def publish_mode(ctx: Ctx) -> None:
    """Say in this device's registry file whether it pushes."""
    from .init_vault import register_device

    if not ctx.vault.marker().read_only:
        register_device(ctx)


def run(ctx: Ctx) -> dict:
    """Commit what changed, and push it in git-remote mode."""
    mode = ctx.settings()["backup.mode"]
    publish_mode(ctx)
    result = {"mode": mode, "committed": False, "pushed": False}
    if mode == "none":
        return result
    root = ctx.vault.root
    try:
        with fs.locked(ctx.state_dir / "backup.lock"):
            # No dt write may land in the middle of the snapshot.
            with fs.locked(ctx.state_dir / "vault.lock"):
                _prepare(root)
                files = _commit(ctx)
                result["committed"] = bool(files)
            if mode == "git-remote":
                refuse_second_pusher(ctx)
                _push(root)
                result["pushed"] = True
    except DtError as error:
        _remember(ctx, error=error.message)
        raise
    _remember(ctx, succeeded=ctx.calendar().now().isoformat(timespec="seconds"), files=files)
    return result
