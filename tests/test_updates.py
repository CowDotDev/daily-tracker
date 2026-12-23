"""Updates against a stand-in for GitHub Releases (plan §16.10).

The server is on this machine; the home, data and config folders are a temporary
folder, and the app and uv are stand-ins.
"""

from __future__ import annotations

import datetime as dt
import json
import os
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

from support import Sandbox

import fake_releases
from fake_releases import REPO

from daily_tracker import attest, devmode, discovery, migrate, releases, update_state, updates, versions
from daily_tracker.errors import DtError
from daily_tracker.platform import fs, ipc, layout, processes, scheduler


class Versions(unittest.TestCase):
    def test_order(self):
        order = ["0.1.0", "0.1.1-dev.1+abc", "0.1.1.dev2", "0.1.1-dev.10", "0.1.1", "0.2.0"]
        self.assertEqual(sorted(order, key=versions.key), order)
        self.assertFalse(versions.newer("1.0.0+b", "1.0.0+a"))
        for bad in ("", "1.0", "1.0.0rc1", "v1.0.0", "../1.0.0"):
            with self.assertRaises(ValueError):
                versions.key(bad)


class Updating(Sandbox):
    """A device with 0.1.0 installed by the installer."""

    def setUp(self):
        super().setUp()
        home = self.root / "home"
        os.environ.update({"HOME": str(home), "USERPROFILE": str(home),
                           "LOCALAPPDATA": str(home / "local"), "APPDATA": str(home / "roaming"),
                           "XDG_DATA_HOME": str(home / "share"),
                           "XDG_CONFIG_HOME": str(home / "config"),
                           "XDG_BIN_HOME": str(home / "bin")})
        self.server = fake_releases.Server()
        self.addCleanup(self.server.close)
        os.environ["DT_UPDATE_BASE_URL"] = self.server.url
        self.programs = fake_releases.Programs()
        self.app = fake_releases.App()
        self.patch(processes, "run", self.programs.run)
        self.patch(processes, "detach", self.app.start)
        self.patch(ipc, "send", self.app.send)
        self.patch(attest, "verify", fake_releases.fake_attest)
        self.patch(layout, "find_uv", lambda: "uv")
        self.patch(updates, "_QUIT_WAIT", 0.3)
        self.patch(updates, "_START_WAIT", 0.5)
        if layout.windows():
            from daily_tracker.platform import app_install

            self.patch(app_install, "register", lambda dt_path, login: [])
            self.patch(app_install, "refresh_entries", lambda: None)
        elif layout.mac():
            from daily_tracker.platform import app_install

            # Only app_install's: the developer-mode tests run a real git.
            self.patch(app_install, "subprocess",
                       mock.Mock(run=mock.Mock(return_value=mock.Mock(returncode=0))))
        self.moment = dt.datetime(2026, 12, 21, 12, 0).astimezone()
        self.patch(update_state, "now", lambda: self.moment)

    def patch(self, target, name, value):
        patcher = mock.patch.object(target, name, value)
        patcher.start()
        self.addCleanup(patcher.stop)

    def installed(self, version: str = "0.1.0", **release) -> None:
        self.server.publish(version, **release)
        updates.bootstrap(REPO, release.get("channel", "stable"))
        self.app.start([str(layout.stable_app_binary())])
        self.app.started.clear()

    def in_use(self) -> tuple[str, str]:
        """The versions behind the stable dt and app paths."""
        if layout.windows():
            folder = Path((layout.bin_dir() / "current.txt").read_text())
            return tuple(json.loads(p.read_bytes())["version"]
                         for p in (layout.core_dt(folder), layout.app_binary(folder)))
        return tuple(json.loads(p.read_bytes())["version"]
                     for p in (layout.stable_dt(), layout.stable_app_binary()))

    def kept(self) -> list[str]:
        return sorted(f.name for f in layout.versions_dir().iterdir())

    def fails(self, code: str, call, *args, **kwargs) -> DtError:
        with self.assertRaises(DtError) as caught:
            call(*args, **kwargs)
        self.assertEqual(caught.exception.code, code, caught.exception.message)
        return caught.exception


class Checking(Updating):
    def test_newer_same_and_older(self):
        self.installed("0.2.0")
        self.assertEqual(updates.check()["result"], "current")
        self.server.publish("0.1.9")
        found = updates.check()
        self.assertEqual((found["result"], found["offer"], found["available"]),
                         ("current", False, None))
        self.server.publish("0.3.0")
        found = updates.check()
        self.assertEqual((found["result"], found["offer"], found["available"]["version"]),
                         ("available", True, "0.3.0"))
        self.assertEqual(found["available"]["notes"], "- Changes in 0.3.0")
        self.assertEqual(found["summary"], "Checked today 12:00 · 0.3.0 available")

    def test_checks_are_anonymous_and_cheap(self):
        self.installed()
        updates.check()
        updates.check()
        asked = self.server.asked("latest/download/manifest.json")
        self.assertNotIn("Authorization", asked[-1])
        self.assertIn("If-None-Match", asked[-1])  # answered with 304 and the kept copy

    def test_each_channel_has_its_own_address(self):
        self.installed()
        self.server.publish("0.1.1-dev.7+abc", channel="edge")
        self.assertEqual(updates.check()["result"], "current")
        found = updates.check(channel="edge")
        self.assertEqual(found["available"]["version"], "0.1.1-dev.7+abc")
        self.assertTrue(self.server.asked("download/edge/manifest.json"))

    def test_edge_is_left_for_stable_only_by_a_newer_release(self):
        self.installed("0.1.1-dev.7", channel="edge")
        self.server.publish("0.1.0")
        self.assertEqual(updates.check(channel="stable")["result"], "current")

    def test_offline_keeps_the_last_good_check(self):
        self.installed()
        updates.check()
        self.moment += dt.timedelta(days=1)
        self.server.close()
        found = updates.check()
        self.assertEqual(found["result"], "offline")
        self.assertEqual(found["summary"], "Couldn't check. Last check yesterday 12:00")

    def test_rate_limiting_backs_off(self):
        self.installed()
        self.server.status = 429
        self.assertEqual(updates.check()["result"], "offline")
        asked = len(self.server.requests)
        updates.check()
        self.assertEqual(len(self.server.requests), asked)  # told to wait an hour
        updates.check(force=True)
        self.assertGreater(len(self.server.requests), asked)
        self.server.status = None
        self.moment += dt.timedelta(hours=5)
        self.assertEqual(updates.check()["result"], "current")

    def test_a_signed_in_gh_is_asked_when_rate_limited(self):
        self.installed()
        self.server.publish("0.2.0")
        manifest = self.server.files[f"/{REPO}/releases/latest/download/manifest.json"]
        self.server.status = 429
        with mock.patch.object(releases, "gh_manifest", lambda repo, channel: manifest):
            self.assertEqual(updates.check()["available"]["version"], "0.2.0")

    def test_gh_is_given_only_the_repository_and_channel(self):
        ran = []

        def run(command, **options):
            ran.append(command[1:])
            return subprocess.CompletedProcess(command, 0, b"{}", b"")

        with mock.patch.dict(os.environ), mock.patch.object(releases.shutil, "which", lambda n: "gh"), \
                mock.patch.object(releases.subprocess, "run", run):
            os.environ.pop("DT_TEST_ROOT", None)
            self.assertEqual(releases.gh_manifest(REPO, "edge"), b"{}")
        self.assertEqual(ran, [["release", "download", "edge", "--repo", REPO, "--pattern",
                                "manifest.json", "--output", "-"]])

    def test_no_repository_and_no_release(self):
        self.assertEqual(updates.check()["result"], "not_configured")
        update_state.set_device("updates.repo", REPO)
        found = updates.check()
        self.assertEqual((found["result"], found["summary"]),
                         ("current", "Checked today 12:00 · no release yet"))

    def test_a_manifest_that_makes_no_sense_is_refused(self):
        self.installed()
        self.server.publish("0.2.0", tag="../../elsewhere")
        found = updates.check()
        self.assertEqual(found["result"], "error")
        self.assertFalse(found["offer"])

    def test_a_release_without_a_build_for_this_system_is_not_offered(self):
        self.installed()
        manifest = self.server.publish("0.2.0")
        del manifest["artifacts"][f"app-{updates.platform_key()}"]
        self.server.files[f"/{REPO}/releases/latest/download/manifest.json"] = \
            json.dumps(manifest).encode()
        found = updates.check()
        self.assertFalse(found["offer"])
        self.assertIn("no build for this system", found["available"]["blocked"])
        self.fails("blocked", updates.apply)

    def test_skip_and_tomorrow(self):
        self.installed()
        self.server.publish("0.2.0")
        updates.check()
        updates.snooze()
        self.assertFalse(updates.status()["offer"])
        self.moment += dt.timedelta(hours=25)
        self.assertTrue(updates.status()["offer"])
        updates.skip()
        found = updates.check()
        self.assertEqual((found["offer"], found["available"]["version"]), (False, "0.2.0"))
        self.assertIn("0.2.0 skipped", found["summary"])
        self.server.publish("0.3.0")
        self.assertTrue(updates.check()["offer"])

    def test_a_renamed_repository_is_followed_once_and_remembered(self):
        self.installed()
        self.server.publish("0.2.0", repo_moved_to="someone/renamed")
        self.server.publish("0.2.0", repo="someone/renamed")
        found = updates.check()
        self.assertEqual((found["repo"], found["offer"]), ("someone/renamed", True))
        self.assertEqual(update_state.device_settings()["repo"], "someone/renamed")

    def test_a_move_is_believed_only_with_an_attestation(self):
        self.installed()
        self.server.publish("0.2.0", repo_moved_to="attacker/fork", attested=False)
        found = updates.check()
        self.assertEqual(found["result"], "error")
        self.assertEqual(update_state.device_settings()["repo"], REPO)


class Applying(Updating):
    def test_side_by_side_then_switch_and_restart(self):
        self.installed()
        self.server.publish("0.2.0")
        said = []
        done = updates.apply(say=said.append)
        self.assertEqual((done["from"], done["to"]), ("0.1.0", "0.2.0"))
        self.assertEqual(self.in_use(), ("0.2.0", "0.2.0"))
        self.assertEqual(self.kept(), ["0.1.0", "0.2.0"])
        self.assertEqual(self.app.started, ["0.2.0"])
        self.assertEqual(said, ["Downloading", "Checking", "Installing", "Restarting"])
        found = updates.status()
        self.assertEqual((found["version"], found["previous"], found["offer"], found["running"]),
                         ("0.2.0", "0.1.0", False, False))
        self.assertEqual((found["notice"]["kind"], found["notice"]["version"]),
                         ("updated", "0.2.0"))
        # The fallback job is rewritten only if it has to be, by the new dt.
        self.assertTrue(any(c[1:] == ["schedule", "install", "--if-changed"]
                            for c in self.programs.ran))

    def test_the_tool_environment_is_inside_the_version(self):
        self.installed()
        installs = [e for c, e in zip(self.programs.ran, self.programs.environments)
                    if "tool" in c]
        self.assertEqual(Path(installs[0]["UV_TOOL_DIR"]),
                         layout.version_dir("0.1.0") / "core" / "tools")
        self.assertIn("--constraints", next(c for c in self.programs.ran if "tool" in c))

    def test_current_and_two_before_it_are_kept(self):
        self.installed()
        for version in ("0.2.0", "0.3.0", "0.4.0"):
            self.server.publish(version)
            updates.apply()
        self.assertEqual(self.kept(), ["0.2.0", "0.3.0", "0.4.0"])

    def test_an_app_that_is_not_running_is_not_started(self):
        self.installed()
        self.app.running = None
        self.server.publish("0.2.0")
        updates.apply()
        self.assertEqual((self.app.started, self.in_use()), ([], ("0.2.0", "0.2.0")))

    def test_it_waits_while_the_app_holds_something(self):
        self.installed()
        self.server.publish("0.2.0")
        self.app.busy = ["a check-in card is open"]
        said = []
        updates.apply(say=said.append)
        self.assertEqual(said[0], "Waiting: a check-in card is open")

    def test_nothing_newer(self):
        self.installed()
        self.fails("up_to_date", updates.apply)

    def test_a_wrong_checksum_is_refused(self):
        self.installed()
        manifest = self.server.publish("0.2.0")
        name = manifest["artifacts"]["wheel"]["name"]
        self.server.files[f"/{REPO}/releases/download/v0.2.0/{name}"] = \
            b"x" * manifest["artifacts"]["wheel"]["size"]
        self.fails("bad_checksum", updates.apply)
        self.refused_and_unchanged("0.2.0 couldn't be verified, so it wasn't installed.")

    def refused_and_unchanged(self, message: str) -> None:
        self.assertEqual(self.in_use(), ("0.1.0", "0.1.0"))
        self.assertEqual(self.kept(), ["0.1.0"])
        self.assertEqual(self.app.started, [])
        self.assertIsNotNone(self.app.running)
        noted = updates.status()["notice"]
        self.assertEqual((noted["kind"], noted["message"]), ("failed", message))

    def test_an_unattested_release_is_refused(self):
        self.installed()
        self.server.publish("0.2.0", attested=False)
        self.fails("not_attested", updates.apply)
        self.refused_and_unchanged("0.2.0 couldn't be verified, so it wasn't installed.")

    def test_attestation_can_be_turned_off_on_a_device(self):
        self.installed()
        self.server.publish("0.2.0", attested=False)
        update_state.set_device("updates.require_attestation", False)
        updates.apply()
        self.assertEqual(self.in_use(), ("0.2.0", "0.2.0"))

    def test_a_longer_download_than_announced_stops(self):
        self.installed()
        manifest = self.server.publish("0.2.0")
        self.server.publish("0.2.0", corrupt=manifest["artifacts"]["wheel"]["name"])
        self.fails("bad_download", updates.apply)
        self.assertEqual(self.in_use(), ("0.1.0", "0.1.0"))

    def test_cancel_during_the_download(self):
        self.installed()
        self.server.publish("0.2.0")
        with mock.patch.object(updates.Progress, "cancelled", lambda progress:
                               progress.data["step"] == "downloading"):
            self.fails("cancelled", updates.apply)
        self.assertEqual((self.in_use(), self.kept()), (("0.1.0", "0.1.0"), ["0.1.0"]))
        self.assertIsNone(updates.status()["notice"])

    def test_one_update_at_a_time(self):
        self.installed()
        with updates.exclusive():
            self.assertTrue(updates.running())
            self.fails("busy", updates.apply)
        self.assertFalse(updates.running())


class BadReleases(Updating):
    def rolled_back(self, why: str, **release) -> None:
        self.installed()
        self.server.publish("0.2.0", **release)
        self.fails("unhealthy", updates.apply)
        self.assertEqual(self.in_use(), ("0.1.0", "0.1.0"))
        self.assertEqual(self.kept()[0], "0.1.0")
        self.assertIsNotNone(self.app.running)
        self.assertEqual(self.app.running["version"], "0.1.0")
        found = updates.status()
        self.assertEqual(found["notice"]["kind"], "rolled_back")
        self.assertEqual(found["notice"]["message"], f"0.2.0 didn't pass its health check: {why}.")
        self.assertFalse(updates.check()["offer"])  # auto mode does not try it again

    def test_dt_that_does_not_start(self):
        self.rolled_back("dt doesn't start", core={"healthy": False})

    def test_app_that_does_not_start(self):
        self.rolled_back("the app doesn't start", app={"starts": False})

    def test_app_and_dt_of_different_api_versions(self):
        self.rolled_back("the app and dt couldn't connect", app={"api": ipc.API_VERSION + 1})

    def test_app_that_starts_and_never_answers(self):
        self.rolled_back("the app didn't start", app={"starts_running": False})

    def test_app_that_cannot_talk_to_its_dt(self):
        self.rolled_back("the app and dt couldn't connect", app={"dt_ok": False})

    def test_an_app_that_will_not_close_is_not_switched_under(self):
        self.installed()
        self.server.publish("0.2.0")
        self.app.stays = True
        self.fails("app_stays", updates.apply)
        self.assertEqual(self.in_use(), ("0.1.0", "0.1.0"))


class RollingBack(Updating):
    def test_back_without_downloading(self):
        self.installed()
        self.server.publish("0.2.0")
        updates.apply()
        self.server.requests.clear()
        done = updates.rollback()
        self.assertEqual((done["from"], done["to"]), ("0.2.0", "0.1.0"))
        self.assertEqual(self.in_use(), ("0.1.0", "0.1.0"))
        self.assertEqual(self.app.started[-1], "0.1.0")
        self.assertEqual(self.server.requests, [])
        self.assertIsNone(updates.status()["previous"])
        self.assertFalse(updates.check()["offer"])  # the one just left is skipped

    def test_nothing_to_go_back_to(self):
        self.installed()
        self.fails("nothing_to_roll_back", updates.rollback)

    def test_not_past_a_vault_upgrade(self):
        self.init()
        self.installed()
        self.server.publish("0.2.0", requires_migration=True, max_vault_schema=2,
                            min_vault_schema=2)
        offered = updates.check()["available"]
        self.assertEqual((offered["requires_migration"], offered["blocked"]), (True, None))
        updates.apply()
        self.assertTrue(self.programs.dt_calls("backup"))
        self.assertTrue(self.programs.dt_calls("migrate"))
        self.set_schema_version(2)  # what the new dt's migrate would have written
        found = updates.status()
        self.assertIn("Your vault has been upgraded since", found["rollback_blocked"])
        self.fails("blocked", updates.rollback)


class Installing(Updating):
    def test_the_first_install_sets_up_the_stable_paths_and_the_entries(self):
        self.server.publish("0.1.0")
        done = updates.bootstrap(REPO, "stable")
        self.assertEqual((done["version"], self.in_use()), ("0.1.0", ("0.1.0", "0.1.0")))
        conf = update_state.device_settings()
        self.assertEqual((conf["repo"], conf["channel"], conf["source"]),
                         (REPO, "stable", "release"))
        if layout.windows() or layout.mac():
            return
        entry = Path(os.environ["XDG_DATA_HOME"]) / "applications/dev.dailytracker.app.desktop"
        self.assertIn(f'--dt "{layout.stable_dt()}"', entry.read_text())

    @unittest.skipIf(os.name == "nt", "symlinks")
    def test_another_program_called_dt_is_not_taken_over(self):
        theirs = layout.stable_dt()
        theirs.parent.mkdir(parents=True)
        theirs.write_text("someone else's")
        self.server.publish("0.1.0")
        self.fails("in_the_way", updates.bootstrap, REPO, "stable")
        self.assertEqual(theirs.read_text(), "someone else's")
        self.assertEqual(self.server.requests, [])

    def scheduled(self) -> bool:
        return any(c[1:] == ["schedule", "install"] for c in self.programs.ran)

    def test_the_fallback_job_is_installed_once_there_is_a_vault(self):
        self.server.publish("0.1.0")
        updates.bootstrap(REPO, "stable")
        self.assertFalse(self.scheduled())  # `dt init` will do it
        self.init()
        done = updates.bootstrap(REPO, "stable")
        self.assertTrue(self.scheduled())
        self.assertEqual(done["warnings"], [])

    def test_the_installed_app_is_started_once(self):
        self.fails("no_app", processes.open_app)
        self.server.publish("0.1.0")
        updates.bootstrap(REPO, "stable")
        os.environ["WAYLAND_DISPLAY"] = "wayland-1"
        self.assertTrue(processes.open_app())
        self.assertFalse(processes.open_app())
        self.assertEqual(self.app.started, ["0.1.0"])

    @unittest.skipUnless(sys.platform.startswith("linux"), "only Linux can lack a desktop")
    def test_the_app_is_not_started_without_a_desktop(self):
        self.server.publish("0.1.0")
        updates.bootstrap(REPO, "stable")
        for name in ("DISPLAY", "WAYLAND_DISPLAY"):
            os.environ.pop(name, None)
        self.fails("no_desktop", processes.open_app)
        self.assertEqual(self.app.started, [])

    def test_no_release_yet(self):
        self.fails("no_release", updates.bootstrap, REPO, "stable")

    def test_scheduler_and_entries_use_the_stable_dt(self):
        with mock.patch.object(layout, "managed", lambda: True):
            command = scheduler.command()
        self.assertEqual(command[1:], ["due", "--headless"])
        self.assertEqual(Path(command[0]).parent, layout.bin_dir())


class Attestation(Sandbox):
    """The real verifier's refusals; accepting a real one needs a published release."""

    def setUp(self):
        super().setUp()
        self.file = self.root / "artifact"
        self.file.write_bytes(b"x")
        self.bundle = self.root / "bundle.json"
        hidden = mock.patch.object(attest.shutil, "which", lambda name: None)
        hidden.start()
        self.addCleanup(hidden.stop)

    def refused(self) -> str:
        with self.assertRaises(attest.Refused) as caught:
            attest.verify([self.file], self.bundle, REPO)
        return caught.exception.message

    def test_no_bundle(self):
        self.assertIn("no attestation", self.refused())

    def test_a_bundle_that_is_not_one(self):
        self.bundle.write_text('{"mediaType": "nonsense"}')
        self.assertIn("unreadable", self.refused())

    def test_the_statement_has_to_name_every_file(self):
        import hashlib

        from sigstore.models import Bundle
        from sigstore.verify import Verifier

        self.bundle.write_text("{}")
        other = self.root / "other"
        other.write_bytes(b"y")
        statement = json.dumps({"subject": [
            {"name": "artifact", "digest": {"sha256": hashlib.sha256(b"x").hexdigest()}}]}).encode()
        rules = []

        class Stand:
            def verify_dsse(self, bundle, rule):
                rules.append(rule)
                return "application/vnd.in-toto+json", statement

        with mock.patch.object(Bundle, "from_json", lambda raw: object()), \
                mock.patch.object(Verifier, "production", lambda: Stand()):
            attest.verify([self.file], self.bundle, REPO)
            with self.assertRaises(attest.Refused) as caught:
                attest.verify([self.file, other], self.bundle, REPO)
        self.assertIn("does not cover other", caught.exception.message)
        self.assertEqual(attest.signer(REPO),
                         "https://github.com/someone/daily-tracker/"
                         ".github/workflows/release.yml@refs/heads/main")


class ReadOnlyQueue(Sandbox):
    """Device A upgrades the vault; device B queues until it has updated (§16.10)."""

    def test_the_whole_path(self):
        self.init()
        self.use_device("second")
        self.init()

        def to_two(ctx):
            fs.atomic_write(ctx.vault.root / "daily-tracker/upgraded.md", b"two\n")

        def newer():
            return mock.patch.multiple(discovery, SCHEMA_VERSION=2), \
                mock.patch.multiple(migrate, SCHEMA_VERSION=2, MIGRATIONS={1: to_two})

        self.use_device("first")
        first, second = newer()
        with first, second:
            self.assertEqual(self.dt_json("migrate")[1]["applied"], [2])
            self.assertEqual(self.dt_json("migrate")[1]["applied"], [])  # idempotent

        self.use_device("second")  # still on the old version
        before = self.snapshot()
        code, data = self.dt_json("log", "written while read-only")
        self.assertEqual((code, data["queued"]), (0, 1))
        code, data = self.dt_json("status")
        self.assertEqual((data["read_only"], data["queued"]), (True, 1))
        self.assertTrue(data["upgraded_by"])
        self.assertEqual(self.snapshot(), before)

        self.clock.moment += dt.timedelta(hours=2)
        first, second = newer()
        with first, second:  # after the update
            code, data = self.dt_json("status")
        self.assertEqual((data["read_only"], data["queued"]), (False, 0))
        note = self.read("Daily/2026/2026-12-21.md")
        self.assertIn("16:00 written while read-only", note)  # the time it was captured


class DevMode(Updating):
    """A device that runs from a clone and updates with `git pull` (§16.6)."""

    def setUp(self):
        super().setUp()
        self.built = []
        self.patch(devmode, "build_app", self.build)
        self.upstream = self.root / "upstream.git"
        self.git(self.root, "init", "--quiet", "--bare", "-b", "main", str(self.upstream))
        self.author = self.root / "author"
        self.git(self.root, "clone", "--quiet", str(self.upstream), str(self.author))
        for name, content in {
            "VERSION": "0.1.0\n", "app/Cargo.toml": "[package]\n", "README.md": "one\n",
            "src/daily_tracker/__init__.py": "", "pyproject.toml": "[project]\n",
            "uv.lock": "", ".githooks/pre-commit": "#!/bin/sh\n",
        }.items():
            self.commit(name, content, push=False)
        self.git(self.author, "push", "--quiet", "origin", "main")
        self.checkout = self.root / "checkout"
        self.git(self.root, "clone", "--quiet", str(self.upstream), str(self.checkout))

    def git(self, folder, *args) -> str:
        done = subprocess.run(["git", "-C", str(folder), "-c", "user.name=Test",
                               "-c", "user.email=test@example.invalid", *args],
                              capture_output=True, text=True, check=True)
        return done.stdout.strip()

    def commit(self, name: str, content: str, *, push: bool = True, where=None) -> None:
        where = where or self.author
        (where / name).parent.mkdir(parents=True, exist_ok=True)
        (where / name).write_text(content)
        self.git(where, "add", "-A")
        self.git(where, "commit", "--quiet", "-m", f"Change {name}")
        if push:
            self.git(where, "push", "--quiet", "origin", "main")

    def build(self, checkout: Path, folder: Path) -> None:
        self.built.append(self.head())
        target = layout.app_binary(folder)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps({
            "version": "0.1.0", "api": ipc.API_VERSION,
            "starts": not (checkout / "app/broken").exists()}))
        if layout.windows():
            for stub in layout.WINDOWS_STUBS:
                (folder / "app" / stub).write_bytes(b"stub")

    def head(self, where=None) -> str:
        return self.git(where or self.checkout, "rev-parse", "HEAD")

    def linked(self) -> None:
        devmode.link(str(self.checkout))
        self.app.start([str(layout.stable_app_binary())])
        self.app.started.clear()
        self.built.clear()

    def test_linking(self):
        self.init()
        done = devmode.link(str(self.checkout))
        self.assertEqual(done["warnings"], [])
        self.assertTrue(any(c[1:] == ["schedule", "install"] for c in self.programs.ran))
        self.assertEqual(self.in_use(), ("0.1.0", "0.1.0"))
        self.assertEqual(self.git(self.checkout, "config", "core.hooksPath"), ".githooks")
        found = updates.status()
        self.assertEqual((found["source"], found["checkout"], found["version"]),
                         ("checkout", str(self.checkout.resolve()), versions.current()))
        self.assertIsNone(found["previous"])

    def test_not_a_checkout(self):
        self.fails("no_checkout", devmode.link, str(self.root))
        self.fails("not_linked", devmode.reload)

    def test_new_commits_are_counted_and_pulled(self):
        self.linked()
        self.assertEqual(updates.check()["summary"], "Up to date with upstream")
        self.commit("README.md", "two\n")
        self.commit("README.md", "three\n")
        found = updates.check()
        self.assertEqual((found["offer"], found["dev"]["label"]), (True, "2 new commits on main"))
        updates.apply()
        self.assertEqual(self.head(), self.head(self.author))
        self.assertEqual(self.built, [])  # nothing under app/ changed
        self.assertEqual(self.app.started, ["0.1.0"])  # restarted on the new code
        found = updates.status()
        self.assertEqual((found["offer"], found["notice"]["kind"]), (False, "updated"))
        self.assertIn("Change README.md", found["notice"]["notes"])
        self.assertRegex(found["notice"]["version"], r"^main at [0-9a-f]{7}$")

    def test_a_checkout_is_never_pulled_on_its_own(self):
        self.linked()
        self.commit("README.md", "two\n")
        update_state.set_device("updates.mode", "auto")
        with mock.patch.object(updates, "may_apply_now", lambda idle: True):
            found = self.dt_json("update", "check", "--force")[1]
        self.assertEqual((found["offer"], found["apply_now"]), (True, False))

    def test_the_app_is_built_again_only_when_it_changed(self):
        self.linked()
        self.commit("app/src/main.rs", "fn main() {}\n")
        updates.apply()
        self.assertEqual(self.built, [self.head(self.author)])

    def test_dt_is_installed_again_when_its_dependencies_change(self):
        self.linked()
        installs = lambda: sum("--editable" in c for c in self.programs.ran)  # noqa: E731
        before = installs()
        self.commit("uv.lock", "new\n")
        updates.apply()
        self.assertEqual(installs(), before + 1)

    def test_uncommitted_changes_are_never_touched(self):
        self.linked()
        self.commit("README.md", "upstream\n")
        (self.checkout / "README.md").write_text("mine\n")
        head = self.head()
        with self.assertRaises(devmode.Blocked):
            updates.apply()
        self.assertEqual((self.head(), (self.checkout / "README.md").read_text()),
                         (head, "mine\n"))
        found = updates.check()
        self.assertEqual(found["dev"]["problem"], "Uncommitted changes")
        self.assertEqual(found["notice"]["kind"], "blocked")

    def test_a_diverged_branch_is_never_touched(self):
        self.linked()
        self.commit("README.md", "upstream\n")
        self.commit("local.md", "mine\n", push=False, where=self.checkout)
        head = self.head()
        with self.assertRaises(devmode.Blocked) as caught:
            updates.apply()
        self.assertIn("diverged", caught.exception.message)
        self.assertEqual(self.head(), head)
        self.assertEqual(updates.check()["dev"]["problem"], "Diverged from upstream")

    def undone(self, name: str) -> None:
        self.linked()
        before = self.head()
        self.commit(name, "x\n")
        self.fails("unhealthy", updates.apply)
        self.assertEqual(self.head(), before)
        self.assertEqual(self.git(self.checkout, "rev-parse", "--abbrev-ref", "HEAD"), "main")
        self.assertEqual(updates.status()["notice"]["kind"], "rolled_back")
        self.assertIsNotNone(self.app.running)
        self.assertEqual(updates.check()["dev"]["commits"], 1)  # still upstream

    def test_a_pull_that_breaks_dt_is_undone(self):
        self.undone("broken-core")

    def test_a_pull_that_breaks_the_app_is_undone(self):
        self.undone("app/broken")

    def test_reload_builds_what_is_there(self):
        self.linked()
        (self.checkout / "app/scratch.rs").write_text("// not committed\n")
        devmode.reload()
        self.assertEqual(len(self.built), 1)
        self.assertEqual(self.app.started, ["0.1.0"])

    def test_no_rollback_from_a_checkout(self):
        self.linked()
        self.fails("dev_mode", updates.rollback)

    def test_unlink_goes_back_to_releases(self):
        self.installed()
        self.linked()
        done = devmode.unlink()
        self.assertEqual(done["version"], "0.1.0")
        found = updates.status()
        self.assertEqual((found["source"], found["version"]), ("release", "0.1.0"))
        self.assertEqual(self.kept(), ["0.1.0"])
        self.assertIsNone(found["previous"])

    def test_unlink_uses_the_kept_release_when_offline(self):
        self.installed()
        self.linked()
        self.server.close()
        done = devmode.unlink()
        self.assertEqual(done["version"], "0.1.0")
        self.assertTrue(done["warnings"])
        self.assertEqual(updates.status()["source"], "release")

class Commands(Updating):
    """What the app calls (§16.9)."""

    def test_version_check_status_apply_rollback(self):
        self.installed()
        code, found = self.dt_json("version")
        self.assertEqual((code, found["version"], found["api_version"], found["source"]),
                         (0, "0.1.0", ipc.API_VERSION, "release"))
        self.server.publish("0.2.0")
        self.assertTrue(self.dt_json("update", "check")[1]["offer"])
        code, done = self.dt_json("update", "apply")
        self.assertEqual((code, done["to"]), (0, "0.2.0"))
        self.assertEqual(self.dt_json("update", "status")[1]["previous"], "0.1.0")
        self.assertEqual(self.dt_json("update", "rollback")[1]["to"], "0.1.0")

    def test_skip_snooze_seen_and_the_log(self):
        self.installed()
        self.assertEqual(self.dt_json("update", "skip")[1]["error"]["code"], "nothing_to_skip")
        self.server.publish("0.2.0")
        self.dt_json("update", "check")
        self.assertEqual(self.dt_json("update", "snooze")[0], 0)
        self.assertEqual(self.dt_json("update", "skip")[1]["skipped"], "0.2.0")
        updates.notice("updated", "0.1.0")
        self.dt_json("update", "seen")
        self.assertTrue(updates.status()["notice"]["seen"])
        code, text = self.dt("update", "log")
        self.assertEqual(code, 0, text)

    def test_auto_mode_says_when_it_may_apply(self):
        self.init()
        self.installed()
        self.server.publish("0.2.0")
        self.assertNotIn("apply_now", self.dt_json("update", "check")[1])  # notify mode
        update_state.set_device("updates.mode", "auto")
        # Monday noon, in the check-in window: only when nobody has been there a while.
        self.clock.moment = self.moment
        with mock.patch.object(updates, "may_apply_now",
                               lambda idle: idle is not None and idle >= 600):
            self.assertFalse(self.dt_json("update", "check", "--idle-seconds", "5")[1]["apply_now"])
            self.assertTrue(self.dt_json("update", "check", "--idle-seconds", "900")[1]["apply_now"])

    def test_the_check_in_window_is_not_interrupted(self):
        self.init()
        calendar = mock.Mock()
        calendar.is_workday.return_value = True
        context = mock.Mock()
        context.calendar.return_value = calendar
        context.settings.return_value = {"checkins.enabled": True, "checkins.start": "09:00",
                                         "checkins.end": "17:00"}
        from daily_tracker import ctx, schedule

        with mock.patch.object(ctx, "open_ctx", lambda: context), \
                mock.patch.object(schedule, "paused_until", lambda *a: None):
            calendar.now.return_value = dt.datetime(2026, 12, 21, 12, 0)
            self.assertFalse(updates.may_apply_now(5))
            self.assertTrue(updates.may_apply_now(601))
            calendar.now.return_value = dt.datetime(2026, 12, 21, 20, 0)
            self.assertTrue(updates.may_apply_now(5))

    def detached(self) -> None:
        """Run the worker here, where `dt` would start it on its own."""
        def start(command, unit=""):
            if unit == "daily-tracker-update":
                self.dt(*command[command.index("daily_tracker") + 1:])
            else:
                self.app.start(command)

        self.patch(processes, "detach", start)

    def test_detached_apply_leaves_a_notice(self):
        self.installed()
        self.detached()
        self.server.publish("0.2.0")
        self.assertEqual(self.dt_json("update", "apply", "--detach", "--trigger", "auto")[0], 0)
        noted = updates.status()["notice"]
        self.assertEqual((noted["kind"], noted["trigger"]), ("updated", "auto"))
        self.assertEqual(self.in_use(), ("0.2.0", "0.2.0"))

    def test_a_detached_run_that_cannot_start_says_so(self):
        self.installed()
        self.detached()
        self.assertEqual(self.dt_json("update", "apply", "--detach")[0], 0)
        noted = updates.status()["notice"]
        self.assertEqual((noted["kind"], noted["message"]), ("failed", "0.1.0 is up to date"))


if __name__ == "__main__":
    unittest.main()
