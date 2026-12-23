import os
import stat
import subprocess
import sys
import threading
import unittest
from pathlib import Path
from unittest import mock

from support import SRC, Sandbox

from daily_tracker.errors import DtError
from daily_tracker.platform import fs, paths


class SafeNames(unittest.TestCase):
    def test_windows_hostile_titles(self):
        cases = {
            'Fix: <retry> "now"?': "Fix retry now",
            "a/b\\c|d*e": "a b c d e",
            "tabs\tand\nlines": "tabs and lines",
            "bell\x07 and nul\x00": "bell and nul",
            "trailing dots... ": "trailing dots",
            "  .hidden": "hidden",
            "_private": "private",
            "C# tips [draft] ^ref": "C tips draft ref",
            "CON": "CON_",
            "con.notes": "con_.notes",
            "LPT1": "LPT1_",
            "COM¹": "COM¹_",
            "console": "console",
            "": "Untitled",
            "...": "Untitled",
            "???": "Untitled",
        }
        for title, expected in cases.items():
            with self.subTest(title=title):
                self.assertEqual(fs.safe_name(title), expected)

    def test_length_is_capped_in_characters_and_bytes(self):
        self.assertEqual(len(fs.safe_name("x" * 200)), 80)
        emoji = fs.safe_name("\U0001F600" * 200)
        self.assertLessEqual(len(emoji.encode()), fs.MAX_TITLE_BYTES)
        self.assertFalse(fs.safe_name("a" * 79 + " . b").endswith((" ", ".")))

    def test_names_are_normalised(self):
        self.assertEqual(fs.safe_name("Cafe\u0301"), "Caf\u00e9")
        self.assertEqual(fs.fold("CAFE\u0301"), fs.fold("caf\u00e9"))

    def test_relative_paths_cannot_leave_the_vault(self):
        for bad in ("", "/etc/x", "../x", "a/../b", "a//b", "a\\b", "C:/x", ".obsidian/app.json"):
            with self.subTest(path=bad), self.assertRaises(DtError):
                fs.check_relative(bad)
        self.assertEqual(str(fs.check_relative("Daily/2026/x.md")), "Daily/2026/x.md")

    def test_conflict_copies_are_recognised(self):
        for name in ("Plan (Conflicted copy laptop 202612210900).md",
                     "Plan (conflicted copy).md",
                     "Plan (someone's conflicted copy 2026-12-21).md",
                     "Plan.sync-conflict-20261221-090000-ABC1234.md"):
            with self.subTest(name=name):
                self.assertTrue(fs.is_conflict_copy(name))
        self.assertFalse(fs.is_conflict_copy("Plan (draft).md"))

    def test_end_of_line_detection(self):
        self.assertEqual(fs.detect_eol("a\r\nb\r\n"), "\r\n")
        self.assertEqual(fs.detect_eol("a\nb\n"), "\n")
        self.assertEqual(fs.detect_eol(""), "\n")
        self.assertEqual(fs.detect_eol("a\r\nb\nc\n"), "\n")


class Files(Sandbox):
    def test_resolve_case_reuses_existing_spelling(self):
        (self.root / "daily/2026").mkdir(parents=True)
        self.assertEqual(fs.resolve_case(self.root, "Daily/2026/A.md"), "daily/2026/A.md")
        (self.root / "daily/2026/a.MD").write_text("x")
        self.assertEqual(fs.resolve_case(self.root, "Daily/2026/A.md"), "daily/2026/a.MD")
        self.assertTrue(fs.taken(self.root / "daily/2026", "A.md"))

    def test_atomic_write_keeps_permissions_and_leaves_no_temp_file(self):
        target = self.root / "note.md"
        target.write_bytes(b"old")
        os.chmod(target, 0o600)
        fs.atomic_write(target, b"new")
        self.assertEqual(target.read_bytes(), b"new")
        if os.name != "nt":
            self.assertEqual(stat.S_IMODE(target.stat().st_mode), 0o600)
        self.assertEqual([p.name for p in self.root.iterdir() if p.is_file()], ["note.md"])

    def test_failed_write_leaves_the_old_file(self):
        target = self.root / "note.md"
        target.write_bytes(b"old")
        with mock.patch.object(os, "replace", side_effect=OSError("disk")):
            with self.assertRaises(OSError):
                fs.atomic_write(target, b"new")
        self.assertEqual(target.read_bytes(), b"old")
        self.assertEqual([p.name for p in self.root.iterdir() if p.is_file()], ["note.md"])

    def test_briefly_held_file_is_retried(self):
        target = self.root / "note.md"
        target.write_bytes(b"old")
        real, calls = os.replace, []

        def held_twice(source, destination):
            calls.append(1)
            if len(calls) < 3:
                raise PermissionError("held by another program")
            real(source, destination)

        with mock.patch.object(os, "replace", held_twice), mock.patch("time.sleep"):
            fs.atomic_write(target, b"new")
        self.assertEqual(target.read_bytes(), b"new")

    def test_refuses_to_overwrite_an_unexpected_file(self):
        target = self.root / "note.md"
        target.write_bytes(b"theirs")
        with self.assertRaises(fs.Changed):
            fs.atomic_write(target, b"mine", new=True)
        with self.assertRaises(fs.Changed):
            fs.atomic_write(target, b"mine", expect=fs.digest(b"older"))
        self.assertEqual(target.read_bytes(), b"theirs")

    @unittest.skipIf(os.name == "nt", "symlinks need extra rights on Windows")
    def test_symlinked_note_is_written_through(self):
        real = self.root / "real.md"
        real.write_bytes(b"old")
        link = self.root / "link.md"
        link.symlink_to(real)
        fs.atomic_write(link, b"new")
        self.assertTrue(link.is_symlink())
        self.assertEqual(real.read_bytes(), b"new")

    def test_lock_excludes_other_threads(self):
        lock = self.root / "x.lock"
        results = []

        def contender():
            try:
                with fs.locked(lock, timeout=0.2):
                    results.append("got it")
            except DtError as error:
                results.append(error.code)

        with fs.locked(lock):
            with fs.locked(lock):  # re-entrant in the same thread
                pass
            thread = threading.Thread(target=contender)
            thread.start()
            thread.join()
        self.assertEqual(results, ["locked"])

    def test_lock_excludes_other_processes(self):
        lock = self.root / "x.lock"
        code = ("import sys; sys.path.insert(0, sys.argv[1]);"
                "from pathlib import Path; from daily_tracker.platform import fs\n"
                "try:\n    fs.locked(Path(sys.argv[2]), timeout=0.2).__enter__(); print('got it')\n"
                "except Exception as e:\n    print(e.code)")
        with fs.locked(lock):
            run = subprocess.run([sys.executable, "-c", code, str(SRC), str(lock)],
                                 capture_output=True, text=True, timeout=60)
        self.assertEqual(run.stdout.strip(), "locked", run.stderr)


class TestGuard(Sandbox):
    def test_a_long_path_prefix_does_not_put_a_file_outside(self):
        # What Windows resolves a lock file to when it is deleted midway.
        resolve = Path.resolve

        def prefixed(path, *args, **kwargs):
            found = resolve(path, *args, **kwargs)
            return Path("\\\\?\\" + str(found)) if path.name == "vault.lock" else found

        with mock.patch.object(Path, "resolve", prefixed):
            paths.guard(self.root / "vault.lock")
            with self.assertRaises(DtError):
                paths.guard(self.root.parent / "vault.lock")

    def test_nothing_outside_the_sandbox_can_be_written(self):
        outside = self.root.parent / "dt-guard-probe.md"
        with self.assertRaises(DtError) as caught:
            fs.atomic_write(outside, b"x")
        self.assertEqual(caught.exception.code, "outside_test_root")
        self.assertFalse(outside.exists())

    def test_real_config_folder_is_refused(self):
        del os.environ["DT_CONFIG_DIR"]
        # A home outside the sandbox, as yours is. Nothing is made there.
        os.environ["HOME"] = os.environ["USERPROFILE"] = str(self.root.parent / "dt-guard-home")
        with self.assertRaises(DtError):
            paths.config_dir()


if __name__ == "__main__":
    unittest.main()
