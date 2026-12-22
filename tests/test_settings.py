import unittest

from support import Sandbox

from daily_tracker import init_vault, markdown, resources, settings, yamlio
from daily_tracker.errors import DtError

MARKER = "daily-tracker/vault.md"


class Schema(unittest.TestCase):
    def test_schema_is_valid_and_complete(self):
        import jsonschema

        jsonschema.Draft202012Validator.check_schema(settings.schema())
        for key, rule in settings.definitions().items():
            with self.subTest(key=key):
                for part in ("title", "description", "default", "x-scopes", "x-widget", "x-group"):
                    self.assertIn(part, rule)
                self.assertTrue(set(rule["x-scopes"]) <= set(settings.SCOPES))
                settings.validate(key, rule["default"])

    def test_no_setting_is_a_prefix_of_another(self):
        keys = list(settings.definitions())
        self.assertFalse([(a, b) for a in keys for b in keys if b.startswith(a + ".")])

    def test_presets_are_valid_vault_settings(self):
        for preset in init_vault.PRESETS:
            values, problems = settings.scope_values(init_vault.preset_values(preset), "vault")
            self.assertEqual(problems, [], preset)
            self.assertTrue(values)

    def test_shipped_marker_shows_the_built_in_defaults(self):
        text = (resources.folder("defaults") / MARKER).read_text(encoding="utf-8")
        values, problems = settings.scope_values(
            yamlio.load(markdown.read_block(text)), "vault")
        self.assertEqual(problems, [])
        for key, value in values.items():
            if key != "tags.patterns":  # two generic examples are filled in
                self.assertEqual(value, settings.definitions()[key]["default"], key)

    def test_yaml_is_read_as_1_2(self):
        self.assertEqual(yamlio.load("a: NO\nb: 10:00\nc: on\nd: 2026-12-21"),
                         {"a": "NO", "b": "10:00", "c": "on", "d": "2026-12-21"})


class Precedence(unittest.TestCase):
    def test_device_then_vault_then_default(self):
        key = "checkins.enabled"
        cases = [({}, {}, False, "default"),
                 ({"checkins": {"enabled": True}}, {}, True, "vault"),
                 ({"checkins": {"enabled": True}}, {"checkins": {"enabled": False}},
                  False, "device"),
                 ({"checkins": {"enabled": False}}, {"checkins": {"enabled": True}},
                  True, "device")]
        for vault, device, value, source in cases:
            merged = settings.merge(vault, device)
            self.assertEqual((merged[key], merged.sources[key]), (value, source))

    def test_a_scope_cannot_set_what_it_does_not_own(self):
        merged = settings.merge({"appearance": "dark"}, {"timezone": "Europe/Oslo"})
        self.assertEqual((merged["appearance"], merged["timezone"]), ("auto", "UTC"))
        self.assertEqual(len(merged.problems), 2)

    def test_a_bad_stored_value_falls_back(self):
        merged = settings.merge({"checkins": {"every_minutes": "often", "start": "25:00"}}, {})
        self.assertEqual(merged["checkins.every_minutes"], 60)
        self.assertEqual(merged["checkins.start"], "09:00")
        self.assertEqual(len(merged.problems), 2)

    def test_defaults_cannot_be_changed_by_a_caller(self):
        settings.merge({}, {})["me.handles"].append("@x")
        self.assertEqual(settings.merge({}, {})["me.handles"], ["@me"])

    def test_values_are_validated(self):
        bad = {"timezone": "Mars/Olympus", "calendar.holidays": "XX",
               "calendar.extra_holidays": ["2026-13-01"], "checkins.days": ["funday"],
               "checkins.every_minutes": 1, "checkins.plan_prompt.at": "end",
               "llm.escalation": "always", "llm.flow_models": {"bogus": "m"},
               "tags.patterns": [{"regex": "(", "tag": "x"}], "tags.keywords": {"a": "["}}
        for key, value in bad.items():
            with self.subTest(key=key), self.assertRaises(DtError):
                settings.validate(key, value)


class Commands(Sandbox):
    def setUp(self):
        super().setUp()
        self.init(preset="work")

    def get(self, key: str) -> tuple:
        code, data = self.dt_json("settings", "get", "--key", key)
        self.assertEqual(code, 0, data)
        return data["value"], data["source"]

    def set(self, scope: str, key: str, value: str) -> dict:
        code, data = self.dt_json("settings", "set", "--scope", scope,
                                  "--key", key, "--value", value)
        self.assertEqual(code, 0, data)
        return data

    def test_device_override_and_back(self):
        self.assertEqual(self.get("checkins.enabled"), (True, "vault"))
        self.set("device", "checkins.enabled", "false")
        self.assertEqual(self.get("checkins.enabled"), (False, "device"))
        self.assertIn("overrides", self.set("vault", "checkins.enabled", "true")["warnings"][0])
        code, data = self.dt_json("settings", "unset", "--scope", "device",
                                  "--key", "checkins.enabled")
        self.assertEqual((code, data["removed"]), (0, True))
        self.assertEqual(self.get("checkins.enabled"), (True, "vault"))

    def test_device_settings_never_reach_the_vault(self):
        before = self.snapshot()
        self.set("device", "appearance", "dark")
        self.assertEqual(self.snapshot(), before)

    def test_vault_edit_keeps_comments_style_and_other_text(self):
        self.write(MARKER, self.read(MARKER) + "\nMy own note about these settings.\n")
        before = self.read(MARKER).splitlines()
        self.set("vault", "checkins.every_minutes", "90")
        self.set("vault", "checkins.start", "10:00")
        self.set("vault", "checkins.days", "[mon, tue]")
        after = self.read(MARKER).splitlines()
        changed = [(a, b) for a, b in zip(before, after, strict=True) if a != b]
        self.assertEqual([b.strip() for _, b in changed], [
            "days: [mon, tue]", 'start: "10:00"',
            'every_minutes: 90            # or `times: ["10:00", "13:30", "15:00"]`'])

    def test_map_entries_and_country_codes(self):
        self.set("vault", "llm.flow_models.wrapup", "claude-sonnet-5.5")
        self.set("vault", "calendar.holidays", "NO")
        self.assertEqual(self.get("llm.flow_models"),
                         ({"wrapup": "claude-sonnet-5.5"}, "vault"))
        self.assertEqual(self.get("llm.flow_models.wrapup")[0], "claude-sonnet-5.5")
        self.assertEqual(self.get("calendar.holidays")[0], "NO")

    def test_unset_vault_value_returns_to_default(self):
        self.assertEqual(self.dt("settings", "unset", "--scope", "vault",
                                 "--key", "calendar.holidays")[0], 0)
        self.assertEqual(self.get("calendar.holidays"), ("none", "default"))

    def test_stale_base_hash_is_refused(self):
        _, data = self.dt_json("settings", "get")
        self.write(MARKER, self.read(MARKER) + "\nedited in Obsidian\n")
        before = self.snapshot()
        code, reply = self.dt_json("settings", "set", "--scope", "vault", "--key",
                                   "timezone", "--value", "UTC", "--base-hash", data["base_hash"])
        self.assertEqual((code, reply["error"]["code"]), (1, "changed"))
        self.assertEqual(self.snapshot(), before)
        _, data = self.dt_json("settings", "get")
        code, _ = self.dt_json("settings", "set", "--scope", "vault", "--key", "timezone",
                               "--value", "UTC", "--base-hash", data["base_hash"])
        self.assertEqual(code, 0)

    def test_rejected_values_write_nothing(self):
        before = self.snapshot()
        for scope, key, value, error in (
                ("vault", "timezone", "Mars/Olympus", "bad_value"),
                ("vault", "appearance", "dark", "wrong_scope"),
                ("device", "timezone", "UTC", "wrong_scope"),
                ("vault", "nope", "1", "unknown_setting"),
                ("vault", "checkins.days", "[mon", "bad_yaml"),
                ("planet", "timezone", "UTC", "bad_scope")):
            code, data = self.dt_json("settings", "set", "--scope", scope,
                                      "--key", key, "--value", value)
            self.assertEqual((code, data["error"]["code"]), (1, error), key)
        self.assertEqual(self.snapshot(), before)

    def test_settings_from_one_device_reach_the_other(self):
        self.use_device("second")
        self.init()
        self.set("vault", "checkins.every_minutes", "120")
        self.set("device", "appearance", "light")
        self.use_device("first")
        self.assertEqual(self.get("checkins.every_minutes"), (120, "vault"))
        self.assertEqual(self.get("appearance"), ("auto", "default"))

    def test_schema_command_lists_every_setting(self):
        code, data = self.dt_json("settings", "schema")
        self.assertEqual(code, 0)
        self.assertEqual(set(data["schema"]["properties"]), set(settings.definitions()))


if __name__ == "__main__":
    unittest.main()
