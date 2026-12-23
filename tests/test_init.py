import json
import os
import shutil
import subprocess
import sys
import unittest
from unittest import mock

from support import SRC, Sandbox

from daily_tracker import device_config, discovery, init_vault, markdown
from daily_tracker.errors import DtError
from daily_tracker.platform import layout, scheduler


class Create(Sandbox):
    def test_layout_and_marker(self):
        result = self.init("Work Notes", preset="work")
        self.assertEqual(result["action"], "created")
        for folder in ("Daily", "Weekly", "Meetings", "Snippets", "Notes"):
            self.assertTrue((self.vault / folder).is_dir(), folder)
        for name in ("daily", "weekly", "meeting", "snippet", "note"):
            self.assertTrue((self.vault / f"daily-tracker/templates/{name}.md").is_file())
        marker = discovery.read_marker(self.vault)
        self.assertEqual((marker.name, marker.schema_version), ("Work Notes", 1))
        context = self.ctx()
        values = context.settings()
        self.assertEqual(values["timezone"], "Europe/Berlin")
        self.assertEqual(values["calendar.holidays"], "US")
        self.assertTrue(values["checkins.enabled"])
        self.assertEqual(values["flows.primary_device"], context.device.device_id)
        self.assertEqual(values.problems, [])
        self.assertTrue(context.state_dir.is_dir())
        self.assertIn(marker.vault_id, str(context.state_dir))

    def test_personal_preset_is_the_default_and_quiet(self):
        self.init()
        values = self.ctx().settings()
        self.assertFalse(values["checkins.enabled"])
        self.assertEqual(values["calendar.holidays"], "none")

    def test_created_date_and_name_options(self):
        self.init(name="Home")
        self.assertEqual(self.vault.name, "Notes")
        text = self.read("daily-tracker/vault.md")
        self.assertEqual(markdown.read_frontmatter(text)["created"], "2026-12-21")
        self.assertEqual(discovery.read_marker(self.vault).name, "Home")

    def test_obsidian_settings_are_merged(self):
        vault = self.folder()
        (vault / ".obsidian").mkdir()
        (vault / ".obsidian/app.json").write_text(
            json.dumps({"theme": "x", "userIgnoreFilters": ["Archive/"]}))
        (vault / ".obsidian/daily-notes.json").write_text(
            json.dumps({"folder": "Journal", "autorun": True}))
        result = self.init()
        app = json.loads(self.read(".obsidian/app.json"))
        self.assertEqual(app["theme"], "x")
        self.assertEqual(app["userIgnoreFilters"],
                         ["Archive/", "daily-tracker/ledgers/", "daily-tracker/devices/"])
        self.assertEqual(json.loads(self.read(".obsidian/daily-notes.json")),
                         {"folder": "Daily", "autorun": True, "format": "YYYY/YYYY-MM-DD",
                          "template": "daily-tracker/templates/daily"})
        self.assertIn('was {"folder": "Journal"}', "".join(result["changes"]))

    def test_unreadable_obsidian_file_is_left_alone(self):
        vault = self.folder()
        (vault / ".obsidian").mkdir()
        (vault / ".obsidian/app.json").write_text("{broken")
        result = self.init()
        self.assertEqual(self.read(".obsidian/app.json"), "{broken")
        self.assertTrue(result["warnings"])

    @unittest.skipUnless(shutil.which("git"), "needs git")
    def test_git_repository_for_backups(self):
        self.init()
        self.assertTrue((self.vault / ".git").is_dir())

    def test_existing_files_are_not_overwritten(self):
        self.folder()
        self.vault = self.root / "Notes"
        self.write("daily-tracker/templates/daily.md", "my template\n")
        self.write("Daily/keep.md", "keep\n")
        self.init()
        self.assertEqual(self.read("daily-tracker/templates/daily.md"), "my template\n")
        self.assertEqual(self.read("Daily/keep.md"), "keep\n")

    def test_other_case_of_a_folder_is_reused(self):
        (self.folder() / "daily").mkdir()
        self.init()
        names = os.listdir(self.vault)
        self.assertIn("daily", names)
        self.assertNotIn("Daily", names)

    def test_a_folder_that_does_not_exist(self):
        with self.assertRaises(DtError) as caught:
            init_vault.init(str(self.root / "missing"), clock=self.clock)
        self.assertEqual(caught.exception.code, "no_folder")

    def test_bad_preset_writes_nothing_in_the_vault(self):
        with self.assertRaises(DtError):
            self.init(preset="party")
        self.assertEqual(list(self.vault.iterdir()), [])

    def test_half_synced_vault_is_left_alone(self):
        self.vault = self.folder()
        self.write("daily-tracker/devices/abc-laptop.md", "---\ndevice_id: abc-laptop\n---\n")
        before = self.snapshot()
        with self.assertRaises(DtError) as caught:
            self.init()
        self.assertEqual(caught.exception.code, "half_synced")
        self.assertEqual(self.snapshot(), before)

    def test_interrupted_init_can_be_run_again(self):
        real = init_vault.configure_obsidian
        init_vault.configure_obsidian = lambda *args: (_ for _ in ()).throw(OSError("boom"))
        try:
            with self.assertRaises(OSError):
                self.init()
        finally:
            init_vault.configure_obsidian = real
        self.assertIsNone(discovery.read_marker(self.vault))
        self.assertEqual(self.init()["action"], "created")


class Adopt(Sandbox):
    def test_second_device_touches_no_shared_files(self):
        first = self.init(preset="work")
        before = self.snapshot()
        self.use_device("second")
        second = self.init(preset="personal", name="Other")
        self.assertEqual(second["action"], "adopted")
        self.assertEqual(second["vault_id"], first["vault_id"])
        self.assertNotEqual(second["device_id"], first["device_id"])
        after = self.snapshot()
        own = f"daily-tracker/devices/{second['device_id']}.md"
        self.assertEqual(set(after) - set(before), {own})
        self.assertEqual({k: after[k] for k in before}, before)
        self.assertTrue(second["warnings"])
        self.assertEqual(len(discovery.list_devices(self.vault)), 2)

    def test_running_again_changes_nothing_but_the_day_it_was_seen(self):
        self.init()
        before = self.snapshot()
        self.assertEqual(self.init()["action"], "adopted")
        self.assertEqual(self.snapshot(), before)

    def test_an_edited_device_name_stays(self):
        device = self.init()["device_id"]
        path = f"daily-tracker/devices/{device}.md"
        text = self.read(path)
        name = markdown.read_frontmatter(text)["name"]
        self.write(path, text.replace(f"name: {name}", "name: Study PC"))
        self.clock.moment = self.clock.moment.replace(day=23)
        self.init()
        front = markdown.read_frontmatter(self.read(path))
        self.assertEqual((front["name"], front["last_seen"]), ("Study PC", "2026-12-23"))

    def test_a_moved_vault_is_followed(self):
        self.init()
        moved = self.root / "Moved"
        self.vault.rename(moved)
        self.assertEqual(init_vault.init(str(moved), clock=self.clock)["action"], "adopted")
        self.assertEqual(self.ctx().vault.root, moved)

    def test_one_vault_per_device(self):
        self.init()
        with self.assertRaises(DtError) as caught:
            self.init("Second")
        self.assertEqual(caught.exception.code, "one_vault")
        self.assertIn("one vault per device in v1", caught.exception.message)
        self.assertEqual(list((self.root / "Second").iterdir()), [])
        self.assertEqual(len(device_config.load()["vaults"]), 1)

    def test_a_broken_marker_is_never_replaced(self):
        self.vault = self.folder()
        self.write("daily-tracker/vault.md", "half a fi")
        before = self.snapshot()
        with self.assertRaises(DtError) as caught:
            self.init()
        self.assertEqual(caught.exception.code, "bad_marker")
        self.assertEqual(self.snapshot(), before)


class CommandLine(Sandbox):
    def test_init_and_show(self):
        vault = self.folder()
        code, data = self.dt_json("init", "--vault", str(vault), "--preset", "work")
        self.assertEqual((code, data["action"]), (0, "created"))
        code, shown = self.dt_json("vault", "show")
        self.assertEqual(code, 0)
        self.assertEqual(shown["vault_id"], data["vault_id"])
        self.assertEqual(shown["primary_device"], data["device_id"])
        self.assertFalse(shown["read_only"])

    def test_an_installed_dt_adds_the_fallback_job(self):
        installed = mock.Mock(return_value={"backend": "systemd", "changed": True})
        with mock.patch.object(layout, "managed", lambda: True), \
                mock.patch.object(scheduler, "install", installed):
            code, data = self.dt_json("init", "--vault", str(self.folder()))
        self.assertEqual(code, 0, data)
        self.assertIn("installed the fallback job (systemd)", data["changes"])

    def test_no_scheduler_is_a_warning_and_the_vault_is_set_up(self):
        failing = mock.Mock(side_effect=DtError("no_scheduler", "no crontab here"))
        with mock.patch.object(layout, "managed", lambda: True), \
                mock.patch.object(scheduler, "install", failing):
            code, data = self.dt_json("init", "--vault", str(self.folder()))
        self.assertEqual((code, data["action"]), (0, "created"))
        self.assertIn("the fallback job was not installed: no crontab here", data["warnings"])

    def test_a_dt_run_from_source_adds_no_job(self):
        installed = mock.Mock()
        with mock.patch.object(scheduler, "install", installed):
            self.dt_json("init", "--vault", str(self.folder()))
        installed.assert_not_called()

    def test_output_is_utf8_even_on_a_narrow_console(self):
        self.init(name="Notiz \u65e5\u8a18")
        run = subprocess.run(
            [sys.executable, "-c", "import sys; sys.path.insert(0, sys.argv.pop(1)); "
             "from daily_tracker.cli import main; main()", str(SRC), "vault", "show", "--json"],
            capture_output=True, timeout=60, env=os.environ | {"PYTHONIOENCODING": "cp1252"})
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(json.loads(run.stdout.decode("utf-8"))["name"], "Notiz \u65e5\u8a18")

    def test_before_init(self):
        code, data = self.dt_json("vault", "show")
        self.assertEqual((code, data["error"]["code"], data["vault_id"]), (1, "not_set_up", None))
        code, data = self.dt_json("settings", "set", "--scope", "device",
                                  "--key", "appearance", "--value", "dark")
        self.assertEqual((code, data["error"]["code"]), (1, "not_set_up"))

    def test_doctor(self):
        self.init()
        code, data = self.dt_json("doctor")
        self.assertEqual(code, 0, data)
        self.assertTrue(data["healthy"])
        self.write("daily-tracker/vault.md",
                   self.read("daily-tracker/vault.md").replace("me:\n", "colour: red\nme:\n"))
        (self.vault / "daily-tracker/templates/note.md").rename(self.vault / "gone.md")
        before = self.snapshot()
        code, data = self.dt_json("doctor")
        status = {c["name"]: (c["status"], c["detail"]) for c in data["checks"]}
        self.assertEqual(code, 1)
        self.assertIn("colour", status["settings"][1])
        self.assertEqual(status["note types"][0], "fail")
        self.assertEqual(self.snapshot(), before)

    def test_migrate_has_nothing_to_do(self):
        self.init()
        before = self.snapshot()
        code, data = self.dt_json("migrate")
        self.assertEqual((code, data["from"], data["to"], data["applied"]), (0, 1, 1, []))
        self.assertEqual(self.snapshot(), before)


if __name__ == "__main__":
    unittest.main()
