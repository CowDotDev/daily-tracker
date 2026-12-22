"""Facts about this computer."""

from __future__ import annotations

import os
import shutil
import socket
import sys
from pathlib import Path


def os_name() -> str:
    if sys.platform == "darwin":
        return "macos"
    if sys.platform == "win32":
        return "windows"
    return "linux"


def hostname() -> str:
    return socket.gethostname().split(".")[0] or "device"


def local_timezone() -> str:
    """The IANA name of the system time zone, or UTC if it cannot be told."""
    import tzlocal

    try:
        return tzlocal.get_localzone_name() or "UTC"
    except Exception:  # tzlocal raises several unrelated types on odd setups
        return "UTC"


def _extra_folders() -> list[Path]:
    """Where tools install themselves that an app started at sign-in may not search."""
    home = Path.home()
    if os.name == "nt":
        roaming, local = os.environ.get("APPDATA"), os.environ.get("LOCALAPPDATA")
        return [Path(roaming) / "npm" if roaming else home,
                Path(local) / "Microsoft/WinGet/Links" if local else home]
    return [home / ".local/bin", Path("/opt/homebrew/bin"), Path("/usr/local/bin")]


def find_program(name: str, configured: str | None = None) -> str | None:
    """A program by its configured path, on PATH, or where it is usually installed.

    Under the test guard only a program inside `DT_TEST_ROOT` is found, so a test
    can never run the real one.
    """
    if configured:
        found = shutil.which(os.path.expanduser(configured))
    else:
        found = shutil.which(name)
        if found is None:
            extra = os.pathsep.join(map(str, _extra_folders()))
            found = shutil.which(name, path=extra)
    root = os.environ.get("DT_TEST_ROOT")
    if found and root and not Path(found).resolve().is_relative_to(Path(root).resolve()):
        return None
    return found
