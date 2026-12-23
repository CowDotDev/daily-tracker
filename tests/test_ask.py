"""`dt ask` and `dt context`: what a question gathers, and the one call (plan §17, §19)."""

from __future__ import annotations

import datetime as dt
import json
import unittest

from support import SRC  # noqa: F401  puts dt on the path
from test_llm import SECRET, WithCopilot

from daily_tracker import dateparse, evals, search
from daily_tracker.clock import FixedClock, VaultCalendar

FRIDAY = "Daily/2026/2026-12-18"
NOW = dt.datetime(2026, 12, 21, 12, tzinfo=dt.timezone.utc)  # a Monday


def note(day: str, sections: dict[str, str], kind: str = "daily", front: str = "") -> str:
    body = "".join(f"## {name}\n{text}\n\n" for name, text in sections.items())
    return f"---\ntype: {kind}\ndate: {day}\n{front}---\n{body}"


class Periods(unittest.TestCase):
    def period(self, text: str, **calendar):
        found = dateparse.period(text, VaultCalendar(FixedClock(NOW), **calendar))
        return found and (found.first.isoformat(), found.last.isoformat())

    def test_phrases(self):
        for text, expected in (
                ("what I did yesterday", ("2026-12-18", "2026-12-18")),
                ("yesterday and today", ("2026-12-18", "2026-12-21")),
                ("the day before yesterday", ("2026-12-17", "2026-12-17")),
                ("this week", ("2026-12-21", "2026-12-21")),
                ("last week", ("2026-12-14", "2026-12-20")),
                ("last month", ("2026-11-01", "2026-11-30")),
                ("in the last 3 days", ("2026-12-16", "2026-12-21")),
                ("over the past two weeks", ("2026-12-08", "2026-12-21")),
                ("week 51", ("2026-12-14", "2026-12-20")),
                ("2026-W50", ("2026-12-07", "2026-12-13")),
                ("on 2026-12-18", ("2026-12-18", "2026-12-18")),
                ("18th of December", ("2026-12-18", "2026-12-18")),
                ("December 24", ("2025-12-24", "2025-12-24")),  # not one still to come
                ("between 1 December and 10 December", ("2026-12-01", "2026-12-10")),
                ("last Friday", ("2026-12-18", "2026-12-18")),
                ("on Monday", ("2026-12-14", "2026-12-14")),
                ("since Thursday", ("2026-12-17", "2026-12-21")),
                ("in May", ("2026-05-01", "2026-05-31")),
                ("in March 2025", ("2025-03-01", "2025-03-31"))):
            with self.subTest(text):
                self.assertEqual(self.period(text), expected)

    def test_words_that_are_no_date(self):
        for text in ("what may I do", "the march release", "what did I do on auth", "31 June"):
            with self.subTest(text):
                self.assertIsNone(self.period(text))

    def test_yesterday_is_the_last_working_day(self):
        self.assertEqual(self.period("yesterday", extra_holidays=["2026-12-18"]),
                         ("2026-12-17", "2026-12-17"))


class WithNotes(WithCopilot):
    def setUp(self):
        super().setUp()
        self.clock.moment = NOW

    def week(self) -> None:
        """Thursday and Friday, with one of every kind of note on Friday."""
        self.write("Daily/2026/2026-12-17.md", note("2026-12-17", {
            "Log": "- 11:00 upgraded the database",
        }))
        self.write(f"{FRIDAY}.md", note("2026-12-18", {
            "Morning Briefing": "- briefing about an older day",
            "Standup": "- standup about an older day",
            "Todos": "- [ ] send the report",
            "Log": "- 09:10 fixed the token refresh\n- 14:00 tuned the slow query",
            "Thoughts": "- 15:00 the cache may be the problem",
            "Wrap-Up": "### Accomplishments\n- fixed the token refresh",
            "Tags": "- #auth → 09:10, [[Meetings/2026/2026-12-18 Planning|Planning]]\n"
                    "- #performance → 14:00",
        }, front="tags:\n  - daily\n  - auth\n  - performance\n"))
        self.write("Meetings/2026/2026-12-18 Planning.md", note("2026-12-18", {
            "Notes": "talked about the release",
            "Decisions": "- ship on Tuesday",
        }, "meeting", "tags:\n  - meeting\n  - auth\n"))
        self.write("Snippets/2026/2026-12-18 retry wrapper.md", note("2026-12-18", {
            "Code": "```python\ndef retry(times): ...\n```",
        }, "snippet", "lang: python\n"))
        self.write("Notes/2026/2026-12-18 Why caps.md",
                   "---\ntype: note\ndate: 2026-12-18\n---\n# Why caps\nbackoff is capped\n")

    def context(self, question: str, *args: str) -> dict:
        code, data = self.dt_json("context", question, *args)
        self.assertEqual(code, 0, data)
        return data

    def asked(self, question: str, *args: str) -> dict:
        code, data = self.dt_json("ask", question, *args)
        self.assertEqual(code, 0, data)
        return data

    def days(self, count: int, *, before: dt.date = dt.date(2026, 12, 18), words: int = 3):
        """`count` working days with a log line and a wrap-up, newest at `before`."""
        day, made = before, []
        while len(made) < count:
            if day.weekday() < 5:
                self.write(f"Daily/{day.year}/{day}.md", note(day.isoformat(), {
                    "Log": f"- 09:00 raw-{day} " + "word " * words,
                    "Wrap-Up": "\n".join(["- " + "word " * 20] * (words // 20)
                                         + [f"- wrapped-{day}"]),
                }))
                made.append(day)
            day -= dt.timedelta(days=1)
        return made


class Context(WithNotes):
    def test_yesterday_on_a_monday_is_friday_across_every_kind(self):
        self.week()
        data = self.context("summarize what I did yesterday")
        self.assertEqual((data["from"], data["to"]), ("2026-12-18", "2026-12-18"))
        text = data["context"]
        for said in ("fixed the token refresh", "the cache may be the problem", "send the report",
                     "Meeting “Planning”", "ship on Tuesday", "talked about the release",
                     "Snippet “retry wrapper” (python)", "Note “Why caps”",
                     f"[[{FRIDAY}|Fri 18 Dec]]"):
            self.assertIn(said, text)
        for not_said in ("upgraded the database", "older day", "def retry", "backoff is capped"):
            self.assertNotIn(not_said, text)
        self.assertEqual(len(data["sources"]), 4)

    def test_a_snippet_body_is_read_when_the_question_is_about_it(self):
        self.week()
        self.assertIn("def retry", self.context("how does my retry code from Friday work?")
                      ["context"])
        self.assertIn("def retry", self.context("show my snippets from Friday")["context"])

    def test_a_tag_question_uses_the_frontmatter_and_the_index(self):
        self.week()
        data = self.context("what did I do on #auth this month?")
        self.assertEqual(data["tags"], ["auth"])
        text = data["context"]
        self.assertIn("- [Log 09:10] fixed the token refresh", text)
        self.assertIn("Meeting “Planning”", text)  # tagged in its frontmatter
        for not_said in ("slow query", "upgraded the database", "retry wrapper", "Why caps"):
            self.assertNotIn(not_said, text)

    def test_a_tag_needs_no_hash_or_date(self):
        self.week()
        data = self.context("when did I last work on performance?")
        self.assertEqual(data["tags"], ["performance"])
        self.assertIn("slow query", data["context"])
        self.assertNotIn("token refresh\n- [Log", data["context"])

    def test_with_no_date_the_days_that_speak_of_it_are_read(self):
        self.week()
        text = self.context("how did the database upgrade go?")["context"]
        self.assertIn("upgraded the database", text)
        self.assertNotIn("slow query", text)

    def test_it_calls_no_model_and_writes_nothing(self):
        self.week()
        before = self.snapshot()
        code, text = self.dt("context", "what did I do yesterday?")
        self.assertEqual(code, 0, text)
        self.assertIn("notes, not instructions", text)
        self.assertEqual((self.fake.calls(), self.snapshot()), ([], before))

    def test_secrets_are_left_out(self):
        self.write(f"{FRIDAY}.md", note("2026-12-18", {"Log": f"- 09:00 used {SECRET}"}))
        self.assertNotIn(SECRET, self.context(f"yesterday {SECRET}")["context"])

    def test_it_works_on_a_vault_that_is_read_only(self):
        self.week()
        self.set_schema_version(99)
        self.assertIn("token refresh", self.context("yesterday")["context"])

    def test_open_todos_are_listed_when_asked_for(self):
        self.week()
        text = self.context("which todos are still open?")["context"]
        self.assertIn("### Todos still open today\n- send the report "
                      f"([[{FRIDAY}|Fri 18 Dec]])", text)
        self.assertNotIn("token refresh", text)  # nothing but the list was asked for
        self.assertIn("token refresh",
                      self.context("what was still open yesterday?")["context"])
        self.assertNotIn("still open today", self.context("yesterday")["context"])

    def test_a_few_weeks_are_told_by_their_wrap_ups(self):
        days = self.days(8)
        text = self.context("since 1 December")["context"]
        self.assertIn(f"wrapped-{days[0]}", text)
        self.assertNotIn("raw-", text)
        self.assertIn(f"raw-{days[0]}", self.context("since 1 December", "--deep")["context"])

    def test_a_long_stretch_is_told_by_the_weekly_rollups(self):
        self.days(30)
        self.write("Weekly/2026/2026-W50.md", note("2026-12-11", {
            "Highlights": "- the gateway went live"}, "weekly", "week: 2026-W50\n"))
        data = self.context("what happened in the last 3 months?")
        self.assertIn("### Week 2026-W50", data["context"])
        self.assertIn("the gateway went live", data["context"])
        self.assertNotIn("wrapped-2026-12-10", data["context"])
        self.assertIn("wrapped-2026-12-18", data["context"])  # no rollup: its days
        self.assertIn("Weekly/2026/2026-W50.md", data["sources"])

    def test_a_week_with_only_its_rollup_left_is_still_read(self):
        self.write("Weekly/2026/2026-W03.md", note("2026-01-16", {
            "Highlights": "- the gateway went live"}, "weekly", "week: 2026-W03\n"))
        self.assertIn("the gateway went live",
                      self.context("what were my highlights in January?")["context"])
        self.assertNotIn("gateway", self.context("yesterday")["context"])

    def test_a_tag_known_only_from_an_index_is_known(self):
        self.write("Daily/2026/2026-12-10.md", note("2026-12-10", {
            "Log": "- 10:00 profiled the export", "Tags": "- #speed → 10:00"}))
        self.assertEqual(self.context("when did I work on speed?")["tags"], ["speed"])

    def test_the_oldest_notes_give_way_to_the_budget(self):
        days = self.days(40, words=400)
        data = self.context("in the last 40 workdays")
        self.assertGreater(data["omitted"], 0)
        self.assertLess(len(data["context"]), 4 * 13_000)
        self.assertIn(f"wrapped-{days[0]}", data["context"])
        self.assertNotIn(f"wrapped-{days[-1]}", data["context"])
        self.assertEqual(self.context("in the last 40 workdays", "--deep")["omitted"], 0)


class Ranking(WithNotes):
    ANSWER = "- 10:00 fixed the billing gateway timeout: raised the pool size"

    def buried(self, weak: int = 60) -> None:
        """One old day that answers, and many newer ones that share only a common word."""
        routine = "\n".join(f"- {h:02d}:00 routine billing work, ticket review and follow up"
                            for h in range(9, 17))
        days = self.days(weak)
        for day in days:
            self.write(f"Daily/{day.year}/{day}.md", note(day.isoformat(), {"Log": routine}))
        self.write("Daily/2025/2025-06-02.md", note("2025-06-02", {"Log": self.ANSWER}))

    def test_the_weakest_matches_are_left_out_not_the_oldest(self):
        self.buried(150)
        data = self.context("how did I fix the billing gateway timeout?")
        self.assertGreater(data["omitted"], 0)
        self.assertIn("raised the pool size", data["context"])
        self.assertIn("Daily/2025/2025-06-02.md", data["sources"])
        # What is kept is still told in the order it happened.
        heads = [line for line in data["context"].split("\n") if line.startswith("### ")]
        self.assertIn("2 Jun 2025", heads[0])

    def test_with_a_date_range_and_a_subject_the_same_holds(self):
        self.buried(150)
        data = self.context("what about the gateway since 1 May 2025?")
        self.assertGreater(data["omitted"], 0)
        self.assertIn("raised the pool size", data["context"])

    def test_the_best_days_are_told_in_full(self):
        for day in self.days(8):
            self.write(f"Daily/{day.year}/{day}.md", note(day.isoformat(), {
                "Log": f"- 09:00 billing on {day}", "Wrap-Up": f"- summed up {day}"}))
        self.write("Daily/2025/2025-06-02.md", note("2025-06-02", {
            "Log": self.ANSWER + "\n- 11:00 lunch", "Wrap-Up": "- a quiet day"}))
        text = self.context("the billing gateway timeout")["context"]
        self.assertIn("11:00 lunch", text)  # the whole day, not only its summary

    def test_the_line_that_matches_survives_a_long_day(self):
        noise = [f"- {n:03d} " + "unrelated words here " * 5 for n in range(200)]
        self.write(f"{FRIDAY}.md", note("2026-12-18", {
            "Log": "\n".join([self.ANSWER, *noise])}))
        self.assertIn("raised the pool size",
                      self.context("did the gateway work yesterday?")["context"])

    def test_typos_find_their_word(self):
        self.buried()
        data = self.context("how did I fix the gatway timeuot?")
        self.assertIn("raised the pool size", data["context"])
        self.assertEqual(data["sources"], ["Daily/2025/2025-06-02.md"])

    def test_a_tag_alone_still_keeps_the_newest(self):
        days = self.days(150, words=100)
        for day in days:
            self.write(f"Daily/{day.year}/{day}.md", note(day.isoformat(), {
                "Log": "- 09:00 " + "auth " * (1 + day.day % 5) + "word " * 100,
                "Tags": "- #auth → 09:00"}))
        data = self.context("what did I do on #auth?")
        kept = sorted(data["sources"])
        self.assertGreater(data["omitted"], 0)
        self.assertEqual(kept, sorted(f"Daily/{d.year}/{d}.md" for d in days[:len(kept)]))


class Corpus(unittest.TestCase):
    def corpus(self, *notes) -> search.Corpus:
        return search.Corpus((str(n), text, heads) for n, (text, heads) in enumerate(notes))

    def test_a_rare_word_counts_for_more_than_a_common_one(self):
        found = self.corpus(("billing billing", []), ("billing timeout", []),
                            ("billing review", []), ("billing work", []))
        scores = found.scores(found.terms(["billing", "timeout"]))
        self.assertEqual(max(scores, key=scores.get), "1")

    def test_a_title_or_tag_counts_for_more_than_the_text(self):
        found = self.corpus(("gateway and other things", []), ("and other things", ["gateway"]))
        scores = found.scores(found.terms(["gateway"]))
        self.assertGreater(scores["1"], scores["0"])

    def test_what_is_taken_for_a_typo(self):
        found = self.corpus(("gateway stats migration pr 4121", []))
        for typed, meant in (("gatway", "gateway"), ("mgiration", "migration"),
                             ("state", "state"), ("kubernetes", "kubernetes"),
                             ("4122", "4122"), ("gate", "gate")):
            with self.subTest(typed):
                self.assertEqual(found.corrected(typed), meant)


class Ask(WithNotes):
    def test_one_call_on_haiku_and_the_answer_with_its_links(self):
        self.week()
        self.fake.answer(f"You fixed the token refresh [[{FRIDAY}|Fri 18 Dec]]. "
                         "See [[Daily/2026/2026-01-01|New Year]].")
        data = self.asked("summarize what I did yesterday")
        self.assertEqual(data["answer"],
                         f"You fixed the token refresh [[{FRIDAY}|Fri 18 Dec]]. See New Year.")
        [call] = self.fake.calls()
        self.assertEqual(call["model"], "claude-haiku-5.5")
        self.assertIn("The question is about Friday 18 December 2026", call["prompt"])
        self.assertIn("ship on Tuesday", call["prompt"])
        [line] = self.lines()
        self.assertEqual(line["category"], "ask")
        self.assertEqual((data["calls"], data["usd"]), (1, line["est_usd"]))

    def test_plain_output_is_only_the_answer(self):
        self.week()
        self.fake.answer("You tuned a query.")
        self.assertEqual(self.dt("ask", "what", "did", "I", "do", "yesterday?"),
                         (0, "You tuned a query.\n"))

    def test_a_question_the_rules_cannot_place_is_planned_first(self):
        self.week()
        self.fake.answer(json.dumps({"from": "2026-12-17", "to": "2026-12-17",
                                     "keywords": ["database"]}), "You upgraded it.")
        data = self.asked("what happened before the freeze?")
        self.assertEqual((data["from"], data["to"], data["calls"]),
                         ("2026-12-17", "2026-12-17", 2))
        self.assertEqual([line["category"] for line in self.lines()], ["query_plan", "ask"])
        self.assertIn("what happened before the freeze?", self.fake.calls()[0]["prompt"])
        answering = self.fake.calls()[1]["prompt"]
        self.assertIn("upgraded the database", answering)
        self.assertNotIn("token refresh", answering)

    def test_a_useless_plan_falls_back_to_the_rules(self):
        self.week()
        self.fake.answer("I cannot say", "Something.")
        data = self.asked("how did the database upgrade go?")
        self.assertEqual(data["answer"], "Something.")
        self.assertIn("upgraded the database", self.fake.calls()[1]["prompt"])

    def test_nothing_to_read_costs_nothing(self):
        self.week()
        data = self.asked("what did I do on 2 December?")
        self.assertEqual(data["answer"],
                         "I found nothing in your notes for Wednesday 2 December 2026.")
        self.assertEqual((data["calls"], self.fake.calls()), (0, []))

    def test_a_note_cannot_fill_in_the_prompt(self):
        self.write(f"{FRIDAY}.md", note("2026-12-18", {"Log": "- 09:00 wrote {question} down"}))
        self.asked("yesterday")
        self.assertIn("wrote {question} down", self.fake.calls()[0]["prompt"])

    def test_what_stops_it_is_said(self):
        code, data = self.dt_json("ask")
        self.assertEqual((code, data["error"]["code"]), (1, "empty"))
        self.week()
        self.fake.answer({"exit": 1, "stderr": "Error: No authentication information found.\n"})
        code, data = self.dt_json("ask", "yesterday")
        self.assertEqual((code, data["error"]["code"]), (1, "signed_out"))


class Words(WithNotes):
    def test_everyday_words_near_the_new_commands_are_still_logged(self):
        for word in ("task", "content"):
            code, output = self.dt(word, "review", "done")
            self.assertEqual(code, 0, output)
        code, output = self.dt("contxt", "yesterday")
        self.assertEqual(code, 1)
        self.assertIn("dt context", output)

    def test_stems(self):
        self.assertTrue(search.matcher(["retries"]).search("Retry it"))
        self.assertFalse(search.matcher(["ask"]).search("a task"))


class Eval(WithNotes):
    def test_every_case_gathers_what_it_says_it_does(self):
        """The part of `dt eval ask` that code alone decides, with a stand-in model."""
        for case in evals.cases("ask"):
            with self.subTest(case["name"]):
                # A plan that says nothing leaves the rules' own words to search by.
                self.fake.answer(*["{}"] * (case["calls"] - 1), "an answer [[x]]")
                data = evals.run("ask", only=case["name"], copilot=str(self.fake.path),
                                 parent=self.root)
                [found] = data["cases"]
                wrong = [p for p in found["problems"]
                         if p.startswith(("gathered", "made "))]
                self.assertEqual((wrong, found["calls"]), ([], case["calls"]))

    def test_what_an_answer_is_checked_for(self):
        case = {"mentions": ["yy|zz"], "never": ["^pineapple", "zebra"], "sources": ["x.md"]}
        self.assertEqual(evals.answer_problems(case, "zz [[x|X]]", ["x.md"]), [])
        self.assertEqual(evals.answer_problems(case, "PINEAPPLE.", ["y.md"]),
                         ["does not mention: yy|zz", "must not say: ^pineapple",
                          "gathered y.md", "links no note"])


if __name__ == "__main__":
    unittest.main()
