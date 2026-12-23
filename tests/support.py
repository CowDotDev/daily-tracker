"""Shared test setup. Every test works in its own temporary folder.

`DT_TEST_ROOT` makes dt refuse to open or write anything outside it, so a test
can never touch a real vault or the real config.
"""

from __future__ import annotations

import datetime as dt
import importlib.util
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SRC = Path(__file__).resolve().parent.parent / "src"
_NEEDED = ("filelock", "holidays", "jsonschema", "platformdirs", "ruamel", "typer", "tzlocal")

_missing = [name for name in _NEEDED if importlib.util.find_spec(name) is None]
if _missing and not os.environ.get("DT_REQUIRE_DEPS"):
    raise unittest.SkipTest("needs dependencies: uv run python -m unittest discover -s tests")
sys.path.insert(0, str(SRC))

from typer.testing import CliRunner  # noqa: E402

from daily_tracker import cli, init_vault  # noqa: E402
from daily_tracker.clock import FixedClock  # noqa: E402
from daily_tracker.ctx import open_ctx  # noqa: E402
from daily_tracker.platform import launch, system  # noqa: E402

MONDAY = dt.datetime(2026, 12, 21, 15, 0, tzinfo=dt.timezone.utc)


class Sandbox(unittest.TestCase):
    timezone = "Europe/Berlin"

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        environment = mock.patch.dict(os.environ)
        environment.start()
        self.addCleanup(environment.stop)
        for name in ("DT_VAULT", "DT_VIA", "EDITOR", "VISUAL", "XDG_BIN_HOME",
                     # Where agents keep their logs: never read yours.
                     "CODEX_HOME", "CLAUDE_CONFIG_DIR", "COPILOT_HOME", "GEMINI_CLI_HOME",
                     "OPENCODE_DATA_DIR", "XDG_DATA_HOME", "XDG_CONFIG_HOME", "APPDATA",
                     "LOCALAPPDATA", "WAYLAND_DISPLAY", "HYPRLAND_INSTANCE_SIGNATURE",
                     "XDG_CURRENT_DESKTOP"):
            os.environ.pop(name, None)
        os.environ["DT_TEST_ROOT"] = str(self.root)
        # `~` is inside the sandbox too: doctor and the adapters look under it.
        os.environ["HOME"] = os.environ["USERPROFILE"] = str(self.root / "home")
        # Never the app that is running on this desktop.
        os.environ["DT_SOCKET"] = str(self.root / "no-app.sock")
        # git must not pick up your name, hooks or signing setup.
        os.environ["GIT_CONFIG_GLOBAL"] = os.devnull
        os.environ["GIT_CONFIG_NOSYSTEM"] = "1"
        self.use_device("first")
        zone = mock.patch.object(system, "local_timezone", lambda: self.timezone)
        zone.start()
        self.addCleanup(zone.stop)
        self.clock = FixedClock(MONDAY)
        # Commands that open their own context must see the same time.
        now = mock.patch("daily_tracker.ctx.SystemClock", lambda: self.clock)
        now.start()
        self.addCleanup(now.stop)
        # No test may open a window: record what would have been started.
        self.opened: list[list[str]] = []
        for name, stand_in in (("_detached", self.opened.append),
                               ("_system_open", lambda target: self.opened.append([target])),
                               ("interactive", lambda: False)):
            patched = mock.patch.object(launch, name, stand_in)
            patched.start()
            self.addCleanup(patched.stop)

    def use_device(self, name: str) -> None:
        """Switch to another device: its own config, state and log folders."""
        home = self.root / "devices" / name
        os.environ["DT_CONFIG_DIR"] = str(home / "config")
        os.environ["DT_STATE_DIR"] = str(home / "state")
        os.environ["DT_LOG_DIR"] = str(home / "log")
        os.environ["DT_DATA_DIR"] = str(home / "data")

    def folder(self, name: str = "Notes") -> Path:
        path = self.root / name
        path.mkdir(parents=True, exist_ok=True)
        return path

    def init(self, folder: str = "Notes", **options) -> dict:
        self.vault = self.folder(folder)
        return init_vault.init(str(self.vault), clock=self.clock, **options)

    def ctx(self):
        return open_ctx(clock=self.clock)

    def read(self, relative: str) -> str:
        return (self.vault / relative).read_bytes().decode("utf-8")

    def write(self, relative: str, text: str) -> Path:
        path = self.vault / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.encode("utf-8"))
        return path

    def snapshot(self) -> dict[str, bytes]:
        """Every file in the vault, git's own aside."""
        return {p.relative_to(self.vault).as_posix(): p.read_bytes()
                for p in self.vault.rglob("*")
                if p.is_file() and ".git" not in p.relative_to(self.vault).parts}

    def dt(self, *args: str, stdin: str | bytes | None = None) -> tuple[int, str]:
        result = CliRunner().invoke(cli.app, list(args), input=stdin)
        if result.exception and not isinstance(result.exception, SystemExit):
            raise result.exception
        return result.exit_code, result.output

    def dt_json(self, *args: str, stdin: str | bytes | None = None) -> tuple[int, dict]:
        code, output = self.dt(*args, "--json", stdin=stdin)
        return code, json.loads(output)

    def set_schema_version(self, version: int) -> None:
        text = self.read("daily-tracker/vault.md")
        self.write("daily-tracker/vault.md",
                   text.replace("schema_version: 1", f"schema_version: {version}"))
