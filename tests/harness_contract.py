"""The contract every agent source has to pass (plan §10.5).

Mix `Contract` into a `Sandbox` test case and give it a builder from
`harness_fixtures`. A new adapter is done when it passes this.
"""

from __future__ import annotations

import datetime as dt
import os
from pathlib import Path

from harness_fixtures import Fake, Tokens, home_in

from daily_tracker.harness import collect, registry

MONDAY = dt.date(2026, 12, 21)  # in Berlin: 20th 23:00 UTC to 21st 23:00 UTC
SPENT = (Tokens(100, 1000, 50, 20), Tokens(200, 2000, 0, 30))


class Contract:
    builder_class = None
    surface_name: str | None = None  # None: the builder's own

    def setUp(self):
        super().setUp()
        home_in(self.root)
        self.init()
        self.builder = self.builder_class(self.root / "agent-data", self.surface_name)
        self.ident = self.builder.adapter
        self.point_at(self.builder.path())

    def point_at(self, path: Path) -> None:
        """Turn every other source off and tell this one where to look."""
        for source in registry.sources(self.ctx()):
            if source.id != self.ident:
                self.setting("device", f"harness.adapters.{source.id}.enabled", "false")
        self.setting("device", f"harness.adapters.{self.ident}.path", str(path))

    def setting(self, scope: str, key: str, value: str) -> None:
        code, output = self.dt("settings", "set", "--scope", scope, "--key", key,
                               f"--value={value}")
        self.assertEqual(code, 0, output)

    def gather(self, day: dt.date = MONDAY) -> collect.Collected:
        return collect.collect(self.ctx(), day)

    def write(self, *fakes: Fake) -> None:  # shadows Sandbox.write, which vault tests use
        self.builder.write(*fakes)

    def titles(self, found: collect.Collected) -> list[str]:
        return [s.first_message for s in found.sessions]

    def only(self, found: collect.Collected):
        self.assertEqual(found.warnings, [], found.problems)
        self.assertEqual(len(found.sessions), 1, self.titles(found))
        return found.sessions[0]

    def usual(self, name: str = "one", **options) -> Fake:
        model = options.pop("model", "model-a")
        return (Fake(name, model=model, **options)
                .user("21 09:00", f"{name}: make the retry test stable")
                .agent("21 09:05", "Looking at it", SPENT[0])
                .run("21 09:06", "pytest -k retry")
                .edit("21 09:07", "/home/dev/code/payments-api/tests/test_retry.py")
                .agent("21 09:20", "The test passes now", SPENT[1]))

    # --- what a session is made of ---------------------------------------------------

    def test_a_session_is_read(self):
        self.write(self.usual(title="Fix the flaky retry test"))
        session = self.only(self.gather())
        self.assertEqual(session.adapter, self.ident)
        self.assertEqual(session.surface, self.builder.surface)
        self.assertEqual(session.title, "Fix the flaky retry test")
        self.assertEqual(session.first_message, "one: make the retry test stable")
        said = "\n".join(t.text for t in session.turns) + "\n".join(session.artifacts_md)
        self.assertIn("The test passes now", said)
        for noise in ("SECRET TOOL OUTPUT", "not for the summary", "environment_context"):
            self.assertNotIn(noise, said)
        if self.ident != "antigravity":  # it keeps only what was asked and written up
            self.assertEqual(session.cwd, "/home/dev/code/payments-api")
            self.assertEqual(session.commands, ["pytest -k retry"])
            self.assertEqual(session.files, ["/home/dev/code/payments-api/tests/test_retry.py"])
            self.assertEqual(session.models, ["model-a"])
            self.assertEqual((session.started.hour, session.ended.minute), (10, 20))  # Berlin
        self.assertEqual(session.repo, "payments-api")

    def test_usage_is_counted_once(self):
        fake = self.usual()
        if not self.builder.cache_write:
            fake.events = [(w, k, t, u and Tokens(u.input, u.cached, 0, u.output))
                           for w, k, t, u in fake.events]
        self.write(fake)
        found = self.gather()
        session = self.only(found)
        if not self.builder.usage:
            self.assertIsNone(session.usage_by_model)
            self.assertEqual([(u.model, u.usage.total, u.sessions) for u in found.used],
                             [("", 0, 1)])
            return
        written = 50 if self.builder.cache_write else 0
        total = session.usage
        self.assertEqual((total.input, total.cached, total.cache_write, total.output),
                         (300, 3000, written, 50))
        self.assertEqual([(u.model, u.usage.total, u.sessions) for u in found.used],
                         [("model-a", 3350 + written, 1)])

    # --- which day -------------------------------------------------------------------

    def around_midnight(self) -> None:
        self.write(Fake("late").user("20 22:30", "late: before midnight in Berlin")
                   .agent("20 22:40", "ok"),
                   Fake("early").user("20 23:30", "early: after midnight in Berlin")
                   .agent("20 23:40", "ok"),
                   Fake("night").user("21 23:30", "night: already Tuesday")
                   .agent("21 23:40", "ok"))

    def test_the_day_is_the_vaults(self):
        self.around_midnight()
        self.assertEqual(self.titles(self.gather()), ["early: after midnight in Berlin"])
        self.assertEqual(self.titles(self.gather(MONDAY - dt.timedelta(days=1))),
                         ["late: before midnight in Berlin"])
        self.assertEqual(self.titles(self.gather(MONDAY + dt.timedelta(days=1))),
                         ["night: already Tuesday"])

    def test_another_time_zone_splits_the_days_elsewhere(self):
        self.around_midnight()
        self.setting("vault", "timezone", "America/New_York")  # 05:00 UTC to 05:00 UTC
        self.assertEqual(self.titles(self.gather()), ["night: already Tuesday"])

    def test_only_that_days_part_of_a_long_session(self):
        self.write(Fake("long").user("20 09:00", "long: start the migration")
                   .agent("20 09:30", "Started yesterday", SPENT[0])
                   .user("21 09:00", "finish it")
                   .agent("21 09:30", "Finished", SPENT[1]))
        session = self.only(self.gather())
        self.assertEqual(session.first_message, "long: start the migration")
        said = " ".join(t.text for t in session.turns)
        if self.builder.dated_answers:
            said += " ".join(session.artifacts_md)
        else:
            said += "Finished" if "Finished" in " ".join(session.artifacts_md) else ""
        self.assertNotIn("Started yesterday", said)
        self.assertIn("Finished", said)
        if self.builder.usage:
            self.assertEqual(session.usage.output, 30)

    # --- what is left out ------------------------------------------------------------

    def test_private_sessions(self):
        mine = "/home/dev/code/payments-api"
        self.write(Fake("a", cwd=mine).user("21 08:00", "a: kept, though it says #privateer")
                   .agent("21 08:01", "ok").user("21 08:02", "and nolog later is only a word"),
                   Fake("b", cwd=mine).user("21 09:00", "b: nolog, salary question")
                   .agent("21 09:01", "no"),
                   Fake("c", cwd=mine).user("20 09:00", "c: #private from yesterday")
                   .agent("21 10:00", "no"),
                   Fake("d", cwd=mine, title="Health notes #private").user("21 11:00", "d: hello")
                   .agent("21 11:01", "no"))
        found = self.gather()
        self.assertEqual(self.titles(found), ["a: kept, though it says #privateer"])
        self.assertEqual(found.left_out, 3)

    def test_dts_own_calls_are_left_out(self):
        sandbox = str(self.ctx().state_dir / "llm-sandbox")
        self.write(self.usual("mine"), self.usual("dt", cwd=sandbox))
        self.assertEqual(self.titles(self.gather()), ["mine: make the retry test stable"])

    def test_the_vaults_folder_rules(self):
        self.write(self.usual("work", cwd="/home/dev/work/shop"),
                   self.usual("secret", cwd="/home/dev/work/secret/deeper"),
                   self.usual("hobby", cwd="/home/dev/hobby"),
                   self.usual("twin", cwd="/home/dev/workshop"))
        self.setting("vault", "harness.include_paths", "[/home/dev/work]")
        self.setting("vault", "harness.exclude_paths", "[/home/dev/work/secret/]")
        found = self.gather()
        self.assertEqual(self.titles(found), ["work: make the retry test stable"])
        self.assertEqual(found.left_out, 3)
        if self.builder.usage:
            self.assertEqual(sum(u.sessions for u in found.used), 1)

    # --- subagents -------------------------------------------------------------------

    def family(self, **parent) -> None:
        if not self.builder.subagents:
            self.skipTest("this agent has no subagent sessions")
        self.write(self.usual("parent", **parent),
                   Fake("child", parent="parent", model="model-b")
                   .user("21 09:08", "search the callers")
                   .agent("21 09:09", "Found three callers", Tokens(5, 0, 0, 7))
                   .run("21 09:10", "rg retry"))

    def test_subagents_are_folded_in(self):
        self.family()
        session = self.only(self.gather())
        self.assertEqual(session.first_message, "parent: make the retry test stable")
        self.assertIn("rg retry", session.commands)
        self.assertTrue(any(t.agent and "three callers" in t.text for t in session.turns))
        self.assertEqual(session.usage.output, 57)
        self.assertEqual(sorted(session.usage_by_model), ["model-a", "model-b"])

    def test_a_private_session_takes_its_subagents_with_it(self):
        self.family(title="#private")
        found = self.gather()
        self.assertEqual((found.sessions, found.used), ([], []))

    def test_a_subagent_of_a_session_from_yesterday(self):
        if not self.builder.subagents:
            self.skipTest("this agent has no subagent sessions")
        self.write(Fake("parent").user("20 09:00", "parent: start the crawl").agent("20 09:01", "ok"),
                   Fake("child", parent="parent").user("21 09:00", "crawl")
                   .agent("21 09:01", "Crawled", SPENT[0]))
        session = self.only(self.gather())
        self.assertEqual(session.first_message, "parent: start the crawl")
        self.assertEqual(session.usage.output, 20)

    # --- logs that are not as expected -------------------------------------------------

    def test_unknown_fields_and_records_are_ignored(self):
        self.builder.unknown = True
        self.write(self.usual())
        session = self.only(self.gather())
        self.assertEqual(session.first_message, "one: make the retry test stable")
        if self.builder.usage:
            self.assertEqual(session.usage.output, 50)

    def test_a_line_still_being_written_or_damaged(self):
        self.write(self.usual())
        jsonl = [p for p in self.builder.path().rglob("*.jsonl")]
        for path in jsonl:
            when = path.stat().st_mtime
            with path.open("ab") as handle:
                handle.write(b'not json\n{"timestamp": "2026-12-21T09:3')
            os.utime(path, (when, when))
        session = self.only(self.gather())
        self.assertEqual(session.first_message, "one: make the retry test stable")

    def test_an_enormous_line_is_passed_over(self):
        self.write(self.usual())
        for path in self.builder.path().rglob("*.jsonl"):
            when = path.stat().st_mtime
            lines = path.read_bytes().splitlines(keepends=True)
            huge = b'{"blob": "' + b"x" * (5 * 1024 * 1024) + b'"}\n'
            path.write_bytes(b"".join([lines[0], huge, *lines[1:]]))
            os.utime(path, (when, when))
        self.only(self.gather())

    def test_a_changed_format_is_a_warning(self):
        self.write(self.usual())
        self.builder.break_format()
        found = self.gather()
        self.assertEqual(found.sessions, [])
        name = found.names[self.ident]
        self.assertEqual(found.warnings,
                         [f"{name} logs couldn't be read; run `dt harness test {self.ident}`"])
        code, output = self.dt_json("harness", "test", self.ident, "--day", MONDAY.isoformat())
        self.assertEqual(code, 1)
        self.assertTrue(output["problem"])

    def test_files_not_written_since_are_not_opened(self):
        self.write(self.usual())
        self.builder.break_format()  # reading it would now raise a warning
        later = self.gather(MONDAY + dt.timedelta(days=5))
        self.assertEqual((later.sessions, later.warnings), ([], []), later.problems)

    def test_nothing_there_is_nothing(self):
        found = self.gather()
        self.assertEqual((found.sessions, found.warnings, found.used), ([], [], []))
