"""A LaunchAgent (macOS)."""

from __future__ import annotations

import os
import plistlib
from pathlib import Path

from . import fs, paths, scheduler


def _file() -> Path:
    return Path.home() / "Library/LaunchAgents" / f"{scheduler.NAME}.plist"


def _domain() -> str:
    return f"gui/{os.getuid()}"


def definitions() -> dict[str, str]:
    log = str(paths.log_dir() / "fallback.log")
    agent = {
        "Label": scheduler.NAME,
        "ProgramArguments": scheduler.command(),
        "StartCalendarInterval": [{"Minute": minute} for minute in scheduler.MINUTES],
        "StandardOutPath": log,
        "StandardErrorPath": log,
        "ProcessType": "Background",
    }
    if scheduler.environment():
        agent["EnvironmentVariables"] = scheduler.environment()
    return {str(_file()): plistlib.dumps(agent).decode("utf-8")}


def _current() -> bool:
    return all(fs.read_bytes(Path(path)) == text.encode("utf-8")
               for path, text in definitions().items())


def _loaded() -> bool:
    return scheduler.run(["launchctl", "print", f"{_domain()}/{scheduler.NAME}"]).returncode == 0


def install() -> bool:
    if _current() and _loaded():
        return False
    paths.log_dir().mkdir(parents=True, exist_ok=True)
    for path, text in definitions().items():
        fs.atomic_write(Path(path), text.encode("utf-8"))
    scheduler.run(["launchctl", "bootout", f"{_domain()}/{scheduler.NAME}"])  # if loaded
    scheduler.must(["launchctl", "bootstrap", _domain(), str(_file())])
    return True


def uninstall() -> bool:
    if not _file().exists():
        return False
    scheduler.run(["launchctl", "bootout", f"{_domain()}/{scheduler.NAME}"])
    _file().unlink(missing_ok=True)
    return True


def status() -> dict:
    installed = _file().is_file()
    return {"installed": installed, "active": installed and _loaded(),
            "current": installed and _current()}
