"""A vault written by a newer dt is read-only (plan §4.2)."""

import unittest

from support import Sandbox

from daily_tracker import init_vault, ledger, registry, vault
from daily_tracker.errors import DtError


class NewerVault(Sandbox):
    def setUp(self):
        super().setUp()
        self.init()
        self.context = self.ctx()
        self.daily = vault.ensure_note(self.context, "daily").path
        self.set_schema_version(2)
        self.before = self.snapshot()

    def test_every_write_is_refused(self):
        daily = registry.load(self.vault).note_type("daily")
        writes = {
            "append": lambda: vault.append_entry(self.context, self.daily, "Log", "- x"),
            "replace": lambda: vault.replace_generated(
                self.context, self.daily, daily, "Standup", "x"),
            "frontmatter": lambda: vault.set_frontmatter(
                self.context, self.daily, {"plan_done": True}),
            "new note": lambda: vault.create_note(self.context, "note", "x"),
            "daily note": lambda: vault.ensure_note(self.context, "daily"),
            "ledger": lambda: ledger.append(self.context, "capture", {}),
            "register": lambda: init_vault.register_device(self.context),
        }
        for name, write in writes.items():
            with self.subTest(write=name), self.assertRaises(DtError) as caught:
                write()
            self.assertEqual(caught.exception.code, "read_only")
        for args in (("settings", "set", "--scope", "vault", "--key", "timezone",
                      "--value", "UTC"),
                     ("settings", "unset", "--scope", "vault", "--key", "timezone"),
                     ("migrate",)):
            code, data = self.dt_json(*args)
            self.assertEqual((code, data["error"]["code"]), (1, "read_only"), args)
        self.assertEqual(self.snapshot(), self.before)

    def test_reading_still_works(self):
        code, data = self.dt_json("vault", "show")
        self.assertEqual((code, data["read_only"], data["schema_version"]), (0, True, 2))
        self.assertEqual(self.dt_json("settings", "get")[0], 0)
        self.assertEqual(self.dt_json("registry")[0], 0)
        code, data = self.dt_json("doctor")
        self.assertEqual((code, data["healthy"]), (1, False))

    def test_device_settings_can_still_change(self):
        code, _ = self.dt_json("settings", "set", "--scope", "device",
                               "--key", "appearance", "--value", "dark")
        self.assertEqual(code, 0)
        self.assertEqual(self.snapshot(), self.before)

    def test_a_new_device_adopts_it_read_only(self):
        self.use_device("second")
        result = self.init()
        self.assertTrue(result["read_only"])
        self.assertIn("Update daily-tracker", result["warnings"][-1])
        self.assertEqual(self.snapshot(), self.before)

    def test_the_gate_is_checked_again_at_write_time(self):
        self.write("daily-tracker/vault.md", self.read("daily-tracker/vault.md").replace(
            "schema_version: 2", "schema_version: 1"))
        context = self.ctx()
        vault.append_entry(context, self.daily, "Log", "- before the upgrade")
        self.set_schema_version(2)  # sync delivers a newer marker to a running program
        with self.assertRaises(DtError):
            vault.append_entry(context, self.daily, "Log", "- after")


if __name__ == "__main__":
    unittest.main()
