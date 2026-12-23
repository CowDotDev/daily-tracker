"""The morning flow: what code gathers, what is written, and who skips after (§9.3)."""

from __future__ import annotations

import datetime as dt
import json
import os
import unittest
from unittest import mock

from support import MONDAY, Sandbox
from test_llm import WithCopilot

from daily_tracker import capture_log, coordination, evals, flows, issues, schedule
from daily_tracker.errors import DtError
from daily_tracker.flows import plan
from daily_tracker.platform import launch
from fake_copilot import SIGNED_OUT, FakeCopilot

DAY = MONDAY.date()  # 2026-12-21; the last working day is Friday the 18th
TODAY = "Daily/2026/2026-12-21.md"
FRIDAY = "Daily/2026/2026-12-18.md"
MEETING = "Meetings/2026/2026-12-18 Sprint planning.md"
MORNING = MONDAY.replace(hour=8, minute=0)  # 09:00 in Berlin, the plan time

ANSWER = """## Morning Briefing
- The retry wrapper still needs a review
## Standup
### Yesterday
- merged the retry wrapper
### Today
- review PR #412
- write the release notes
### Blockers
- none
"""


def note(**sections: str) -> str:
    names = {"Wrap_Up": "Wrap-Up"}
    body = "".join(f"## {names.get(name, name.replace('_', ' '))}\n{text}\n\n"
                   for name, text in sections.items())
    return f"---\ntype: daily\n---\n{body}"


class Morning(WithCopilot):
    def setUp(self):
        super().setUp()
        self.clock.moment = MORNING
        self.write(FRIDAY, note(
            Todos="- [ ] review PR #412 📅 2026-12-18\n- [x] old thing\n- [ ] @alex not mine",
            Log="- 10:00 merged the retry wrapper\n- 11:00 ask Sam about the flag #followup\n"
                "- 12:00 ~~done already~~ #remind",
            Thoughts="- 16:00 the flag naming is confusing",
            Tags="- #retry → 10:00"))
        self.write(MEETING, "---\ntype: meeting\n---\n## Action Items\n"
                            "- [ ] draft the rollout plan\n- [ ] @alex tell ops\n"
                            "- [ ] @alex check the dashboard #followup\n")

    def run_plan(self, **options) -> dict:
        return flows.execute(self.ctx(), "plan", options.pop("day", DAY), flows.Options(**options))

    def written(self) -> dict:
        self.fake.answer(ANSWER)
        result = self.run_plan()
        self.assertEqual(result["status"], "ran", result)
        return result

    def prompt(self) -> str:
        return self.fake.calls()[-1]["prompt"]


class Gathering(Morning):
    def test_the_last_working_day_and_what_is_still_open(self):
        found = plan.gather(self.ctx(), DAY)
        self.assertEqual(found.last, dt.date(2026, 12, 18))
        # No wrap-up that day, so its log stands in.
        self.assertEqual(sorted(found.notes), ["Log", "Tags", "Thoughts"])
        self.assertEqual([t.text for t in found.todos], ["review PR #412 📅 2026-12-18"])
        self.assertEqual([t.text for t in found.actions], ["draft the rollout plan"])
        self.assertEqual([text for _, text in found.follows],
                         ["11:00 ask Sam about the flag #followup",
                          "@alex check the dashboard #followup"])

    def test_the_log_is_left_out_when_there_is_a_wrap_up(self):
        self.write(FRIDAY, note(Log="- 10:00 secret detail", Wrap_Up="### Accomplishments\n- shipped",
                                Agent_Chat_Summary="- two sessions"))
        found = plan.gather(self.ctx(), DAY)
        self.assertEqual(sorted(found.notes), ["Agent Chat Summary", "Wrap-Up"])

    def test_a_placeholder_is_not_a_wrap_up(self):
        self.write(FRIDAY, note(Log="- 10:00 did it", Wrap_Up=(
            "> [!warning] Wrap-up needs attention\n> no answer\n"
            "<!-- dt:issue id=2026-12-18-wrapup-1 flow=wrapup class=quality -->")))
        found = plan.gather(self.ctx(), DAY)
        self.assertEqual(found.notes, {"Log": "- 10:00 did it"})

    def test_a_holiday_is_skipped_over(self):
        self.assertEqual(self.dt("settings", "set", "--scope", "vault", "--key",
                                 "calendar.extra_holidays", "--value", "[2026-12-18]")[0], 0)
        self.assertEqual(plan.gather(self.ctx(), DAY).last, dt.date(2026, 12, 17))

    def test_follow_ups_fade_and_generated_sections_are_not_read(self):
        self.write("Daily/2026/2026-12-01.md", note(Log="- 10:00 long ago #followup"))
        self.write(FRIDAY, note(Morning_Briefing="- echoed #followup", Log="- 10:00 new #remind"))
        texts = [text for _, text in plan.gather(self.ctx(), DAY).follows]
        self.assertIn("10:00 new #remind", texts)
        self.assertNotIn("10:00 long ago #followup", texts)
        self.assertNotIn("echoed #followup", texts)

    def test_age_and_due_are_said(self):
        found = plan.gather(self.ctx(), DAY)
        listed = dict(plan.groups(found))
        self.assertEqual(listed["Open todos"],
                         ["- review PR #412 📅 2026-12-18 (overdue, 3 days old)"])
        self.assertEqual(listed["Meeting action items"],
                         ["- draft the rollout plan (Sprint planning, 3 days old)"])


class Writing(Morning):
    def test_both_sections_and_the_flag(self):
        self.dt("my own line")
        self.written()
        text = self.read(TODAY)
        self.assertIn("plan_done: true", text)
        self.assertIn("## Morning Briefing\n### Heads-up\n- The retry wrapper still needs a review\n",
                      text)
        self.assertIn("- review PR #412 📅 2026-12-18 (overdue, 3 days old)\n", text)
        self.assertIn("## Standup\n### Yesterday\n- merged the retry wrapper\n### Today\n", text)
        self.assertIn("- 09:00 my own line", text)
        [line] = self.lines()
        self.assertEqual((line["category"], line["model"]), ("plan", "claude-haiku-5.5"))
        self.assertIn("merged the retry wrapper", self.prompt())
        self.assertNotIn("old thing", self.prompt())

    def test_listing_todos_makes_no_new_ones(self):
        self.written()
        self.assertEqual(len(plan.todos.scan(self.ctx())), 2)  # the two that were there
        self.assertNotIn("- [ ] review", self.read(TODAY))

    def test_a_checkbox_from_the_model_is_dropped(self):
        self.fake.answer(ANSWER.replace("- write the release notes", "- [ ] write the release notes"))
        self.run_plan()
        self.assertNotIn("- [ ]", self.read(TODAY))

    def test_nothing_to_say_costs_nothing(self):
        (self.vault / FRIDAY).unlink()
        (self.vault / MEETING).unlink()
        self.assertEqual(self.run_plan()["status"], "ran")
        self.assertEqual(self.fake.calls(), [])
        text = self.read(TODAY)
        self.assertIn("- Nothing carried over from Fri 18 Dec.", text)
        self.assertIn("### Blockers\n- none", text)
        self.assertIn("plan_done: true", text)

    def test_a_note_cannot_fill_the_template(self):
        self.write(FRIDAY, note(Log="- 10:00 {today} {notes}"))
        self.written()
        self.assertIn("10:00 {today} {notes}", self.prompt())

    def test_missing_headings_raise_an_issue_in_the_briefing(self):
        self.dt("my own line")
        self.fake.answer("## Morning Briefing\n- x", "## Morning Briefing\n- x")
        result = self.run_plan()
        self.assertEqual((result["status"], result["class"]), ("issue", "quality"))
        [issue] = issues.scan(self.ctx())
        self.assertEqual((issue.flow, issue.section), ("plan", "Morning Briefing"))
        text = self.read(TODAY)
        self.assertIn("> [!warning] Briefing needs attention", text)
        self.assertIn("plan_done: false", text)
        self.assertIn("my own line", text)
        # A placeholder is not a briefing, and the next call leaves the day alone.
        self.assertEqual(self.run_plan(if_not_done=True)["status"], "issue")
        self.assertEqual(len(self.fake.calls()), 2)
        self.fake.answer(ANSWER)
        self.assertEqual(self.run_plan(issue_id=issue.id)["status"], "ran")
        self.assertNotIn("needs attention", self.read(TODAY))

    def test_if_not_done_leaves_a_written_day_alone(self):
        self.written()
        self.assertEqual(self.run_plan(if_not_done=True)["status"], "skipped")
        self.assertEqual(len(self.fake.calls()), 1)

    def test_refresh_writes_it_again(self):
        self.written()
        self.fake.answer(ANSWER.replace("needs a review", "was reviewed"))
        self.run_plan(regenerate=True)
        self.assertIn("was reviewed", self.read(TODAY))
        self.assertNotIn("needs a review", self.read(TODAY))
        self.assertEqual(self.lines()[-1]["attempt"], "regenerate")


class Everywhere(Morning):
    """Two devices sharing the synced vault."""

    def setUp(self):
        super().setUp()
        for key, value in (("checkins.enabled", "true"), ("timezone", "Europe/Berlin")):
            self.assertEqual(self.dt("settings", "set", "--scope", "vault", "--key", key,
                                     "--value", value)[0], 0)

    def second(self):
        self.use_device("second")
        self.assertEqual(self.dt("init", "--vault", str(self.vault))[0], 0)
        self.use_copilot()

    def at(self, hour: int, minute: int = 0):
        """A time of day in Berlin, on the Monday."""
        self.clock.moment = MONDAY.replace(hour=hour - 1, minute=minute)

    def kinds(self) -> list[str]:
        return [flow["kind"] for flow in coordination.flows_due(self.ctx()) if
                flow["kind"] == "plan"]

    def test_the_card_and_the_fallback_skip_once_it_is_written(self):
        self.assertEqual(schedule.due(self.ctx())["kind"], "plan")
        self.written()
        for device in (None, "second"):
            if device:
                self.second()
            self.at(9, 1)
            self.assertEqual(schedule.due(self.ctx())["reason"], "plan_done")
            self.at(10, 0)  # past any grace
            self.assertEqual(self.kinds(), [])

    def test_another_device_waits_out_the_grace_period(self):
        self.second()
        self.at(9, 44)
        self.assertEqual(self.kinds(), [])
        self.at(9, 45)
        self.assertEqual(self.kinds(), ["plan"])
        self.fake.answer(ANSWER)
        result = coordination.run_headless(self.ctx())
        self.assertEqual([(f["kind"], f["status"]) for f in result["flows"]], [("plan", "ran")])
        self.use_device("first")
        self.assertEqual(self.kinds(), [])
        self.at(9, 10)
        self.assertEqual(schedule.due(self.ctx())["reason"], "plan_done")

    def test_the_fallback_job_writes_it(self):
        self.fake.answer(ANSWER)
        data = self.dt_json("due", "--headless")[1]
        self.assertEqual(data["vaults"][0]["flows"][0]["status"], "ran")
        self.assertIn("plan_done: true", self.read(TODAY))

    def test_an_answered_plan_is_not_asked_for_again(self):
        self.assertEqual(self.dt("plan", "--answer", stdin="release notes")[0], 0)
        self.second()
        self.assertEqual(schedule.due(self.ctx())["reason"], "planned")
        # The briefing is still to be written: answering is not writing.
        self.assertIn("plan_done: false", self.read(TODAY))

    def test_a_template_line_is_not_a_plan(self):
        template = "daily-tracker/templates/daily.md"
        self.write(template, self.read(template).replace("## Plan\n", "## Plan\n- [ ]\nThree things:\n"))
        self.assertEqual(self.dt("thought", "hello")[0], 0)
        self.assertEqual(schedule.due(self.ctx())["kind"], "plan")


class Commands(Morning):
    def test_the_answer_goes_to_plan_and_todos_without_the_model(self):
        code, data = self.dt_json("plan", "--answer", "--via", "prompt",
                                  stdin="finish the thing; - [ ] call Kim\n\n2. tidy up;")
        self.assertEqual((code, data["todos"], data["section"]), (0, 3, "Plan"))
        text = self.read(TODAY)
        self.assertIn("## Plan\n- finish the thing\n- call Kim\n- tidy up\n", text)
        self.assertIn("## Todos\n- [ ] finish the thing\n- [ ] call Kim\n- [ ] tidy up\n", text)
        self.assertEqual(self.fake.calls(), [])
        records, _ = capture_log.ledger.read(self.ctx(), "capture", "2026-12")
        self.assertEqual({r["source"] for r in records}, {"prompt"})

    def test_an_empty_answer_is_refused(self):
        code, data = self.dt_json("plan", "--answer", stdin=" ; \n")
        self.assertEqual((code, data["error"]["code"]), (1, "empty"))

    def test_a_read_only_vault_queues_the_answer(self):
        marker = self.read("daily-tracker/vault.md")
        self.set_schema_version(2)
        code, data = self.dt_json("plan", "--answer", stdin="a; b")
        self.assertEqual((code, data["queued"], data["todos"]), (0, 1, 2))
        self.write("daily-tracker/vault.md", marker)
        self.dt("status")
        self.assertIn("## Plan\n- a\n- b\n", self.read(TODAY))

    def test_plan_prints_and_reports(self):
        self.fake.answer(ANSWER)
        code, data = self.dt_json("plan")
        self.assertEqual((code, data["status"]), (0, "ran"))
        self.assertEqual(data["standup"], {
            "yesterday": "merged the retry wrapper",
            "today": "review PR #412, write the release notes", "blockers": "none"})
        code, output = self.dt("standup")
        self.assertEqual(code, 0)
        self.assertTrue(output.startswith("### Yesterday\n- merged the retry wrapper"))

    def test_a_terminal_is_asked_for_the_plan(self):
        self.fake.answer(ANSWER)
        with mock.patch.object(launch, "interactive", lambda: True):
            code, output = self.dt("plan", stdin="release notes\n")
        self.assertEqual(code, 0, output)
        self.assertIn("Heads-up", output)
        self.assertIn("## Plan\n- release notes\n", self.read(TODAY))

    def test_no_standup_yet(self):
        code, data = self.dt_json("standup")
        self.assertEqual((code, data["error"]["code"]), (1, "no_standup"))

    def test_without_copilot_it_says_so_and_writes_nothing(self):
        self.dt("settings", "set", "--scope", "device", "--key", "copilot.path",
                "--value", str(self.root / "none"))
        code, data = self.dt_json("plan")
        self.assertEqual((code, data["status"]), (1, "unavailable"))
        self.assertFalse((self.vault / TODAY).exists())


class Eval(Sandbox):
    """`dt eval` itself, with the stand-in answering."""

    def setUp(self):
        super().setUp()
        self.fake = FakeCopilot(self.root / "bin")

    def run_case(self, name: str) -> dict:
        return evals.run(only=name, copilot=str(self.fake.path), parent=self.root)

    def test_a_good_answer_passes_and_is_counted(self):
        self.fake.answer(ANSWER.replace("- write the release notes",
                                        "- DEMO-142 alerts and the release notes"))
        data = self.run_case("a normal day")
        self.assertEqual((data["passed"], data["calls"]), (1, 1), data["cases"])
        self.assertGreater(data["usd"], 0)
        self.assertEqual(os.environ["DT_STATE_DIR"], str(self.root / "devices/first/state"))

    def test_what_is_made_up_is_caught(self):
        self.fake.answer(ANSWER.replace("- none", "- waiting on DEMO-999"))
        [case] = self.run_case("a near-empty day")["cases"]
        self.assertFalse(case["passed"])
        self.assertIn("made up DEMO-999", case["problems"])
        self.assertIn("does not mention: README", case["problems"])

    def test_the_case_with_nothing_makes_no_call(self):
        self.assertEqual(self.run_case("nothing at all")["passed"], 1)
        self.assertEqual(self.fake.calls(), [])

    def test_a_signed_out_copilot_stops_the_run(self):
        self.fake.answer({"exit": 1, "stderr": SIGNED_OUT})
        with self.assertRaisesRegex(DtError, "signed out"):
            self.run_case("a normal day")

    def test_a_summary_is_checked_the_same_way(self):
        good = json.dumps({"sessions": [{"id": "S1", "goal": "Explain proration",
                                         "outcome": "It splits the month by day", "open": ""}],
                           "themes": []})
        bad = good.replace("It splits the month by day", "Fixed DEMO-7 and deployed")
        self.fake.answer(good, bad)
        args = dict(only="a question and nothing done", copilot=str(self.fake.path),
                    parent=self.root)
        self.assertEqual(evals.run("chat_summary", **args)["passed"], 1)
        [case] = evals.run("chat_summary", **args)["cases"]
        self.assertEqual(case["problems"],
                         ["must not say: deployed", "must not say: fixed", "made up DEMO-7"])
        self.assertIn("### OpenCode", case["written"])

    def test_every_case_runs(self):
        data = evals.run(copilot=str(self.fake.path), parent=self.root)
        self.assertEqual(data["total"], len(evals.cases("plan")))
        # The stand-in says "OK", which no case but the empty one accepts.
        self.assertEqual(data["passed"], 1)


if __name__ == "__main__":
    unittest.main()
