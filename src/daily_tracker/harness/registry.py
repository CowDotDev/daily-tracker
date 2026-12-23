"""Which agent sources this device has (plan §10.3, §10.9).

Bundled adapters, installed Python packages (entry point `daily_tracker.harness`),
your own `harnesses/*.py` in the config folder, and your YAML specs in
`harnesses/specs/`. All of it is device-local: nothing that syncs can add code or
point dt at a folder. A plugin file is not even read until you turn it on.
"""

from __future__ import annotations

import importlib.metadata
import importlib.util
import re
import sys
from dataclasses import dataclass
from pathlib import Path

from ..ctx import Ctx
from ..errors import DtError
from ..platform import paths
from . import declarative
from .adapter import HarnessAdapter, Place
from .adapters import BUNDLED

ENTRY_POINTS = "daily_tracker.harness"
_ID = re.compile(r"^[a-z][a-z0-9_-]{0,39}$")


@dataclass
class Source:
    id: str
    origin: str  # bundled, package, plugin or spec
    adapter: HarnessAdapter | None
    enabled: bool
    path: str | None = None  # your override of where it looks
    problem: str | None = None  # why it could not be loaded
    file: Path | None = None

    @property
    def name(self) -> str:
        return self.adapter.name if self.adapter else self.id

    def place(self) -> Place:
        if self.path:
            return Place([Path(self.path).expanduser()])
        return Place(list(self.adapter.default_paths(sys.platform)))


def plugin_dir() -> Path:
    return paths.config_dir() / "harnesses"


def spec_dir() -> Path:
    return plugin_dir() / "specs"


def _load_plugin(path: Path) -> HarnessAdapter:
    name = f"daily_tracker_plugin_{path.stem}"
    found = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(found)
    sys.modules[name] = module  # dataclasses in the plugin look themselves up
    try:
        found.loader.exec_module(module)
    except BaseException:
        sys.modules.pop(name, None)
        raise
    adapter = getattr(module, "adapter", None) or getattr(module, "Adapter")()
    if adapter.id != path.stem:
        raise ValueError(f"its id is {adapter.id!r}, not the file's name")
    return adapter


def _check(adapter) -> HarnessAdapter:
    if not isinstance(adapter, HarnessAdapter) or not _ID.match(str(adapter.id)):
        raise ValueError("it is not an adapter")
    return adapter


def sources(ctx: Ctx) -> list[Source]:
    """Every source, on or off, in a fixed order."""
    chosen = ctx.settings()["harness.adapters"]
    found: dict[str, Source] = {}

    def add(ident: str, origin: str, load, *, default: bool = True, file: Path | None = None):
        if ident in found:  # the first one keeps the name
            return
        setting = chosen.get(ident) or {}
        enabled = setting.get("enabled", default)
        source = Source(ident, origin, None, enabled, setting.get("path"), file=file)
        if load is not None:
            try:
                source.adapter = _check(load())
            except Exception as error:  # someone's plugin must not break the others
                source.problem = f"{type(error).__name__}: {error}"
        found[ident] = source

    for kind in BUNDLED:
        add(kind.id, "bundled", kind)
    for point in sorted(importlib.metadata.entry_points(group=ENTRY_POINTS), key=lambda p: p.name):
        def load(point=point):
            loaded = point.load()
            return loaded() if isinstance(loaded, type) else loaded

        add(point.name, "package", load)
    folder = plugin_dir()
    for path in sorted(folder.glob("*.py")):
        if not _ID.match(path.stem):
            continue
        on = bool((chosen.get(path.stem) or {}).get("enabled"))
        add(path.stem, "plugin", (lambda p=path: _load_plugin(p)) if on else None,
            default=False, file=path)
    for path in sorted([*spec_dir().glob("*.yaml"), *spec_dir().glob("*.yml")]):
        add(path.stem, "spec", lambda p=path: declarative.load(p), file=path)
    return list(found.values())


def source(ctx: Ctx, ident: str) -> Source:
    for item in sources(ctx):
        if item.id == ident:
            return item
    raise DtError("unknown_adapter", f"no agent source called {ident!r}; see dt harness list")
