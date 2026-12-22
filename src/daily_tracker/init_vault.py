"""`dt init`: create a vault's `daily-tracker/` folder, or adopt the one there."""

from __future__ import annotations

import json
import subprocess
import uuid
from pathlib import Path

from . import (SCHEMA_VERSION, __version__, device_config, discovery, markdown, registry,
               resources, settings, yamlio)
from . import vault as vault_io
from .clock import Clock, SystemClock, VaultCalendar
from .ctx import Ctx, Vault, device_from
from .errors import DtError
from .platform import fs, paths, system

PRESETS = ("work", "personal")
_IGNORED = ("daily-tracker/ledgers", "daily-tracker/devices")
_MOMENT = {"{yyyy}": "YYYY", "{mm}": "MM", "{dd}": "DD", "{date}": "YYYY-MM-DD"}


def _root(path: str | None, config: dict | None) -> Path:
    if path is None and config and config["vaults"]:
        path = config["vaults"][0]["path"]
    if path is None:
        here = Path.cwd()
        if not (here / ".obsidian").is_dir() and not (here / discovery.MARKER).is_file():
            raise DtError("no_path", "say which folder is the vault: dt init --vault PATH")
        path = str(here)
    root = Path(path).expanduser().resolve()
    paths.guard(root)
    if not root.is_dir():
        raise DtError("no_folder", f"{root} is not a folder. Create the vault first")
    return root


def _one_vault_only(config: dict, marker: discovery.Marker | None) -> None:
    if not config["vaults"]:
        return
    known = config["vaults"][0]
    if marker is None or marker.vault_id != known["vault_id"]:
        raise DtError(
            "one_vault",
            f"one vault per device in v1: this device already uses {known['path']}. "
            f"To switch, remove it from {device_config.config_path()}",
            vault_id=known["vault_id"])


def _refuse_half_synced(root: Path) -> None:
    """Device and ledger files are only written after the marker. Without it, wait."""
    for folder in (root / discovery.DEVICES, root / "daily-tracker/ledgers"):
        if folder.is_dir() and any(path.is_file() for path in folder.rglob("*")):
            raise DtError(
                "half_synced",
                f"{discovery.FOLDER}/ has files but no vault.md. If this vault is still "
                "syncing, wait for it to finish, then run dt init again")


def _write_new(root: Path, relative: str, text: str) -> bool:
    """Write a file only if nothing is there under that name, in any spelling."""
    target = root / fs.resolve_case(root, relative)
    if target.exists():
        return False
    fs.atomic_write(target, text.encode("utf-8"), new=True)
    return True


def _shipped(relative: str) -> str:
    return (resources.folder("defaults") / relative).read_text(encoding="utf-8")


def preset_values(preset: str) -> dict:
    if preset not in PRESETS:
        raise DtError("bad_preset", f"preset must be one of: {', '.join(PRESETS)}")
    return yamlio.load((resources.folder("presets") / f"{preset}.yaml").read_text("utf-8"))


def marker_text(*, vault_id: str, name: str, created, preset: str, timezone: str,
                primary_device: str) -> str:
    text = _shipped(discovery.MARKER)
    text = markdown.update_frontmatter(
        text, {"vault_id": vault_id, "name": name, "created": created,
               "schema_version": SCHEMA_VERSION}, "\n", union=())
    tree = yamlio.load_editable(markdown.read_block(text))
    chosen = preset_values(preset)
    values, _ = settings.scope_values(chosen, "vault")
    values |= {"timezone": timezone, "flows.primary_device": primary_device}
    for key, value in values.items():
        settings.change(tree, "vault", key, value)
    return markdown.replace_block(text, yamlio.dump(tree), "\n")


def _read_json(path: Path) -> dict | None:
    raw = fs.read_bytes(path)
    if raw is None:
        return {}
    try:
        data = json.loads(raw.decode("utf-8-sig"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return None
    return data if isinstance(data, dict) else None


def _save_json(path: Path, data: dict) -> None:
    fs.atomic_write(path, json.dumps(data, indent=2, ensure_ascii=False).encode("utf-8"))


def configure_obsidian(root: Path, daily: registry.NoteType) -> tuple[list[str], list[str]]:
    """Hide bookkeeping folders and point Obsidian's Daily notes at ours."""
    changes, warnings = [], []

    app_path = root / ".obsidian/app.json"
    app = _read_json(app_path)
    if app is None or not isinstance(app.get("userIgnoreFilters", []), list):
        warnings.append(".obsidian/app.json is not readable; left as it is")
    else:
        filters = list(app.get("userIgnoreFilters", []))
        added = [f"{name}/" for name in _IGNORED
                 if name not in filters and f"{name}/" not in filters]
        if added:
            _save_json(app_path, app | {"userIgnoreFilters": filters + added})
            changes.append(f"Obsidian now ignores {', '.join(added)}")

    base, _, rest = f"{daily.folder}/{daily.filename}".partition("/")
    for field, token in _MOMENT.items():
        rest = rest.replace(field, token)
    wanted = {"folder": base, "format": rest,
              "template": f"{discovery.TEMPLATES}/{daily.template.removesuffix('.md')}"}
    daily_path = root / ".obsidian/daily-notes.json"
    current = _read_json(daily_path)
    if current is None:
        warnings.append(".obsidian/daily-notes.json is not readable; left as it is")
    elif "{" in base + rest:
        warnings.append("the daily note's path cannot be expressed for Obsidian; set it there")
    elif any(current.get(key) != value for key, value in wanted.items()):
        replaced = {k: current[k] for k, v in wanted.items() if k in current and current[k] != v}
        _save_json(daily_path, current | wanted)
        note = f" (was {json.dumps(replaced, ensure_ascii=False)})" if replaced else ""
        changes.append(f"Obsidian's Daily notes now use {base}/{rest}{note}")
    return changes, warnings


def _create(root: Path, *, name: str | None, preset: str, device_id: str,
            clock: Clock) -> tuple[list[str], list[str]]:
    _refuse_half_synced(root)
    preset_values(preset)  # fail before writing anything
    timezone = system.local_timezone()
    today = VaultCalendar(clock, timezone=timezone).today()
    text = marker_text(vault_id=str(uuid.uuid4()), name=name or root.name, created=today,
                       preset=preset, timezone=timezone, primary_device=device_id)

    for template in sorted((resources.folder("defaults") / discovery.TEMPLATES).glob("*.md")):
        relative = f"{discovery.TEMPLATES}/{template.name}"
        _write_new(root, relative, _shipped(relative))
    _write_new(root, discovery.REGISTRY, _shipped(discovery.REGISTRY))

    types = registry.load(root)
    for note in types.note_types.values():
        base = note.folder.split("{")[0].rstrip("/")
        if base:
            paths.guard(root / fs.resolve_case(root, base)).mkdir(parents=True, exist_ok=True)
    changes, warnings = [], []
    if "daily" in types.note_types:
        changes, warnings = configure_obsidian(root, types.note_types["daily"])

    # The marker goes last: until it exists, running dt init again starts over safely.
    _write_new(root, discovery.MARKER, text)
    return changes, warnings


def _git_init(root: Path) -> tuple[list[str], list[str]]:
    if (root / ".git").exists():
        return [], []
    try:
        subprocess.run(["git", "init", "--quiet"], cwd=paths.guard(root), check=True,
                       capture_output=True)
    except (OSError, subprocess.CalledProcessError):
        return [], ["git init failed; backups need git (or set backup.mode to none)"]
    return ["started a local git repository for backups"], []


def init(path: str | None = None, *, name: str | None = None, preset: str | None = None,
         clock: Clock | None = None) -> dict:
    clock = clock or SystemClock()
    root = _root(path, device_config.load())
    with device_config.editing():
        pass  # this device's ID must exist before anything refers to it
    changes, warnings = [], []

    with device_config.editing() as config:
        marker = discovery.read_marker(root)
        _one_vault_only(config, marker)
        if marker is None:
            created = True
            changes, warnings = _create(root, name=name, preset=preset or "personal",
                                        device_id=config["device_id"], clock=clock)
            marker = discovery.read_marker(root)
        else:
            created = False
            if name or preset:
                warnings.append("the vault already exists, so --name and --preset were ignored")
        config["vaults"] = [{"vault_id": marker.vault_id, "path": str(root)}]
        config["active_vault"] = marker.vault_id

    ctx = Ctx(Vault(root, marker.vault_id, marker.name), device_from(config), clock)
    if marker.read_only:
        warnings.append(discovery.too_new(marker).message)
    else:
        register_device(ctx)
    ctx.state_dir.mkdir(parents=True, exist_ok=True)
    paths.log_dir().mkdir(parents=True, exist_ok=True)
    if not marker.read_only and ctx.settings()["backup.mode"].startswith("git"):
        more_changes, more_warnings = _git_init(root)
        changes += more_changes
        warnings += more_warnings

    return {"vault_id": marker.vault_id, "name": marker.name, "path": str(root),
            "action": "created" if created else "adopted",
            "device_id": ctx.device.device_id, "read_only": marker.read_only,
            "changes": changes, "warnings": warnings}


def register_device(ctx: Ctx) -> vault_io.Written:
    """Write this device's own registry file (plan §4.3)."""
    calendar = ctx.calendar()
    today = calendar.today()
    mode = ctx.settings()["backup.mode"]
    now = calendar.now().isoformat(timespec="seconds")

    def entry(current: str | None) -> str:
        return discovery.device_entry(
            current, device_id=ctx.device.device_id, name=ctx.device.name,
            os_name=ctx.device.os, dt_version=__version__, today=today,
            backup_mode=mode, now=now)

    return vault_io.edit(ctx, discovery.device_file(ctx.device.device_id),
                         lambda text, eol: entry(text or None),
                         lambda: entry(None))
