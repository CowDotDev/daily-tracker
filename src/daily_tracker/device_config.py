"""`config.yaml` in the user config folder: what belongs to this device only."""

from __future__ import annotations

import contextlib
import copy
import re
import uuid
from pathlib import Path

from . import yamlio
from .errors import DtError
from .platform import fs, paths, system

FILE = "config.yaml"
_DEVICE_ID = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")


def config_path() -> Path:
    return paths.config_dir() / FILE


def new_device_id(hostname: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", hostname.lower()).strip("-")[:24].strip("-")
    return f"{uuid.uuid4().hex[:8]}-{slug or 'device'}"


def fresh() -> dict:
    name = system.hostname()
    return {"version": 1, "device_id": new_device_id(name), "device_name": name,
            "vaults": [], "active_vault": None, "settings": {}}


def check(data: dict) -> dict:
    def bad(why: str):
        raise DtError("bad_config", f"{config_path()}: {why}")

    if not isinstance(data, dict):
        bad("not a set of keys and values")
    if not _DEVICE_ID.match(str(data.get("device_id", ""))):
        bad("device_id is missing or invalid")
    vaults = data.get("vaults")
    if not isinstance(vaults, list) or not all(
            isinstance(entry, dict) and isinstance(entry.get("vault_id"), str)
            and isinstance(entry.get("path"), str) for entry in vaults):
        bad("vaults must be a list of {vault_id, path}")
    if len(vaults) > 1:
        raise DtError("multiple_vaults",
                      f"{config_path()} lists {len(vaults)} vaults; "
                      "this version supports one vault per device")
    active = data.get("active_vault")
    if vaults and active != vaults[0]["vault_id"]:
        bad("active_vault does not name a listed vault")
    data.setdefault("device_name", system.hostname())
    if not isinstance(data.setdefault("settings", {}), dict):
        bad("settings must be a set of keys and values")
    return data


def load() -> dict | None:
    """The device config, or None before `dt init`."""
    raw = fs.read_bytes(config_path())
    if raw is None:
        return None
    return check(yamlio.load(fs.decode(raw)))


@contextlib.contextmanager
def editing():
    """Lock, load (or start) the config, and save it if the block changed it."""
    with fs.locked(paths.config_dir() / "config.lock"):
        before = load()
        data = copy.deepcopy(before) if before else fresh()
        yield data
        if data != before:
            fs.atomic_write(config_path(), yamlio.dump(check(data)).encode("utf-8"))
