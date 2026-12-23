"""What this desktop can show, and what it may need to be told (plan §12.5, §13).

Read from the environment only. Nothing here asks the compositor.
"""

from __future__ import annotations

import json
import os
import shlex
import sys
from collections.abc import Mapping

from ..errors import DtError
from . import app_install


def overlays(env: Mapping[str, str] | None = None, system: str | None = None) -> tuple[bool, str]:
    """Whether check-in cards can be drawn over other windows, and why we think so."""
    env = os.environ if env is None else env
    system = sys.platform if system is None else system
    if system in ("darwin", "win32"):
        return True, "always-on-top windows"
    if not env.get("WAYLAND_DISPLAY"):
        if env.get("DISPLAY"):
            return True, "always-on-top windows (X11)"
        return False, "no display in this shell, so it could not be told"
    name = env.get("XDG_CURRENT_DESKTOP") or "this compositor"
    if "gnome" in name.casefold():
        return False, ("GNOME on Wayland has no layer-shell panels, which check-in cards and "
                       "quick capture use there; not tried")
    return True, f"layer-shell panels, expected to work on {name}"


def sign_in_line(env: Mapping[str, str] | None = None) -> str | None:
    """For a Hyprland session that does not run `~/.config/autostart` by itself."""
    env = os.environ if env is None else env
    if not sys.platform.startswith("linux") or not env.get("HYPRLAND_INSTANCE_SIGNATURE"):
        return None
    places = app_install._linux_places()
    if not places["autostart"].is_file():
        return None
    try:
        dt = app_install.dt_command()
    except DtError:
        return None
    command = shlex.join([str(places["launcher"]), "--dt", str(dt)])
    config = app_install._xdg("XDG_CONFIG_HOME", ".config") / "hypr"
    line = (f'hl.on("hyprland.start", function() hl.exec_cmd({json.dumps(command)}) end)'
            if (config / "hyprland.lua").exists() else f"exec-once = {command}")
    return ("if the app does not start when you sign in (a session started with uwsm does "
            f"it for you), add to your Hyprland config: {line}")
