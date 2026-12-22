import datetime as dt
import os
import subprocess
import sys
import unittest
from unittest import mock

from support import SRC, Sandbox

from daily_tracker import ledger, markdown, registry, vault
from daily_tracker.errors import DtError
from daily_tracker.platform import fs

ORDER = ["Plan", "Todos", "Log", "Wrap-Up"]


class Sections(unittest.TestCase):
    def test_append_changes_nothing_else(self):
        text = "# Day\n\n## Todos\n- [ ] a  \n\n## Log\n\tindented\n\n## Wrap-Up\n"
        out = markdown.append_to_section(text, "Todos", "- [ ] b", ORDER, "\n")
        self.assertEqual(out, text.replace("- [ ] a  \n", "- [ ] a  \n- [ ] b\n"))

    def test_append_to_empty_section_and_end_of_file(self):
        text = "## Log\n\n## Wrap-Up\n"
        self.assertEqual(markdown.append_to_section(text, "Log", "- x", ORDER, "\n"),
                         "## Log\n- x\n\n## Wrap-Up\n")
        self.assertEqual(markdown.append_to_section("## Log\n- a", "Log", "- b", ORDER, "\n"),
                         "## Log\n- a\n- b\n")

    def test_crlf_is_kept(self):
        text = "## Log\r\n- a\r\n\r\n## Wrap-Up\r\n"
        out = markdown.append_to_section(text, "Log", "- b\n  more", ORDER, "\r\n")
        self.assertEqual(out, "## Log\r\n- a\r\n- b\r\n  more\r\n\r\n## Wrap-Up\r\n")

    def test_headings_inside_code_and_frontmatter_do_not_count(self):
        text = "---\n# Log\n---\n## Log\n```md\n## Wrap-Up\n```\n"
        out = markdown.append_to_section(text, "Log", "- x", ORDER, "\n")
        self.assertEqual(out, text + "- x\n")

    def test_an_unclosed_fence_does_not_hide_headings(self):
        text = "## Log\n```sh\n\n## Wrap-Up\n"
        out = markdown.append_to_section(text, "Wrap-Up", "- x", ORDER, "\n")
        self.assertEqual(out.count("## Wrap-Up"), 1)

    def test_missing_section_is_inserted_in_template_order(self):
        text = "## Plan\np\n\n## Wrap-Up\nw\n"
        out = markdown.append_to_section(text, "Log", "- x", ORDER, "\n")
        self.assertEqual(out, "## Plan\np\n\n## Log\n- x\n\n## Wrap-Up\nw\n")

    def test_headings_keep_hashes_that_are_part_of_the_title(self):
        self.assertEqual(markdown.headings(["## C#\n", "## Closed ##\n"]),
                         [(0, 2, "C#"), (1, 2, "Closed")])
        self.assertEqual(markdown.headings(["## Log   <!-- user -->\n"])[0][2], "Log")

    def test_replace_swaps_only_that_section(self):
        text = "## Log\n- mine\n\n## Wrap-Up\nold\n### old part\n\n## Cost\nc\n"
        out = markdown.replace_section(text, "Wrap-Up", "new\n### part\n", ORDER, "\n")
        self.assertEqual(out, "## Log\n- mine\n\n## Wrap-Up\nnew\n### part\n\n## Cost\nc\n")
        self.assertEqual(markdown.replace_section(out, "Wrap-Up", "new\n### part", ORDER, "\n"),
                         out)

    def test_replacement_may_not_open_a_new_section(self):
        with self.assertRaises(DtError):
            markdown.replace_section("## Wrap-Up\n", "Wrap-Up", "## Sneaky", ORDER, "\n")

    def test_frontmatter_update_only_adds_tags(self):
        text = "---\n# mine\nmood: good\ntags: [daily, mine]\nplan_done: false\n---\nbody\n"
        out = markdown.update_frontmatter(text, {"tags": ["auth", "daily"], "plan_done": True}, "\n")
        self.assertEqual(markdown.read_frontmatter(out),
                         {"mood": "good", "tags": ["daily", "mine", "auth"], "plan_done": True})
        self.assertIn("# mine", out)
        self.assertTrue(out.endswith("---\nbody\n"))
        self.assertEqual(markdown.update_frontmatter(out, {"plan_done": True}, "\n"), out)

    def test_unreadable_frontmatter_is_left_alone(self):
        with self.assertRaises(DtError):
            markdown.update_frontmatter("---\n: [\n---\n", {"a": 1}, "\n")


class Writing(Sandbox):
    def setUp(self):
        super().setUp()
        self.init(preset="work")
        self.context = self.ctx()

    def today(self) -> str:
        return vault.ensure_note(self.context, "daily").path

    def test_daily_note_from_template(self):
        path = self.today()
        self.assertEqual(path, "Daily/2026/2026-12-21.md")
        text = self.read(path)
        front = markdown.read_frontmatter(text)
        self.assertEqual(front["week"], "2026-W52")
        self.assertEqual(front["date"], "2026-12-21")
        self.assertIn("# Monday, Dec 21 2026\n", text)
        sections = [t for _, level, t in markdown.headings(markdown.split_lines(text)) if level == 2]
        self.assertEqual(sections, list(
            registry.load(self.vault).note_type("daily").sections))
        self.assertFalse(vault.ensure_note(self.context, "daily").changed)

    def test_date_follows_the_vault_time_zone(self):
        self.clock.moment = dt.datetime(2026, 12, 21, 23, 30, tzinfo=dt.timezone.utc)
        self.assertEqual(self.today(), "Daily/2026/2026-12-22.md")

    def test_week_note_uses_the_iso_year(self):
        note = vault.ensure_note(self.context, "weekly", dt.date(2027, 1, 1))
        self.assertEqual(note.path, "Weekly/2026/2026-W53.md")

    def test_crlf_and_bom(self):
        path = self.today()
        crlf = self.read(path).replace("\n", "\r\n")
        self.write(path, "\ufeff" + crlf)
        vault.append_entry(self.context, path, "Log", "- 10:00 x")
        raw = (self.vault / path).read_bytes()
        self.assertFalse(raw.startswith(b"\xef\xbb\xbf"))
        self.assertIn(b"- 10:00 x\r\n", raw)
        self.assertNotIn(b"\n", raw.replace(b"\r\n", b""))

    def test_user_sections_cannot_be_replaced(self):
        path = self.today()
        daily = registry.load(self.vault).note_type("daily")
        with self.assertRaises(DtError) as caught:
            vault.replace_generated(self.context, path, daily, "Log", "gone")
        self.assertEqual(caught.exception.code, "not_generated")
        vault.replace_generated(self.context, path, daily, "Standup", "Yesterday: x")
        self.assertIn("## Standup\nYesterday: x\n\n## Plan", self.read(path))

    def test_an_edit_made_meanwhile_survives(self):
        path = self.today()
        real = fs.atomic_write
        interfered = []

        def someone_else_writes_first(target, data, **options):
            if not interfered:
                interfered.append(1)
                target.write_bytes(target.read_bytes() + b"typed in Obsidian\n")
            return real(target, data, **options)

        with mock.patch.object(fs, "atomic_write", someone_else_writes_first):
            vault.append_entry(self.context, path, "Log", "- 10:00 mine")
        text = self.read(path)
        self.assertIn("typed in Obsidian", text)
        self.assertIn("- 10:00 mine", text)

    def test_non_utf8_file_is_not_touched(self):
        path = self.today()
        (self.vault / path).write_bytes(b"caf\xe9\n")
        with self.assertRaises(DtError):
            vault.append_entry(self.context, path, "Log", "- x")
        self.assertEqual((self.vault / path).read_bytes(), b"caf\xe9\n")

    def test_missing_note_is_not_invented(self):
        with self.assertRaises(DtError):
            vault.append_entry(self.context, "Daily/2026/2020-01-01.md", "Log", "- x")

    def test_conflict_copy_is_reported(self):
        path = self.today()
        self.write("Daily/2026/2026-12-21 (Conflicted copy laptop 202612210900).md", "x")
        written = vault.append_entry(self.context, path, "Log", "- x")
        self.assertEqual(len(written.warnings), 1)
        self.assertEqual(len(vault.conflict_files(self.context)), 1)

    def test_titles_that_differ_only_in_case_do_not_collide(self):
        first = vault.create_note(self.context, "meeting", "Sprint Planning")
        second = vault.create_note(self.context, "meeting", "sprint planning")
        third = vault.create_note(self.context, "meeting", "SPRINT PLANNING", body="notes")
        self.assertEqual(first.path, "Meetings/2026/2026-12-21 Sprint Planning.md")
        self.assertEqual(second.path, "Meetings/2026/2026-12-21 sprint planning 2.md")
        self.assertEqual(third.path, "Meetings/2026/2026-12-21 SPRINT PLANNING 3.md")
        self.assertTrue(self.read(third.path).endswith("## Action Items\n\nnotes\n"))

    def test_existing_folder_spelling_is_reused(self):
        (self.vault / "Notes").rename(self.vault / "notes")
        note = vault.create_note(self.context, "note", "Idea")
        self.assertEqual(note.path, "notes/2026/2026-12-21 Idea.md")
        self.assertNotIn("Notes", os.listdir(self.vault))

    def test_hostile_and_very_long_titles(self):
        note = vault.create_note(self.context, "note", 'CON: "a/b"? ' + "long " * 100)
        self.assertLessEqual(fs.path_length(note.path), fs.MAX_REL_PATH)
        self.assertTrue((self.vault / note.path).is_file())
        with self.assertRaises(DtError):
            vault.create_note(self.context, "note", "   ")

    def test_long_folder_still_respects_the_path_limit(self):
        types = self.read("daily-tracker/note-types.md")
        self.write("daily-tracker/note-types.md",
                   types.replace('"Notes/{yyyy}"', f'"{"deep/" * 30}{{yyyy}}"'))
        note = vault.create_note(self.context, "note", "x" * 80)
        self.assertLessEqual(fs.path_length(note.path), fs.MAX_REL_PATH)

    def test_ten_parallel_writers_lose_nothing(self):
        path = self.today()
        code = (
            "import sys, datetime as d\n"
            "sys.path.insert(0, sys.argv[1])\n"
            "from daily_tracker import ledger, vault\n"
            "from daily_tracker.clock import FixedClock\n"
            "from daily_tracker.ctx import open_ctx\n"
            "ctx = open_ctx(clock=FixedClock(d.datetime.fromisoformat('2026-12-21T15:00+00:00')))\n"
            "for n in range(5):\n"
            "    vault.append_entry(ctx, sys.argv[2], 'Log', f'- writer {sys.argv[3]} line {n}')\n"
            "    ledger.append(ctx, 'capture', {'writer': sys.argv[3], 'line': n})\n"
        )
        running = [subprocess.Popen([sys.executable, "-c", code, str(SRC), path, str(i)],
                                    stderr=subprocess.PIPE) for i in range(10)]
        for process in running:
            _, errors = process.communicate(timeout=120)
            self.assertEqual(process.returncode, 0, errors.decode())
        text = self.read(path)
        for writer in range(10):
            for line in range(5):
                self.assertEqual(text.count(f"- writer {writer} line {line}\n"), 1)
        records, bad = ledger.read(self.context, "capture", "2026-12")
        self.assertEqual((len(records), bad), (50, 0))


class Ledgers(Sandbox):
    def setUp(self):
        super().setUp()
        self.init()
        self.context = self.ctx()

    def test_each_line_names_vault_and_device(self):
        written = ledger.append(self.context, "costs", {"category": "plan", "vault_id": "forged"})
        device = self.context.device.device_id
        self.assertEqual(written.path, f"daily-tracker/ledgers/costs/2026-12/{device}.md")
        records, _ = ledger.read(self.context, "costs", "2026-12")
        self.assertEqual(records[0]["vault_id"], self.context.vault.vault_id)
        self.assertEqual(records[0]["device"], device)
        self.assertEqual(records[0]["ts"], "2026-12-21T16:00:00+01:00")

    def test_devices_write_their_own_files_and_reads_merge_them(self):
        ledger.append(self.context, "costs", {"n": 1})
        self.use_device("second")
        self.init()
        other = self.ctx()
        self.clock.moment += dt.timedelta(minutes=1)
        ledger.append(other, "costs", {"n": 2})
        folder = self.vault / "daily-tracker/ledgers/costs/2026-12"
        self.assertEqual(len(list(folder.iterdir())), 2)
        first = next(folder.iterdir())
        (folder / f"{first.stem} (Conflicted copy x).md").write_bytes(first.read_bytes())
        records, bad = ledger.read(other, "costs", "2026-12")
        self.assertEqual(([r["n"] for r in records], bad), ([1, 2], 0))

    def test_damaged_file_is_extended_not_rewritten(self):
        written = ledger.append(self.context, "costs", {"n": 1})
        self.write(written.path, "kept text\n```jsonl\nnot json\n")
        ledger.append(self.context, "costs", {"n": 2})
        self.assertTrue(self.read(written.path).startswith("kept text\n```jsonl\nnot json\n"))
        records, _ = ledger.read(self.context, "costs", "2026-12")
        self.assertIn(2, [r["n"] for r in records])


if __name__ == "__main__":
    unittest.main()
