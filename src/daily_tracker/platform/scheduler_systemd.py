"""A systemd user timer (Linux)."""

from __future__ import annotations

import os
from pathlib import Path

from . import fs, scheduler

SERVICE = f"{scheduler.NAME}.service"
TIMER = f"{scheduler.NAME}.timer"


def folder() -> Path:
    base = os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config"
    return Path(base) / "systemd/user"


def _quote(value: str, in_command: bool = False) -> str:
    value = value.replace("\\", "\\\\").replace('"', '\\"').replace("%", "%%")
    if in_command:
        value = value.replace("$", "$$")
    return f'"{value}"'


def definitions() -> dict[str, str]:
    command = " ".join(_quote(part, in_command=True) for part in scheduler.command())
    environment = "".join(f"Environment={_quote(f'{name}={value}')}\n"
                          for name, value in scheduler.environment().items())
    service = (f"[Unit]\nDescription={scheduler.DESCRIPTION}\n\n"
               f"[Service]\nType=oneshot\n{environment}ExecStart={command}\n")
    minutes = ",".join(f"{m:02d}" for m in scheduler.MINUTES)
    timer = (f"[Unit]\nDescription={scheduler.DESCRIPTION}\n\n"
             f"[Timer]\nOnCalendar=*:{minutes}\nPersistent=true\n\n"
             "[Install]\nWantedBy=timers.target\n")
    return {str(folder() / SERVICE): service, str(folder() / TIMER): timer}


def _current() -> bool:
    return all(fs.read_bytes(Path(path)) == text.encode("utf-8")
               for path, text in definitions().items())


def _is(state: str) -> bool:
    return scheduler.run(["systemctl", "--user", f"is-{state}", TIMER]).returncode == 0


def install() -> bool:
    if _current() and _is("enabled") and _is("active"):
        return False
    for path, text in definitions().items():
        fs.atomic_write(Path(path), text.encode("utf-8"))
    scheduler.must(["systemctl", "--user", "daemon-reload"])
    scheduler.must(["systemctl", "--user", "enable", TIMER])
    scheduler.must(["systemctl", "--user", "restart", TIMER])
    return True


def uninstall() -> bool:
    paths = [folder() / SERVICE, folder() / TIMER]
    if not any(path.exists() for path in paths):
        return False
    scheduler.run(["systemctl", "--user", "disable", "--now", TIMER])
    # Persistent=true leaves a "last run" stamp; only this removes it, and only
    # while the unit still exists (systemd.timer(5)).
    scheduler.run(["systemctl", "--user", "clean", "--what=state", TIMER])
    for path in paths:
        path.unlink(missing_ok=True)
    scheduler.must(["systemctl", "--user", "daemon-reload"])
    return True


def status() -> dict:
    installed = (folder() / TIMER).is_file()
    return {"installed": installed, "active": installed and _is("active"),
            "current": installed and _current()}
