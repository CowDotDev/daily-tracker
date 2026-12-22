"""What the desktop app relies on: the channel, what `dt` reports to it, and
`dt app install`."""

from __future__ import annotations

import json
import os
import socket
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from support import Sandbox

from daily_tracker.errors import DtError
from daily_tracker.platform import app_install, clipboard, hotkey, ipc


@unittest.skipIf(sys.platform == "win32", "Unix sockets")
class Channel(Sandbox):
    def setUp(self):
        super().setUp()
        # A short path: macOS allows only 104 bytes for a socket.
        self.socket = self.root / "app.sock"
        os.environ["DT_SOCKET"] = str(self.socket)
        self.received: list[dict] = []

    def serve(self, reply: dict) -> None:
        server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        server.bind(str(self.socket))
        server.listen(1)
        self.addCleanup(server.close)

        def answer() -> None:
            connection, _ = server.accept()
            with connection, connection.makefile("rb") as reader:
                self.received.append(json.loads(reader.readline()))
                connection.sendall((json.dumps(reply) + "\n").encode())

        thread = threading.Thread(target=answer, daemon=True)
        thread.start()
        self.addCleanup(thread.join, 5)

    def test_capture_asks_the_app_to_open(self):
        self.init()
        self.serve({"ok": True, "api_version": 1})
        code, data = self.dt_json("capture", "todo")
        self.assertEqual((code, data["opened"]), (0, "capture"))
        sent = self.received[0]
        self.assertEqual((sent["cmd"], sent["api_version"], sent["kind"]),
                         ("open_capture", ipc.API_VERSION, "todo"))

    def test_no_app_is_said_plainly(self):
        code, data = self.dt_json("capture")
        self.assertNotEqual(code, 0)
        self.assertEqual(data["error"]["code"], "app_not_running")

    def test_an_app_of_another_version_asks_for_an_update(self):
        self.serve({"ok": False, "error": "api_version"})
        with self.assertRaises(DtError) as caught:
            ipc.send("open_capture")
        self.assertEqual(caught.exception.code, "update_required")


class Endpoint(Sandbox):
    @unittest.skipIf(sys.platform in ("win32", "darwin"), "Linux")
    def test_the_socket_sits_in_the_runtime_folder(self):
        os.environ.pop("DT_SOCKET", None)
        os.environ["XDG_RUNTIME_DIR"] = str(self.root)
        self.assertEqual(ipc.endpoint(), str(self.root / "daily-tracker.sock"))


class Reports(Sandbox):
    def test_status_gives_the_app_its_clock_and_count(self):
        self.init()
        self.dt("log", "one")
        self.dt("log", "two")
        code, data = self.dt_json("status")
        self.assertEqual(code, 0, data)
        self.assertEqual(data["api_version"], ipc.API_VERSION)
        self.assertEqual(data["now"], "2026-12-21T16:00:00+01:00")
        self.assertEqual(data["entries_today"], 2)

    def test_the_registry_lists_template_headings(self):
        self.init()
        code, data = self.dt_json("registry")
        self.assertEqual(code, 0, data)
        self.assertEqual(data["note_types"]["meeting"]["headings"],
                         ["Agenda", "Notes", "Decisions", "Action Items"])

    def test_clipboard_text_is_passed_on(self):
        with mock.patch.object(clipboard, "read_text", lambda: "x = 1"):
            self.assertEqual(self.dt_json("clipboard")[1]["text"], "x = 1")


@unittest.skipIf(sys.platform in ("win32", "darwin"), "the Linux layout")
class Install(Sandbox):
    def setUp(self):
        super().setUp()
        home = self.root / "home"
        os.environ["HOME"] = str(home)
        os.environ["XDG_DATA_HOME"] = str(home / "data")
        os.environ["XDG_CONFIG_HOME"] = str(home / "config")
        self.home = home
        self.built = self.root / "built"
        self.built.write_bytes(b"#!/bin/true\n")

    def entry(self, folder: str) -> Path:
        return self.home / folder / "dev.dailytracker.app.desktop"

    def test_install_starts_at_login_and_uninstall_removes_it_all(self):
        code, data = self.dt_json("app", "install", "--binary", str(self.built))
        self.assertEqual(code, 0, data)
        launcher = self.home / ".local/bin/daily-tracker-app"
        self.assertTrue(launcher.is_symlink())
        self.assertEqual(launcher.resolve().read_bytes(), b"#!/bin/true\n")
        self.assertTrue(os.access(launcher, os.X_OK))
        entry = self.entry("data/applications").read_text()
        self.assertIn(f'Exec="{launcher}" --dt "', entry)
        self.assertIn("StartupWMClass=dev.dailytracker.app", entry)
        self.assertTrue(self.entry("config/autostart").is_file())

        code, data = self.dt_json("app", "uninstall")
        self.assertEqual(code, 0, data)
        self.assertFalse(launcher.is_symlink())
        self.assertFalse(self.entry("data/applications").exists())
        self.assertFalse(self.entry("config/autostart").exists())

    def test_no_login_takes_autostart_away(self):
        app_install.install(binary=self.built)
        app_install.install(binary=self.built, login=False)
        self.assertFalse(self.entry("config/autostart").exists())
        self.assertTrue(self.entry("data/applications").is_file())

    def test_a_file_that_is_not_ours_is_left_alone(self):
        launcher = self.home / ".local/bin/daily-tracker-app"
        launcher.parent.mkdir(parents=True)
        launcher.write_text("mine")
        with self.assertRaises(DtError) as caught:
            app_install.install(binary=self.built)
        self.assertEqual(caught.exception.code, "in_the_way")
        self.assertEqual(launcher.read_text(), "mine")

    def test_nothing_is_written_outside_the_test_folder(self):
        os.environ["XDG_CONFIG_HOME"] = "/nonexistent-outside"
        with self.assertRaises(DtError) as caught:
            app_install.install(binary=self.built)
        self.assertEqual(caught.exception.code, "outside_test_root")


class HotkeyHintTests(unittest.TestCase):
    ENV = {"WAYLAND_DISPLAY": "wayland-1", "HYPRLAND_INSTANCE_SIGNATURE": "x"}

    def test_hyprland_gets_a_bind_in_the_format_its_config_uses(self):
        with tempfile.TemporaryDirectory() as home:
            self.assertEqual(
                hotkey.hint(None, self.ENV, Path(home)),
                "add to your Hyprland config: bind = CTRL ALT, N, global, dev.dailytracker.app:capture")
            hypr = Path(home) / ".config/hypr"
            hypr.mkdir(parents=True)
            (hypr / "hyprland.lua").touch()
            self.assertIn('hl.bind("SUPER + SHIFT + N", hl.dsp.global("dev.dailytracker.app:capture"))',
                          hotkey.hint("super+shift+n", self.ENV, Path(home)))

    def test_no_bind_where_the_app_takes_the_key_itself(self):
        self.assertIsNone(hotkey.hint(None, {}))
        self.assertIn("dt capture", hotkey.hint(None, {"WAYLAND_DISPLAY": "wayland-1"}))


if __name__ == "__main__":
    unittest.main()
