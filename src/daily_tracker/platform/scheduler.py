"""The OS fallback job: `dt due --headless` every quarter of an hour (plan §9.7).

It fires at fixed minutes, just after each quarter hour, and lets dt decide what
is due. So nothing has to be reinstalled when the times, the time zone or the
grace period change, and a computer that was asleep catches up.

One backend per system, each with install(), uninstall(), status() and
definitions().
"""

from __future__ import annotations

import importlib
import os
import shutil
import subprocess
import sys
from pathlib import Path

from ..errors import DtError
from . import layout

NAME = "daily-tracker-fallback"
DESCRIPTION = "daily-tracker scheduled summaries and backup"
MINUTES = (5, 20, 35, 50)
# The job starts without your shell, so these have to travel with it.
_CARRIED = ("DT_CONFIG_DIR", "DT_STATE_DIR", "DT_LOG_DIR", "DT_DATA_DIR",
            "DT_TEST_ROOT",
            "XDG_CONFIG_HOME", "XDG_STATE_HOME", "XDG_DATA_HOME")


def command() -> list[str]:
    """This very installation of dt, by absolute path."""
    if layout.managed():  # an update replaces the version folder, not the stable path
        stable = layout.bin_dir() / "dtw.exe" if layout.windows() else layout.stable_dt()
        return [str(stable), "due", "--headless"]
    python = Path(sys.executable)
    windowless = python.with_name("pythonw.exe")  # no console flashing up on Windows
    if sys.platform == "win32" and windowless.is_file():
        python = windowless
    # -P: the job starts in your home folder, and nothing there may be imported.
    return [str(python), "-P", "-m", "daily_tracker", "due", "--headless"]


def environment() -> dict[str, str]:
    return {name: os.environ[name] for name in _CARRIED if os.environ.get(name)}


def run(args: list[str], stdin: str | None = None) -> subprocess.CompletedProcess:
    """Every call to the system's scheduler goes through here."""
    if os.environ.get("DT_TEST_ROOT"):
        raise DtError("test_guard", f"test guard: will not run {args[0]}")
    try:
        return subprocess.run(args, input=stdin, capture_output=True, encoding="utf-8",
                              errors="replace", timeout=60,
                              stdin=None if stdin is not None else subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired) as error:
        raise DtError("scheduler_failed", f"{args[0]} did not run: {error}") from None


def must(args: list[str], stdin: str | None = None) -> None:
    result = run(args, stdin)
    if result.returncode != 0:
        raise DtError("scheduler_failed",
                      f"{' '.join(args[:3])} failed: {(result.stderr or result.stdout).strip()}")


def backend_name() -> str:
    if sys.platform == "darwin":
        return "launchd"
    if sys.platform == "win32":
        return "windows"
    if shutil.which("systemctl") and \
            run(["systemctl", "--user", "show-environment"]).returncode == 0:
        return "systemd"
    if shutil.which("crontab"):
        return "cron"
    raise DtError("no_scheduler", "neither a systemd user session nor crontab is available")


def backend(name: str | None = None):
    return importlib.import_module(f".scheduler_{name or backend_name()}", __package__)


def install(name: str | None = None) -> dict:
    name = name or backend_name()
    changed = backend(name).install()
    return {"backend": name, "changed": changed}


def uninstall(name: str | None = None) -> dict:
    name = name or backend_name()
    return {"backend": name, "changed": backend(name).uninstall()}


def status(name: str | None = None) -> dict:
    name = name or backend_name()
    return {"backend": name, **backend(name).status()}


def definitions(name: str | None = None) -> dict[str, str]:
    """What install() would write, without writing it."""
    return backend(name).definitions()
