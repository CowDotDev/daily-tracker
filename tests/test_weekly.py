"""The weekly rollup: when it is written, and what goes in it (plan §9.4, §9.5, §19)."""

from __future__ import annotations

import datetime as dt
import json
import unittest

from test_llm import WithCopilot

from daily_tracker import coordination, evals, issues, ledger, markdown

WEEKLY = "Weekly/2026/2026-W52.md"
ALL = ("Highlights", "Accomplishments", "Meetings", "Open Todos", "Agent Work", "Tags", "Cost",
       "Brag Bullets")
WRAP = json.dumps({"wrapup_md": "### Accomplishments\n- shipped it\n### In progress\n- docs\n"
                                "### Candidates for tomorrow\n- tests",
                   "entry_tags": [], "note_tags": [], "day_topics": [], "suggested_new_tags": []})


def rollup(**fields) -> str:
    answer = {
        "highlights": ["The retry wrapper shipped"],
        "accomplishments": [{"project": "payments-api", "points": ["- [ ] Merged the wrapper"]}],
        "agent_work": ["Stabilised a flaky test"],
        "brag_bullets": ["CI is eight minutes faster"],
    } | fields
    return json.dumps(answer)


def note(day: str, sections: dict[str, str], front: str = "") -> str:
    body = "".join(f"## {name}\n{text}\n\n" for name, text in sections.items())
    return f"---\ntype: daily\ndate: {day}\n{front}---\n{body}"


def at(day: int, hour: int, minute: int = 0) -> dt.datetime:
    """A December 2026 moment on the vault's clock (Berlin, one ahead of UTC)."""
    return dt.datetime(2026, 12, day, hour - 1, minute, tzinfo=dt.timezone.utc)


class WithWeek(WithCopilot):
    def set(self, key: str, value: str) -> None:
        code, text = self.dt("settings", "set", "--scope", "vault", "--key", key,
                             "--value", value)
        self.assertEqual(code, 0, text)

    def week(self) -> None:
        """Two days of a week, one wrapped up and one not, and a meeting."""
        self.write("Daily/2026/2026-12-21.md", note("2026-12-21", {
            "Log": "- 09:00 a line the wrap-up already covers",
            "Agent Chat Summary": "- **Retry test**: stabilise it → it passes",
            "Wrap-Up": "### Accomplishments\n- merged the retry wrapper",
            "Tags": "- #ci → 09:00\n- #pr/412 → 09:00",
        }, "projects:\n  - payments-api\n"))
        self.write("Daily/2026/2026-12-22.md", note("2026-12-22", {
            "Todos": "- [ ] write the rollback notes\n- [x] already done",
            "Log": "- 10:00 looked at the oncall alert",
            "Tags": "- #CI → 10:00\n- #oncall → 10:00",
        }))
        self.write("Meetings/2026/2026-12-22 Sprint planning.md",
                   note("2026-12-22", {"Notes": "Ship it next week"}).replace("daily", "meeting"))

    def rollup(self, *args: str) -> tuple[int, dict]:
        return self.dt_json("week", *args)

    def section(self, name: str, path: str = WEEKLY) -> str:
        lines = markdown.split_lines(self.read(path))
        span = markdown.find_section(lines, name)
        return "".join(lines[span[0] + 1:span[1]]).strip() if span else ""

    def front(self, path: str = WEEKLY) -> dict:
        return markdown.read_frontmatter(self.read(path))

    def categories(self) -> list[str]:
        return [line["category"] for line in self.lines() if line.get("kind") == "tracker"]


class Written(WithWeek):
    def test_the_note_is_written_from_the_week(self):
        self.clock.moment = at(24, 18)
        self.week()
        self.fake.answer(rollup())
        code, result = self.rollup()
        self.assertEqual((code, result["status"], result["week"]), (0, "ran", "2026-W52"), result)
        self.assertEqual(result["path"], WEEKLY)
        text = self.read(WEEKLY)
        self.assertEqual(sorted(text.index(f"## {name}") for name in ALL),
                         [text.index(f"## {name}") for name in ALL])
        self.assertEqual(self.section("Highlights"), "- The retry wrapper shipped")
        self.assertEqual(self.section("Accomplishments"),
                         "### payments-api\n- Merged the wrapper")  # never a checkbox
        self.assertEqual(
            self.section("Meetings"),
            "- Tue 22 Dec [[Meetings/2026/2026-12-22 Sprint planning|Sprint planning]]")
        self.assertEqual(self.section("Open Todos"), "- write the rollback notes (2 days old)")
        self.assertEqual(self.section("Agent Work"), "- Stabilised a flaky test")
        self.assertIn("- #ci → [[Daily/2026/2026-12-21|Mon]], [[Daily/2026/2026-12-22|Tue]]",
                      self.section("Tags"))
        self.assertIn("- #pr/412 →", self.section("Tags"))
        self.assertEqual(self.section("Brag Bullets"), "- CI is eight minutes faster")
        front = self.front()
        self.assertEqual(front["tags"], ["weekly", "ci", "oncall", "pr/412"])
        self.assertEqual(front["projects"], ["payments-api"])
        self.assertEqual(str(front["week"]), "2026-W52")

    def test_the_prompt_prefers_summaries_to_raw_lines(self):
        self.clock.moment = at(24, 18)
        self.week()
        self.fake.answer(rollup())
        self.rollup()
        prompt = self.fake.calls()[0]["prompt"]
        self.assertIn("### Mon 21 Dec\nWrap-Up:\n### Accomplishments\n- merged the retry", prompt)
        self.assertNotIn("a line the wrap-up already covers", prompt)
        self.assertIn("looked at the oncall alert", prompt)  # no wrap-up: the Log stands in
        self.assertIn("“Sprint planning”: ## Notes Ship it next week", prompt)
        self.assertIn("of these names, spelled as here: payments-api, ci, oncall.",
                      " ".join(prompt.split()))
        self.assertNotIn("pr/412,", prompt)

    def test_a_group_that_is_no_project_is_asked_for_again(self):
        self.clock.moment = at(24, 18)
        self.week()
        made_up = rollup(accomplishments=[{"project": "warp-drive", "points": ["x"]}])
        self.fake.answer(made_up, rollup(accomplishments=[
            {"project": "Other", "points": ["Tidied up"]},
            {"project": "#oncall", "points": ["Quietened an alert"]}]))
        self.assertEqual(self.rollup()[1]["status"], "ran")
        self.assertEqual(len(self.fake.calls()), 2)
        self.assertEqual(self.section("Accomplishments"),
                         "### oncall\n- Quietened an alert\n\n### Other\n- Tidied up")

    def test_cost_by_category_day_and_device_and_the_agents_apart(self):
        self.week()
        for day, device, usd in ((14, "laptop", 0.004), (21, "laptop", 0.001),
                                 (22, "desktop", 0.002)):
            self.clock.moment = at(day, 12)
            ledger.append(self.ctx(), "costs", {
                "kind": "tracker", "category": "wrapup", "model": "claude-haiku-5.5",
                "est_usd": usd, "attempt": "first", "input_tokens": 10})
        ledger.append(self.ctx(), "costs", {
            "kind": "harness", "adapter": "codex", "sessions": 2, "input_tokens": 1500,
            "cached_tokens": 0, "cache_write_tokens": 0, "output_tokens": 500, "est_usd": 1.5})
        self.clock.moment = at(24, 18)
        self.fake.answer(rollup())
        self.rollup()
        cost = self.section("Cost")
        self.assertIn("(3 calls)", cost)  # the two days, and the rollup's own call
        self.assertIn("by task: wrap-up $0.0030 · weekly rollup $0.0003", cost)
        self.assertIn("by day: Mon $0.0010 · Tue $0.0020 · Thu $0.0003", cost)
        self.assertIn("by device: ", cost)
        self.assertIn("  - Codex: 2 sessions, 2.0k tokens, $1.5000", cost)
        self.assertIn("- The week before: dt $0.0040 (this week $0.0007 less) · your agents "
                      "$0.0000 (this week $1.5000 more)", cost)

    def test_an_empty_week_costs_nothing(self):
        self.clock.moment = at(24, 18)
        self.assertEqual(self.rollup()[1]["status"], "ran")
        self.assertEqual(self.fake.calls(), [])
        self.assertEqual(self.section("Highlights"), "- Nothing noted this week.")
        self.assertEqual(self.section("Meetings"), "- No meetings.")
        self.assertEqual(self.section("Open Todos"), "- Nothing open.")
        self.assertIn("- The week before: nothing recorded", self.section("Cost"))

    def test_a_rollup_before_the_week_is_over_does_not_count(self):
        self.clock.moment = at(22, 12)
        self.week()
        self.fake.answer(rollup(), rollup())
        code, result = self.rollup()
        self.assertEqual((code, result["partial"]), (0, True), result)
        self.assertNotIn("weekly_done", self.front())
        self.clock.moment = at(25, 18)  # Friday, past the wrap-up time
        result = self.rollup("--if-not-done")[1]
        self.assertEqual((result["status"], result["partial"]), ("ran", False))
        self.assertIs(self.front()["weekly_done"], True)
        self.assertEqual(self.rollup("--if-not-done")[1]["status"], "skipped")

    def test_any_day_of_a_week_names_it(self):
        self.week()
        self.clock.moment = at(29, 9)  # the Tuesday after
        self.fake.answer(rollup())
        result = self.rollup("--week", "last")[1]
        self.assertEqual((result["path"], result["partial"]), (WEEKLY, False))
        again = self.rollup("--week", "latest", "--if-not-done")[1]
        self.assertEqual((again["status"], again["week"]), ("skipped", "2026-W52"))
        self.assertEqual(self.rollup("--date", "2026-12-23", "--if-not-done")[1]["status"],
                         "skipped")
        self.assertEqual(self.rollup("--week", "2026-W52", "--date", "today")[0], 1)


class AtTheEndOfTheWeek(WithWeek):
    def setUp(self):
        super().setUp()
        self.set("calendar.holidays", "US")

    def wrap(self, *args: str) -> dict:
        code, result = self.dt_json("wrap", "--headless", *args)
        self.assertEqual(code, 0, result)
        return result

    def test_the_last_working_day_writes_it_even_before_a_holiday(self):
        self.week()
        self.clock.moment = at(23, 18)  # Wednesday
        self.fake.answer(WRAP)
        self.assertNotIn("weekly", self.wrap())
        self.clock.moment = at(24, 18)  # Christmas Eve; Friday is a holiday
        self.write("Daily/2026/2026-12-24.md",
                   note("2026-12-24", {"Log": "- 09:00 cut the release"}))
        self.fake.answer(WRAP, rollup())
        result = self.wrap()
        self.assertEqual((result["weekly"]["status"], result["weekly"]["week"]),
                         ("ran", "2026-W52"), result)
        self.assertIn("### Thu 24 Dec\nWrap-Up:", self.fake.calls()[-1]["prompt"])
        self.assertIs(self.front()["weekly_done"], True)
        self.assertIs(self.front()["weekly_wrapped"], True)

        self.fake.answer(WRAP)
        self.assertNotIn("weekly", self.wrap("--refresh"))
        self.assertEqual(self.categories().count("weekly"), 1)

    def test_one_written_without_that_days_wrap_up_is_written_again(self):
        self.week()
        self.clock.moment = at(24, 18)
        self.fake.answer(rollup())
        self.rollup()
        self.assertIs(self.front()["weekly_wrapped"], False)
        self.write("Daily/2026/2026-12-24.md",
                   note("2026-12-24", {"Log": "- 17:00 cut the release"}))
        self.fake.answer(WRAP, rollup(highlights=["Released"]))
        self.assertEqual(self.wrap()["weekly"]["status"], "ran")
        self.assertEqual(self.section("Highlights"), "- Released")

    def test_it_can_be_switched_off(self):
        self.set("flows.weekly_rollup", "false")
        self.clock.moment = at(24, 18)
        self.week()
        self.assertNotIn("weekly", self.wrap())

    def test_the_schedule_catches_up_when_no_wrap_up_ran(self):
        self.set("flows.auto_plan", "false")
        self.set("flows.auto_wrapup", "false")
        self.week()

        def due() -> list[str]:
            return [f["kind"] for f in coordination.flows_due(self.ctx())]

        for moment, found in ((at(23, 20), []), (at(24, 17, 30), []), (at(24, 17, 45), ["weekly"])):
            self.clock.moment = moment
            self.assertEqual(due(), found, moment)
        self.set("flows.primary_device", "another-device")
        self.assertEqual(due(), [])  # this one waits out a second grace period
        self.clock.moment = at(24, 18, 30)
        self.assertEqual(due(), ["weekly"])
        self.fake.answer(rollup())
        result = coordination.run_headless(self.ctx())
        self.assertEqual([(f["kind"], f["status"]) for f in result["flows"]], [("weekly", "ran")])
        self.assertEqual(due(), [])

    def test_the_fallback_job_writes_both_once(self):
        self.set("flows.auto_plan", "false")
        self.week()
        self.write("Daily/2026/2026-12-24.md",
                   note("2026-12-24", {"Log": "- 09:00 cut the release"}))
        self.clock.moment = at(24, 18, 30)
        self.fake.answer(WRAP, rollup())
        result = coordination.run_headless(self.ctx())
        self.assertEqual([(f["kind"], f["status"]) for f in result["flows"]], [("wrapup", "ran")])
        self.assertEqual(self.categories(), ["wrapup", "weekly"])


class MissedWeeks(WithWeek):
    """A week that ends with no rollup is pointed out until it is written or dismissed."""

    def missed(self) -> list[tuple[str, bool]]:
        code, status = self.dt_json("status")
        self.assertEqual(code, 0, status)
        return [(w["week"], w["early"]) for w in status["missed_weeks"]]

    def test_only_once_the_week_is_over(self):
        self.week()
        self.clock.moment = at(25, 20)  # Friday evening: the schedule still has its turn
        self.assertEqual(self.missed(), [])
        self.clock.moment = at(26, 9)  # Saturday
        self.assertEqual(self.missed(), [("2026-W52", False)])
        self.assertEqual(self.fake.calls(), [])  # nothing is spent by saying so

    def test_it_goes_once_written(self):
        self.week()
        self.clock.moment = at(29, 9)
        self.fake.answer(rollup())
        self.assertEqual(self.rollup("--week", "2026-W52", "--if-not-done")[1]["status"], "ran")
        self.assertEqual(self.missed(), [])

    def test_an_empty_week_is_not_pointed_out(self):
        self.write("Daily/2026/2026-12-23.md", note("2026-12-23", {
            "Wrap-Up": "- Nothing noted today.", "Log": "", "Cost": "- dt: $0.0000 (0 calls)"}))
        self.clock.moment = at(29, 9)
        self.assertEqual(self.missed(), [])

    def test_an_early_rollup_that_was_never_brought_up_to_date(self):
        self.week()
        self.clock.moment = at(22, 12)
        self.fake.answer(rollup())
        self.rollup()
        self.assertEqual(self.missed(), [])
        self.clock.moment = at(29, 9)
        self.assertEqual(self.missed(), [("2026-W52", True)])

    def test_dismissing_it_holds_on_every_device(self):
        self.week()
        self.clock.moment = at(29, 9)
        code, result = self.rollup("--week", "2026-W52", "--dismiss")
        self.assertEqual((code, result["status"]), (0, "dismissed"), result)
        self.assertEqual(self.missed(), [])
        self.assertFalse((self.vault / WEEKLY).exists())
        self.use_device("second")
        self.assertEqual(self.dt("init", "--vault", str(self.vault))[0], 0)
        self.assertEqual(self.missed(), [])
        self.assertEqual(self.rollup("--dismiss")[0], 1)  # which week is not guessed

    def test_not_while_it_is_an_issue_or_switched_off(self):
        self.week()
        self.clock.moment = at(29, 9)
        empty = rollup(highlights=[])
        self.fake.answer(empty, empty)
        self.assertEqual(self.rollup("--week", "2026-W52")[1]["status"], "issue")
        self.assertEqual(self.missed(), [])
        self.set("flows.weekly_rollup", "false")
        self.assertEqual(self.missed(), [])

    def test_weeks_from_before_the_vault_was_set_up_are_not(self):
        self.write("Daily/2026/2026-12-09.md", note("2026-12-09", {"Log": "- 09:00 old notes"}))
        self.clock.moment = at(29, 9)
        self.assertEqual(self.missed(), [])

    def test_no_further_back_than_four_weeks(self):
        self.week()
        self.clock.moment = dt.datetime(2027, 1, 19, 9, tzinfo=dt.timezone.utc)
        self.assertEqual(self.missed(), [("2026-W52", False)])
        self.clock.moment = dt.datetime(2027, 1, 26, 9, tzinfo=dt.timezone.utc)
        self.assertEqual(self.missed(), [])


class Trouble(WithWeek):
    def fail(self) -> dict:
        self.clock.moment = at(24, 18)
        self.week()
        empty = rollup(highlights=[])
        self.fake.answer(empty, empty)
        code, result = self.rollup()
        self.assertEqual((code, result["status"]), (1, "issue"), result)
        return result["issue"]

    def test_a_bad_answer_leaves_an_issue_in_the_weekly_note(self):
        issue = self.fail()
        self.assertEqual((issue["flow"], issue["label"], issue["path"], issue["date"]),
                         ("weekly", "Weekly rollup", WEEKLY, "2026-12-25"))
        self.assertIn("Weekly rollup needs attention", self.section("Highlights"))
        self.assertNotIn("weekly_done", self.front())
        self.assertEqual([i.id for i in issues.scan(self.ctx())], [issue["id"]])
        self.assertEqual(self.rollup("--if-not-done")[1]["status"], "issue")
        self.fake.answer(rollup())
        code, text = self.dt("issues", "retry", issue["id"])
        self.assertEqual(code, 0, text)
        self.assertEqual(self.section("Highlights"), "- The retry wrapper shipped")
        self.assertEqual(issues.scan(self.ctx()), [])

    def test_dismissing_it_leaves_the_week_to_you(self):
        issue = self.fail()
        self.clock.moment = at(29, 9)
        code, text = self.dt("issues", "dismiss", issue["id"])
        self.assertEqual(code, 0, text)
        self.assertEqual(self.section("Highlights"), "")
        self.assertIs(self.front()["weekly_done"], True)

    def test_a_rollup_that_fails_does_not_fail_the_wrap_up(self):
        self.clock.moment = at(25, 18)  # no holidays: Friday ends the week
        self.week()
        self.write("Daily/2026/2026-12-25.md",
                   note("2026-12-25", {"Log": "- 09:00 cut the release"}))
        empty = rollup(highlights=[])
        self.fake.answer(WRAP, empty, empty)
        code, result = self.dt_json("wrap", "--headless")
        self.assertEqual((code, result["status"], result["weekly"]["status"]), (0, "ran", "issue"))


class Eval(WithWeek):
    """`dt eval weekly` with the stand-in: the cases load and the checks judge."""

    def test_the_cases_run_and_say_what_is_wrong(self):
        self.fake.answer(rollup(highlights=["Reviewed two pull requests"], accomplishments=[
            {"project": "Other", "points": ["Reviewed two pull requests"]}],
            agent_work=[], brag_bullets=["Shipped it"]))
        found = evals.run("weekly", only="a quiet week", copilot=str(self.fake.path),
                          parent=self.root)
        self.assertIn("must not say: shipped", found["cases"][0]["problems"])
        self.assertGreaterEqual(len(evals.cases("weekly")), 9)


if __name__ == "__main__":
    unittest.main()
