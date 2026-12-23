"""The wrap-up, automatic tagging and `dt tags` (plan §5.6, §8.4, §9.4)."""

from __future__ import annotations

import datetime as dt
import json
import os
import re
import unittest

from support import MONDAY
from test_llm import WithCopilot
from test_plan import ANSWER

import harness_fixtures as fixtures
from harness_fixtures import Fake, Tokens, home_in

from daily_tracker import coordination, evals, flows, issues, markdown, schedule, tagging

DAY = MONDAY.date()
NOTE = "Daily/2026/2026-12-21.md"
EVENING = MONDAY.replace(hour=17, minute=30)  # 18:30 in Berlin, after the wrap-up time
HAIKU, SONNET = "claude-haiku-5.5", "claude-sonnet-5.5"
MINE = ("Plan", "Todos", "Log", "Thoughts", "Meetings")

SUMMARY = json.dumps({"sessions": [{"id": "S1", "goal": "stabilise a test",
                                    "outcome": "it passes", "open": ""}],
                      "themes": ["testing"]})
WRAP_MD = ("### Accomplishments\n- [ ] merged the retry wrapper\n### In progress\n- alerts\n"
           "### Candidates for tomorrow\n- release notes")


def wrap(**fields) -> str:
    answer = {"wrapup_md": WRAP_MD, "entry_tags": [], "note_tags": [], "day_topics": [],
              "suggested_new_tags": []} | fields
    return json.dumps(answer)


class WithDay(WithCopilot):
    def setUp(self):
        super().setUp()
        home_in(self.root)
        self.codex = fixtures.Codex(self.root / "codex")
        self.device_setting("harness.adapters.codex.path", str(self.codex.path()))
        self.clock.moment = EVENING
        # Captures come from a repository, so that the ledger knows one.
        repo = self.folder("payments-api")
        (repo / ".git").mkdir()
        before = os.getcwd()
        os.chdir(repo)
        self.addCleanup(os.chdir, before)

    def device_setting(self, key: str, value: str):
        code, text = self.dt("settings", "set", "--scope", "device", "--key", key,
                             "--value", value)
        self.assertEqual(code, 0, text)

    def set(self, key: str, value):
        value = value if isinstance(value, str) else json.dumps(value)
        code, text = self.dt("settings", "set", "--scope", "vault", "--key", key,
                             "--value", value)
        self.assertEqual(code, 0, text)

    def session(self):
        self.codex.write(Fake("a", title="Retry test").user("21 09:00", "stabilise the retry test")
                         .agent("21 09:30", "Done, and the tests pass", Tokens(100, 0, 0, 20)))

    def day(self):
        """A day with one of everything you can write."""
        for command in (("merged the retry wrapper, see PR #412",),
                        ("paired on DEMO-142 #release/1-4-2",),
                        ("t:", "write the rollback notes"),
                        ("th:", "the oauth flow wants a second look"),
                        ("meeting", "Sprint planning", "--notes", "Ship DEMO-142 next week",
                         "--open", "none")):
            code, text = self.dt(*command)
            self.assertEqual(code, 0, text)
        self.session()

    def wrap(self, *args: str) -> tuple[int, dict]:
        return self.dt_json("wrap", "--headless", *args)

    def section(self, name: str, path: str = NOTE) -> str:
        lines = markdown.split_lines(self.read(path))
        span = markdown.find_section(lines, name)
        return "".join(lines[span[0] + 1:span[1]]).strip() if span else ""

    def mine(self) -> dict[str, str]:
        """Your own sections, byte for byte."""
        lines = markdown.split_lines(self.read(NOTE))
        found = {}
        for name in MINE:
            span = markdown.find_section(lines, name)
            found[name] = "".join(lines[span[0]:span[1]])
        return found

    def front(self, path: str = NOTE) -> dict:
        return markdown.read_frontmatter(self.read(path))

    def meeting(self) -> str:
        return "Meetings/2026/2026-12-21 Sprint planning.md"

    def categories(self) -> list[tuple[str, str]]:
        return [(line["category"], line["attempt"]) for line in self.lines()
                if line.get("kind") == "tracker"]


class Success(WithDay):
    def test_the_sections_are_written_in_order_and_the_day_is_done(self):
        self.day()
        self.set("tags.vocabulary", ["ci", "auth"])
        before = self.mine()
        note_body = self.read(self.meeting()).split("\n---\n", 1)[1]
        self.fake.answer(SUMMARY, wrap(
            entry_tags=[{"id": "E1", "tags": ["#CI"]}], note_tags=[{"id": "N1", "tags": ["ci"]}],
            day_topics=["auth"], suggested_new_tags=[{"tag": "Rollback plans", "ids": ["E1"]}]))
        code, result = self.wrap()
        self.assertEqual((code, result["status"]), (0, "ran"), result)
        self.assertEqual((result["sessions"], result["entries"]), (1, 4))
        self.assertGreater(result["usd"], 0)

        text = self.read(NOTE)
        at = [text.index(f"## {name}") for name in
              ("Agent Chat Summary", "Wrap-Up", "Tags", "Cost")]
        self.assertEqual(at, sorted(at))
        self.assertIn("**Retry test**", self.section("Agent Chat Summary"))
        self.assertIn("### Accomplishments\n- merged the retry wrapper\n", self.section("Wrap-Up"))
        self.assertNotIn("[ ]", self.section("Wrap-Up"))  # never a todo

        self.assertEqual(self.mine(), before)
        self.assertEqual(self.read(self.meeting()).split("\n---\n", 1)[1], note_body)

        front = self.front()
        self.assertIs(front["wrapup_done"], True)
        self.assertEqual(front["projects"], ["payments-api"])
        self.assertEqual(front["topics"], ["auth"])
        self.assertEqual(front["tags"],
                         ["daily", "auth", "ci", "pr/412", "release/1-4-2", "ticket/DEMO-142"])
        self.assertEqual(self.front(self.meeting())["tags"],
                         ["meeting", "ticket/DEMO-142", "ci"])

        tags = self.section("Tags")
        link = "[[Meetings/2026/2026-12-21 Sprint planning|Sprint planning]]"
        todo = "“write the rollback notes”"  # E1: todos are read first
        self.assertIn(f"- #ci → {todo}, {link}", tags)
        self.assertIn(f"- #ticket/DEMO-142 → 18:30, {link}", tags)
        self.assertIn("- #auth\n", tags)
        self.assertIn(f"### Suggested (not applied)\n- Rollback-plans → {todo}", tags)
        self.assertNotIn("#Rollback", text)  # only ever suggested

        cost = self.section("Cost")
        self.assertIn("(2 calls)", cost)
        self.assertIn("by task: agent summary $", cost)
        self.assertIn("  - Codex: 1 session, 120 tokens", cost)

    def test_windows_line_endings_survive(self):
        self.day()
        text = self.read(NOTE).replace("\n", "\r\n")
        self.write(NOTE, text)
        before = self.mine()
        self.fake.answer(SUMMARY, wrap())
        self.assertEqual(self.wrap()[0], 0)
        self.assertEqual(self.mine(), before)
        self.assertNotRegex(self.read(NOTE), r"(?<!\r)\n")

    def test_the_prompt_carries_the_day_with_ids(self):
        self.day()
        self.fake.answer(SUMMARY, wrap())
        self.wrap()
        prompt = self.fake.calls()[1]["prompt"]
        self.assertIn("[E1] (Todos) write the rollback notes", prompt)
        self.assertIn("(Log 18:30) merged the retry wrapper", prompt)
        self.assertIn("[N1] meeting “Sprint planning”", prompt)
        self.assertIn("**Retry test**", prompt)
        self.assertNotIn("Sprint planning|", prompt)  # the link line is the note itself

    def test_an_empty_day_costs_nothing(self):
        code, result = self.wrap()
        self.assertEqual((code, result["status"]), (0, "ran"))
        self.assertEqual(self.fake.calls(), [])
        self.assertEqual(self.section("Wrap-Up"), "- Nothing noted today.")
        self.assertEqual(self.section("Tags"), "- no tags")
        self.assertIn("(0 calls)", self.section("Cost"))

    def test_done_means_no_prompt_and_no_second_run_anywhere(self):
        self.set("checkins.enabled", "true")
        self.day()
        self.fake.answer(SUMMARY, wrap())
        self.wrap()
        ctx = self.ctx()
        self.assertEqual([f["kind"] for f in coordination.flows_due(ctx) if f["kind"] == "wrapup"],
                         [])
        flags, _ = schedule.day_flags(ctx, DAY)
        self.assertTrue(flags["wrapup_done"])
        code, result = self.wrap("--if-not-done")
        self.assertEqual(result["status"], "skipped")
        self.assertEqual(len(self.fake.calls()), 2)

    def test_the_fallback_job_wraps_up(self):
        self.day()
        self.fake.answer(SUMMARY, wrap())
        result = coordination.run_headless(self.ctx())
        self.assertIn(("wrapup", "ran"), [(f["kind"], f["status"]) for f in result["flows"]])

    def test_with_no_sessions_here_another_devices_summary_stays(self):
        self.dt("my own line")
        self.write(NOTE, markdown.replace_section(
            self.read(NOTE), "Agent Chat Summary", "- **From the laptop**", [], "\n"))
        self.fake.answer(wrap())
        self.assertEqual(self.wrap()[0], 0)
        self.assertEqual(self.section("Agent Chat Summary"), "- **From the laptop**")
        self.assertIn("From the laptop", self.fake.calls()[0]["prompt"])


class LaterNews(WithDay):
    """A later session finishes what an earlier one left open: both calls are told."""

    def test_the_wrap_up_and_the_briefing_see_which_session_was_later(self):
        # The one that finishes starts first: what counts is when it was last active.
        claude = fixtures.ClaudeCode(self.root / "claude-code")
        self.device_setting("harness.adapters.claude-code.path", str(claude.path()))
        claude.write(Fake("b", title="Export release")
                     .user("21 07:30", "plan the export release")
                     .agent("21 10:20", "Committed, pushed and merged the export"))
        self.codex.write(Fake("a", title="Export button")
                         .user("21 08:00", "add the export button")
                         .agent("21 08:40", "Built the export button; it is not committed"))
        self.fake.answer(
            json.dumps({"sessions": [
                {"id": "S1", "goal": "add export", "outcome": "built, uncommitted",
                 "open": "commit the export"},
                {"id": "S2", "goal": "release export", "outcome": "merged", "open": ""}],
                "themes": ["export"]}),
            wrap(), ANSWER)
        self.assertEqual(self.wrap()[0], 0)
        summary_call, wrap_call = (call["prompt"] for call in self.fake.calls())

        earlier, later = "Export button · 09:00–09:40", "Export release · 08:30–11:20"
        self.assertLess(summary_call.index(earlier), summary_call.index(later))
        self.assertIn("a later\nsession says is newer", summary_call)
        self.assertIn("it is no longer open", summary_call)

        earlier = ("**Export button** (payments-api, CLI, 09:00–09:40): add export → built, "
                   "uncommitted\n  - Open: commit the export")
        later = "**Export release** (payments-api, CLI, 08:30–11:20): release export → merged"
        self.assertLess(wrap_call.index(earlier), wrap_call.index(later))
        self.assertIn("The one that ended later is newer", wrap_call)

        self.clock.moment = MONDAY + dt.timedelta(days=1, hours=-7)  # Tuesday, 09:00 in Berlin
        result = flows.execute(self.ctx(), "plan", DAY + dt.timedelta(days=1), flows.Options())
        self.assertEqual(result["status"], "ran", result)
        briefing_call = self.fake.calls()[-1]["prompt"]
        self.assertLess(briefing_call.index(earlier), briefing_call.index(later))
        self.assertIn("the one that ended later is newer", briefing_call)
        self.assertIn("never give it as open", briefing_call)


class ForTheApp(WithDay):
    """The lines and names the app reads (app/src/controller/evening.rs, app/src/issue.rs)."""

    def test_progress_is_a_line_for_each_step_then_the_reply(self):
        self.day()
        self.fake.answer(SUMMARY, wrap())
        code, output = self.dt("wrap", "--headless", "--progress", "--json")
        lines = [json.loads(line) for line in output.strip().split("\n")]
        self.assertEqual(code, 0, output)
        self.assertEqual(lines[:-1], [{"progress": "chat_summary"},
                                      {"progress": "wrapup", "sessions": 1}, {"progress": "cost"}])
        self.assertEqual({"ok", "status", "path", "sessions", "entries", "usd", "warnings"}
                         - set(lines[-1]), set())

    def test_an_issue_is_shown_with_everything_the_panel_says(self):
        self.day()
        self.fake.answer(SUMMARY, "no object", "still none")
        self.wrap()
        [listed] = self.dt_json("status")[1]["issues"]
        self.assertEqual({"id", "label", "date"} - set(listed), set())
        shown = self.dt_json("issues", "show", listed["id"])[1]
        self.assertEqual({"label", "step", "date", "class", "message", "attempts", "cost", "path"}
                         - set(shown["issue"]), set())
        self.assertEqual({"checks", "answer", "code", "at"} - set(shown["details"]), set())
        self.assertEqual(shown["estimates"]["retry"]["model"], HAIKU)
        self.set("llm.flow_models.wrapup", SONNET)
        after = self.dt_json("issues", "show", listed["id"])[1]
        # The attempts keep their model; only the next retry changes.
        self.assertIs(after["always"], True)
        self.assertEqual((after["model_label"], after["estimates"]["retry"]["model"]),
                         ("Haiku 5.5", SONNET))
        self.assertEqual(shown["estimates"]["escalate"]["model"], SONNET)
        self.assertIs(shown["always"], False)
        self.assertGreater(shown["estimates"]["escalate"]["usd"], 0)


class Failure(WithDay):
    def fail(self) -> dict:
        self.day()
        self.fake.answer(SUMMARY, "no object", "still none")
        code, result = self.wrap()
        self.assertEqual((code, result["status"]), (1, "issue"), result)
        return result

    def test_a_failed_wrap_up_leaves_a_placeholder_and_keeps_the_rest(self):
        before_lines = None
        self.day()
        before_lines = self.mine()
        self.fake.answer(SUMMARY, "no object", "still none")
        code, result = self.wrap()
        self.assertEqual((code, result["class"], result["step"]), (1, "quality", "wrapup"))
        self.assertIn("> [!warning] Wrap-up needs attention", self.section("Wrap-Up"))
        self.assertIn("**Retry test**", self.section("Agent Chat Summary"))
        self.assertIn("#pr/412", self.section("Tags"))
        self.assertIn("(3 calls)", self.section("Cost"))
        self.assertIs(self.front()["wrapup_done"], False)
        self.assertEqual(self.mine(), before_lines)
        [issue] = self.dt_json("status")[1]["issues"]
        self.assertEqual((issue["label"], issue["step"]), ("Wrap-up", "wrapup"))

    def test_a_tag_outside_the_vocabulary_is_a_failed_check(self):
        self.day()
        self.set("tags.vocabulary", ["ci"])
        bad = wrap(day_topics=["invented"])
        self.fake.answer(SUMMARY, bad, bad)
        self.assertEqual(self.wrap()[1]["class"], "quality")
        self.assertIn("Only tags from your vocabulary", self.fake.calls()[2]["prompt"])
        self.assertNotIn("invented", self.read(NOTE))

    def test_retry_with_sonnet_runs_only_the_failed_step(self):
        issue = self.fail()["issue"]
        self.fake.answer(wrap())
        code, result = self.dt_json("issues", "retry", issue["id"], "--model", SONNET)
        self.assertEqual((code, result["status"]), (0, "ran"), result)
        self.assertGreater(result["usd"], 0)  # the app says what a retry cost
        self.assertEqual([call["model"] for call in self.fake.calls()],
                         [HAIKU, HAIKU, HAIKU, SONNET])
        self.assertEqual(self.categories(), [("chat_summary", "first"), ("wrapup", "first"),
                                             ("wrapup", "repair"), ("wrapup", "escalated")])
        self.assertNotIn("needs attention", self.read(NOTE))
        self.assertIn("- escalated: 1 call · claude-sonnet-5.5", self.section("Cost"))
        self.assertIs(self.front()["wrapup_done"], True)
        self.assertEqual(issues.scan(self.ctx()), [])

    def test_after_always_use_a_retry_runs_on_that_model(self):
        issue = self.fail()["issue"]
        self.set("llm.flow_models.wrapup", SONNET)
        shown = self.dt_json("issues", "show", issue["id"])[1]
        # One retry to offer, and it isn't an escalation any more.
        self.assertEqual((shown["estimates"]["retry"]["model"], shown["estimates"]["escalate"],
                          shown["always"]), (SONNET, None, True))
        self.fake.answer(wrap())
        self.assertEqual(self.dt("issues", "retry", issue["id"])[0], 0)
        self.assertEqual(self.fake.calls()[-1]["model"], SONNET)
        self.assertEqual(self.categories()[-1], ("wrapup", "retry"))

    def test_a_failed_summary_is_reported_in_its_own_section(self):
        self.day()
        self.fake.answer("nothing", "nothing")
        code, result = self.wrap()
        self.assertEqual(result["step"], "chat_summary")
        self.assertIn("Agent Chat Summary needs attention", self.section("Agent Chat Summary"))
        [issue] = issues.scan(self.ctx())
        self.assertEqual(issue.section, "Agent Chat Summary")
        self.assertEqual(self.section("Wrap-Up"), "")
        self.fake.answer(SUMMARY, wrap())
        self.assertEqual(self.dt("issues", "retry", issue.id)[0], 0)
        self.assertNotIn("needs attention", self.read(NOTE))

    def test_a_later_failure_at_another_step_leaves_one_placeholder(self):
        self.day()
        self.fake.answer("nothing", "nothing")
        self.wrap()
        self.fake.answer(SUMMARY, "no object", "no object")
        self.wrap()
        [issue] = issues.scan(self.ctx())
        self.assertEqual(issue.step, "wrapup")
        self.assertEqual(self.read(NOTE).count("needs attention"), 1)


class Again(WithDay):
    def setUp(self):
        super().setUp()
        self.day()
        self.fake.answer(SUMMARY, wrap())
        self.assertEqual(self.wrap()[0], 0)

    def test_twice_is_free_and_never_duplicates(self):
        before, mine = self.read(NOTE), self.mine()
        self.assertEqual(self.wrap()[0], 0)
        self.assertEqual(len(self.fake.calls()), 2)
        self.assertEqual(self.section("Wrap-Up").count("### Accomplishments"), 1)
        self.assertEqual(self.mine(), mine)
        self.assertEqual(self.read(NOTE), before)

    def test_regenerating_the_wrap_up_reuses_the_summary(self):
        self.fake.answer(wrap(wrapup_md=WRAP_MD.replace("alerts", "dashboards")))
        code, result = self.wrap("--refresh")
        self.assertEqual(code, 0, result)
        self.assertEqual(len(self.fake.calls()), 3)
        self.assertIn("- dashboards", self.section("Wrap-Up"))
        self.assertEqual(self.categories()[-1], ("wrapup", "regenerate"))

    def test_fresh_pays_for_both_again(self):
        self.fake.answer(SUMMARY, wrap())
        self.wrap("--refresh", "--fresh")
        self.assertEqual(len(self.fake.calls()), 4)

    def test_the_summary_alone(self):
        before = self.section("Wrap-Up")
        self.fake.answer(SUMMARY.replace("it passes", "now green"))
        code, result = self.wrap("--only", "chat_summary")
        self.assertEqual(code, 0, result)
        self.assertEqual(len(self.fake.calls()), 3)
        self.assertIn("now green", self.section("Agent Chat Summary"))
        self.assertEqual(self.section("Wrap-Up"), before)


class NotNow(WithDay):
    def test_a_declined_wrap_up_is_not_run_here_by_schedule(self):
        self.day()
        self.assertEqual([f["kind"] for f in coordination.flows_due(self.ctx())], ["wrapup"])
        schedule.ack(self.ctx(), "17:00", "declined", "2026-12-21")
        self.assertEqual(coordination.flows_due(self.ctx()), [])


class Eval(WithCopilot):
    def run_case(self, answer: str) -> dict:
        self.fake.answer(answer)
        return evals.run("wrapup", only="an ordinary day", copilot=str(self.fake.path),
                         parent=self.root)

    def test_a_good_answer_passes_and_reads_no_agent_logs(self):
        # E1 is the open todo, then the log lines in order.
        data = self.run_case(wrap(
            wrapup_md=("### Accomplishments\n- fixed the flaky retry test\n- faster CI\n"
                       "### In progress\n- oauth token refresh\n"
                       "### Candidates for tomorrow\n- rollback notes"),
            entry_tags=[{"id": "E1", "tags": ["release"]},
                        {"id": "E2", "tags": ["flaky-tests"]},
                        {"id": "E4", "tags": ["ci"]}, {"id": "E5", "tags": ["auth"]}]))
        self.assertEqual([case["problems"] for case in data["cases"]], [[], []])
        self.assertEqual((data["tags"]["precision"], data["tags"]["recall"]), (1.0, 1.0))
        self.assertEqual(len(self.fake.calls()), 1)

    def test_wrong_tags_fail_the_tag_target(self):
        data = self.run_case(wrap(entry_tags=[{"id": "E3", "tags": ["oncall", "ci"]}]))
        self.assertFalse(data["tags"]["passed"])
        self.assertFalse(data["cases"][-1]["passed"])
        self.assertIn("lunch", " ".join(data["cases"][-1]["problems"]))


class Tags(WithDay):
    def suggest(self):
        self.day()
        self.set("tags.vocabulary", ["ci"])
        self.fake.answer(SUMMARY, wrap(
            day_topics=["ci"],
            suggested_new_tags=[{"tag": "rollback", "ids": ["E1", "E2", "N1"]},
                                {"tag": "caching", "ids": []}]))
        self.assertEqual(self.wrap()[0], 0)

    def listed(self) -> dict:
        return self.dt_json("tags", "list")[1]

    def test_a_typed_tag_ends_where_obsidian_ends_it(self):
        self.assertEqual(tagging.typed_tags("shipped #release/1.4.2 and #release/1-5-0. #ci."),
                         ["release/1", "release/1-5-0", "ci"])

    def test_a_tag_we_make_has_no_dot_to_cut_it_short(self):
        self.assertEqual(tagging.sanitize("release/1.4.2"), "release/1-4-2")
        self.assertEqual(tagging.sanitize("#node.js."), "node-js")
        self.assertIsNone(tagging.sanitize("2026"))

    def test_suggestions_are_listed_until_accepted(self):
        self.suggest()
        self.assertEqual(self.listed()["suggestions"],
                         [{"tag": "rollback", "count": 3}, {"tag": "caching", "count": 1}])
        base = self.listed()["base_hash"]
        code, data = self.dt_json("tags", "accept", "#rollback", "--base-hash", base)
        self.assertEqual(code, 0, data)
        self.assertEqual(data["vocabulary"], ["ci", "rollback"])
        self.assertEqual([s["tag"] for s in data["suggestions"]], ["caching"])
        code, data = self.dt_json("tags", "accept", "caching", "--base-hash", base)
        self.assertEqual(data["error"]["code"], "changed")

    def test_rebuild_applies_what_was_accepted_and_keeps_your_lines(self):
        self.suggest()
        self.dt("tags", "accept", "rollback")
        before = self.mine()
        code, data = self.dt_json("tags", "rebuild")
        self.assertEqual((code, data["changed"]), (0, [NOTE]), data)
        tags = self.section("Tags")
        self.assertIn("- #rollback → ", tags)
        self.assertNotIn("- rollback", tags)
        self.assertIn("- caching", tags)
        self.assertIn("- #ci", tags)  # the model's topic is kept
        self.assertIn("rollback", self.front()["tags"])
        self.assertIn("rollback", self.front(self.meeting())["tags"])
        self.assertEqual(self.mine(), before)
        self.assertEqual(len(self.fake.calls()), 2)  # free

    def test_an_alias_counts_as_its_tag(self):
        self.suggest()
        code, data = self.dt_json("tags", "alias", "rollback", "ci")
        self.assertEqual(code, 0, data)
        self.assertEqual(data["aliases"], {"rollback": "ci"})
        self.assertEqual([s["tag"] for s in data["suggestions"]], ["caching"])
        self.dt("tags", "rebuild")
        self.assertNotIn("rollback →", self.section("Tags"))
        self.assertRegex(self.section("Tags"), r"#ci → .*18:30")

    def test_an_alias_needs_a_known_tag(self):
        code, data = self.dt_json("tags", "alias", "a", "b")
        self.assertEqual(data["error"]["code"], "unknown_tag")

    def test_repository_and_keyword_rules(self):
        self.set("tags.repos", {"payments-api": "project/payments-api"})
        self.set("tags.keywords", {"auth": "auth|oauth|login"})
        self.day()
        self.dt("thought", "the author of the report")  # "auth" is not a word here
        self.fake.answer(SUMMARY, wrap())
        self.wrap()
        tags = self.section("Tags")
        self.assertIn("- #project/payments-api → ", tags)
        [auth] = [line for line in tags.split("\n") if line.startswith("- #auth")]
        self.assertEqual(auth.count("18:30"), 1)

    def test_the_index_reads_back(self):
        tagged = tagging.Tagged()
        tagged.add("ci", "14:05")
        tagged.add("ci", "“a, b and c”")
        tagged.add("ci", "[[Meetings/a|x, y]]")
        tagged.add("oncall")
        tagged.suggest("caching", "10:00")
        self.assertEqual(tagging.parse(tagging.render(tagged)),
                         (tagged.index, tagged.suggested))

    def test_typed_tags_are_not_found_in_code_links_or_numbers(self):
        text = "see [[Notes/a#heading]] `#no` http://x.test/#frag PR #412 (#yes) #a/b"
        self.assertEqual(tagging.typed_tags(text), ["yes", "a/b"])


if __name__ == "__main__":
    unittest.main()
