"""Start the app, or open a note in your own editor or in Obsidian when there is none.

A terminal editor is only started when there is a terminal, so that a script or
an agent never gets stuck inside one.
"""

from __future__ import annotations

import os
import shlex
import shutil
import subprocess
import sys
from pathlib import Path
from urllib.parse import quote

from ..errors import DtError


def interactive() -> bool:
    return all(stream is not None and stream.isatty() for stream in (sys.stdin, sys.stdout))


def _editor_command() -> list[str] | None:
    value = os.environ.get("VISUAL") or os.environ.get("EDITOR")
    if not value:
        return None
    if sys.platform == "win32":
        return [part.strip('"') for part in shlex.split(value, posix=False)]
    return shlex.split(value)


def _detached(command: list[str]) -> None:
    options = ({"creationflags": subprocess.DETACHED_PROCESS} if sys.platform == "win32"
               else {"start_new_session": True})
    subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL, **options)


def _system_open(target: str) -> None:
    if sys.platform == "win32":
        os.startfile(target)  # noqa: S606 (the user asked to open it)
        return
    if sys.platform == "darwin":
        _detached(["open", target])
        return
    if not (os.environ.get("WAYLAND_DISPLAY") or os.environ.get("DISPLAY")):
        raise DtError("no_editor", "no desktop to open an editor on; set $EDITOR")
    if not shutil.which("xdg-open"):
        raise DtError("no_editor", "xdg-open is missing; set $EDITOR")
    _detached(["xdg-open", target])


def open_editor(path: Path) -> str:
    """Open the file and say how: "editor" (waited for it) or "system"."""
    command = _editor_command()
    try:
        if command and interactive():
            subprocess.run([*command, str(path)], check=True)
            return "editor"
        if sys.platform == "win32":
            _detached(["notepad", str(path)])
        elif sys.platform == "darwin":
            _detached(["open", "-t", str(path)])
        else:
            _system_open(str(path))
    except (OSError, subprocess.CalledProcessError) as error:
        raise DtError("no_editor", f"could not open an editor: {error}") from None
    return "system"


def open_obsidian(path: Path) -> str:
    try:
        _system_open(f"obsidian://open?path={quote(str(path), safe='')}")
    except OSError as error:
        raise DtError("no_editor", f"could not open Obsidian: {error}") from None
    return "obsidian"


def start_app(*args: str) -> bool:
    """Start the installed app with `args`; False if there is none or no desktop."""
    if sys.platform not in ("darwin", "win32") and not (
            os.environ.get("WAYLAND_DISPLAY") or os.environ.get("DISPLAY")):
        return False
    from . import layout

    try:
        binary = layout.stable_app_binary()
        if not binary.is_file():
            return False
        _detached([str(binary), *args])
    except OSError as error:
        raise DtError("app_unreachable", f"could not start the app: {error}") from None
    except DtError:  # nowhere to look
        return False
    return True
