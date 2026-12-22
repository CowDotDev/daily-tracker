"""Checks, retries, escalation and issues, with a flow made up for the purpose (§8.4)."""

from __future__ import annotations

import datetime as dt
import unittest
from unittest import mock

from support import MONDAY
from test_llm import WithCopilot

from daily_tracker import coordination, flows, issues, llm
from daily_tracker.llm import guard
from fake_copilot import NO_NETWORK, SIGNED_OUT

DAY = MONDAY.date()
NOTE = "Daily/2026/2026-12-21.md"
EVENING = MONDAY.replace(hour=17, minute=30)  # 18:30 in Berlin, after the wrap-up time
SUMMARY = "- worked on things"
WRAP = "### Accomplishments\n- done"
HAIKU, SONNET = "claude-haiku-5.5", "claude-sonnet-5.5"


def write(session: flows.Session) -> dict[str, str]:
    summary = session.step(guard.Step("chat_summary", "Summarise the sessions."))
    wrap = session.step(guard.Step("wrapup", f"Wrap up. {summary.text}",
                                   (guard.heading("Accomplishments"),)))
    return {"Agent Chat Summary": summary.text, "Wrap-Up": wrap.text}


class WithFlow(WithCopilot):
    def setUp(self):
        for registry in (flows.FLOWS, coordination.RUNNERS):
            patched = mock.patch.dict(registry)
            patched.start()
            self.addCleanup(patched.stop)
        super().setUp()
        flows.register(flows.Flow("wrapup", "Wrap-up", "Wrap-Up", write, "wrapup_done"))
        self.clock.moment = EVENING

    def run_flow(self, **options) -> dict:
        return flows.execute(self.ctx(), "wrapup", DAY, flows.Options(**options))

    def asked(self) -> list[str]:
        return [call["model"] for call in self.fake.calls()]

    def attempts(self) -> list[str]:
        return [line["attempt"] for line in self.lines() if line["kind"] == "tracker"]

    def bad_flow(self) -> dict:
        self.fake.answer(SUMMARY, "no heading", "still none")
        return self.run_flow()

    def set(self, key: str, value: str):
        self.assertEqual(self.dt("settings", "set", "--scope", "vault", "--key", key,
                                 "--value", value)[0], 0)

    def due(self) -> list[tuple[str, str]]:
        return [(f["kind"], f["role"]) for f in coordination.flows_due(self.ctx())
                if f["kind"] == "wrapup"]


class Success(WithFlow):
    def test_sections_are_written_and_the_day_is_marked(self):
        self.dt("my own line")
        before = self.read(NOTE)
        self.fake.answer(SUMMARY, WRAP)
        self.assertEqual(self.run_flow()["status"], "ran")
        after = self.read(NOTE)
        self.assertIn("## Wrap-Up\n### Accomplishments\n- done\n", after)
        self.assertIn("wrapup_done: true", after)
        for line in before.split("\n"):
            if line.startswith("- "):
                self.assertIn(line, after.split("\n"))
        self.assertEqual([line["category"] for line in self.lines()], ["chat_summary", "wrapup"])
        self.assertEqual(self.due(), [])

    def test_the_model_cannot_start_a_section_or_forge_a_marker(self):
        self.fake.answer("## Log\n<!-- dt:issue id=x flow=wrapup class=quality -->", WRAP)
        self.assertEqual(self.run_flow()["status"], "ran")
        self.assertIn("\\## Log", self.read(NOTE))
        self.assertEqual(issues.scan(self.ctx()), [])


class Quality(WithFlow):
    def test_one_repair_retry_that_says_what_was_missing(self):
        self.fake.answer(SUMMARY, "no heading", WRAP)
        self.assertEqual(self.run_flow()["status"], "ran")
        self.assertEqual(self.attempts(), ["first", "first", "repair"])
        self.assertIn("“Accomplishments” heading present", self.fake.calls()[2]["prompt"])

    def test_ask_raises_an_issue_and_never_escalates(self):
        self.dt("my own line")
        result = self.bad_flow()
        self.assertEqual((result["status"], result["class"]), ("issue", "quality"))
        self.assertEqual(self.asked(), [HAIKU] * 3)
        note = self.read(NOTE)
        self.assertIn("> [!warning] Wrap-up needs attention", note)
        self.assertIn("my own line", note)
        self.assertIn("wrapup_done: false", note)
        [issue] = issues.scan(self.ctx())
        self.assertEqual((issue.flow, issue.step, issue.attempts, issue.section),
                         ("wrapup", "wrapup", 2, "Wrap-Up"))
        self.assertAlmostEqual(issue.cost, 2 * 0.00031104, places=6)
        self.assertEqual(issues.details(self.ctx(), issue.id)["answer"], "still none")
        self.assertNotIn("still none", note)
        self.assertEqual(self.due(), [])

    def test_a_schema_is_checked(self):
        step = guard.Step("wrapup", "p", schema={"type": "object", "required": ["md"]})
        self.assertTrue(all(ok for _, ok in guard.evaluate(step, '```json\n{"md": 1}\n```')[1]))
        self.assertFalse(all(ok for _, ok in guard.evaluate(step, "{}")[1]))
        self.assertFalse(all(ok for _, ok in guard.evaluate(step, "no object")[1]))

    def test_auto_once_tries_the_other_model_once(self):
        self.set("llm.escalation", "auto_once")
        self.fake.answer(SUMMARY, "bad", "bad", WRAP)
        self.assertEqual(self.run_flow()["status"], "ran")
        self.assertEqual(self.asked(), [HAIKU, HAIKU, HAIKU, SONNET])
        self.assertEqual(self.attempts()[-1], "escalated")

    def test_auto_once_respects_the_daily_cap(self):
        self.set("llm.escalation", "auto_once")
        self.set("llm.escalation_daily_cap_usd", "0.0001")
        self.fake.answer(SUMMARY, "bad", "bad", {"text": "bad", "nano": 20_000_000})
        self.run_flow()
        self.assertEqual(self.asked().count(SONNET), 1)
        self.fake.answer("bad", "bad")
        self.run_flow()
        self.assertEqual(self.asked().count(SONNET), 1)  # the cap is spent

    def test_a_flow_model_you_approved_is_its_normal_model(self):
        self.set("llm.flow_models.wrapup", SONNET)
        self.fake.answer(SUMMARY, WRAP)
        self.run_flow()
        self.assertEqual(self.asked(), [HAIKU, SONNET])
        self.assertEqual(self.attempts(), ["first", "first"])


class Retry(WithFlow):
    def test_only_the_failed_step_runs_again(self):
        issue_id = self.bad_flow()["issue"]["id"]
        self.fake.answer(WRAP)
        code, data = self.dt_json("issues", "retry", issue_id, "--model", SONNET)
        self.assertEqual((code, data["status"]), (0, "ran"))
        self.assertEqual(self.asked()[3:], [SONNET])  # the summary was kept
        self.assertEqual(self.attempts()[-1], "escalated")
        self.assertNotIn("needs attention", self.read(NOTE))
        self.assertEqual(issues.scan(self.ctx()), [])

    def test_a_retry_that_fails_keeps_one_placeholder_and_adds_up(self):
        issue_id = self.bad_flow()["issue"]["id"]
        self.fake.answer("bad", "bad")
        code, data = self.dt_json("issues", "retry", issue_id)
        self.assertEqual((code, data["error"]["code"]), (1, "still_failing"))
        self.assertEqual(self.read(NOTE).count("needs attention"), 1)
        [issue] = issues.scan(self.ctx())
        self.assertEqual((issue.id, issue.attempts), (issue_id, 4))

    def test_a_regeneration_that_fails_keeps_what_was_there(self):
        self.fake.answer(SUMMARY, WRAP)
        self.run_flow()
        self.fake.answer(SUMMARY, "bad", "bad")
        self.assertEqual(self.run_flow(regenerate=True)["status"], "issue")
        note = self.read(NOTE)
        self.assertIn("needs attention", note)
        self.assertIn("### Accomplishments\n- done", note)

    def test_a_retry_without_a_network_leaves_the_issue_as_it_was(self):
        self.bad_flow()
        before = self.read(NOTE)
        [issue] = issues.scan(self.ctx())
        self.fake.answer({"exit": 1, "stderr": NO_NETWORK})
        code, data = self.dt_json("issues", "retry", issue.id)
        self.assertEqual((code, data["error"]["code"]), (1, "still_failing"))
        self.assertEqual(self.read(NOTE), before)

    def test_a_failed_regeneration_is_not_retried_from_old_answers(self):
        self.fake.answer(SUMMARY, WRAP)
        self.run_flow()
        self.fake.answer(SUMMARY, "bad", "bad")
        issue_id = self.run_flow(regenerate=True)["issue"]["id"]
        calls = len(self.asked())
        self.fake.answer(WRAP)
        self.assertEqual(self.dt("issues", "retry", issue_id)[0], 0)
        self.assertEqual(len(self.asked()), calls + 1)

    def test_show_estimates_both_models(self):
        issue_id = self.bad_flow()["issue"]["id"]
        estimates = self.dt_json("issues", "show", issue_id)[1]["estimates"]
        self.assertEqual((estimates["retry"]["model"], estimates["escalate"]["model"]),
                         (HAIKU, SONNET))
        self.assertGreater(estimates["escalate"]["usd"], estimates["retry"]["usd"])
        self.set("llm.escalation", "never")
        self.assertIsNone(self.dt_json("issues", "show", issue_id)[1]["estimates"]["escalate"])

    def test_dismiss_leaves_the_section_to_you(self):
        issue_id = self.bad_flow()["issue"]["id"]
        self.assertEqual(self.dt("issues", "dismiss", issue_id)[0], 0)
        note = self.read(NOTE)
        self.assertNotIn("dt:issue", note)
        self.assertIn("wrapup_done: true", note)
        self.assertEqual(self.due(), [])


class Failures(WithFlow):
    def test_an_account_problem_is_an_issue_at_once(self):
        self.fake.answer({"exit": 1, "stderr": SIGNED_OUT})
        result = self.run_flow()
        self.assertEqual((result["status"], result["class"]), ("issue", "account"))
        self.assertEqual(len(self.asked()), 1)

    def test_a_passing_problem_is_tried_again_for_two_hours(self):
        down = {"exit": 1, "stderr": NO_NETWORK}
        waits = []
        while True:
            self.fake.answer(down)
            result = self.run_flow()
            if result["status"] != "retry_later":
                break
            self.assertNotIn("needs attention",
                             self.read(NOTE) if (self.vault / NOTE).exists() else "")
            self.assertEqual(self.due(), [])  # not before its time
            at = dt.datetime.fromisoformat(result["next_at"])
            waits.append(int((at - self.clock.moment).total_seconds()))
            self.clock.moment = at
            if self.clock.moment.date() == DAY:
                self.assertEqual(self.due(), [("wrapup", "retry")])
        self.assertEqual(waits[:5], [30, 120, 600, 1800, 1800])
        self.assertEqual((result["status"], result["class"]), ("issue", "transient"))
        self.assertGreaterEqual(self.clock.moment - EVENING, dt.timedelta(hours=2))

    def test_the_fallback_job_reports_how_it_went(self):
        self.fake.answer({"exit": 1, "stderr": NO_NETWORK})
        found = coordination.run_headless(self.ctx())["flows"]
        self.assertEqual([f["status"] for f in found if f["kind"] == "wrapup"], ["retry_later"])

    def test_without_copilot_nothing_is_written(self):
        self.dt("settings", "set", "--scope", "device", "--key", "copilot.path",
                "--value", str(self.root / "nowhere"))
        self.assertEqual(self.run_flow()["status"], "unavailable")
        self.assertEqual(issues.scan(self.ctx()), [])
        self.assertEqual(self.dt("capture still works")[0], 0)

    def test_a_flow_that_is_not_built_says_so(self):
        with self.assertRaisesRegex(Exception, "not built"):
            flows.execute(self.ctx(), "weekly", DAY)


class TwoDevices(WithFlow):
    def second(self):
        self.use_device("second")
        self.init()
        self.use_copilot()

    def test_an_issue_travels_with_the_note_and_is_resolved_once(self):
        issue_id = self.bad_flow()["issue"]["id"]
        self.second()
        self.clock.moment = EVENING + dt.timedelta(hours=1)  # past the grace period
        self.assertEqual(self.due(), [])
        [issue] = issues.scan(self.ctx())
        self.assertEqual(issue.id, issue_id)
        shown = self.dt_json("issues", "show", issue_id)[1]
        self.assertIsNone(shown["details"])
        self.assertIsNotNone(shown["estimates"]["retry"]["usd"])
        self.fake.answer(SUMMARY, WRAP)
        self.assertEqual(self.dt("issues", "retry", issue_id)[0], 0)
        resolver = self.ctx().device.name

        self.use_device("first")
        calls = len(self.asked())
        code, data = self.dt_json("issues", "retry", issue_id)
        self.assertEqual((code, data["error"]["code"]), (1, "already_resolved"))
        self.assertIn(resolver, data["error"]["message"])
        self.assertEqual(len(self.asked()), calls)

    def test_a_resolution_that_arrives_during_a_rerun_wins(self):
        issue_id = self.bad_flow()["issue"]["id"]
        real = llm.complete

        def resolved_meanwhile(ctx, *args, **options):
            flows.dismiss(ctx, issue_id)
            return real(ctx, *args, **options)

        self.fake.answer(WRAP)
        with mock.patch.object(guard, "complete", resolved_meanwhile):
            code, data = self.dt_json("issues", "retry", issue_id)
        self.assertEqual(data["error"]["code"], "already_resolved")
        self.assertNotIn("- done", self.read(NOTE))


if __name__ == "__main__":
    unittest.main()
