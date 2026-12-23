"""What the app's editor asks `dt` for (plan §11)."""

from __future__ import annotations

import json
import os
import socket
import sys
import threading
import unittest
from pathlib import Path

from support import Sandbox

from daily_tracker import editing
from daily_tracker.platform import ipc, layout

DAILY = "Daily/2026/2026-12-21.md"
WEEKLY = "Weekly/2026/2026-W52.md"
# The editor's window test opens the same files (app/tests/editor.rs).
FIXTURES = Path(__file__).resolve().parent.parent / "app" / "tests" / "fixtures" / "editor"
ISSUE = """---
type: daily
date: 2026-12-21
week: 2026-W52
tags: [daily, Release]
plan_done: false
---
## Wrap-Up

> [!warning] Wrap-up needs attention
> Summary was short. Cost so far: $0.0026.
> Run `dt issues retry 2026-12-21-wrapup-ab12`, or `dt issues dismiss 2026-12-21-wrapup-ab12` to write it yourself.
<!-- dt:issue id=2026-12-21-wrapup-ab12 flow=wrapup class=quality step=wrapup attempts=2 device=first cost=0.002600 input=4000 model=claude-haiku-5.5 -->
"""


class RoundTrip(Sandbox):
    """Plan §11: what is read and saved again is the same file, byte for byte."""

    def setUp(self):
        super().setUp()
        self.init()
        self.files = {path.stem: path.read_bytes() for path in sorted(FIXTURES.glob("*.md"))}

    def test_the_fixtures_are_still_what_their_names_say(self):
        # A checkout that converted line endings would leave nothing to test.
        self.assertGreaterEqual(len(self.files), 10)
        for name, raw in self.files.items():
            with self.subTest(name):
                if "crlf" in name:
                    self.assertEqual(raw.count(b"\n"), raw.count(b"\r\n"))
                    self.assertGreater(raw.count(b"\r\n"), 0)
                if "bom" in name:
                    self.assertTrue(raw.startswith(b"\xef\xbb\xbf"))

    def test_read_and_write_give_every_fixture_back(self):
        target = self.write(DAILY, "")
        for name, raw in self.files.items():
            with self.subTest(name):
                target.write_bytes(raw)
                code, got = self.dt_json("read", "--path", DAILY)
                self.assertEqual(code, 0, got)
                code, saved = self.dt_json("write", "--path", DAILY, "--base-hash", got["base_hash"],
                                           "--stdin", stdin=got["content"].encode())
                self.assertEqual(code, 0, saved)
                self.assertEqual(target.read_bytes(), raw)


class Describe(Sandbox):
    def setUp(self):
        super().setUp()
        self.init()

    def note(self, content: str | bytes, path: str = DAILY) -> dict:
        target = self.write(path, "")
        target.write_bytes(content.encode() if isinstance(content, str) else content)
        code, data = self.dt_json("read", "--path", path)
        self.assertEqual(code, 0, data)
        return data

    def test_where_the_frontmatter_ends(self):
        for content, front in (
                ("---\ntype: note\n---\nbody\n", "---\ntype: note\n---\n"),
                ("\ufeff---\r\ntype: note\r\n---\r\n\r\nbody", "\ufeff---\r\ntype: note\r\n---\r\n"),
                ("\ufeffbody\n", "\ufeff"),
                ("no frontmatter\n", ""),
                ("---\nnever closed\n", ""),
                # Typing after it would join the closing line.
                ("---\ntype: note\n---", "")):
            with self.subTest(content=content):
                got = self.note(content)
                raw = got["content"].encode()
                self.assertEqual(raw[:got["body_start"]].decode(), front)
                self.assertEqual(raw, content.encode())

    def test_who_owns_each_property(self):
        got = self.note("---\ntype: snippet\nlang: python\nrepo:\ntags: [snippet, api]\n---\n")
        self.assertEqual([(p["key"], p["value"], p["owned"]) for p in got["properties"]],
                         [("type", "snippet", True), ("lang", "python", False),
                          ("repo", "", True), ("tags", "snippet api", False)])
        got = self.note("---\ntype: note\nlang: python\n---\n")
        self.assertTrue(got["properties"][1]["owned"])

    def test_how_a_generated_section_is_written_again(self):
        got = self.note("---\ntype: daily\ndate: 2026-12-21\n---\n")
        runs = {g["section"]: g["run"] for g in got["generated"]}
        self.assertEqual(runs["Standup"],
                         ["plan", "--headless", "--refresh", "--date", "2026-12-21"])
        self.assertEqual(runs["Agent Chat Summary"],
                         ["wrap", "--headless", "--only", "chat_summary", "--date", "2026-12-21"])
        self.assertEqual(runs["Wrap-Up"],
                         ["wrap", "--headless", "--refresh", "--date", "2026-12-21"])
        self.assertEqual(runs["Cost"], [])
        wrap = next(g for g in got["generated"] if g["section"] == "Wrap-Up")
        self.assertIn("Agent Chat Summary", wrap["rewrites"])
        first, second = wrap["regenerate"]
        self.assertEqual((first["label"], second["label"]), ("Haiku 5.5", "Sonnet 5.5"))
        self.assertLess(first["usd"], second["usd"])

    def test_the_weekly_note_has_its_week(self):
        got = self.note("---\ntype: weekly\nweek: 2026-W52\n---\n", WEEKLY)
        runs = {g["section"]: g["run"] for g in got["generated"]}
        self.assertEqual(runs["Highlights"],
                         ["week", "--headless", "--refresh", "--week", "2026-W52"])
        self.assertEqual(runs["Meetings"], [])

    def test_open_issues_and_what_a_retry_costs(self):
        got = self.note(ISSUE)
        [issue] = got["issues"]
        self.assertEqual(issue["id"], "2026-12-21-wrapup-ab12")
        self.assertEqual(issue["retry"]["label"], "Haiku 5.5")
        self.assertEqual(issue["escalate"]["label"], "Sonnet 5.5")

    def test_the_vault_its_tags_and_the_file(self):
        got = self.note("x\n")
        self.assertEqual(got["file"], str(self.vault / DAILY))
        self.assertEqual(got["vault"], self.ctx().vault.marker().name)
        self.assertEqual(got["vault_id"], self.ctx().vault.vault_id)
        self.assertEqual(got["tags"], list(self.ctx().settings()["tags.vocabulary"]))

    def test_broken_frontmatter_still_opens(self):
        content = "---\ntags: [unclosed\n---\nbody\n"
        got = self.note(content)
        self.assertEqual((got["content"], got["properties"]), (content, []))
        self.assertTrue(got["warnings"])


class Properties(unittest.TestCase):
    FRONT = "---\r\ntype: snippet\r\nlang: python\r\n# kept\r\ntags:\r\n  - snippet\r\n---\r\n"

    def test_tags_keep_their_spelling_and_line_endings(self):
        got = editing.set_property("\ufeff" + self.FRONT, "tags", "#Snippet, api  #new tag")
        self.assertEqual(got["front"], "\ufeff" + self.FRONT.replace(
            "  - snippet\r\n", "  - snippet\r\n  - api\r\n  - new\r\n  - tag\r\n"))
        self.assertEqual(got["properties"][-1]["value"], "snippet api new tag")

    def test_tags_can_be_removed(self):
        got = editing.set_property("---\ntype: note\ntags: [a]\n---\n", "tags", "")
        self.assertEqual(got["front"], "---\ntype: note\ntags: []\n---\n")

    def test_a_snippets_language(self):
        got = editing.set_property(self.FRONT, "lang", "rust")
        self.assertEqual(got["front"], self.FRONT.replace("python", "rust"))

    def test_only_your_keys(self):
        for front, key, value, code in (
                (self.FRONT, "type", "note", "read_only_property"),
                ("---\ntype: note\n---\n", "lang", "rust", "read_only_property"),
                (self.FRONT, "lang", "not a language", "bad_value"),
                (self.FRONT, "tags", "2026", "bad_value")):
            with self.subTest(key=key, value=value):
                with self.assertRaises(Exception) as caught:
                    editing.set_property(front, key, value)
                self.assertEqual(caught.exception.code, code)


class Commands(Sandbox):
    def setUp(self):
        super().setUp()
        self.init()

    def test_a_paste_loses_its_secrets(self):
        secret = "ghp_" + "a1B2" * 9
        code, data = self.dt_json("redact", "--stdin", stdin=f"one\r\ntoken {secret}\r\n")
        self.assertEqual(code, 0, data)
        self.assertNotIn(secret, data["text"])
        self.assertTrue(data["text"].startswith("one\r\ntoken "))
        self.assertEqual(sum(data["redactions"].values()), 1)

    def test_redaction_can_be_off(self):
        code, _ = self.dt("settings", "set", "--scope", "vault",
                          "--key", "capture.redact_on_save", "--value", "false")
        self.assertEqual(code, 0)
        secret = "ghp_" + "a1B2" * 9
        code, data = self.dt_json("redact", "--stdin", stdin=secret)
        self.assertEqual((data["text"], data["redactions"]), (secret, {}))

    def test_save_a_copy_beside_a_note(self):
        self.write("Notes/plan.md", "theirs\n")
        for wanted in ("Notes/plan (copy).md", "Notes/plan (copy 2).md"):
            code, data = self.dt_json("write", "--path", "Notes/plan.md", "--copy", "--stdin",
                                      stdin=b"mine\r\n")
            self.assertEqual((code, data["path"]), (0, wanted))
            self.assertEqual((self.vault / wanted).read_bytes(), b"mine\r\n")
        self.assertEqual(self.read("Notes/plan.md"), "theirs\n")

    def test_save_needs_one_way(self):
        for extra in ([], ["--copy", "--base-hash", "new"]):
            code, data = self.dt_json("write", "--path", "Notes/a.md", "--stdin", *extra,
                                      stdin="x")
            self.assertEqual((code, data["error"]["code"]), (1, "bad_option"))

    def test_frontmatter_changes_nothing_on_disk(self):
        before = self.snapshot()
        code, data = self.dt_json("frontmatter", "--set", "tags=a b", "--stdin",
                                  stdin="---\ntype: note\n---\n")
        self.assertEqual(code, 0, data)
        self.assertIn("- a", data["front"])
        self.assertEqual(self.snapshot(), before)


@unittest.skipIf(sys.platform == "win32", "Unix sockets")
class OpenInTheApp(Sandbox):
    def setUp(self):
        super().setUp()
        self.init()
        self.write("Notes/plan.md", "x\n")
        os.environ["WAYLAND_DISPLAY"] = "wayland-test"
        # A short path: macOS allows only 104 bytes for a socket.
        self.socket = self.root / "app.sock"
        os.environ["DT_SOCKET"] = str(self.socket)

    def serve(self, reply: dict) -> list[dict]:
        server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        server.bind(str(self.socket))
        server.listen(1)
        self.addCleanup(server.close)
        received: list[dict] = []

        def answer() -> None:
            connection, _ = server.accept()
            with connection, connection.makefile("rb") as reader:
                received.append(json.loads(reader.readline()))
                connection.sendall((json.dumps(reply) + "\n").encode())

        thread = threading.Thread(target=answer, daemon=True)
        thread.start()
        self.addCleanup(thread.join, 5)
        return received

    def install(self) -> str:
        """A stand-in for the installed app, inside the sandbox."""
        os.environ["XDG_BIN_HOME"] = str(self.root / "bin")
        os.environ["HOME"] = str(self.root)
        binary = layout.stable_app_binary()
        binary.parent.mkdir(parents=True, exist_ok=True)
        binary.write_bytes(b"")
        return str(binary)

    def edit(self) -> dict:
        code, data = self.dt_json("edit", "Notes/plan.md")
        self.assertEqual(code, 0, data)
        return data

    def test_the_running_app_is_asked(self):
        received = self.serve({"ok": True, "api_version": ipc.API_VERSION})
        self.assertEqual(self.edit()["opened"], "app")
        self.assertEqual((received[0]["cmd"], received[0]["path"], received[0]["vault_id"]),
                         ("open_editor", "Notes/plan.md", self.ctx().vault.vault_id))
        self.assertEqual(self.opened, [])

    def test_an_app_that_is_not_running_is_started(self):
        binary = self.install()
        self.assertEqual(self.edit()["opened"], "app")
        self.assertEqual(self.opened, [[binary, "--open", "editor", "--path", "Notes/plan.md"]])

    def test_without_an_app_your_editor_opens(self):
        self.assertEqual(self.edit()["opened"], "system")
        # macOS asks `open -t`; the note is last on every system.
        self.assertEqual([command[-1] for command in self.opened], [str(self.vault / "Notes/plan.md")])

    def test_another_vaults_note_opens_in_your_editor(self):
        self.serve({"ok": False, "error": "other_vault"})
        got = self.edit()
        self.assertEqual(got["opened"], "system")
        self.assertTrue(got["warnings"])

    @unittest.skipIf(sys.platform == "darwin", "Linux")
    def test_no_desktop_no_app(self):
        self.install()
        os.environ.pop("WAYLAND_DISPLAY")
        os.environ.pop("DISPLAY", None)
        self.assertEqual(self.edit()["opened"], "system")
        self.assertEqual(len(self.opened), 1)
        self.assertTrue(self.opened[0][0].endswith("plan.md"))


if __name__ == "__main__":
    unittest.main()
