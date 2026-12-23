"""`VERSION` is the one place a version is written (plan §16.2)."""

from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FILES = ("VERSION", "pyproject.toml", "Cargo.toml", "Cargo.lock", "uv.lock",
         "src/daily_tracker/__init__.py", "scripts/sync_version.py")


class SyncVersion(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.copy = Path(folder.name)
        for name in FILES:
            (self.copy / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(ROOT / name, self.copy / name)

    def run_script(self, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run([sys.executable, str(self.copy / "scripts/sync_version.py"), *args],
                              capture_output=True, text=True)

    def test_the_repository_agrees_with_itself(self):
        done = self.run_script("--check")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)

    def test_a_new_version_reaches_every_file(self):
        self.assertEqual(self.run_script("--set", "7.8.9").returncode, 0)
        self.assertEqual(self.run_script("--check").returncode, 0)
        for name in FILES[:-1]:
            self.assertIn("7.8.9", (self.copy / name).read_text(), name)

    def test_an_edge_build_is_stamped_without_changing_VERSION(self):
        before = (self.copy / "VERSION").read_text()
        self.assertEqual(self.run_script("--set", "0.1.1-dev.42+abc1234").returncode, 0)
        self.assertEqual((self.copy / "VERSION").read_text(), before)
        self.assertIn('version = "0.1.1.dev42"', (self.copy / "pyproject.toml").read_text())
        self.assertIn('version = "0.1.1-dev.42+abc1234"', (self.copy / "Cargo.toml").read_text())

    def test_windows_line_endings_are_read_and_kept(self):
        for name in FILES[:-1]:
            path = self.copy / name
            path.write_bytes(path.read_bytes().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n"))
        self.assertEqual(self.run_script("--check").returncode, 0)
        self.assertEqual(self.run_script("--set", "7.8.9").returncode, 0)
        for name in FILES[1:-1]:
            data = (self.copy / name).read_bytes()
            self.assertIn(b"7.8.9", data, name)
            self.assertEqual(data.count(b"\r\n"), data.count(b"\n"), name)

    def test_a_file_left_behind_is_reported(self):
        (self.copy / "VERSION").write_text("9.9.9\n")
        done = self.run_script("--check")
        self.assertEqual(done.returncode, 1)
        self.assertIn("pyproject.toml", done.stdout + done.stderr)


if __name__ == "__main__":
    unittest.main()
