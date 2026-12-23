"""Check for releases, install them side by side, switch, check, and roll back
(plan §16.4, §16.5, §16.9).

The order of an install: wait for a safe moment, download, verify, install into
the version's own folder, check that it starts, then switch the stable paths and
restart the app. Until the switch nothing in use has been touched; after it, any
failure puts the old paths back.

Each version gets its own uv tool environment, so the running dt is never
replaced under its own feet and going back needs no download.
"""

from __future__ import annotations

import contextlib
import datetime as dt
import json
import os
import platform
import shutil
import subprocess
import sys
import tarfile
import time
import zipfile
from pathlib import Path

import filelock

from . import SCHEMA_VERSION, attest, device_config, releases, update_state, versions
from .errors import DtError
from .platform import ipc, layout, processes

KEPT_PREVIOUS = 2
CHECKOUT = "checkout"  # the version folder of a device that runs from a checkout
SNOOZE = dt.timedelta(hours=24)
_BACKOFF = dt.timedelta(minutes=15)
_BACKOFF_LIMIT = dt.timedelta(hours=24)
_SAFE_WAIT = 30 * 60.0  # seconds; after this an update gives up waiting
_QUIT_WAIT = 30.0
_START_WAIT = 30.0
_IDLE_ENOUGH = 600


def platform_key() -> str:
    system = {"win32": "windows", "darwin": "macos"}.get(sys.platform, "linux")
    machine = platform.machine().lower()
    machine = {"amd64": "x86_64", "x64": "x86_64", "arm64": "aarch64"}.get(machine, machine)
    return f"{system}-{machine}"


# --- what is in use -------------------------------------------------------------


def current_version() -> str:
    """The version the stable paths lead to, else this dt's own."""
    record = update_state.installed().get("current")
    if record and record != CHECKOUT:
        return str(record)
    return versions.current()


def repo_of(conf: dict) -> str | None:
    return conf["repo"] or versions.build_info().get("repo") or None


def checkout_of(conf: dict) -> Path | None:
    source = conf["source"]
    return Path(source.removeprefix("checkout:")) if source.startswith("checkout:") else None


def vault_schema() -> int | None:
    """The format of this device's vault, or None if there is none to read."""
    from .ctx import open_ctx

    try:
        return open_ctx().vault.marker().schema_version
    except (DtError, OSError):
        return None


# --- checking -------------------------------------------------------------------


def _latest(repo: str, channel: str, state: dict) -> dict | None:
    """The channel's manifest, asked with the ETag from last time."""
    url = releases.manifest_url(repo, channel)
    cache = state.setdefault("cache", {})
    held = cache.get(url) or {}
    try:
        found = releases.fetch(url, etag=held.get("etag") if held.get("manifest") else None)
    except releases.RateLimited:
        body = releases.gh_manifest(repo, channel)
        if body is None:
            raise
        found = releases.Fetched(200, body)
    if found.status == 404:
        cache.pop(url, None)
        return None
    if found.status == 304:
        return releases.parse_manifest(held["manifest"].encode("utf-8"))
    manifest = releases.parse_manifest(found.body)
    cache.clear()  # one channel of one repository at a time
    cache[url] = {"etag": found.etag, "manifest": found.body.decode("utf-8")}
    return manifest


def _follow_move(repo: str, channel: str, manifest: dict, conf: dict, state: dict):
    """A renamed repository announces its new name once; we move and ask again."""
    moved = manifest.get("repo_moved_to")
    if not moved or moved.lower() == repo.lower():
        return repo, manifest
    if conf["require_attestation"]:
        # Only the repository we already trust may send us somewhere else.
        with _scratch() as folder:
            data = state["cache"][releases.manifest_url(repo, channel)]["manifest"]
            (folder / releases.MANIFEST).write_bytes(data.encode("utf-8"))
            _fetch_bundle(repo, manifest["tag"], folder / releases.BUNDLE)
            attest.verify([folder / releases.MANIFEST], folder / releases.BUNDLE, repo)
    update_state.set_device("updates.repo", moved)
    update_state.log(f"the repository moved from {repo} to {moved}")
    return moved, _latest(moved, channel, state) or manifest


def blocked_reason(manifest: dict, schema: int | None) -> str | None:
    """Why this release cannot be offered here, or None."""
    if f"app-{platform_key()}" not in manifest["artifacts"]:
        return "That release has no build for this system."
    if schema is None:
        return None
    if schema > manifest["max_vault_schema"]:
        return "That release is older than your vault's format."
    if schema < manifest["min_vault_schema"] and not manifest["requires_migration"]:
        return "That release needs a newer vault format than yours."
    return None


def _offered(manifest: dict, schema: int | None) -> dict:
    upgrades = manifest["requires_migration"] and \
        (schema or SCHEMA_VERSION) < manifest["max_vault_schema"]
    return {"version": manifest["version"], "notes": manifest["notes"],
            "requires_migration": upgrades, "blocked": blocked_reason(manifest, schema),
            "breaking_notes": str(manifest.get("breaking_notes") or "")}


def check(*, force: bool = False, channel: str | None = None) -> dict:
    """Ask the release server, unless it told us to wait, and record the answer."""
    conf = update_state.device_settings()
    if checkout_of(conf):
        from . import devmode

        return devmode.check()
    channel = channel or conf["channel"]
    if channel not in releases.CHANNELS:
        raise DtError("bad_option", "--channel is stable or edge")
    state = update_state.load()
    moment = update_state.now()
    until = state.get("backoff_until")
    if until and not force and moment < dt.datetime.fromisoformat(until):
        return status()

    repo = repo_of(conf)
    result: dict = {"channel": channel, "checked_at": moment.isoformat(timespec="seconds")}
    keep: dict = {}
    if not repo:
        result |= {"result": "not_configured", "available": None}
    else:
        try:
            manifest = _latest(repo, channel, state)
            if manifest:
                repo, manifest = _follow_move(repo, channel, manifest, conf, state)
            available = manifest and versions.newer(manifest["version"], current_version())
            result |= {"result": "available" if available else "current",
                       "available": _offered(manifest, vault_schema()) if available else None,
                       "published": bool(manifest)}
            keep = {"failures": 0, "backoff_until": None, "good_check": result["checked_at"]}
        except releases.RateLimited as error:
            failures = int(state.get("failures") or 0) + 1
            wait = min(_BACKOFF * 2 ** (failures - 1), _BACKOFF_LIMIT)
            if error.retry_after:
                wait = max(wait, dt.timedelta(seconds=error.retry_after))
            result |= {"result": "offline", "error": "rate limited"}
            keep = {"failures": failures,
                    "backoff_until": (moment + wait).isoformat(timespec="seconds")}
        except releases.Offline as error:
            result |= {"result": "offline", "error": error.message}
        except DtError as error:
            result |= {"result": "error", "error": error.message}
    if result["result"] in ("offline", "error"):
        update_state.log(f"check failed: {result['error']}")
    with update_state.editing() as data:
        data["cache"] = state.get("cache", {})
        data["last"] = {**(data.get("last") or {}), **result} \
            if result["result"] in ("offline", "error") else result
        data.update(keep)
    return status()


def _when(moment: str | None) -> str:
    """`today 12:00`, `yesterday 18:00`, `9 Mar 12:00`."""
    if not moment:
        return "never"
    then = dt.datetime.fromisoformat(moment).astimezone()
    days = (update_state.now().date() - then.date()).days
    if days == 0:
        return f"today {then:%H:%M}"
    if days == 1:
        return f"yesterday {then:%H:%M}"
    return f"{then.day} {then:%b %H:%M}"


def _summary(last: dict, state: dict, offer: dict | None, skipped: bool) -> str:
    result = last.get("result")
    if not result:
        return "Not checked yet"
    if result == "not_configured":
        return "Not set up: this install has no release repository"
    if result in ("offline", "error"):
        good = state.get("good_check")
        return "Couldn't check." + (f" Last check {_when(good)}" if good else "")
    if not offer:
        what = "up to date" if last.get("published", True) else "no release yet"
    elif offer["blocked"]:
        what = f"{offer['version']} can't be installed: {offer['blocked'].rstrip('.')}"
    elif skipped:
        what = f"{offer['version']} skipped"
    else:
        what = f"{offer['version']} available"
    return f"Checked {_when(last.get('checked_at'))} · {what}"


def _rollback_target() -> tuple[dict | None, str | None]:
    """The version before this one, and why it cannot be gone back to."""
    history = [h for h in update_state.installed().get("history") or []
               if h["version"] != CHECKOUT]
    if not history:
        return None, None
    previous = history[-1]
    if not layout.core_dt(Path(previous["dir"])).is_file():
        return None, None
    schema = vault_schema()
    if schema is not None and schema > int(previous.get("max_vault_schema") or SCHEMA_VERSION):
        return previous, ("Your vault has been upgraded since. "
                          f"{previous['version']} could not read it.")
    return previous, None


def running() -> bool:
    lock = filelock.FileLock(str(update_state.lock_file()))
    update_state.lock_file().parent.mkdir(parents=True, exist_ok=True)
    try:
        lock.acquire(timeout=0)
    except filelock.Timeout:
        return True
    lock.release()
    return False


def status() -> dict:
    """Everything the app and `dt update status` show. No network."""
    conf = update_state.device_settings()
    state = update_state.load()
    checkout = checkout_of(conf)
    last = state.get("last") or {}
    if (last.get("source") == "checkout") != bool(checkout):
        last = {}
    current = current_version()
    offer = last.get("available")
    if offer and not checkout and not versions.newer(offer["version"], current):
        offer = None  # installed since the check
    skipped = bool(offer) and state.get("skipped") == offer.get("version")
    snoozed = state.get("snoozed_until")
    snoozed = bool(snoozed) and update_state.now() < dt.datetime.fromisoformat(snoozed)
    previous, rollback_blocked = (None, None) if checkout else _rollback_target()
    busy = running()
    progress = state.get("progress")
    found = {
        "version": current,
        "api_version": ipc.API_VERSION,
        "source": "checkout" if checkout else "release",
        "checkout": str(checkout) if checkout else None,
        "channel": conf["channel"],
        "mode": conf["mode"],
        "repo": repo_of(conf),
        "checked_at": last.get("checked_at"),
        "result": last.get("result") or "never",
        "available": offer,
        "offer": bool(offer) and not offer.get("blocked") and not skipped and not snoozed,
        "summary": _summary(last, state, offer, skipped),
        "dev": last.get("dev") if checkout else None,
        "previous": previous and previous["version"],
        "rollback_blocked": rollback_blocked,
        "running": busy,
        "progress": progress if busy else None,
        "notice": state.get("notice"),
    }
    if checkout:
        from . import devmode

        devmode.describe(found)
    return found


def may_apply_now(idle_seconds: float | None) -> bool:
    """In auto mode: outside the check-in window, or nobody at the keyboard (§16.5)."""
    if idle_seconds is not None and idle_seconds >= _IDLE_ENOUGH:
        return True
    from . import schedule
    from .ctx import open_ctx

    try:
        ctx = open_ctx()
        values = ctx.settings()
        calendar = ctx.calendar()
        if not values["checkins.enabled"] or not calendar.is_workday(calendar.today()):
            return True
        if schedule.paused_until(ctx, calendar):
            return True
        clock = f"{calendar.now():%H:%M}"
        return not values["checkins.start"] <= clock <= values["checkins.end"]
    except (DtError, OSError):
        return True  # no vault, so no check-ins to interrupt


# --- the choices a person makes ---------------------------------------------------


def skip(version: str | None = None) -> str:
    version = version or ((update_state.load().get("last") or {}).get("available") or {}) \
        .get("version")
    if not version:
        raise DtError("nothing_to_skip", "there is no update to skip")
    with update_state.editing() as state:
        state["skipped"] = version
    return version


def snooze() -> str:
    until = (update_state.now() + SNOOZE).isoformat(timespec="seconds")
    with update_state.editing() as state:
        state["snoozed_until"] = until
    return until


def seen() -> None:
    with update_state.editing() as state:
        if state.get("notice"):
            state["notice"]["seen"] = True


def cancel() -> None:
    with update_state.editing() as state:
        state["cancel"] = True


def notice(kind: str, version: str, message: str = "", *, previous: str = "",
           notes: str = "", trigger: str = "manual") -> None:
    with update_state.editing() as state:
        state["notice"] = {"kind": kind, "version": version, "from": previous,
                           "message": message, "notes": notes, "trigger": trigger, "seen": False,
                           "at": update_state.now().isoformat(timespec="seconds")}


# --- progress ---------------------------------------------------------------------


class Progress:
    """What the update window shows, written where `dt update status` reads it."""

    def __init__(self, version: str, say=None):
        self.data = {"version": version, "step": "waiting", "done": 0, "total": 0,
                     "waiting": None, "cancellable": True}
        self.say = say
        self.written = 0.0
        self.said = None
        with update_state.editing() as state:
            state["cancel"] = False
            state["progress"] = self.data

    def step(self, name: str, *, cancellable: bool = True, **more) -> None:
        self.data |= {"step": name, "cancellable": cancellable, "waiting": None, **more}
        self.write()

    def waiting(self, why: str) -> None:
        if self.data["waiting"] != why:
            self.data["waiting"] = why
            self.write()

    def received(self, count: int) -> None:
        self.data["done"] += count
        if time.monotonic() - self.written > 0.2 or self.data["done"] >= self.data["total"]:
            self.write()

    def write(self) -> None:
        self.written = time.monotonic()
        with update_state.editing() as state:
            state["progress"] = dict(self.data)
        line = self.data["waiting"] and f"Waiting: {self.data['waiting']}" or {
            "downloading": "Downloading", "checking": "Checking", "installing": "Installing",
            "restarting": "Restarting"}.get(self.data["step"])
        if self.say and line and line != self.said:
            self.said = line
            with contextlib.suppress(OSError):  # whoever was listening may have gone
                self.say(line)

    def cancelled(self) -> bool:
        return bool(update_state.load().get("cancel"))


@contextlib.contextmanager
def exclusive():
    """One update at a time on this device."""
    path = update_state.lock_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    lock = filelock.FileLock(str(path))
    try:
        lock.acquire(timeout=0)
    except filelock.Timeout:
        raise DtError("busy", "an update is already running") from None
    try:
        yield
    finally:
        lock.release()
        with contextlib.suppress(DtError, OSError), update_state.editing() as state:
            state.pop("progress", None)


@contextlib.contextmanager
def _scratch():
    import tempfile

    with tempfile.TemporaryDirectory(prefix="daily-tracker-") as folder:
        yield Path(folder)


def wait_for_safe_moment(progress: Progress, limit: float = _SAFE_WAIT) -> None:
    """Not while a flow writes to the vault, nor while the app holds something."""
    started = time.monotonic()
    while True:
        if progress.cancelled():
            raise releases.Cancelled()
        why = _vault_busy() or processes.app_busy()
        if not why:
            return
        if time.monotonic() - started > limit:
            raise DtError("not_safe", f"gave up waiting: {why}")
        progress.waiting(why)
        time.sleep(1.0)


def _vault_busy() -> str | None:
    from .ctx import open_ctx

    try:
        path = open_ctx().state_dir / "vault.lock"
    except (DtError, OSError):
        return None
    path.parent.mkdir(parents=True, exist_ok=True)
    lock = filelock.FileLock(str(path))
    try:
        lock.acquire(timeout=0)
    except filelock.Timeout:
        return "something is writing to the vault"
    lock.release()
    return None


# --- downloading and verifying ---------------------------------------------------


def _fetch_bundle(repo: str, tag: str, target: Path) -> bool:
    found = releases.fetch(releases.asset_url(repo, tag, releases.BUNDLE), limit=1024 * 1024)
    if found.status != 200:
        return False
    target.write_bytes(found.body)
    return True


def _wanted(manifest: dict) -> list[dict]:
    keys = ("wheel", "constraints", f"app-{platform_key()}")
    return [manifest["artifacts"][key] for key in keys]


def fetch_release(repo: str, manifest: dict, raw: str, folder: Path, require: bool,
                  progress: Progress) -> None:
    """Download what this system needs into `folder` and verify all of it."""
    wanted = _wanted(manifest)
    progress.step("downloading", done=0, total=sum(a["size"] for a in wanted))
    folder.mkdir(parents=True, exist_ok=True)
    (folder / releases.MANIFEST).write_bytes(raw.encode("utf-8"))
    for artifact in wanted:
        url = releases.asset_url(repo, manifest["tag"], artifact["name"])
        releases.download(url, folder / artifact["name"], artifact["size"],
                          progress.received, progress.cancelled)
    progress.step("checking")
    for artifact in wanted:
        with open(folder / artifact["name"], "rb") as file:
            import hashlib

            found = hashlib.file_digest(file, "sha256").hexdigest()
        if found != artifact["sha256"]:
            raise DtError("bad_checksum",
                          f"{artifact['name']} does not match the release's checksum")
    if require:
        _fetch_bundle(repo, manifest["tag"], folder / releases.BUNDLE)
        files = [folder / a["name"] for a in wanted] + [folder / releases.MANIFEST]
        attest.verify(files, folder / releases.BUNDLE, repo)


# --- installing into a version folder ------------------------------------------


def install_core(folder: Path, spec: list[str]) -> None:
    """dt into its own uv tool environment inside the version folder."""
    environment = os.environ | {"UV_TOOL_DIR": str(folder / "core" / "tools"),
                                "UV_TOOL_BIN_DIR": str(folder / "core" / "bin")}
    command = [layout.find_uv(), "tool", "install", "--force", *spec]
    done = processes.run(command, environment, timeout=600)
    if done.returncode:
        update_state.log(f"uv tool install failed:\n{done.stderr.strip()}")
        said = done.stderr.strip().splitlines()
        raise DtError("install_failed",
                      f"uv could not install it: {said[-1] if said else 'no reason given'}")


def unpack_app(archive: Path, folder: Path) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    if archive.name.endswith(".zip"):
        with zipfile.ZipFile(archive) as bundle:
            for name in bundle.namelist():
                if not (folder / name).resolve().is_relative_to(folder.resolve()):
                    raise DtError("bad_release", "the app archive reaches outside its folder")
            bundle.extractall(folder)
    else:
        with tarfile.open(archive) as bundle:
            try:
                bundle.extractall(folder, filter="data")
            except tarfile.TarError as error:
                raise DtError("bad_release", f"the app archive is unsafe: {error}") from None
    if layout.mac():
        processes.run(["xattr", "-dr", "com.apple.quarantine", str(folder)], None, timeout=60)


def health(folder: Path, version: str, api: int) -> None:
    """Does what was installed start, and do its two halves agree?"""
    def failed(why: str):
        raise DtError("unhealthy", f"{version} didn't pass its health check: {why}.")

    done = processes.run([str(layout.core_dt(folder)), "doctor", "--quick", "--json"], None,
                         timeout=120)
    try:
        report = json.loads(done.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        report = {}
    if done.returncode or not report.get("healthy"):
        update_state.log(f"dt doctor --quick failed: {done.stdout.strip()} {done.stderr.strip()}")
        failed("dt doesn't start")
    done = processes.run([str(layout.app_binary(folder)), "--version"], None, timeout=30)
    words = done.stdout.split()
    if done.returncode or len(words) != 4 or words[2] != "api":
        update_state.log(f"the app did not report its version: {done.stderr.strip()}")
        failed("the app doesn't start")
    try:
        same = versions.key(words[1]) == versions.key(version) and \
            versions.key(report.get("version", "")) == versions.key(version)
    except ValueError:
        same = False
    if not same:
        failed("it is not the version it says it is")
    if report.get("api_version") != api or words[3] != str(api):
        failed("the app and dt couldn't connect")


def prepare(repo: str, manifest: dict, raw: str, conf: dict, progress: Progress) -> Path:
    """Download, verify, install and check one version. Nothing in use changes."""
    version = manifest["version"]
    folder = layout.version_dir(version)
    if folder.exists():
        shutil.rmtree(folder)
    try:
        files = folder / "files"
        fetch_release(repo, manifest, raw, files, conf["require_attestation"], progress)
        if progress.cancelled():
            raise releases.Cancelled()
        progress.step("installing", cancellable=False)
        artifacts = manifest["artifacts"]
        install_core(folder, ["--constraints", str(files / artifacts["constraints"]["name"]),
                              str(files / artifacts["wheel"]["name"])])
        unpack_app(files / artifacts[f"app-{platform_key()}"]["name"], folder / "app")
        health(folder, version, manifest["api_version"])
    except BaseException:
        shutil.rmtree(folder, ignore_errors=True)
        raise
    return folder


# --- switching ---------------------------------------------------------------------


def switch_and_restart(folder: Path, version: str, progress: Progress, *,
                       core: bool = True, app: bool = True) -> None:
    """Point the stable paths at `folder` and restart a running app.

    Raises, with the old version back in place, if the new one does not come up.
    """
    progress.step("restarting", cancellable=False)
    running_app = processes.quit_app(_QUIT_WAIT)
    before = processes.links()
    try:
        layout.switch(folder, core=core, app=app)
        _refresh_entries()
        if running_app:
            processes.start_app()
            processes.await_app(version, _START_WAIT)
    except BaseException as error:
        update_state.log(f"putting the old version back: {error}")
        processes.quit_app(_QUIT_WAIT, force=True)
        processes.restore_links(before)
        _refresh_entries()
        if running_app:
            processes.start_app()
        raise


def _refresh_entries() -> None:
    """Desktop and sign-in entries name the stable paths, whatever they named before."""
    from .platform import app_install

    try:
        app_install.refresh_entries()
    except (DtError, OSError) as error:
        update_state.log(f"could not refresh the desktop entries: {error}")


def _refresh_schedule() -> None:
    """The new dt rewrites the fallback job if its definition changed."""
    dt_path = layout.stable_dt()
    done = processes.run([str(dt_path), "schedule", "install", "--if-changed"], None, timeout=60)
    if done.returncode:
        update_state.log(f"the fallback job was not refreshed: {done.stderr.strip()}")


def _migrate() -> str | None:
    """Upgrade the vault with the new dt, after a git snapshot (§16.8)."""
    dt_path = str(layout.stable_dt())
    processes.run([dt_path, "backup"], None, timeout=300)
    done = processes.run([dt_path, "migrate"], None, timeout=600)
    if done.returncode:
        update_state.log(f"dt migrate failed: {done.stderr.strip()}")
        return "The vault was not upgraded; run `dt migrate`."
    return None


def record(folder: Path, version: str, manifest: dict | None) -> None:
    """Remember what is in use, and prune everything older than the kept few."""
    schema = (manifest or {}).get("max_vault_schema", SCHEMA_VERSION)
    with update_state.editing_install() as data:
        history = [h for h in data.get("history") or [] if h["version"] != version]
        if data.get("current") not in (None, version, CHECKOUT):
            history.append({"version": data["current"], "dir": data["dir"],
                            "max_vault_schema": data.get("max_vault_schema", SCHEMA_VERSION)})
        data.update(current=version, dir=str(folder), max_vault_schema=schema,
                    history=history[-KEPT_PREVIOUS:])
    prune()


def prune() -> None:
    """Delete the version folders that nothing refers to."""
    data = update_state.installed()
    kept = {Path(h["dir"]).name for h in data.get("history") or []}
    if data.get("dir"):
        kept.add(Path(data["dir"]).name)
    if layout.managed():  # never the one this very process runs from
        inside = Path(sys.prefix).resolve().relative_to(layout.versions_dir().resolve())
        kept.add(inside.parts[0])
    if not layout.versions_dir().is_dir():
        return
    for folder in layout.versions_dir().iterdir():
        if folder.name not in kept and folder.is_dir() and not folder.is_symlink():
            shutil.rmtree(folder, ignore_errors=True)


# --- the two operations --------------------------------------------------------


def apply(*, trigger: str = "manual", channel: str | None = None, say=None,
          even_if_older: bool = False) -> dict:
    """Install the channel's release and switch to it."""
    conf = update_state.device_settings()
    if checkout_of(conf):
        from . import devmode

        return devmode.update(trigger=trigger, say=say)
    channel = channel or conf["channel"]
    repo = repo_of(conf)
    if not repo:
        raise DtError("not_configured", "no release repository is set (updates.repo)")
    with exclusive():
        state = update_state.load()
        manifest = _latest(repo, channel, state)
        if manifest:
            repo, manifest = _follow_move(repo, channel, manifest, conf, state)
        previous = current_version()
        if not manifest or not (even_if_older or versions.newer(manifest["version"], previous)):
            raise DtError("up_to_date", f"{previous} is up to date")
        version = manifest["version"]
        raw = state["cache"][releases.manifest_url(repo, channel)]["manifest"]
        progress = Progress(version, say)
        update_state.log(f"updating from {previous} to {version} ({channel}, {trigger})")
        switching = False
        try:
            why = blocked_reason(manifest, vault_schema())
            if why:
                raise DtError("blocked", why)
            wait_for_safe_moment(progress)
            folder = prepare(repo, manifest, raw, conf, progress)
            switching = True
            switch_and_restart(folder, version, progress)
        except releases.Cancelled:
            update_state.log("cancelled")
            raise
        except (DtError, OSError, subprocess.SubprocessError) as error:
            _failed(version, previous, error, switching, trigger)
            raise
        record(folder, version, manifest)
        warnings = []
        _refresh_schedule()
        schema = vault_schema()
        if manifest["requires_migration"] and schema and schema < manifest["max_vault_schema"]:
            warnings += [w for w in [_migrate()] if w]
        with update_state.editing() as data:
            data.pop("skipped", None)
            data.pop("snoozed_until", None)
            data["last"] = {**(data.get("last") or {}), "result": "current", "available": None,
                            "checked_at": update_state.now().isoformat(timespec="seconds")}
        notice("updated", version, " ".join(warnings), previous=previous,
               notes=manifest["notes"], trigger=trigger)
        update_state.log(f"updated to {version}")
        return {"from": previous, "to": version, "warnings": warnings}


def _failed(version: str, previous: str, error: Exception, switching: bool, trigger: str) -> None:
    message = error.message if isinstance(error, DtError) else str(error)
    update_state.log(f"update to {version} failed: {message}")
    code = error.code if isinstance(error, DtError) else "failed"
    if code == "unhealthy" or switching:
        kind = "rolled_back"
        if code != "unhealthy":
            message = f"{version} didn't pass its health check: {message}."
        with update_state.editing() as state:
            state["skipped"] = version  # auto mode must not try it again and again
    else:
        kind = "failed"
        if code in ("bad_checksum", "not_attested"):
            message = f"{version} couldn't be verified, so it wasn't installed."
    notice(kind, version, message, previous=previous, trigger=trigger)


def rollback(*, trigger: str = "manual", say=None) -> dict:
    """Back to the version before this one, without downloading anything."""
    conf = update_state.device_settings()
    if checkout_of(conf):
        raise DtError("dev_mode", "this device follows a checkout; use git to go back")
    with exclusive():
        previous, blocked = _rollback_target()
        if not previous:
            raise DtError("nothing_to_roll_back", "no earlier version is kept here")
        if blocked:
            raise DtError("blocked", blocked)
        leaving = current_version()
        progress = Progress(previous["version"], say)
        wait_for_safe_moment(progress)
        folder = Path(previous["dir"])
        update_state.log(f"rolling back from {leaving} to {previous['version']}")
        switch_and_restart(folder, previous["version"], progress)
        with update_state.editing_install() as data:
            data.update(current=previous["version"], dir=previous["dir"],
                        max_vault_schema=previous.get("max_vault_schema", SCHEMA_VERSION),
                        history=[h for h in data.get("history") or []
                                 if h["version"] not in (CHECKOUT, previous["version"])])
        with update_state.editing() as state:
            state["skipped"] = leaving
            state.pop("notice", None)
        _refresh_schedule()
        prune()
        return {"from": leaving, "to": previous["version"]}


def bootstrap(repo: str, channel: str, *, login: bool = True, say=None) -> dict:
    """The first install, run by `install.sh` from a throwaway environment (§16.7)."""
    releases.check_repo(repo)
    update_state.set_device("updates.repo", repo)
    update_state.set_device("updates.channel", channel)
    update_state.set_device("updates.source", "release")
    # The stable paths must be free before anything is downloaded.
    layout.check_replaceable(layout.stable_dt())
    layout.check_replaceable(layout.stable_app())
    conf = update_state.device_settings()
    with exclusive():
        state: dict = {}
        manifest = _latest(repo, channel, state)
        if not manifest:
            raise DtError("no_release", f"{repo} has no {channel} release yet")
        why = blocked_reason(manifest, vault_schema())
        if why:
            raise DtError("blocked", why)
        raw = state["cache"][releases.manifest_url(repo, channel)]["manifest"]
        progress = Progress(manifest["version"], say)
        folder = prepare(repo, manifest, raw, conf, progress)
        layout.switch(folder)
        from .platform import app_install

        files = app_install.register(layout.stable_dt(), login=login)
        record(folder, manifest["version"], manifest)
    problem = install_schedule()
    return {"version": manifest["version"], "dt": str(layout.stable_dt()),
            "app": str(layout.stable_app()), "files": files,
            "warnings": [problem] if problem else []}


def install_schedule() -> str | None:
    """The fallback job, written by the installed dt once there is a vault for it (§15.2).

    Returns what went wrong: an install does not fail over it. Without a vault,
    `dt init` installs the job.
    """
    if not active_config():
        return None
    done = processes.run([str(layout.stable_dt()), "schedule", "install"], None, timeout=60)
    if not done.returncode:
        return None
    problem = f"the fallback job was not installed: {done.stderr.strip()}"
    update_state.log(problem)
    return problem


def active_config() -> bool:
    config = device_config.load()
    return bool(config and config["vaults"])
