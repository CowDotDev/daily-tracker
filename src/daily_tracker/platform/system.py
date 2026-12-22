"""Facts about this computer."""

from __future__ import annotations

import socket
import sys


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
