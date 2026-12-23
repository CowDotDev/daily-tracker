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
from daily_tracker.platform import app_install, clipboard, desktop, hotkey, ipc, scheduler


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

    def doctor(self) -> dict:
        code, data = self.dt_json("doctor")
        self.assertEqual(code, 0, data)
        return {c["name"]: (c["status"], c["detail"]) for c in data["checks"]}

    def test_doctor_says_the_app_is_not_running(self):
        self.init()
        found = self.doctor()
        self.assertEqual(found["app"][0], "warn")
        self.assertIn("not running", found["app"][1])
        self.assertNotIn("tray", found)

    def test_doctor_passes_on_what_the_app_says_about_the_desktop(self):
        self.init()
        self.serve({"ok": True, "api_version": ipc.API_VERSION, "version": "1.2.3",
                    "tray": False, "hotkey_error": "the key is taken"})
        found = self.doctor()
        self.assertEqual(found["app"][0], "ok")
        self.assertIn("1.2.3", found["app"][1])
        self.assertEqual((found["tray"][0], found["hotkey"]), ("warn", ("warn", "the key is taken")))
        self.assertEqual(self.received[0]["cmd"], "hello")

    def test_doctor_notices_an_app_of_another_version(self):
        self.init()
        self.serve({"ok": True, "api_version": ipc.API_VERSION - 1, "version": "0.0.9"})
        self.assertIn("different versions", self.doctor()["app"][1])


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

    def test_with_a_vault_the_fallback_job_is_installed_too(self):
        installed = mock.Mock(return_value={"backend": "systemd", "changed": True})
        with mock.patch.object(scheduler, "install", installed):
            self.dt_json("app", "install", "--binary", str(self.built))
            installed.assert_not_called()  # no vault yet
            self.init()
            code, data = self.dt_json("app", "install", "--binary", str(self.built))
        self.assertEqual(code, 0, data)
        installed.assert_called_once_with()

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


class DesktopTests(unittest.TestCase):
    def test_where_cards_can_be_drawn(self):
        for env, system, shows in (
                ({}, "darwin", True), ({}, "win32", True), ({"DISPLAY": ":0"}, "linux", True),
                ({"WAYLAND_DISPLAY": "w", "XDG_CURRENT_DESKTOP": "Hyprland"}, "linux", True),
                ({"WAYLAND_DISPLAY": "w", "XDG_CURRENT_DESKTOP": "ubuntu:GNOME"}, "linux", False),
                ({}, "linux", False)):
            with self.subTest(env=env, system=system):
                self.assertEqual(desktop.overlays(env, system)[0], shows)


@unittest.skipUnless(sys.platform.startswith("linux"), "Hyprland")
class SignInLine(Sandbox):
    def test_only_where_an_autostart_entry_might_be_ignored(self):
        env = {"HYPRLAND_INSTANCE_SIGNATURE": "x"}
        self.assertIsNone(desktop.sign_in_line(env))  # nothing is installed
        entry = app_install._linux_places()["autostart"]
        entry.parent.mkdir(parents=True)
        entry.touch()
        self.assertIn("exec-once = ", desktop.sign_in_line(env))
        hypr = self.root / "home/.config/hypr"
        hypr.mkdir(parents=True)
        (hypr / "hyprland.lua").touch()
        self.assertIn("hl.exec_cmd(", desktop.sign_in_line(env))
        self.assertIsNone(desktop.sign_in_line({}))


if __name__ == "__main__":
    unittest.main()
