import os
import sys
import unittest
from unittest import mock

from support import Sandbox

from daily_tracker import cli
from daily_tracker.platform import clipboard, launch
from typer.testing import CliRunner

DAILY = "Daily/2026/2026-12-21.md"


class ReadAndWrite(Sandbox):
    def setUp(self):
        super().setUp()
        self.init()

    def read_json(self, path=DAILY) -> dict:
        code, data = self.dt_json("read", "--path", path)
        self.assertEqual(code, 0, data)
        return data

    def save(self, content: bytes, base: str, path=DAILY) -> tuple[int, dict]:
        return self.dt_json("write", "--path", path, "--base-hash", base, "--stdin",
                            stdin=content)

    def test_round_trip_is_byte_for_byte(self):
        for raw in (b"plain\n", b"a\r\nb\r\n", b"\xef\xbb\xbfbom\r\n", b"no newline",
                    b"mixed\r\nends\nhere", b"", "emoji \U0001F600\u2028x\n".encode()):
            with self.subTest(raw=raw):
                self.write(DAILY, "")
                (self.vault / DAILY).write_bytes(raw)
                got = self.read_json()
                code, _ = self.save(got["content"].encode("utf-8"), got["base_hash"])
                self.assertEqual(code, 0)
                self.assertEqual((self.vault / DAILY).read_bytes(), raw)

    def test_plain_read_prints_the_bytes(self):
        self.write(DAILY, "a\r\nb")
        # The raw bytes: the runner's text output folds line endings.
        result = CliRunner().invoke(cli.app, ["read", "--path", DAILY])
        self.assertEqual(result.stdout_bytes, b"a\r\nb")

    def test_save_only_if_unchanged(self):
        self.write(DAILY, "one\n")
        base = self.read_json()["base_hash"]
        self.write(DAILY, "changed in Obsidian\n")
        code, data = self.save(b"mine\n", base)
        self.assertEqual((code, data["error"]["code"]), (1, "conflict"))
        self.assertEqual(self.read(DAILY), "changed in Obsidian\n")
        code, data = self.save(b"mine\n", self.read_json()["base_hash"])
        self.assertEqual(code, 0)
        self.assertEqual(data["base_hash"], self.read_json()["base_hash"])

    def test_save_as_a_new_file(self):
        code, data = self.save(b"copy\n", "new", path="Notes/copy.md")
        self.assertEqual((code, data["path"]), (0, "Notes/copy.md"))
        code, data = self.save(b"again\n", "new", path="notes/Copy.md")
        self.assertEqual((code, data["error"]["code"]), (1, "conflict"))

    def test_refusals(self):
        self.write(DAILY, "x\n")
        base = self.read_json()["base_hash"]
        for path in ("../outside.md", ".obsidian/app.json", "daily-tracker/x.txt", "/etc/x.md"):
            code, data = self.dt_json("read", "--path", path)
            self.assertEqual((code, data["error"]["code"]), (1, "bad_path"), path)
            code, data = self.save(b"y", "new", path=path)
            self.assertEqual((code, data["error"]["code"]), (1, "bad_path"), path)
        self.assertEqual(self.dt_json("read", "--path", "Daily/none.md")[1]["error"]["code"],
                         "no_such_note")
        code, data = self.save(b"caf\xe9", base)
        self.assertEqual((code, data["error"]["code"]), (1, "not_utf8"))
        self.set_schema_version(2)
        code, data = self.save(b"y", base)
        self.assertEqual((code, data["error"]["code"]), (1, "read_only"))
        self.assertTrue(self.read_json()["read_only"])
        self.assertEqual(self.read(DAILY), "x\n")


class Edit(Sandbox):
    def setUp(self):
        super().setUp()
        self.init()

    def path_of(self, *what) -> str:
        code, data = self.dt_json("edit", *what, "--open", "none")
        self.assertEqual(code, 0, data)
        return data["path"]

    def test_today_is_created_and_yesterday_is_the_last_working_day(self):
        self.assertEqual(self.path_of(), DAILY)
        self.assertTrue((self.vault / DAILY).is_file())
        code, data = self.dt_json("edit", "yesterday")
        self.assertEqual((code, data["error"]["code"]), (1, "no_such_note"))
        self.write("Daily/2026/2026-12-18.md", "friday\n")
        self.assertEqual(self.path_of("yesterday"), "Daily/2026/2026-12-18.md")

    def test_a_read_only_vault_can_still_be_opened(self):
        self.path_of()
        self.set_schema_version(2)
        self.assertEqual(self.path_of(), DAILY)

    def test_by_path_and_by_title(self):
        for title in ("Sprint planning", "Sprint planning follow-up", "Retro"):
            self.assertEqual(self.dt("m", title)[0], 0)
        retro = "Meetings/2026/2026-12-21 Retro.md"
        self.assertEqual(self.path_of("retro"), retro)
        self.assertEqual(self.path_of(retro.lower()), retro)
        self.assertEqual(self.path_of("2026-12-21 sprint planning"),
                         "Meetings/2026/2026-12-21 Sprint planning.md")  # exact name wins
        code, data = self.dt_json("edit", "sprint")
        self.assertEqual((code, data["error"]["code"]), (1, "ambiguous"))
        self.assertIn("follow-up", data["error"]["message"])
        self.assertEqual(self.dt_json("edit", "nothing")[1]["error"]["code"], "no_such_note")

    def test_opens_with_the_system_when_there_is_no_terminal(self):
        os.environ["EDITOR"] = "vim"
        code, data = self.dt_json("edit")
        self.assertEqual((code, data["opened"]), (0, "system"))
        self.assertNotIn("vim", self.opened[0])
        self.assertIn(str(self.vault / DAILY), self.opened[0])

    def test_uses_the_editor_in_a_terminal(self):
        os.environ["EDITOR"] = "myeditor --wait"
        with mock.patch.object(launch, "interactive", lambda: True), \
                mock.patch("subprocess.run") as run:
            code, data = self.dt_json("edit")
        self.assertEqual((code, data["opened"]), (0, "editor"))
        self.assertEqual(run.call_args.args[0],
                         ["myeditor", "--wait", str(self.vault / DAILY)])

    def test_obsidian_link(self):
        code, data = self.dt_json("edit", "--open", "obsidian")
        self.assertEqual(data["opened"], "obsidian")
        self.assertTrue(self.opened[0][0].startswith("obsidian://open?path="))
        self.assertNotIn(" ", self.opened[0][0])

    def test_a_meeting_opens_only_for_a_person_at_a_terminal(self):
        self.dt("m", "quiet")
        self.assertEqual(self.opened, [])
        with mock.patch.object(launch, "interactive", lambda: True):
            self.dt("m", "loud")
        self.assertEqual(len(self.opened), 1)
        self.dt("m", "forced", "--open", "app")
        self.assertEqual(len(self.opened), 2)

    def test_meeting_open_setting(self):
        self.dt("settings", "set", "--scope", "device", "--key", "meeting.open_in",
                "--value", "none")
        with mock.patch.object(launch, "interactive", lambda: True):
            self.dt("m", "quiet")
        self.assertEqual(self.opened, [])


class Clipboard(unittest.TestCase):
    def tool(self, platform: str, available: set[str], wayland: bool = False):
        environment = {"WAYLAND_DISPLAY": "w"} if wayland else {}
        with mock.patch.object(sys, "platform", platform), \
                mock.patch.dict(os.environ, environment, clear=True), \
                mock.patch("shutil.which", lambda name: name if name in available else None):
            command = clipboard.command()
        return command and command[0]

    def test_tool_per_system(self):
        every = {"pbpaste", "powershell", "wl-paste", "xclip", "xsel"}
        self.assertEqual(self.tool("darwin", every), "pbpaste")
        self.assertEqual(self.tool("win32", every), "powershell")
        self.assertEqual(self.tool("linux", every, wayland=True), "wl-paste")
        self.assertEqual(self.tool("linux", every), "xclip")
        self.assertEqual(self.tool("linux", {"xsel"}), "xsel")
        self.assertIsNone(self.tool("linux", set()))

    def read(self, output: bytes, code: int = 0) -> str:
        done = mock.Mock(returncode=code, stdout=output)
        with mock.patch.object(clipboard, "command", lambda: ["tool"]), \
                mock.patch("subprocess.run", return_value=done):
            return clipboard.read_text()

    def test_contents(self):
        self.assertEqual(self.read("h\u00e9\r\n".encode()), "h\u00e9\r\n")
        for output, code in ((b"", 0), (b"  \n", 0), (b"\xff\xfe", 0), (b"x", 1)):
            with self.assertRaises(Exception) as caught:
                self.read(output, code)
            self.assertEqual(caught.exception.code, "empty_clipboard")


if __name__ == "__main__":
    unittest.main()
