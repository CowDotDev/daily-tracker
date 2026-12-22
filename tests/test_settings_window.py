"""What the settings window relies on: the commands it runs and what they answer."""

from __future__ import annotations

import os
import shutil
import unittest
from unittest import mock

from support import Sandbox

from daily_tracker.platform import app_install


class Window(Sandbox):
    timezone = "UTC"

    def setUp(self):
        super().setUp()
        self.init()
        self.set("vault", "checkins.enabled", "true")

    def set(self, scope: str, key: str, value: str, *extra: str) -> dict:
        code, data = self.dt_json("settings", "set", "--scope", scope,
                                  "--key", key, "--value", value, *extra)
        self.assertEqual(code, 0, data)
        return data

    def due(self) -> dict:
        data = self.dt_json("due")[1]
        return (data["due"] + data["skipped"])[0]

    def next_slot(self) -> str:
        found = self.dt_json("status")[1]["next"]
        return found and f"{found['date'][8:]} {found['slot']}"


class TakesEffect(Window):
    """MONDAY is 2026-12-21, 15:00 in the vault."""

    def test_frequency(self):
        self.assertEqual((self.due()["slot"], self.next_slot()), ("15:00", "21 16:00"))
        self.set("vault", "checkins.every_minutes", "30")
        self.assertEqual(self.next_slot(), "21 15:30")
        self.set("vault", "checkins.every_minutes", "240")
        self.assertEqual((self.due()["slot"], self.next_slot()), ("13:00", "21 17:00"))
        self.set("vault", "checkins.times", '["14:55", "18:00"]')
        self.assertEqual((self.due()["slot"], self.next_slot()), ("14:55", "21 17:00"))

    def test_window(self):
        self.set("vault", "checkins.end", "14:00")
        self.assertEqual(self.next_slot(), "22 09:00")

    def test_days(self):
        self.set("vault", "checkins.days", '["tue"]')
        self.assertEqual((self.due()["reason"], self.next_slot()), ("not_workday", "22 09:00"))

    def test_enabled(self):
        self.set("vault", "checkins.enabled", "false")
        self.assertEqual((self.due()["reason"], self.next_slot()), ("disabled", None))
        self.set("vault", "checkins.enabled", "true")
        self.set("device", "checkins.enabled", "false")
        self.assertEqual(self.due()["reason"], "disabled")
        self.dt_json("settings", "unset", "--scope", "device", "--key", "checkins.enabled")
        self.assertEqual(self.due()["slot"], "15:00")


class SecondDevice(Window):
    """Two devices, each with its own config and its own copy of the vault."""

    def setUp(self):
        super().setUp()
        self.first = self.vault
        self.second = self.folder("Elsewhere")
        self.sync()
        self.use_device("second")
        self.init("Elsewhere")
        self.sync(back=True)

    def sync(self, back: bool = False) -> None:
        """What a sync tool carries: every file outside hidden folders."""
        source, target = (self.second, self.first) if back else (self.first, self.second)
        for path in source.rglob("*"):
            relative = path.relative_to(source)
            if path.is_file() and not any(part.startswith(".") for part in relative.parts):
                (target / relative).parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(path, target / relative)

    def values(self) -> dict:
        return self.dt_json("settings", "get")[1]["values"]

    def test_vault_settings_arrive_and_device_settings_stay(self):
        self.use_device("first")
        before = self.values()
        self.set("vault", "checkins.every_minutes", "240")
        self.set("device", "appearance", "dark")
        self.set("device", "checkins.skip_when_idle", "false")
        self.set("device", "checkins.enabled", "false")

        self.sync()
        self.use_device("second")
        found = self.values()
        self.assertEqual(found["checkins.every_minutes"], 240)
        self.assertEqual(self.due()["slot"], "13:00")
        for key in ("appearance", "checkins.skip_when_idle", "checkins.enabled"):
            self.assertEqual(found[key], before[key], key)


class Replies(Window):
    def test_get_separates_the_scopes(self):
        self.set("device", "checkins.enabled", "false")
        data = self.dt_json("settings", "get")[1]
        self.assertIs(data["values"]["checkins.enabled"], False)
        self.assertIs(data["vault_values"]["checkins.enabled"], True)
        self.assertIs(data["device_values"]["checkins.enabled"], False)

    def test_each_write_returns_the_hash_the_next_one_checks(self):
        first = self.dt_json("settings", "get")[1]["base_hash"]
        second = self.set("vault", "checkins.end", "16:00", "--base-hash", first)["base_hash"]
        self.assertNotEqual(first, second)
        self.set("vault", "checkins.end", "15:30", "--base-hash", second)
        code, data = self.dt_json("settings", "set", "--scope", "vault", "--key",
                                  "checkins.end", "--value", "15:00", "--base-hash", first)
        self.assertEqual((code, data["error"]["code"]), (1, "changed"))

    def test_bad_values_say_why_and_change_nothing(self):
        for key, value, why in (
                ("checkins.end", "08:00", "End must be after start."),
                ("checkins.start", "17:00", "End must be after start."),
                ("checkins.start", "9", "Use a time such as 09:00."),
                ("checkins.auto_dismiss_seconds", "soon", "Use a whole number."),
                ("flows.grace_minutes", "-1", "Use a number from 0 to 1440."),
                ("calendar.extra_holidays", '["20 March"]', "Use a date such as 2026-03-20.")):
            before = self.snapshot()
            code, data = self.dt_json("settings", "set", "--scope", "vault",
                                      "--key", key, "--value", value)
            self.assertEqual(code, 1, key)
            self.assertTrue(data["error"]["message"].endswith(why), data["error"]["message"])
            self.assertEqual(self.snapshot(), before, key)

    def test_schema_lists_what_can_be_picked(self):
        choices = self.dt_json("settings", "schema")[1]["choices"]
        self.assertIn("Europe/London", choices["timezone"])
        self.assertEqual(choices["calendar.holidays"][0], "none")
        self.assertIn("GB", choices["calendar.holidays"])

    def test_status_names_the_next_holiday(self):
        self.assertIsNone(self.dt_json("status")[1]["next_holiday"])
        self.set("vault", "calendar.holidays", "GB")
        self.assertEqual(self.dt_json("status")[1]["next_holiday"],
                         {"date": "2026-12-25", "name": "Christmas Day"})
        self.set("vault", "calendar.extra_holidays", '["2026-12-23"]')
        self.assertEqual(self.dt_json("status")[1]["next_holiday"],
                         {"date": "2026-12-23", "name": None})

    def test_vault_show_lists_devices(self):
        data = self.dt_json("vault", "show")[1]
        [device] = data["devices"]
        self.assertEqual(device["last_seen"], "2026-12-21")
        self.assertEqual(sorted(device), ["device_id", "last_seen", "name", "os"])
        self.assertIn("hotkey_hint", data)

    def test_conflict_copies_and_the_last_backup(self):
        self.assertEqual(self.dt_json("conflicts")[1]["conflicts"], [])
        self.write("Daily/2026/2026-12-18 (Conflicted copy).md", "x")
        self.assertEqual(self.dt_json("conflicts")[1]["conflicts"],
                         ["Daily/2026/2026-12-18 (Conflicted copy).md"])
        self.assertEqual(self.dt_json("backup")[0], 0)
        saved = self.dt_json("status")[1]["backup"]
        self.assertGreater(saved["files"], 0)
        self.assertIsNone(saved["other_pusher"])


class LaunchAtLogin(Window):
    def setUp(self):
        super().setUp()
        self.home = self.folder("home")
        for patched in (mock.patch.object(app_install, "_home", lambda: self.home),
                        mock.patch.object(app_install.sys, "platform", "linux"),
                        mock.patch.object(app_install, "dt_command", lambda: self.home / "dt"),
                        mock.patch.dict("os.environ", {
                            "XDG_CONFIG_HOME": str(self.home / ".config")})):
            patched.start()
            self.addCleanup(patched.stop)
        self.autostart = self.home / ".config/autostart" / f"{app_install.APP_ID}.desktop"

    def test_an_app_that_is_not_installed_is_left_alone(self):
        data = self.set("device", "launch_at_login", "true")
        self.assertEqual(len(data["warnings"]), 1)
        self.assertFalse(self.autostart.exists())

    @unittest.skipUnless(os.name == "posix", "the Linux layout uses a symlink")
    def test_the_entry_follows_the_setting(self):
        launcher = self.home / ".local/bin" / app_install.BINARY
        launcher.parent.mkdir(parents=True)
        launcher.symlink_to(self.home / "app")
        self.assertEqual(self.set("device", "launch_at_login", "true")["warnings"], [])
        self.assertIn("Exec=", self.autostart.read_text("utf-8"))
        self.set("device", "launch_at_login", "false")
        self.assertFalse(self.autostart.exists())


if __name__ == "__main__":
    unittest.main()
