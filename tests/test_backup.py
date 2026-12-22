import json
import os
import shutil
import subprocess
import unittest

from support import Sandbox

from daily_tracker import backup, discovery, markdown
from daily_tracker.errors import DtError


@unittest.skipUnless(shutil.which("git"), "needs git")
class Git(Sandbox):
    def setUp(self):
        super().setUp()
        self.init()

    def git(self, *args: str, cwd=None) -> str:
        identity = ["-c", "user.name=T", "-c", "user.email=t@example.invalid"]
        return subprocess.run(["git", *identity, *args], cwd=cwd or self.vault, check=True,
                              capture_output=True, encoding="utf-8").stdout

    def commits(self, cwd=None) -> int:
        try:
            return int(self.git("rev-list", "--count", "HEAD", cwd=cwd))
        except subprocess.CalledProcessError:
            return 0

    def backup(self, expect: str | None = None) -> dict:
        code, data = self.dt_json("backup")
        if expect:
            self.assertEqual((code, data["error"]["code"]), (1, expect), data)
        else:
            self.assertEqual(code, 0, data)
        return data

    def set_mode(self, mode: str) -> tuple[int, dict]:
        return self.dt_json("settings", "set", "--scope", "device",
                            "--key", "backup.mode", "--value", mode)

    def remote(self) -> str:
        path = self.root / "remote.git"
        self.git("init", "--quiet", "--bare", str(path), cwd=self.root)
        self.git("remote", "add", "origin", str(path))
        return str(path)

    def entry(self) -> dict:
        ctx = self.ctx()
        return markdown.read_frontmatter(self.read(discovery.device_file(ctx.device.device_id)))


class Local(Git):
    def test_commits_only_when_something_changed(self):
        self.assertEqual(self.backup()["committed"], True)
        self.assertEqual(self.backup()["committed"], False)
        self.dt("something new")
        self.assertEqual(self.backup()["committed"], True)
        self.assertEqual(self.commits(), 2)
        self.assertIn("Daily/2026/2026-12-21.md", self.git("ls-files"))
        self.assertEqual(self.git("status", "--porcelain"), "")
        self.assertTrue(self.git("log", "-1", "--format=%s %ae").startswith("backup 2026-12-21"))
        self.assertIn("daily-tracker@localhost", self.git("log", "-1", "--format=%ae"))
        self.assertEqual(self.dt_json("status")[1]["backup"]["last_success"][:10], "2026-12-21")

    def test_your_git_identity_is_used_if_you_have_one(self):
        self.git("config", "user.name", "Sam Sample")
        self.git("config", "user.email", "sam@example.invalid")
        self.backup()
        self.assertEqual(self.git("log", "-1", "--format=%an %ae").strip(),
                         "Sam Sample sam@example.invalid")

    def test_a_missing_repository_is_started(self):
        shutil.rmtree(self.vault / ".git")
        self.assertTrue(self.backup()["committed"])

    def test_mode_none_leaves_git_alone(self):
        shutil.rmtree(self.vault / ".git")
        self.assertEqual(self.set_mode("none")[0], 0)
        self.assertEqual(self.backup()["committed"], False)
        self.assertFalse((self.vault / ".git").exists())

    def test_git_hook_variables_do_not_redirect_the_backup(self):
        other = self.folder("project")
        self.git("init", "--quiet", cwd=other)
        os.environ["GIT_DIR"] = str(other / ".git")
        os.environ["GIT_WORK_TREE"] = str(other)
        self.backup()
        del os.environ["GIT_DIR"], os.environ["GIT_WORK_TREE"]
        self.assertEqual((self.commits(), self.commits(cwd=other)), (1, 0))

    def test_an_unfinished_merge_is_not_committed(self):
        self.backup()
        head = self.git("rev-parse", "HEAD")
        (self.vault / ".git/MERGE_HEAD").write_text(head)
        self.dt("more")
        self.backup("unfinished_git")
        self.assertEqual(self.commits(), 1)
        self.assertIn("merge", self.dt_json("status")[1]["backup"]["last_error"])

    def test_a_detached_head_is_not_committed(self):
        self.backup()
        self.git("checkout", "--quiet", "--detach")
        self.dt("more")
        self.backup("unfinished_git")
        self.assertEqual(self.commits(), 1)


class Remote(Git):
    def setUp(self):
        super().setUp()
        self.assertEqual(self.set_mode("git-remote")[0], 0)

    def test_pushes_and_remembers_the_branch(self):
        remote = self.remote()
        self.assertTrue(self.backup()["pushed"])
        self.dt("more")
        self.assertTrue(self.backup()["pushed"])
        self.assertEqual(self.commits(cwd=remote), 2)

    def test_without_a_remote_the_commit_still_happens(self):
        self.backup("no_remote")
        self.assertEqual(self.commits(), 1)
        self.assertIsNone(backup.last_success(self.ctx()))

    def test_a_rejected_push_changes_nothing_on_the_remote(self):
        remote = self.remote()
        self.backup()
        clone = self.root / "clone"
        self.git("clone", "--quiet", remote, str(clone), cwd=self.root)
        (clone / "theirs.md").write_text("x\n")
        self.git("add", "theirs.md", cwd=clone)
        self.git("commit", "--quiet", "-m", "theirs", cwd=clone)
        self.git("push", "--quiet", cwd=clone)
        before = self.git("rev-parse", "HEAD", cwd=remote)
        self.dt("mine")
        self.backup("push_failed")
        self.assertEqual(self.git("rev-parse", "HEAD", cwd=remote), before)
        self.assertEqual(self.commits(), 2)

    def test_passwords_in_the_address_stay_out_of_the_error(self):
        self.git("remote", "add", "origin",
                 "https://sam:" + "hunter2-hunter2" + "@invalid.invalid/notes.git")
        data = self.backup("push_failed")
        self.assertNotIn("hunter2-hunter2", json.dumps(data))


class OnePusher(Git):
    """Plan §14.2: with Obsidian Sync, only one device may use git-remote."""

    def obsidian_sync(self, on: bool = True):
        self.write(".obsidian/core-plugins.json", json.dumps({"sync": on}))

    def second_device(self):
        self.clock.moment = self.clock.moment.replace(hour=16)
        self.use_device("second")
        self.init()

    def test_a_second_device_is_refused_and_keeps_its_setting(self):
        self.obsidian_sync()
        self.assertEqual(self.set_mode("git-remote")[0], 0)
        self.assertEqual(self.entry()["backup_mode"], "git-remote")
        self.second_device()
        code, data = self.set_mode("git-remote")
        self.assertEqual((code, data["error"]["code"]), (1, "one_remote_device"))
        self.assertEqual(self.ctx().settings()["backup.mode"], "git-local")
        self.assertEqual(self.entry()["backup_mode"], "git-local")

    def test_without_obsidian_sync_there_is_no_limit(self):
        self.obsidian_sync(False)
        self.assertEqual(self.set_mode("git-remote")[0], 0)
        self.second_device()
        self.assertEqual(self.set_mode("git-remote")[0], 0)

    def test_two_claims_made_before_syncing_leave_one_pusher(self):
        self.assertEqual(self.set_mode("git-remote")[0], 0)
        remote = self.remote()
        self.second_device()
        self.assertEqual(self.set_mode("git-remote")[0], 0)  # not yet known to clash
        self.obsidian_sync()
        self.backup("one_remote_device")
        self.assertEqual((self.commits(), self.commits(cwd=remote)), (1, 0))
        checks = {c["name"]: c for c in self.dt_json("doctor")[1]["checks"]}
        self.assertIn("already pushes", checks["backup"]["detail"])
        self.use_device("first")
        self.assertTrue(self.backup()["pushed"])

    def test_switching_away_releases_the_claim(self):
        self.obsidian_sync()
        self.set_mode("git-remote")
        self.assertIsNotNone(self.entry()["git_remote_since"])
        self.assertEqual(self.dt_json("settings", "unset", "--scope", "device",
                                      "--key", "backup.mode")[0], 0)
        self.assertIsNone(self.entry()["git_remote_since"])
        self.second_device()
        self.assertEqual(self.set_mode("git-remote")[0], 0)

    def test_how_obsidian_sync_is_recognised(self):
        for name, content, expected in (
                ("core-plugins.json", '{"sync": true}', True),
                ("core-plugins.json", '{"sync": false}', False),
                ("core-plugins.json", '["file-explorer", "sync"]', True),
                ("core-plugins.json", "not json", False),
                ("sync.json", "{}", True)):
            shutil.rmtree(self.vault / ".obsidian", ignore_errors=True)
            self.write(f".obsidian/{name}", content)
            self.assertEqual(backup.uses_obsidian_sync(self.vault), expected, content)


class NoGit(Sandbox):
    def test_a_missing_git_is_explained(self):
        self.init()
        os.environ["PATH"] = str(self.root)
        with self.assertRaises(DtError) as caught:
            backup.run(self.ctx())
        self.assertEqual(caught.exception.code, "no_git")


if __name__ == "__main__":
    unittest.main()
