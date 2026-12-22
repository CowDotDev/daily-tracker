"""The compositor bind for the quick-capture key.

Under Wayland an app cannot take a global key by itself. It registers a shortcut
through the desktop portal; on Hyprland the user then binds a key to it.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from pathlib import Path

DEFAULT = "ctrl+alt+n"
#: The app ID and the shortcut ID the app registers.
SHORTCUT = "dev.dailytracker.app:capture"


def hint(accelerator: str | None, env: Mapping[str, str] | None = None,
         home: Path | None = None) -> str | None:
    """What to add so the hotkey works, or None where the app takes the key itself."""
    env = os.environ if env is None else env
    if not env.get("WAYLAND_DISPLAY"):
        return None
    if not env.get("HYPRLAND_INSTANCE_SIGNATURE"):
        return "if the hotkey does nothing, bind a key to `dt capture` in your desktop's settings"
    *mods, key = [part.strip().upper() for part in (accelerator or DEFAULT).split("+")]
    config = Path(env.get("XDG_CONFIG_HOME") or (home or Path.home()) / ".config") / "hypr"
    if (config / "hyprland.lua").exists():
        keys = " + ".join([*mods, key])
        return f'add to your Hyprland config: hl.bind("{keys}", hl.dsp.global("{SHORTCUT}"))'
    return f"add to your Hyprland config: bind = {' '.join(mods)}, {key}, global, {SHORTCUT}"
