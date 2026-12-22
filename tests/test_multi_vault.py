"""Decisions made now so that several vaults are easy later (plan §4.6).

`dt due` is not built yet; what it will iterate, `configured_vaults`, is.
"""

import os
import unittest
import uuid

from support import Sandbox

from daily_tracker import device_config, ledger, yamlio
from daily_tracker.ctx import configured_vaults
from daily_tracker.errors import DtError


class OneVaultForNow(Sandbox):
    def setUp(self):
        super().setUp()
        self.vault_id = self.init("Personal")["vault_id"]

    def add_second_vault(self):
        path = device_config.config_path()
        data = yamlio.load(path.read_text(encoding="utf-8"))
        data["vaults"].append({"vault_id": str(uuid.uuid4()), "path": str(self.folder("Work"))})
        path.write_text(yamlio.dump(data), encoding="utf-8")

    def test_a_second_vault_is_rejected_cleanly(self):
        self.add_second_vault()
        config = device_config.config_path().read_bytes()
        for args in (("vault", "show"), ("settings", "get"), ("registry",)):
            code, data = self.dt_json(*args)
            self.assertEqual((code, data["error"]["code"]), (1, "multiple_vaults"), args)
            self.assertIn("one vault per device", data["error"]["message"])
        code, data = self.dt_json("doctor")
        self.assertEqual(code, 1)
        with self.assertRaises(DtError):
            self.init("Personal")
        self.assertEqual(device_config.config_path().read_bytes(), config)

    def test_every_json_response_names_the_vault(self):
        calls = [("init", "--vault", str(self.vault)), ("vault", "show"), ("registry",),
                 ("migrate",), ("doctor",), ("settings", "schema"), ("settings", "get"),
                 ("settings", "get", "--scope", "vault"),
                 ("settings", "set", "--scope", "vault", "--key", "timezone", "--value", "UTC"),
                 ("settings", "set", "--scope", "device", "--key", "appearance",
                  "--value", "dark"),
                 ("settings", "unset", "--scope", "device", "--key", "appearance"),
                 ("settings", "set", "--scope", "vault", "--key", "nope", "--value", "1"),
                 ("init", "--vault", str(self.folder("Work")))]
        for args in calls:
            with self.subTest(args=args):
                self.assertEqual(self.dt_json(*args)[1]["vault_id"], self.vault_id)

    def test_ledger_lines_and_state_paths_name_the_vault(self):
        context = self.ctx()
        ledger.append(context, "capture", {"kind": "log"})
        records, _ = ledger.read(context, "capture", "2026-12")
        self.assertEqual(records[0]["vault_id"], self.vault_id)
        self.assertEqual(context.state_dir.name, self.vault_id)

    def test_vaults_are_a_list(self):
        vaults = configured_vaults(device_config.load())
        self.assertEqual([v.vault_id for v in vaults], [self.vault_id])

    def test_choosing_the_vault(self):
        for selector in (self.vault_id, "Personal", "personal"):
            self.assertEqual(self.dt("--vault", selector, "vault", "show")[0], 0, selector)
        code, data = self.dt_json("--vault", "Work", "vault", "show")
        self.assertEqual((code, data["error"]["code"]), (1, "unknown_vault"))
        os.environ["DT_VAULT"] = "Work"
        self.assertEqual(self.dt("vault", "show")[0], 1)
        self.assertEqual(self.dt("--vault", "Personal", "vault", "show")[0], 0)

    def test_a_different_vault_at_the_same_path(self):
        marker = self.read("daily-tracker/vault.md").replace(self.vault_id, str(uuid.uuid4()))
        self.write("daily-tracker/vault.md", marker)
        code, data = self.dt_json("vault", "show")
        self.assertEqual((code, data["error"]["code"]), (1, "vault_changed"))


if __name__ == "__main__":
    unittest.main()
