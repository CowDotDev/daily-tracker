"""`dt doctor`: tools, the running app and this desktop, config, vault, Copilot, agents.

It changes nothing in the vault, except that checking Copilot makes one tiny call,
which the cost ledger records.
"""

from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile

from . import backup, costs, device_config, discovery, issues, llm, registry, settings, vault
from .clock import SystemClock
from .ctx import Ctx, configured_vaults, device_from, select_vault
from .errors import DtError
from .platform import clipboard, desktop, hotkey, ipc, scheduler

_TOOLS = (
    ("uv", "installs and updates dt"),
    ("git", "local backups"),
)


def unknown_keys(tree: dict, prefix: str = "") -> list[str]:
    known = settings.definitions()
    found = []
    for name, value in tree.items():
        key = f"{prefix}{name}"
        if key in known:
            continue
        if isinstance(value, dict) and any(k.startswith(f"{key}.") for k in known):
            found += unknown_keys(value, f"{key}.")
        else:
            found.append(key)
    return found


def _check_backup(ctx: Ctx, mode: str, add) -> None:
    root = ctx.vault.root
    if mode == "none":
        return add("backup", "ok", mode)
    if not (root / ".git").exists():
        return add("backup", "warn", f"backup.mode is {mode} but the vault has no git "
                   "repository; dt backup will start one")
    problems = []
    if mode == "git-remote":
        other = backup.pusher_ahead_of_us(ctx)
        if other:
            problems.append(f"{other.get('name') or other['device_id']} already pushes this "
                            "vault; only one device may while Obsidian Sync carries it")
        try:
            if not backup.has_remote(root):
                problems.append("no remote to push to")
        except DtError as error:
            problems.append(error.message)
    error = backup.state(ctx)["last_error"]
    if error:
        problems.append(f"last backup failed: {error}")
    add("backup", "warn" if problems else "ok", "; ".join(problems) or mode)


def _check_copilot(ctx: Ctx, add) -> None:
    age = costs.stale(ctx.calendar().today())
    add("prices", "warn" if age else "ok",
        f"checked {age} days ago; update daily-tracker" if age else "current")
    if llm.program(ctx) is None:
        return add("copilot", "warn", "not installed (needed for summaries; capture works "
                   "without it)")
    if ctx.vault.marker().read_only:
        return add("copilot", "warn", "not checked: the vault is read-only")
    try:
        found = llm.test(ctx)
    except (DtError, OSError) as error:
        return add("copilot", "warn", f"not checked: {error}")
    add("copilot", "ok" if found["passed"] else "warn",
        f"{found['version'] or ''} signed in, {found['model_label']} answers".strip()
        if found["passed"] else found["error"]["message"])
    open_issues = issues.scan(ctx)
    add("issues", "warn" if open_issues else "ok",
        f"{len(open_issues)} need attention (dt issues)" if open_issues else "none")


def _check_agents(ctx: Ctx, add) -> None:
    """Whether the logs of each agent that is on can still be read."""
    from .harness import report

    readable, broken = [], []
    for source in report.detect(ctx):
        if not source["enabled"]:
            continue
        if source["problem"]:
            broken.append(f"{source['name']}: {source['problem']} (dt harness test {source['id']})")
        elif source["found"]:
            readable.append(source["id"])
    add("agents", "warn" if broken else "ok",
        "; ".join(broken) or ", ".join(readable) or "no agent sessions found")


def _check_schedule(add) -> None:
    try:
        found = scheduler.status()
    except (DtError, OSError) as error:
        return add("fallback job", "warn", str(error))
    good = found["installed"] and found["active"] and found["current"]
    add("fallback job", "ok" if good else "warn",
        found["backend"] if good else "not in place (dt schedule install)")


def _check_app(add) -> dict:
    """Whether the app is running and answers. Returns what it says about itself."""
    found: dict = {}
    if os.environ.get("DT_TEST_ROOT") and not os.environ.get("DT_SOCKET"):
        return found  # a test must never reach the app on your desktop
    try:
        found = ipc.send("hello")
    except ipc.NotRunning:
        add("app", "warn", "not running, so there are no check-ins or quick capture "
                           "(start daily-tracker)")
    except DtError as error:
        add("app", "warn", f"{error.message} ({ipc.endpoint()})")
    else:
        same = found.get("api_version") == ipc.API_VERSION
        add("app", "ok" if same else "warn",
            f"{found.get('version')} running, reached at {ipc.endpoint()}" if same
            else "the app and dt are different versions; update both and restart the app")
    if found.get("tray") is not None:
        add("tray", "ok" if found["tray"] else "warn",
            "shown" if found["tray"]
            else "nothing shows the icon, so the app is a small window instead "
                 "(GNOME needs the AppIndicator extension)")
    shows, detail = desktop.overlays()
    add("overlay", "ok" if shows else "warn", detail)
    start = desktop.sign_in_line()
    if start:
        add("sign-in", "ok", start)
    return found


def quick() -> dict:
    """Whether this installation works, whatever the state of your notes (§16.5).

    An update runs it on the new dt before switching to it, so it fails only for
    things that a release can break.
    """
    import importlib
    import pkgutil

    from . import __path__ as package, resources, versions
    checks: list[dict] = []

    def attempt(name: str, work) -> None:
        try:
            work()
            checks.append({"name": name, "status": "ok", "detail": ""})
        except Exception as error:  # anything at all means this install is broken
            checks.append({"name": name, "status": "fail",
                           "detail": f"{type(error).__name__}: {error}"})

    def modules() -> None:
        for found in pkgutil.walk_packages(package, f"{__package__}."):
            if not found.name.endswith("__main__"):
                importlib.import_module(found.name)
        for name in ("holidays", "jsonschema", "sigstore.verify", "tzlocal"):
            importlib.import_module(name)

    def data() -> None:
        settings.definitions()
        for name in ("defaults", "presets", "prompts"):
            if not resources.folder(name).is_dir():
                raise FileNotFoundError(f"the bundled {name} are missing")
        costs.table()

    def config() -> None:
        found = device_config.load()
        if found and found["vaults"]:
            try:
                chosen = select_vault(configured_vaults(found), None, found["active_vault"])
            except DtError as error:
                if error.code not in ("vault_missing", "vault_changed", "unknown_vault"):
                    raise
                return  # a drive that is not mounted is not the release's fault
            Ctx(chosen, device_from(found), SystemClock()).settings()

    attempt("modules", modules)
    attempt("bundled files", data)
    attempt("settings and vault", config)
    return {"checks": checks, "version": versions.current(), "api_version": ipc.API_VERSION,
            "healthy": not any(c["status"] == "fail" for c in checks)}


def run(selector: str | None = None) -> dict:
    checks: list[dict] = []

    def add(name: str, status: str, detail: str) -> None:
        checks.append({"name": name, "status": status, "detail": detail})

    version = ".".join(map(str, sys.version_info[:3]))
    add("python", "ok" if sys.version_info >= (3, 12) else "fail", version)
    for tool, why in _TOOLS:
        found = shutil.which(tool)
        add(tool, "ok" if found else "warn", found or f"not on PATH ({why})")

    tool = clipboard.command()
    add("clipboard", "ok" if tool else "warn",
        tool[0] if tool else "no tool found (wl-paste, xclip or xsel)")
    app = _check_app(add)

    vault_id = None
    try:
        config = device_config.load()
        if config is None or not config["vaults"]:
            add("vault", "fail", "no vault set up on this device; run dt init")
        else:
            vault_id = config["active_vault"]
            chosen = select_vault(configured_vaults(config), selector, config["active_vault"])
            vault_id = chosen.vault_id
            add("config", "ok", str(device_config.config_path()))
            _check_vault(Ctx(chosen, device_from(config), SystemClock()), add, app)
    except DtError as error:
        add("vault", "fail", error.message)
    except OSError as error:
        add("vault", "fail", f"{error.strerror}: {error.filename}")
    return {"vault_id": vault_id, "checks": checks,
            "healthy": not any(c["status"] == "fail" for c in checks)}


def _check_vault(ctx: Ctx, add, app: dict) -> None:
    marker = ctx.vault.marker()
    root = ctx.vault.root
    if marker.read_only:
        add("schema", "fail", discovery.too_new(marker).message)
    else:
        add("schema", "ok", f"format {marker.schema_version}")

    values = ctx.settings()
    problems = list(values.problems)
    problems += [f"unknown setting in vault.md: {key}" for key in unknown_keys(marker.settings)]
    if values["checkins.start"] >= values["checkins.end"]:
        problems.append("checkins.start is not before checkins.end")
    primary = values["flows.primary_device"]
    if primary and primary not in {d["device_id"] for d in discovery.list_devices(root)}:
        problems.append(f"flows.primary_device {primary} is not a registered device")
    add("settings", "warn" if problems else "ok", "; ".join(problems) or "valid")

    try:
        types = registry.load(root)
        missing = [t.template for t in types.note_types.values()
                   if vault.read(ctx, f"{discovery.TEMPLATES}/{t.template}") is None]
        add("note types", "fail" if missing else "ok",
            f"missing templates: {', '.join(missing)}" if missing
            else ", ".join(types.note_types))
    except DtError as error:
        add("note types", "fail", error.message)

    conflicts = vault.conflict_files(ctx)
    add("conflict copies", "warn" if conflicts else "ok", ", ".join(conflicts) or "none")

    try:
        ctx.state_dir.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryFile(dir=ctx.state_dir):
            pass
        add("state folder", "ok", str(ctx.state_dir))
    except OSError as error:
        add("state folder", "fail", f"{ctx.state_dir}: {error.strerror}")

    bind = hotkey.hint(values["hotkey"])
    refused = app.get("hotkey_error")
    if refused:
        add("hotkey", "warn", f"{refused}; {bind}" if bind else refused)
    elif bind:
        add("hotkey", "ok", bind)

    _check_backup(ctx, values["backup.mode"], add)
    _check_schedule(add)
    _check_copilot(ctx, add)
    _check_agents(ctx, add)

    try:
        app = json.loads((root / ".obsidian/app.json").read_text(encoding="utf-8-sig"))
        ignored = {str(f).rstrip(os.sep).rstrip("/") for f in app.get("userIgnoreFilters", [])}
    except (OSError, ValueError, AttributeError):
        ignored = set()
    wanted = {"daily-tracker/ledgers", "daily-tracker/devices"}
    add("obsidian", "ok" if wanted <= ignored else "warn",
        "bookkeeping folders are excluded" if wanted <= ignored
        else "Excluded files does not list daily-tracker/ledgers and daily-tracker/devices")
