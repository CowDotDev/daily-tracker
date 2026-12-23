"""What the release workflow runs, tried here (plan §16.2, §16.3, §16.11)."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
import unittest.mock
from pathlib import Path

import support  # noqa: F401 (skips without the dependencies, and finds src/)

import ruamel.yaml

from daily_tracker import releases, versions

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import check_provenance  # noqa: E402
import release  # noqa: E402

SHA = "0123456789abcdef"


class Planning(unittest.TestCase):
    def plan(self, current, tags, **options):
        found = release.plan(current, tags, sha=SHA, run=options.pop("run", 42), **options)
        return found["channel"], found["version"], found["tag"], found["bumped"]

    def test_edge_builds_before_the_first_stable_release(self):
        self.assertEqual(self.plan("0.1.0", []),
                         ("edge", "0.1.0-dev.42+0123456", "edge-42", False))
        # The first stable one is only ever asked for, even with a newer VERSION.
        self.assertEqual(self.plan("0.2.0", ["edge-1"])[0], "edge")
        self.assertEqual(self.plan("0.1.0", [], event="dispatch"),
                         ("stable", "0.1.0", "v0.1.0", False))

    def test_after_a_release_edge_builds_lead_to_the_next_one(self):
        self.assertEqual(self.plan("0.1.0", ["v0.1.0"])[1], "0.1.1-dev.42+0123456")

    def test_raising_VERSION_releases_it(self):
        self.assertEqual(self.plan("0.2.0", ["v0.1.0", "edge-3"]),
                         ("stable", "0.2.0", "v0.2.0", False))
        # A VERSION below the last release is not a release.
        self.assertEqual(self.plan("0.0.9", ["v0.1.0"])[0], "edge")

    def test_the_button_bumps(self):
        for bump, version in (("patch", "0.1.1"), ("minor", "0.2.0"), ("major", "1.0.0")):
            self.assertEqual(self.plan("0.1.0", ["v0.1.0"], event="dispatch", bump=bump),
                             ("stable", version, f"v{version}", True))
        with self.assertRaises(SystemExit):
            self.plan("0.1.0", ["v0.1.0"], event="dispatch")

    def test_every_planned_version_sorts_after_what_came_before(self):
        order = [self.plan("0.1.0", [], run=1)[1], self.plan("0.1.0", [], run=2)[1], "0.1.0",
                 self.plan("0.1.0", ["v0.1.0"], run=3)[1], "0.1.1"]
        self.assertEqual(sorted(order, key=versions.key), order)

    def test_ten_edge_builds_are_kept(self):
        tags = [f"edge-{n}" for n in (1, 2, 30, 4, 5, 6, 7, 8, 9, 10, 11, 12)] + ["edge", "v1.0.0"]
        self.assertEqual(release.stale_edges(tags, 10), ["edge-2", "edge-1"])


class Settling(unittest.TestCase):
    """When a push releases, and what (the clock only moves when it sleeps)."""

    def settle(self, merges, *, released=(), failed=(), button_at=None):
        clock = [0]

        def head():
            when, sha = max(m for m in merges if m[0] <= clock[0])
            return sha, when

        def sleep(seconds):
            clock[0] += seconds

        sha, why = release.settle(
            900, head=head, released=lambda s: s in released, passed=lambda s: s not in failed,
            button_waiting=lambda: button_at is not None and clock[0] >= button_at,
            now=lambda: clock[0], sleep=sleep)
        return sha, why, clock[0]

    def test_it_waits_for_merging_to_stop_and_takes_the_last(self):
        self.assertEqual(self.settle([(0, "a")]), ("a", "", 900))
        # Each merge starts the wait again; one run releases all three.
        self.assertEqual(self.settle([(0, "a"), (600, "b"), (1200, "c")]), ("c", "", 2100))

    def test_no_release(self):
        for found, why in ((self.settle([(0, "a")], released={"a"}), "already released"),
                           (self.settle([(0, "a")], failed={"a"}), "CI has not passed"),
                           (self.settle([(0, "a")], button_at=120), "the button")):
            self.assertEqual(found[0], "")
            self.assertIn(why, found[1])
        self.assertEqual(found[2], 120)  # it makes way at once, not after the wait

    def test_only_release_tags_count_as_released(self):
        listed = ("aaa\trefs/tags/edge-3\nbbb\trefs/tags/v1.0.0^{}\n"
                  "ccc\trefs/tags/edge\nddd\trefs/tags/mine")
        with unittest.mock.patch.object(release, "_git", return_value=listed):
            self.assertEqual([release._released(s) for s in ("aaa", "bbb", "ccc", "ddd", "eee")],
                             [True, True, False, False, False])


class Changelog(unittest.TestCase):
    TEXT = "# Changelog\n\n## Unreleased\n\n- new\n\n## 0.1.0 - 2026-01-01\n\n- first\n"

    def test_notes(self):
        self.assertEqual(release.notes(self.TEXT, "0.1.0"), "- first")
        self.assertEqual(release.notes(self.TEXT, "0.2.0"), "- new")
        self.assertEqual(release.notes(self.TEXT, "0.1.1-dev.3+abc"), "- new")

    def test_a_release_closes_the_section(self):
        text = release.released_changelog(self.TEXT, "0.2.0", "2026-02-02")
        self.assertEqual(release.section(text, "0.2.0"), "- new")
        self.assertEqual(release.entries(release.section(text, "Unreleased")), [])

    def test_only_what_changed_since_the_release_before(self):
        app, cli = "### Application Changes", "### CLI Changes"
        before = f"## Unreleased\n\n{app}\n\n- old\n\n{cli}\n\n- `dt old`\n"
        now = (f"## Unreleased\n\n{app}\n\n- old\n- new,\n  wrapped\n\n"
               f"{cli}\n\n- `dt old`\n")
        self.assertEqual(release.notes(now, "0.1.0-dev.2+abc", before),
                         f"{app}\n\n- new,\n  wrapped")
        self.assertEqual(release.notes(before, "0.1.0-dev.2+abc", before), "No notable changes.")
        self.assertEqual(release.notes(now, "0.1.0"),
                         f"{app}\n\n- old\n- new,\n  wrapped\n\n{cli}\n\n- `dt old`")

    def test_the_changelog_is_grouped_with_the_application_first(self):
        text = (ROOT / "CHANGELOG.md").read_text("utf-8")
        found = release.section(text, "Unreleased")
        groups = [line for line in found.splitlines() if line.startswith("### ")]
        self.assertEqual(groups, ["### Application Changes", "### CLI Changes"])
        self.assertTrue(all(group for group, _ in release.entries(found)))


@unittest.skipUnless(shutil.which("git"), "needs git")
class Previous(unittest.TestCase):
    """Which earlier release the notes are compared with, in a throwaway repository."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.repo = Path(folder.name)
        self.git("init", "-q")
        patched = unittest.mock.patch.object(release, "ROOT", self.repo)
        patched.start()
        self.addCleanup(patched.stop)

    def git(self, *args: str) -> None:
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid",
                        "-c", "commit.gpgsign=false", "-c", "tag.gpgsign=false",
                        "-c", "core.hooksPath=none", *args],
                       cwd=self.repo, check=True, capture_output=True)

    def commit(self, text: str, *tags: str) -> None:
        (self.repo / "CHANGELOG.md").write_text(text, "utf-8")
        self.git("add", "CHANGELOG.md")
        self.git("commit", "-q", "-m", text)
        for tag in tags:
            self.git("tag", tag)

    def test_edge_follows_the_nearest_release_and_stable_the_last_stable(self):
        self.assertEqual((self.commit("- a", "edge-1"), release.previous_changelog(
            "0.1.0-dev.1+abc"))[1], "")
        self.commit("- b", "v0.1.0", "edge")
        self.commit("- c", "edge-9")
        self.commit("- d", "edge-10")
        self.assertEqual(release.previous_changelog("0.1.1-dev.10+abc"), "- c")
        self.assertEqual(release.previous_changelog("0.2.0"), "- b")
        self.assertEqual(release.previous_changelog("0.1.0"), "")


class Files(unittest.TestCase):
    """A release put together from stand-in binaries, read back by the updater's code."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.dist = Path(folder.name) / "dist"
        self.binaries = Path(folder.name) / "bin"
        self.binaries.mkdir()
        self.dist.mkdir()
        for name in ("daily-tracker-app", "daily-tracker-app.exe", "launcher.exe",
                     "launcher-w.exe"):
            (self.binaries / name).write_bytes(b"program")
        self.notices = Path(folder.name) / release.NOTICES
        self.notices.write_text("notices", encoding="utf-8")

    def build(self, version: str, channel: str) -> dict:
        (self.dist / f"daily_tracker-{version.split('-')[0]}-py3-none-any.whl").write_bytes(b"w")
        (self.dist / "constraints.txt").write_text("typer==1\n")
        for system in release.ARCH:
            release.package(system, self.binaries, self.dist, version,
                            notices=self.notices, sign=False)
        release.manifest(self.dist, version=version, channel=channel, repo="someone/x")
        return releases.parse_manifest((self.dist / "manifest.json").read_bytes())

    def test_the_updater_can_read_it(self):
        found = self.build("0.2.0-dev.7+abc", "edge")
        self.assertEqual((found["tag"], found["api_version"]), ("edge-7", release.api_version()))
        self.assertEqual(sorted(found["artifacts"]),
                         ["app-linux-x86_64", "app-macos-aarch64", "app-windows-x86_64",
                          "constraints", "wheel"])
        for artifact in found["artifacts"].values():
            self.assertNotIn("+", artifact["name"])
            self.assertEqual(release.sha256(self.dist / artifact["name"]), artifact["sha256"])

    def test_every_archive_carries_the_licences(self):
        import tarfile
        import zipfile

        self.build("0.2.0", "stable")
        for path in self.dist.glob("daily-tracker-*"):
            if path.suffix == ".zip":
                names = zipfile.ZipFile(path).namelist()
                self.assertIn("launcher-w.exe", names)
            else:
                names = [Path(n).name for n in tarfile.open(path).getnames()]
            self.assertIn(release.NOTICES, names, path.name)
            self.assertIn("LICENSE", names, path.name)

    def test_a_release_without_every_system_is_refused(self):
        (self.dist / "daily_tracker-0.2.0-py3-none-any.whl").write_bytes(b"w")
        with self.assertRaises(SystemExit):
            release.manifest(self.dist, version="0.2.0", channel="stable", repo="someone/x")

    def test_installers_and_checksums(self):
        self.build("0.2.0", "stable")
        release.installers(self.dist, repo="someone/x", tag="v0.2.0", channel="stable")
        release.checksums(self.dist)
        script = (self.dist / "install.sh").read_text("utf-8")
        wheel = next(self.dist.glob("*.whl"))
        self.assertIn(release.sha256(wheel), script)
        self.assertIsNone(re.search(r"@[A-Z][A-Z0-9_]+@", script))
        self.assertIn(f"{release.sha256(wheel)}  {wheel.name}",
                      (self.dist / "SHA256SUMS").read_text("utf-8"))
        if shutil.which("sh") and os.name == "posix":
            subprocess.run(["sh", "-n", str(self.dist / "install.sh")], check=True)
        with self.assertRaises(SystemExit):
            release.installers(self.dist, repo="a b/$(x)", tag="v0.2.0", channel="stable")


class Provenance(unittest.TestCase):
    def test_a_fixture_needs_to_say_where_it_is_from(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "tests/fixtures/a").mkdir(parents=True)
            (root / "tests/fixtures/a/session.jsonl").write_text("{}\n")
            paths = ["tests/fixtures/a/session.jsonl", "tests/test_x.py"]
            self.assertEqual(len(check_provenance.problems(root, paths)), 1)
            note = root / "tests/fixtures/a/session.jsonl.provenance"
            note.write_text("borrowed\n")
            self.assertEqual(len(check_provenance.problems(root, paths)), 1)
            note.write_text("synthetic\n2026-01-01\n")
            self.assertEqual(check_provenance.problems(root, paths), [])


class Notices(unittest.TestCase):
    def test_licences_and_what_rune_bundles_are_carried(self):
        import third_party_notices

        with tempfile.TemporaryDirectory() as folder:
            repo = Path(folder)
            crate = repo / "crates/a"
            crate.mkdir(parents=True)
            (crate / "Cargo.toml").write_text("")
            (repo / "LICENSE").write_text("the MIT text")
            (repo / "THIRD_PARTY_NOTICES.md").write_text("fonts and cursors")
            text = third_party_notices.collect({"workspace_members": ["ours"], "packages": [
                {"id": "a", "name": "a", "version": "1.0.0", "license": "MIT",
                 "manifest_path": str(crate / "Cargo.toml")},
                {"id": "ours", "name": "ours", "version": "1", "license": "MIT",
                 "manifest_path": str(crate / "Cargo.toml")}]})
        for wanted in ("a 1.0.0: MIT", "the MIT text", "fonts and cursors", "Inter font"):
            self.assertIn(wanted, text)
        self.assertNotIn("ours 1", text)


class Workflows(unittest.TestCase):
    """The guardrails of §16.11.5 that can be read off the files."""

    def load(self, path: Path) -> dict:
        return ruamel.yaml.YAML(typ="safe").load(path.read_text("utf-8"))

    def test_permissions_pins_and_triggers(self):
        for path in (ROOT / ".github/workflows").glob("*.yml"):
            flow = self.load(path)
            self.assertEqual(flow["permissions"], {}, path.name)
            self.assertNotIn("pull_request_target", flow[True] if True in flow else flow["on"])
            for name, job in flow["jobs"].items():
                self.assertIn("permissions", job, f"{path.name}: {name}")
                self.assertNotIn("self-hosted", str(job["runs-on"]))
                for step in job["steps"]:
                    if "uses" in step:
                        self.assertRegex(step["uses"], r"^[\w./-]+@[0-9a-f]{40}$",
                                         f"{path.name}: {name}")
                    # Event text never goes straight into a shell.
                    self.assertNotRegex(step.get("run", ""), r"\$\{\{\s*(github\.event|inputs)")

    def test_releases_only_from_the_protected_environment(self):
        flow = self.load(ROOT / ".github/workflows/release.yml")
        for name, job in flow["jobs"].items():
            if "write" in job["permissions"].values():
                self.assertEqual(job.get("environment"), "release", name)
        self.assertEqual(flow["jobs"]["publish"]["permissions"]["id-token"], "write")


if __name__ == "__main__":
    unittest.main()
