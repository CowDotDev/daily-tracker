import contextlib
import json
import os
import plistlib
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock
from xml.etree import ElementTree

from support import SRC, Sandbox

from daily_tracker.errors import DtError
from daily_tracker.platform import (scheduler, scheduler_cron, scheduler_launchd,
                                    scheduler_systemd, scheduler_windows)


class Jobs(Sandbox):
    """Nothing here talks to a real scheduler: `run` is replaced."""

    def setUp(self):
        super().setUp()
        for name in ("HOME", "USERPROFILE"):
            os.environ[name] = str(self.root / "home")
        os.environ["XDG_CONFIG_HOME"] = str(self.root / "home/.config")
        os.environ.pop("XDG_STATE_HOME", None)
        os.environ.pop("XDG_DATA_HOME", None)
        self.calls: list[list[str]] = []
        self.crontab: str | None = None
        self.loaded = False
        patched = mock.patch.object(scheduler, "run", self.fake)
        patched.start()
        self.addCleanup(patched.stop)

    def fake(self, args, stdin=None):
        self.calls.append(args)
        code, out, errors = 0, "", ""
        if args[0] == "crontab":
            if args[1] == "-l":
                if self.crontab is None:
                    code, errors = 1, "no crontab for sam"
                else:
                    out = self.crontab
            else:
                self.crontab = stdin
        else:
            text = " ".join(args)
            if any(w in text for w in ("enable", "restart", "bootstrap", "/Create")):
                self.loaded = True
            elif any(w in text for w in ("disable", "bootout", "/Delete")):
                self.loaded = False
            elif any(w in text for w in ("is-enabled", "is-active", "print", "/Query")):
                code = 0 if self.loaded else 1
        return subprocess.CompletedProcess(args, code, out, errors)


class Common(Jobs):
    def test_install_status_uninstall_on_every_backend(self):
        for name in ("systemd", "cron", "launchd", "windows"):
            with self.subTest(name), mock.patch.object(os, "getuid", lambda: 501, create=True):
                self.loaded, self.crontab = False, None
                self.assertEqual(scheduler.status(name)["installed"], False)
                self.assertFalse(scheduler.uninstall(name)["changed"])
                self.assertTrue(scheduler.install(name)["changed"])
                self.assertFalse(scheduler.install(name)["changed"])  # idempotent
                found = scheduler.status(name)
                self.assertEqual((found["installed"], found["active"], found["current"]),
                                 (True, True, True))
                os.environ["DT_LOG_DIR"] = str(self.root / f"moved-{name}")
                if name != "windows":  # a task cannot carry variables
                    self.assertFalse(scheduler.status(name)["current"])
                    self.assertTrue(scheduler.install(name)["changed"])
                self.assertTrue(scheduler.uninstall(name)["changed"])
                self.assertEqual(scheduler.status(name)["installed"], False)

    def test_the_job_runs_this_dt(self):
        # Windows swaps in the windowless interpreter: the next test.
        with mock.patch.object(sys, "platform", "linux"):
            self.assertEqual(scheduler.command(),
                             [sys.executable, "-P", "-m", "daily_tracker", "due", "--headless"])

    def test_pythonw_on_windows(self):
        python = self.root / "python.exe"
        python.with_name("pythonw.exe").write_text("")
        with mock.patch.object(sys, "platform", "win32"), \
                mock.patch.object(sys, "executable", str(python)):
            self.assertTrue(scheduler.command()[0].endswith("pythonw.exe"))

    def test_which_backend(self):
        def have(*names):
            return mock.patch("shutil.which", lambda n: n if n in names else None)

        for platform, expected in (("darwin", "launchd"), ("win32", "windows")):
            with mock.patch.object(sys, "platform", platform):
                self.assertEqual(scheduler.backend_name(), expected)
        with mock.patch.object(sys, "platform", "linux"):
            with have("systemctl", "crontab"):
                self.assertEqual(scheduler.backend_name(), "systemd")
                no_session = subprocess.CompletedProcess([], 1, "", "no bus")
                with mock.patch.object(scheduler, "run", return_value=no_session):
                    self.assertEqual(scheduler.backend_name(), "cron")
            with have(), self.assertRaises(DtError):
                scheduler.backend_name()

    def test_the_guard_stops_real_scheduler_calls(self):
        mock.patch.stopall()
        with mock.patch.dict(os.environ, {"DT_TEST_ROOT": "/anywhere"}), \
                self.assertRaises(DtError):
            scheduler.run(["systemctl", "--user", "daemon-reload"])

    def test_dry_run_writes_nothing(self):
        self.init()
        with mock.patch.object(scheduler, "backend_name", lambda: "systemd"):
            code, data = self.dt_json("schedule", "install", "--dry-run")
        self.assertEqual((code, len(data["files"])), (0, 2))
        self.assertFalse(Path(next(iter(data["files"]))).exists())

    def test_no_job_without_a_vault(self):
        code, data = self.dt_json("schedule", "install")
        self.assertEqual((code, data["error"]["code"]), (1, "not_set_up"))
        self.assertEqual(self.calls, [])


class Definitions(Jobs):
    def test_systemd_quoting(self):
        os.environ["DT_STATE_DIR"] = str(self.root / 'a b%c$d"e')
        service, timer = scheduler_systemd.definitions().values()
        self.assertIn('%%c$d\\"e"', service)  # % is doubled, $ only matters in ExecStart
        self.assertIn('"-P" "-m" "daily_tracker" "due" "--headless"', service)
        self.assertIn("OnCalendar=*:05,20,35,50", timer)
        self.assertIn("Persistent=true", timer)

    def test_systemd_clears_the_timer_stamp_before_removing_the_unit(self):
        scheduler_systemd.install()
        timer = scheduler_systemd.folder() / scheduler_systemd.TIMER
        seen = []

        def watch(args, stdin=None):
            seen.append((args[2], timer.is_file()))
            return self.fake(args, stdin)

        with mock.patch.object(scheduler, "run", watch):
            scheduler_systemd.uninstall()
        self.assertEqual(seen, [("disable", True), ("clean", True), ("daemon-reload", False)])

    def test_cron_keeps_your_lines(self):
        yours = "# mine\n0 1 * * * /usr/bin/true\n"
        self.crontab = yours.rstrip("\n")
        os.environ["DT_STATE_DIR"] = str(self.root / "50% done")
        scheduler_cron.install()
        self.assertTrue(self.crontab.startswith(yours))
        self.assertIn("50\\% done", self.crontab)
        self.crontab += "30 2 * * * /usr/bin/later\n"
        os.environ["DT_STATE_DIR"] = str(self.root / "elsewhere")
        scheduler_cron.install()
        self.assertEqual(self.crontab.count(scheduler_cron.BEGIN), 1)
        scheduler_cron.uninstall()
        self.assertEqual(self.crontab, yours + "30 2 * * * /usr/bin/later\n")

    def test_cron_never_overwrites_what_it_cannot_read(self):
        failing = subprocess.CompletedProcess([], 1, "", "permission denied")
        with mock.patch.object(scheduler, "run", return_value=failing) as run, \
                self.assertRaises(DtError):
            scheduler_cron.install()
        self.assertEqual(run.call_count, 1)
        self.crontab = f"{scheduler_cron.BEGIN}\nhalf a block\n"
        with self.assertRaises(DtError):
            scheduler_cron.install()

    def test_launchd(self):
        agent = plistlib.loads(next(iter(scheduler_launchd.definitions().values())).encode())
        self.assertEqual(agent["ProgramArguments"], scheduler.command())
        self.assertEqual([t["Minute"] for t in agent["StartCalendarInterval"]], [5, 20, 35, 50])
        self.assertEqual(agent["EnvironmentVariables"]["DT_CONFIG_DIR"],
                         os.environ["DT_CONFIG_DIR"])

    def test_windows(self):
        xml = next(iter(scheduler_windows.definitions().values()))
        task = ElementTree.fromstring(xml.encode("utf-16"))
        space = {"t": "http://schemas.microsoft.com/windows/2004/02/mit/task"}
        self.assertEqual(task.find(".//t:Interval", space).text, "PT15M")
        self.assertEqual(task.find(".//t:LogonType", space).text, "InteractiveToken")
        self.assertEqual(task.find(".//t:Arguments", space).text,
                         "-P -m daily_tracker due --headless")


class Fires(Sandbox):
    """Run the job's own command, the way a scheduler would: a bare environment."""

    def test_the_command_the_job_runs(self):
        self.init(preset="work")
        environment = scheduler.environment() | {
            name: os.environ[name] for name in ("PATH", "SYSTEMROOT", "HOME", "USERPROFILE",
                                                "GIT_CONFIG_GLOBAL", "GIT_CONFIG_NOSYSTEM")
            if name in os.environ}
        environment["PYTHONPATH"] = str(SRC)  # an installed dt needs no such help
        result = subprocess.run([*scheduler.command(), "--json"], env=environment,
                                stdin=subprocess.DEVNULL, capture_output=True, timeout=180,
                                cwd=self.root)
        with contextlib.suppress(ValueError):
            data = json.loads(result.stdout)
            self.assertEqual(data["ok"], True, data)
            state = self.ctx().state_dir / "headless.json"
            self.assertTrue(state.is_file())
            return
        self.fail((result.stdout + result.stderr).decode())


if __name__ == "__main__":
    unittest.main()
