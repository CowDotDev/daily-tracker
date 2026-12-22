"""What this device remembers about updates, and where they are logged.

Two files in the state folder, both device-local: `update.json` (last check, what
was skipped, the progress of a running update, the last outcome) and, in the data
folder, `install.json` (the version in use and the ones kept).
"""

from __future__ import annotations

import contextlib
import copy
import datetime as dt
import json
from pathlib import Path

from . import device_config, settings
from .platform import fs, layout, paths

_LOG_LIMIT = 256 * 1024


def now() -> dt.datetime:
    """Local time. Updates are about this device, not the vault's calendar."""
    return dt.datetime.now().astimezone()


def _read(path: Path) -> dict:
    raw = fs.read_bytes(path)
    if raw is None:
        return {}
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


@contextlib.contextmanager
def _editing(path: Path):
    with fs.locked(path.with_suffix(".lock")):
        before = _read(path)
        data = copy.deepcopy(before)
        yield data
        if data != before:
            fs.atomic_write(path, json.dumps(data).encode("utf-8"))


def state_file() -> Path:
    return paths.state_dir() / "update.json"


def load() -> dict:
    return _read(state_file())


def editing():
    return _editing(state_file())


def install_file() -> Path:
    return layout.data_root() / "install.json"


def installed() -> dict:
    return _read(install_file())


def editing_install():
    return _editing(install_file())


def lock_file() -> Path:
    """Held for as long as an update runs."""
    return paths.state_dir() / "update-running.lock"


def log_file() -> Path:
    return paths.log_dir() / "update.log"


def log(message: str) -> None:
    """One line. No note content ever goes here."""
    path = log_file()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.exists() and path.stat().st_size > _LOG_LIMIT:
            path.write_bytes(path.read_bytes()[-_LOG_LIMIT // 2:])
        with open(path, "a", encoding="utf-8") as out:
            out.write(f"{now():%Y-%m-%d %H:%M:%S} {message}\n")
    except OSError:
        pass  # a log that cannot be written must not stop an update


# --- device settings ---------------------------------------------------------

_KEYS = ("updates.channel", "updates.mode", "updates.source", "updates.repo",
         "updates.require_attestation")


def device_settings() -> dict:
    """The `updates.*` settings, readable before any vault is set up."""
    config = device_config.load()
    found, _ = settings.scope_values(config["settings"] if config else {}, "device")
    known = settings.definitions()
    return {key.removeprefix("updates."): found.get(key, known[key]["default"]) for key in _KEYS}


def set_device(key: str, value) -> None:
    with device_config.editing() as config:
        settings.change(config["settings"], "device", key, value)
