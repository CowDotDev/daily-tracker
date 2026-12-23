import os
import subprocess
import sys
import unittest
from unittest import mock

from support import SRC, Sandbox

from daily_tracker import capture, capture_log, discovery, ledger, markdown, registry
from daily_tracker.platform import clipboard

DAILY = "Daily/2026/2026-12-21.md"
# Built from parts so that secret scanners do not flag this file.
TOKEN = "ghp_" + "a1" * 18


class Capturing(Sandbox):
    def setUp(self):
        super().setUp()
        self.init()

    def ok(self, *args, stdin=None) -> dict:
        code, data = self.dt_json(*args, stdin=stdin)
        self.assertEqual(code, 0, data)
        return data

    def refused(self, error: str, *args, stdin=None) -> str:
        before = self.snapshot()
        code, data = self.dt_json(*args, stdin=stdin)
        self.assertEqual((code, data["error"]["code"]), (1, error), data)
        self.assertEqual(self.snapshot(), before)
        return data["error"]["message"]

    def section(self, name: str, path: str = DAILY) -> list[str]:
        lines = markdown.split_lines(self.read(path))
        start, end = markdown.find_section(lines, name)
        return [line.rstrip("\r\n") for line in lines[start + 1:end] if line.strip()]

    def records(self) -> list[dict]:
        return ledger.read(self.ctx(), "capture", "2026-12")[0]


class EveryKind(Capturing):
    """Each row of plan §5.3: the command, the short form and the prefix."""

    def test_log(self):
        for args in (["bare words"], ["log", "with log"], ["l", "with", "l"]):
            self.assertEqual(self.ok(*args)["section"], "Log")
        self.assertEqual(self.section("Log"),
                         ["- 16:00 bare words", "- 16:00 with log", "- 16:00 with l"])

    def test_todo(self):
        for args in (["todo", "one"], ["t", "two"], ["t: three"], ["t:", "four"]):
            self.ok(*args)
        self.assertEqual(self.section("Todos"),
                         ["- [ ] one", "- [ ] two", "- [ ] three", "- [ ] four"])

    def test_thought(self):
        for args in (["thought", "one"], ["th", "two"], ["th: three"]):
            self.ok(*args)
        self.assertEqual(self.section("Thoughts"),
                         ["- 16:00 one", "- 16:00 two", "- 16:00 three"])

    def test_meeting(self):
        for args in (["meeting", "Sprint planning"], ["m", "Retro"], ["m: One to one"]):
            data = self.ok(*args)
            self.assertEqual(data["linked_in"], DAILY)
            self.assertIn("## Action Items", self.read(data["path"]))
        self.assertEqual(self.section("Meetings")[0],
                         "- 16:00 [[Meetings/2026/2026-12-21 Sprint planning|Sprint planning]]")
        self.assertEqual(len(self.section("Meetings")), 3)
        self.assertEqual(self.opened, [])  # --json and no terminal: nothing is opened

    def test_meeting_notes(self):
        first = self.ok("meeting", "A", "--notes", "agreed on it")["path"]
        second = self.ok("meeting", "B", "--notes", "-", stdin="from stdin\n")["path"]
        self.assertEqual(self.section("Notes", first), ["agreed on it"])
        self.assertEqual(self.section("Notes", second), ["from stdin"])
        third = self.ok("m", "C", "--notes", "-", stdin="## Decisions\ntext")["path"]
        self.assertEqual(self.section("Notes", third), ["\\## Decisions", "text"])

    def test_snippet(self):
        with mock.patch.object(clipboard, "read_text", return_value="print(1)\r\n"):
            by_prefix = self.ok("s: from clipboard")
            by_flag = self.ok("snip", "flagged", "--clip", "--lang", "python")
        piped = self.ok("snip", "piped", stdin="ls -la\n")
        self.assertIn("## Code\n```\nprint(1)\n```", self.read(by_prefix["path"]))
        self.assertIn("```python\nprint(1)\n```", self.read(by_flag["path"]))
        self.assertIn("```\nls -la\n```", self.read(piped["path"]))
        self.assertIn("snippet: [[Snippets/2026/2026-12-21 flagged|flagged]] (python)",
                      self.read(DAILY))
        self.assertIn("[[Snippets/2026/2026-12-21 piped|piped]]\n", self.read(DAILY))

    def test_note(self):
        empty = self.ok("note", "Empty one")
        prefixed = self.ok("n: Prefixed")
        piped = self.ok("note", "Piped", "--stdin", stdin="# Heading\n\nbody\n")
        source = self.root / "draft.md"
        source.write_text("from a file\n", encoding="utf-8")
        filed = self.ok("note", "Filed", "--file", str(source))
        self.assertTrue(self.read(empty["path"]).endswith("# Empty one\n"))
        self.assertTrue(self.read(prefixed["path"]).endswith("# Prefixed\n"))
        self.assertTrue(self.read(piped["path"]).endswith("# Piped\n\n# Heading\n\nbody\n"))
        self.assertTrue(self.read(filed["path"]).endswith("from a file\n"))
        self.assertIn("note: [[Notes/2026/2026-12-21 Piped|Piped]]", self.read(DAILY))

    def test_ledger_has_one_line_for_each_capture(self):
        self.ok("a log")
        self.ok("t: a todo")
        self.ok("m: A meeting")
        records = self.records()
        self.assertEqual([r["kind"] for r in records], ["log", "todo", "meeting"])
        self.assertEqual([r["section"] for r in records], ["Log", "Todos", None])
        self.assertEqual(records[2]["note"], "Meetings/2026/2026-12-21 A meeting.md")
        for record in records:
            self.assertEqual(record["vault_id"], self.ctx().vault.vault_id)
            self.assertEqual((record["source"], len(record["entry_hash"])), ("cli", 12))

    def test_human_output(self):
        code, out = self.dt("hello there")
        self.assertEqual((code, out), (0, "Saved to Log · 16:00\n"))


class Input(Capturing):
    def test_due_dates(self):
        for word, day in (("today", "2026-12-21"), ("tomorrow", "2026-12-22"),
                          ("friday", "2026-12-25"), ("mon", "2026-12-28"),
                          ("+2w", "2027-01-04"), ("2027-02-01", "2027-02-01")):
            self.ok("t", "x " + word, "--due", word)
            self.assertIn(f"- [ ] x {word} 📅 {day}", self.section("Todos"))
        self.refused("bad_date", "t", "x", "--due", "someday")
        self.refused("bad_date", "t", "x", "--due", "2027-02-30")
        self.refused("bad_option", "add", "log", "x", "--due", "today")

    def test_prefix_needs_a_space_and_explicit_commands_keep_it(self):
        self.ok("t:00 is when it started")
        self.ok("log", "t: literally this")
        self.assertEqual(self.section("Log"),
                         ["- 16:00 t:00 is when it started", "- 16:00 t: literally this"])

    def test_a_mistyped_command_is_not_logged(self):
        for words in (["doctr"], ["setting", "get"], ["meetin", "x"]):
            self.assertIn("did you mean", self.refused("unknown_command", *words))
        for words in (["lunch"], ["doctor who marathon"], ["reviewed", "it"]):
            self.ok(*words)

    def test_short_multiline_entry_is_indented(self):
        self.ok("log", "--stdin", stdin="first\r\n  second\n\nfourth\n")
        self.assertIn("## Log\n- 16:00 first\n    second\n\n  fourth\n", self.read(DAILY))

    def test_long_entry_becomes_a_note(self):
        text = "Why the queue stalls\n" + "\n".join(f"line {n}" for n in range(6))
        data = self.ok("th", "--stdin", stdin=text)
        self.assertEqual(data["path"], "Notes/2026/2026-12-21 Why the queue stalls.md")
        self.assertIn(text, self.read(data["path"]))
        self.assertIn("saved as a note", data["warnings"][-1])
        self.assertEqual(self.section("Thoughts"), [])
        self.assertEqual(len(self.section("Log")), 1)

    def test_an_entry_cannot_break_the_note(self):
        self.ok("log", "--stdin", stdin="look:\n## Wrap-Up\n```\nunclosed")
        self.ok("th: after")
        lines = markdown.split_lines(self.read(DAILY))
        titles = [title for _, level, title in markdown.headings(lines) if level == 2]
        self.assertEqual(titles, list(registry.load(self.vault).note_type("daily").sections))
        self.assertEqual(self.section("Thoughts"), ["- 16:00 after"])
        self.assertIn("\\## Wrap-Up", self.read(DAILY))

    def test_your_brackets_stay(self):
        self.ok("call main () first")
        self.ok("t: fix run ()")
        self.ok("snip", "run ()", stdin="x")
        self.assertIn("- 16:00 call main () first", self.section("Log"))
        self.assertEqual(self.section("Todos"), ["- [ ] fix run ()"])
        self.assertIn("|run ()]]", self.read(DAILY))

    def test_nothing_to_capture(self):
        self.refused("empty", "log")
        self.refused("empty", "log", "--stdin", stdin="  \n\n")
        self.refused("empty", "t:")
        self.refused("no_title", "meeting")
        self.refused("no_title", "n:")
        self.refused("empty", "snip", "x", stdin="")

    def test_bad_input(self):
        self.refused("not_utf8", "log", "--stdin", stdin=b"caf\xe9")
        self.refused("too_large", "log", "--stdin", stdin="x" * (capture.MAX_INPUT + 1))
        self.refused("bad_option", "log", "words", "--stdin", stdin="more")
        self.refused("bad_option", "note", "x", "--stdin", "--editor", stdin="y")
        self.refused("bad_option", "snip", "x", "--lang", "a b", stdin="y")
        self.refused("no_file", "note", "x", "--file", str(self.root / "missing"))
        binary = self.root / "a.bin"
        binary.write_bytes(b"\0\1\2")
        self.refused("not_utf8", "snip", "x", "--file", str(binary))

    def test_windows_hostile_titles(self):
        data = self.ok("note", 'CON: <what> "is" this? a/b\\c |*.')
        self.assertEqual(data["path"], "Notes/2026/2026-12-21 CON what is this a b c.md")
        self.assertIn('# CON: <what> "is" this?', self.read(data["path"]))
        link = self.section("Log")[0]
        self.assertEqual(link.count("|"), 1)
        self.assertTrue(link.endswith("]]"))

    def test_same_title_twice(self):
        first, second = self.ok("m: Sync")["path"], self.ok("m: sync")["path"]
        self.assertEqual(second, "Meetings/2026/2026-12-21 sync 2.md")
        self.assertIn(f"[[{second.removesuffix('.md')}|sync]]", self.read(DAILY))
        self.assertNotEqual(first, second)


class Snippets(Capturing):
    def test_file_gives_language_and_source_and_the_folder_gives_the_repo(self):
        project = self.folder("web-shop")
        (project / ".git").mkdir()
        (project / "retry.py").write_text("x = '```'\n", encoding="utf-8")
        with mock.patch("pathlib.Path.cwd", return_value=project):
            data = self.ok("snip", "retry", "--file", str(project / "retry.py"))
        front = markdown.read_frontmatter(self.read(data["path"]))
        self.assertEqual((front["lang"], front["source"], front["repo"]),
                         ("python", "retry.py", "web-shop"))
        self.assertIn("````python\nx = '```'\n````", self.read(data["path"]))
        self.assertEqual(self.records()[-1]["repo"], "web-shop")

    def test_source_option(self):
        data = self.ok("snip", "x", "--source", "docs page", stdin="a")
        self.assertEqual(markdown.read_frontmatter(self.read(data["path"]))["source"], "docs page")

    def test_code_with_headings_stays_in_its_block(self):
        data = self.ok("snip", "md", stdin="## Notes\ntext")
        self.assertIn("## Code\n```\n## Notes\ntext\n```\n\n## Notes", self.read(data["path"]))

    def test_editor_opens_the_new_note(self):
        data = self.ok("snip", "later", "--editor", "--lang", "rust")
        self.assertEqual(data["opened"], "system")
        self.assertIn("```rust\n\n```", self.read(data["path"]))
        self.assertEqual(len(self.opened), 1)

    def test_editor_keeps_code_that_is_piped_in(self):
        data = self.ok("snip", "copied", "--editor", "--lang", "rust", stdin="retry();\n")
        self.assertIn("```rust\nretry();\n```", self.read(data["path"]))
        self.assertEqual(len(self.opened), 1)


class Secrets(Capturing):
    def test_redacted_everywhere_and_reported(self):
        data = self.ok(f"token is {TOKEN}")
        self.assertEqual(data["redactions"], [{"kind": "github-token", "count": 1}])
        note = self.ok("note", f"about {TOKEN}", "--stdin", stdin=f"use {TOKEN} now")
        self.assertEqual(note["redactions"][0]["count"], 2)
        self.ok("snip", "cfg", "--source", TOKEN, stdin=f"T={TOKEN}")
        for name, content in self.snapshot().items():
            self.assertNotIn(TOKEN, name)
            self.assertNotIn(TOKEN.encode(), content, name)
        code, out = self.dt(f"again {TOKEN}")
        self.assertIn("Redacted: 1 github-token", out)

    def test_can_be_turned_off(self):
        self.ok("settings", "set", "--scope", "vault",
                "--key", "capture.redact_on_save", "--value", "false")
        self.assertEqual(self.ok(f"keep {TOKEN}")["redactions"], [])
        self.assertIn(TOKEN, self.read(DAILY))


class Origin(Capturing):
    def test_who_captured(self):
        self.ok("a", "--via", "harness:codex")
        os.environ["DT_VIA"] = "app"
        self.ok("b")
        records = self.records()
        self.assertEqual([r["source"] for r in records], ["harness:codex", "app"])
        self.assertTrue(records[0]["cwd"])
        self.assertEqual((records[1]["cwd"], records[1]["repo"]), (None, None))
        self.refused("bad_via", "c", "--via", "somewhere")

    def test_repo_of_a_linked_worktree(self):
        work = self.folder("elsewhere/feature-x")
        (work / ".git").write_text("gitdir: /src/payments-api/.git/worktrees/feature-x\n")
        self.assertEqual(capture_log.repo_name(work), "payments-api")

    def test_the_vaults_own_repository_is_not_a_project(self):
        with mock.patch("pathlib.Path.cwd", return_value=self.vault):
            self.ok("in the vault")
        self.assertIsNone(self.records()[0]["repo"])
        (self.vault / ".git").mkdir(exist_ok=True)
        with mock.patch("pathlib.Path.cwd", return_value=self.vault):
            data = self.ok("snip", "here", stdin="x")
        self.assertIsNone(markdown.read_frontmatter(self.read(data["path"]))["repo"])


class Registry(Capturing):
    def test_kinds_added_to_the_registry_work_without_code(self):
        path = "daily-tracker/note-types.md"
        text = self.read(path).replace("entry_kinds:\n", (
            '  decision: {folder: "Decisions/{yyyy}", filename: "{date} {title}",\n'
            '             template: note.md, prefix: "d:"}\n'
            'entry_kinds:\n'
            '  win: {note: daily, section: Wins, format: "- {time} won: {text}", prefix: "w:"}\n'))
        self.write(path, text.replace("Todos, Log, Thoughts", "Todos, Log, Wins, Thoughts"))
        self.ok("w: shipped")
        self.ok("add", "win", "again")
        self.assertEqual(self.section("Wins"), ["- 16:00 won: shipped", "- 16:00 won: again"])
        self.assertEqual(self.ok("d: One queue")["path"],
                         "Decisions/2026/2026-12-21 One queue.md")
        self.assertEqual(self.ok("add", "decision", "Two", "--stdin", stdin="why")["kind"],
                         "decision")
        self.refused("unknown_kind", "add", "loss", "x")


class Trouble(Capturing):
    def test_a_newer_vault_takes_no_captures(self):
        self.set_schema_version(2)
        before = self.snapshot()
        for waiting, args in enumerate((["x"], ["t: x"], ["m: x"], ["snip", "x"]), 1):
            data = self.ok(*args, stdin="y" if args[0] == "snip" else None)
            self.assertEqual((data["queued"], data["path"]), (waiting, ""))
        self.assertEqual(self.snapshot(), before)  # kept on this device, not in the vault

    def test_ledger_failure_does_not_lose_the_entry(self):
        with mock.patch.object(ledger, "append", side_effect=OSError("disk")):
            data = self.ok("still saved")
        self.assertIn("ledger", data["warnings"][0])
        self.assertIn("still saved", self.read(DAILY))

    def test_a_link_failure_keeps_the_note(self):
        (self.vault / discovery.TEMPLATES / "daily.md").rename(self.vault / "moved.md")
        data = self.ok("m: Orphan")
        self.assertIsNone(data["linked_in"])
        self.assertIn("not linked", data["warnings"][0])
        self.assertTrue((self.vault / data["path"]).is_file())

    def test_ten_parallel_writers_lose_nothing(self):
        program = ("import sys; sys.path.insert(0, sys.argv.pop(1)); "
                   "from daily_tracker.cli import main; main()")

        def start(*args):
            return subprocess.Popen(
                [sys.executable, "-c", program, str(SRC), *args, "--json"],
                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE)

        kinds = ("log", "t", "th", "m", "note")
        running = [start(kinds[i % 5], "Same title" if i % 5 > 2 else f"entry {i}")
                   for i in range(10)]
        for process in running:
            out, errors = process.communicate(timeout=180)
            self.assertEqual(process.returncode, 0, (out + errors).decode())
        # The real clock is used here, so look at whatever days it wrote to.
        daily = "".join(path.read_text(encoding="utf-8")
                        for path in (self.vault / "Daily").rglob("*.md"))
        for i in (0, 1, 2, 5, 6, 7):
            self.assertEqual(daily.count(f"entry {i}\n"), 1, i)
        for folder in ("Meetings", "Notes"):
            made = sorted((self.vault / folder).rglob("*.md"))
            self.assertEqual(len(made), 2)
            for path in made:
                link = path.relative_to(self.vault).with_suffix("").as_posix()
                self.assertEqual(daily.count(f"[[{link}|"), 1, link)
        ledgers = list((self.vault / "daily-tracker/ledgers/capture").rglob("*.md"))
        lines = sum(line.startswith("{") for path in ledgers
                    for line in path.read_text(encoding="utf-8").splitlines())
        self.assertEqual(lines, 10)


if __name__ == "__main__":
    unittest.main()
