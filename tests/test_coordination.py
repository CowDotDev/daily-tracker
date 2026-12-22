import datetime as dt
import threading
import unittest

import test_schedule
from test_schedule import DAILY

from daily_tracker import backup, coordination, markdown
from daily_tracker.errors import DtError
from daily_tracker.platform import fs


class Flows(test_schedule.Scheduled):
    def due_flows(self) -> list[tuple[str, str]]:
        return [(f["kind"], f["role"]) for f in coordination.flows_due(self.ctx())]

    def second_device(self):
        self.use_device("second")
        self.init()

    def test_the_primary_runs_at_the_slot(self):
        self.at("08:59")
        self.assertEqual(self.due_flows(), [])
        self.at("09:00")
        self.assertEqual(self.due_flows(), [("plan", "primary")])
        self.at("17:00")
        self.assertEqual(self.due_flows(), [("wrapup", "primary")])

    def test_others_wait_out_the_grace_period(self):
        self.second_device()
        self.at("09:44")
        self.assertEqual(self.due_flows(), [])
        self.at("09:45")
        self.assertEqual(self.due_flows(), [("plan", "after_grace")])
        self.set("flows.grace_minutes", "0")
        self.at("09:00")
        self.assertEqual(self.due_flows(), [("plan", "after_grace")])

    def test_the_synced_flag_stops_every_device(self):
        self.note(plan_done=True)
        self.assertEqual(self.due_flows(), [])
        self.second_device()
        self.assertEqual(self.due_flows(), [])

    def test_no_primary_and_a_primary_that_is_gone(self):
        self.set("flows.primary_device", "null")
        self.assertEqual(self.due_flows(), [("plan", "primary")])
        self.set("flows.primary_device", "retired-device")
        self.assertEqual(self.due_flows(), [("plan", "after_grace")])

    def test_switches_workdays_and_read_only(self):
        self.set("flows.auto_plan", "false")
        self.assertEqual(self.due_flows(), [])
        self.set("flows.auto_plan", "true")
        self.set("checkins.enabled", "false")  # flows have their own switches
        self.assertEqual(self.due_flows(), [("plan", "primary")])
        self.at("10:00", "2026-12-25")
        self.assertEqual(self.due_flows(), [])
        self.at("10:00")
        self.set_schema_version(2)
        self.assertEqual(self.due_flows(), [])

    def test_no_briefing_once_the_day_is_over(self):
        self.set("flows.auto_wrapup", "false")
        self.at("16:59")
        self.assertEqual(self.due_flows(), [("plan", "primary")])
        self.at("17:00")
        self.assertEqual(self.due_flows(), [])


class Headless(test_schedule.Scheduled):
    def setUp(self):
        super().setUp()
        self.ran = []

    def runner(self, ctx, day):
        self.ran.append(day)
        text = self.read(DAILY) if (self.vault / DAILY).exists() else "---\n---\n"
        self.write(DAILY, markdown.update_frontmatter(text, {"plan_done": True}, "\n"))

    def run_headless(self, **runners) -> dict:
        return coordination.run_headless(self.ctx(), runners)

    def test_a_flow_runs_once(self):
        self.assertEqual([f["status"] for f in self.run_headless(plan=self.runner)["flows"]],
                         ["ran"])
        self.assertEqual(self.run_headless(plan=self.runner)["flows"], [])
        self.assertEqual(self.ran, [dt.date(2026, 12, 21)])

    def test_without_the_llm_layer_it_is_only_reported(self):
        data = self.dt_json("due", "--headless")[1]
        self.assertEqual(data["vaults"][0]["flows"][0]["status"], "not_available")
        self.assertEqual(self.dt_json("status")[1]["fallback_ran"][:16], "2026-12-21T10:00")

    def test_a_failure_is_recorded_and_tried_again(self):
        def broken(ctx, day):
            raise DtError("llm_failed", "no answer")

        for _ in range(2):
            flow = self.run_headless(plan=broken)["flows"][0]
            self.assertEqual((flow["status"], flow["message"]), ("failed", "no answer"))

    def test_two_at_once(self):
        ctx = self.ctx()
        held, release = threading.Event(), threading.Event()

        def hold():
            with fs.locked(ctx.state_dir / "flows.lock"):
                held.set()
                release.wait(30)

        other = threading.Thread(target=hold)
        other.start()
        self.addCleanup(other.join)
        self.addCleanup(release.set)
        held.wait(30)
        self.assertTrue(coordination.run_headless(ctx, {"plan": self.runner})["busy"])
        self.assertEqual(self.ran, [])

    def test_backup_once_a_day_after_wrapup_and_caught_up(self):
        self.note(plan_done=True)
        self.assertTrue(self.run_headless()["backup"]["committed"])  # the first one ever
        self.at("16:59")
        self.note("- 11:00 more", plan_done=True)
        self.assertIsNone(self.run_headless()["backup"])
        self.at("17:05")
        self.assertTrue(self.run_headless()["backup"]["committed"])
        self.assertIsNone(self.run_headless()["backup"])
        self.at("08:00", "2026-12-23")  # off since before 17:00 the day before
        self.assertIsNotNone(self.run_headless()["backup"])
        self.assertIsNone(self.run_headless()["backup"])

    def test_backup_after_a_flow_and_never_in_mode_none(self):
        self.run_headless()
        self.assertIsNotNone(self.run_headless(plan=self.runner)["backup"])
        self.set("backup.mode", "none", "device")
        self.at("18:00")
        self.assertIsNone(self.run_headless()["backup"])
        self.assertFalse(coordination.backup_wanted(self.ctx()))

    def test_a_failed_backup_is_an_error(self):
        self.set("backup.mode", "git-remote", "device")  # there is no remote
        code, data = self.dt_json("due", "--headless")
        self.assertEqual(code, 1)
        self.assertEqual(data["vaults"][0]["backup"]["error"]["code"], "no_remote")
        self.assertIsNone(backup.last_success(self.ctx()))

    def test_silent_when_there_is_nothing_to_do(self):
        self.at("08:00", "2026-12-20")  # a Sunday
        self.run_headless()
        self.assertEqual(self.dt("due", "--headless"), (0, ""))


if __name__ == "__main__":
    unittest.main()
