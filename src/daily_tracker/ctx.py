"""`Ctx(vault, device, clock)`: the only way core code learns where it is (plan §3.1)."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from . import device_config, discovery, settings
from .clock import Clock, SystemClock, VaultCalendar
from .errors import DtError
from .platform import paths, system


@dataclass(frozen=True)
class Vault:
    root: Path
    vault_id: str
    name: str

    def marker(self) -> discovery.Marker:
        """Read again every time: sync may have changed it (plan §14.1 rule 6)."""
        marker = discovery.read_marker(self.root)
        if marker is None or marker.vault_id != self.vault_id:
            raise DtError("vault_missing", f"{self.root} no longer holds this vault",
                          vault_id=self.vault_id)
        return marker


@dataclass(frozen=True)
class Device:
    device_id: str
    name: str
    os: str
    settings: dict = field(default_factory=dict)


@dataclass(frozen=True)
class Ctx:
    vault: Vault
    device: Device
    clock: Clock

    def settings(self) -> settings.Settings:
        return settings.merge(self.vault.marker().settings, self.device.settings)

    def calendar(self) -> VaultCalendar:
        values = self.settings()
        return VaultCalendar(
            self.clock,
            timezone=values["timezone"],
            holidays=values["calendar.holidays"],
            observe_saturday_on_friday=values["calendar.observe_saturday_on_friday"],
            extra_holidays=values["calendar.extra_holidays"],
            work_anyway=values["calendar.work_anyway"],
            days=values["checkins.days"],
        )

    @property
    def state_dir(self) -> Path:
        return paths.state_dir(self.vault.vault_id)


def device_from(config: dict) -> Device:
    return Device(config["device_id"], config["device_name"], system.os_name(),
                  config["settings"])


def configured_vaults(config: dict) -> list[Vault]:
    """Every vault this device knows. A list from the start (one entry in v1)."""
    vaults = []
    for entry in config["vaults"]:
        root = paths.guard(Path(entry["path"]))
        marker = discovery.read_marker(root)
        if marker is None:
            raise DtError("vault_missing",
                          f"no vault at {root} (missing {discovery.MARKER})",
                          vault_id=entry["vault_id"])
        if marker.vault_id != entry["vault_id"]:
            raise DtError("vault_changed",
                          f"{root} holds a different vault than the one set up here",
                          vault_id=entry["vault_id"])
        vaults.append(Vault(root, marker.vault_id, marker.name))
    return vaults


def select_vault(vaults: list[Vault], selector: str | None, active: str | None) -> Vault:
    """`--vault`, then `DT_VAULT`, then the active vault (plan §4.5)."""
    selector = selector or os.environ.get("DT_VAULT") or None
    if selector is None:
        matches = [vault for vault in vaults if vault.vault_id == active]
    else:
        matches = [vault for vault in vaults if vault.vault_id == selector]
        matches = matches or [v for v in vaults if v.name.casefold() == selector.casefold()]
    if not matches:
        if selector is None:
            raise DtError("not_set_up", "no vault set up on this device; run `dt init`")
        raise DtError("unknown_vault", f"no vault here called {selector!r}")
    return matches[0]


def open_ctx(selector: str | None = None, clock: Clock | None = None) -> Ctx:
    config = device_config.load()
    if config is None:
        raise DtError("not_set_up", "no vault set up on this device; run `dt init`")
    vault = select_vault(configured_vaults(config), selector, config["active_vault"])
    return Ctx(vault, device_from(config), clock or SystemClock())
