"""Tests for scripts/denylist_scan.py. Run: python3 -m unittest discover -s tests"""

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "denylist_scan.py"
TERM = "Zebra-Corp"  # made-up term; this file must not trip the real list


class DenylistScanTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.repo = Path(self.tmp.name) / "repo"
        self.repo.mkdir()
        self.list = Path(self.tmp.name) / "deny.txt"
        self.list.write_text(f"# comment\n\n{TERM}\n")
        self.env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        self.env.pop("PUBLIC_DENYLIST", None)
        self.env.update(
            DT_DENYLIST=str(self.list),
            GIT_CONFIG_GLOBAL=os.devnull,
            GIT_CONFIG_SYSTEM=os.devnull,
            GIT_AUTHOR_NAME="t",
            GIT_AUTHOR_EMAIL="t@example.invalid",
            GIT_COMMITTER_NAME="t",
            GIT_COMMITTER_EMAIL="t@example.invalid",
        )
        self.git("init", "-q", "-b", "main")

    def git(self, *args):
        return subprocess.run(["git", *args], cwd=self.repo, env=self.env,
                              check=True, capture_output=True, text=True).stdout

    def run_scan(self, *args, env=None, stdin=""):
        return subprocess.run([sys.executable, str(SCRIPT), *args], cwd=self.repo,
                              env=env or self.env, input=stdin,
                              capture_output=True, text=True)

    def write(self, name, text):
        (self.repo / name).write_text(text)

    def test_clean_tree_passes(self):
        self.write("a.txt", "nothing here\n")
        self.assertEqual(self.run_scan("--tree").returncode, 0)

    def test_hit_is_case_insensitive_and_never_printed(self):
        self.write("a.txt", "ok\nwork for zebra-corp\n")
        result = self.run_scan("--tree")
        self.assertEqual(result.returncode, 1)
        self.assertIn("a.txt:2:", result.stderr)
        self.assertNotIn("zebra", result.stderr.lower())

    def test_term_in_file_name_is_redacted(self):
        self.write(f"{TERM}.txt", "clean\n")
        result = self.run_scan("--tree")
        self.assertEqual(result.returncode, 1)
        self.assertNotIn("zebra", result.stderr.lower())

    def test_staged_reads_the_index_not_the_working_file(self):
        self.write("a.txt", TERM)
        self.git("add", "a.txt")
        self.write("a.txt", "cleaned but not re-staged")
        self.assertEqual(self.run_scan("--staged").returncode, 1)

    def test_range_catches_a_term_removed_in_a_later_commit(self):
        self.write("a.txt", TERM)
        self.git("add", "a.txt")
        self.git("commit", "-q", "-m", "one")
        self.write("a.txt", "clean")
        self.git("commit", "-q", "-am", "two")
        self.assertEqual(self.run_scan("--range", "HEAD").returncode, 1)

    def test_pre_push_scans_commit_messages(self):
        self.write("a.txt", "clean")
        self.git("add", "a.txt")
        self.git("commit", "-q", "-m", f"fix for {TERM}")
        head = self.git("rev-parse", "HEAD").strip()
        line = f"refs/heads/main {head} refs/heads/main {'0' * 40}\n"
        self.assertEqual(self.run_scan("--pre-push", stdin=line).returncode, 1)

    def test_missing_list_fails_closed(self):
        env = dict(self.env, DT_DENYLIST=str(self.list) + ".missing")
        self.assertEqual(self.run_scan("--tree", env=env).returncode, 2)
        self.assertEqual(self.run_scan("--tree", "--allow-missing", env=env).returncode, 0)


if __name__ == "__main__":
    unittest.main()
