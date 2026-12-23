"""A device that runs from a checkout of the repository (plan §16.6).

dt is installed editable, the app is built from source, and an update is
`git pull --ff-only`. A dirty tree or a diverged branch is never touched; a pull
that leaves something that does not start is undone.
"""

from __future__ import annotations

import os
import shutil
from pathlib import Path

from . import releases, update_state, updates, versions
from .errors import DtError
from .platform import layout, processes

FOLDER = updates.CHECKOUT
# A change under these means the app must be built again, or dt installed again.
_APP_PARTS = ("app/", "themes/", "Cargo.toml", "Cargo.lock", "rust-toolchain.toml")
_CORE_PARTS = ("pyproject.toml", "uv.lock")


class Blocked(DtError):
    """The checkout cannot be pulled; the message says why."""


def checkout() -> Path:
    path = updates.checkout_of(update_state.device_settings())
    if not path:
        raise DtError("not_linked", "this device is not linked to a checkout (dt dev link)")
    return path


def _verify(path: Path) -> Path:
    path = path.expanduser().resolve()
    if not ((path / "app" / "Cargo.toml").is_file() and (path / "VERSION").is_file()
            and (path / "src" / "daily_tracker").is_dir()):
        raise DtError("no_checkout", f"{path} is not a daily-tracker checkout")
    return path


def _git(path: Path, *args: str, timeout: float = 60, check: bool = True) -> str:
    git = shutil.which("git")
    if not git:
        raise DtError("no_git", "git is not installed")
    environment = os.environ | {"GIT_TERMINAL_PROMPT": "0"}
    done = processes.run([git, "-C", str(path), *args], environment, timeout=timeout)
    if check and done.returncode:
        said = done.stderr.strip().splitlines()
        raise DtError("git_failed", f"git {args[0]} failed: {said[-1] if said else done.returncode}")
    return done.stdout.strip() if not done.returncode else ""


def inspect(path: Path, *, fetch: bool = True) -> dict:
    """Branch, how far behind, and what stands in the way of a pull."""
    offline = False
    if fetch:
        try:
            _git(path, "fetch", "--quiet", timeout=120)
        except DtError as error:
            update_state.log(error.message)
            offline = True
    branch = _git(path, "rev-parse", "--abbrev-ref", "HEAD", check=False) or "HEAD"
    counts = _git(path, "rev-list", "--left-right", "--count", "HEAD...@{upstream}",
                  check=False).split()
    ahead, behind = (int(counts[0]), int(counts[1])) if len(counts) == 2 else (0, 0)
    return {"branch": branch, "upstream": len(counts) == 2, "commits": behind, "ahead": ahead,
            "dirty": bool(_git(path, "status", "--porcelain")),
            "diverged": bool(ahead and behind), "offline": offline}


def blocked_by(found: dict) -> str | None:
    if found["dirty"]:
        return "The checkout has uncommitted changes, so nothing was pulled."
    if found["diverged"]:
        return f"{found['branch']} has diverged from upstream, so nothing was pulled."
    if not found["upstream"]:
        return f"{found['branch']} has no upstream branch, so nothing can be pulled."
    return None


def commits_label(found: dict) -> str:
    count = found["commits"]
    if not count:
        return "Up to date with upstream"
    return f"{count} new commit{'s' if count != 1 else ''} on {found['branch']}"


def check() -> dict:
    path = checkout()
    result: dict = {"source": "checkout", "available": None,
                    "checked_at": update_state.now().isoformat(timespec="seconds")}
    try:
        found = inspect(path)
        result |= {"result": "offline" if found["offline"] else
                   "available" if found["commits"] else "current", "dev": found}
        if found["offline"]:
            result["error"] = "git fetch failed"
    except DtError as error:
        result |= {"result": "error", "error": error.message}
    with update_state.editing() as state:
        state["last"] = result
        if result["result"] in ("available", "current"):
            state["good_check"] = result["checked_at"]
    return updates.status()


def describe(found: dict) -> None:
    """Fill in the parts of `dt update status` that differ for a checkout."""
    dev = found.get("dev")
    if not dev:
        return
    label = commits_label(dev)
    reason = blocked_by(dev)
    dev |= {"label": label, "blocked": reason,
            "problem": "Uncommitted changes" if dev["dirty"] else
            "Diverged from upstream" if dev["diverged"] else
            "No upstream branch" if not dev["upstream"] else None}
    found["offer"] = bool(dev["commits"])
    if found["result"] in ("available", "current"):
        found["summary"] = label


# --- installing from the checkout -------------------------------------------------


def build_app(path: Path, folder: Path) -> None:
    """A release build, copied into the version folder. The `tooling` feature stays off."""
    cargo = shutil.which("cargo") or str(Path.home() / ".cargo/bin/cargo")
    if not Path(cargo).is_file():
        raise DtError("no_cargo", "cargo is not installed")
    command = [cargo, "build", "--release", "--locked", "-p", layout.APP_BINARY]
    done = processes.run(command, None, timeout=3600, cwd=path)
    if done.returncode:
        update_state.log(f"cargo build failed:\n{done.stderr[-4000:]}")
        raise DtError("build_failed", "cargo could not build the app")
    target = Path(os.environ.get("CARGO_TARGET_DIR") or path / "target")
    name = f"{layout.APP_BINARY}.exe" if layout.windows() else layout.APP_BINARY
    built = (target if target.is_absolute() else path / target) / "release" / name
    if not built.is_file():
        raise DtError("build_failed", f"the build did not produce {built}")
    _place_app(built, folder)


def _place_app(built: Path, folder: Path) -> None:
    destination = layout.app_binary(folder)
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_name(f".{destination.name}.new")
    shutil.copy2(built, temporary)
    try:
        os.replace(temporary, destination)
    except PermissionError:  # Windows keeps a running program locked, but lets it be renamed
        old = destination.with_name(f"{destination.name}.old")
        old.unlink(missing_ok=True)
        os.replace(destination, old)
        os.replace(temporary, destination)
    if layout.mac():
        import plistlib

        contents = destination.parent.parent
        (contents / "Info.plist").write_bytes(plistlib.dumps({
            "CFBundleIdentifier": "dev.dailytracker.app", "CFBundleName": layout.NAME,
            "CFBundleExecutable": layout.APP_BINARY, "CFBundlePackageType": "APPL",
            "CFBundleShortVersionString": versions.current(), "LSUIElement": True}))
        processes.run(["codesign", "-s", "-", "--force", "--deep",
                       str(layout.app_path(folder))], None, timeout=120)


def install_core(path: Path, folder: Path) -> None:
    updates.install_core(folder, ["--editable", str(path)])


def _healthy(folder: Path) -> None:
    done = processes.run([str(layout.core_dt(folder)), "doctor", "--quick"], None, timeout=120)
    if done.returncode:
        update_state.log(f"dt doctor --quick failed: {done.stdout} {done.stderr}")
        raise DtError("unhealthy", "the new code didn't pass its health check: dt doesn't start.")
    done = processes.run([str(layout.app_binary(folder)), "--version"], None, timeout=30)
    if done.returncode:
        raise DtError("unhealthy",
                      "the new code didn't pass its health check: the app doesn't start.")


def _built_version(folder: Path) -> str:
    done = processes.run([str(layout.app_binary(folder)), "--version"], None, timeout=30)
    words = done.stdout.split()
    return words[1] if len(words) > 1 else versions.current()


def _start_using(folder: Path, progress: updates.Progress) -> None:
    updates.switch_and_restart(folder, _built_version(folder), progress)


def link(target: str, *, say=None) -> dict:
    """`dt dev link`: run this device from a checkout."""
    path = _verify(Path(target))
    folder = layout.version_dir(FOLDER)
    layout.check_replaceable(layout.stable_dt())
    layout.check_replaceable(layout.stable_app())
    with updates.exclusive():
        progress = updates.Progress(FOLDER, say)
        progress.step("installing", cancellable=False)
        build_app(path, folder)
        install_core(path, folder)
        _healthy(folder)
        before = update_state.device_settings()["source"]
        update_state.set_device("updates.source", f"checkout:{path}")
        try:
            _start_using(folder, progress)
        except BaseException:
            update_state.set_device("updates.source", before)
            raise
        updates.record(folder, FOLDER, None)
    from .platform import app_install

    app_install.register(layout.stable_dt(), login=_login())
    problem = updates.install_schedule()
    warnings = [problem] if problem else []
    if (path / ".githooks").is_dir():
        # The hooks keep secrets and private terms out of what gets pushed (§16.11.2).
        try:
            _git(path, "config", "core.hooksPath", ".githooks")
        except DtError as error:
            warnings.append(f"git hooks were not switched on: {error.message}")
    return {"checkout": str(path), "dt": str(layout.stable_dt()), "warnings": warnings}


def _login() -> bool:
    from . import device_config, settings

    config = device_config.load()
    chosen = config and settings.lookup(config["settings"], "launch_at_login", None)
    return chosen is not False


def reload(*, say=None) -> dict:
    """Build what is in the checkout now and restart on it, committed or not."""
    path = checkout()
    folder = layout.version_dir(FOLDER)
    with updates.exclusive():
        progress = updates.Progress(FOLDER, say)
        progress.step("installing", cancellable=False)
        build_app(path, folder)
        install_core(path, folder)
        _healthy(folder)
        _start_using(folder, progress)
    return {"checkout": str(path), "version": _built_version(folder)}


def update(*, trigger: str = "manual", say=None) -> dict:
    """Pull, rebuild what changed, restart; put the old commit back if that fails."""
    path = checkout()
    folder = layout.version_dir(FOLDER)
    with updates.exclusive():
        found = inspect(path)
        label = commits_label(found)
        reason = blocked_by(found)
        if reason:
            updates.notice("blocked", label, reason, trigger=trigger)
            raise Blocked("checkout_blocked", reason)
        if found["offline"]:
            raise releases.Offline("git fetch failed")
        if not found["commits"]:
            raise DtError("up_to_date", "the checkout is up to date")
        before = _git(path, "rev-parse", "HEAD")
        progress = updates.Progress(label, say)
        updates.wait_for_safe_moment(progress)
        update_state.log(f"pulling {label}")
        progress.step("downloading", cancellable=False)
        _git(path, "pull", "--ff-only", "--quiet", timeout=300)
        changed = _git(path, "diff", "--name-only", before, "HEAD").splitlines()
        try:
            progress.step("installing", cancellable=False)
            _rebuild(path, folder, changed)
            progress.step("checking", cancellable=False)
            _healthy(folder)
            _start_using(folder, progress)
        except (DtError, OSError) as error:
            _undo(path, folder, before, changed)
            message = error.message if isinstance(error, DtError) else str(error)
            updates.notice("rolled_back", label, message, previous=before[:7], trigger=trigger)
            raise
        # "Updated to main at 1a2b3c4": there is no new version number to name.
        reached = f"{found['branch']} at {_git(path, 'rev-parse', '--short=7', 'HEAD')}"
        update_state.log(f"updated to {reached}")
        updates.notice("updated", reached,
                       previous=before[:7], trigger=trigger,
                       notes=_git(path, "log", "--format=- %s", f"{before}..HEAD"))
        check()
        return {"from": before[:12], "to": _git(path, "rev-parse", "--short=12", "HEAD")}


def _rebuild(path: Path, folder: Path, changed: list[str]) -> None:
    uv = layout.find_uv()
    done = processes.run([uv, "sync", "--locked"], None, timeout=600, cwd=path)
    if done.returncode:
        update_state.log(f"uv sync failed: {done.stderr.strip()}")
        raise DtError("install_failed", "uv sync failed")
    if any(name in _CORE_PARTS for name in changed):
        install_core(path, folder)
    if any(name.startswith(_APP_PARTS) for name in changed) \
            or not layout.app_binary(folder).is_file():
        build_app(path, folder)


def _undo(path: Path, folder: Path, commit: str, changed: list[str]) -> None:
    """Back to the commit before the pull. The pulled commits are still upstream."""
    update_state.log(f"putting the checkout back at {commit[:12]}")
    try:
        _git(path, "reset", "--keep", "--quiet", commit)
        _rebuild(path, folder, changed)
    except (DtError, OSError) as error:
        update_state.log(f"could not put everything back: {error}")


def unlink(*, say=None) -> dict:
    """Back to releases, at the channel's latest version."""
    path = checkout()
    update_state.set_device("updates.source", "release")
    conf = update_state.device_settings()
    failure = None
    if updates.repo_of(conf):
        try:
            done = updates.apply(say=say, even_if_older=True)
            return {"checkout": str(path), "version": done["to"], "warnings": done["warnings"]}
        except DtError as error:
            failure = error.message
    history = update_state.installed().get("history") or []
    releases_kept = [h for h in history if h["version"] != FOLDER
                     and layout.core_dt(Path(h["dir"])).is_file()]
    if not releases_kept:
        update_state.set_device("updates.source", f"checkout:{path}")
        raise DtError("no_release", "no release to go back to"
                      + (f": {failure}" if failure else "; set updates.repo"))
    previous = releases_kept[-1]
    folder = Path(previous["dir"])
    with updates.exclusive():
        updates.switch_and_restart(folder, previous["version"],
                                   updates.Progress(previous["version"], say))
        updates.record(folder, previous["version"],
                       {"max_vault_schema": previous.get("max_vault_schema", 1)})
    return {"checkout": str(path), "version": previous["version"],
            "warnings": [f"used the kept release: {failure}"] if failure else []}
