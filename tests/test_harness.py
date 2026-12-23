"""The parts around the adapters: filters, caps, plugins, usage, the summary and `dt harness`."""

from __future__ import annotations

import datetime as dt
import json
import os
import re
import shlex
import tracemalloc
import unittest
from pathlib import Path
from unittest import mock

from support import Sandbox

import harness_fixtures as fixtures
from harness_fixtures import Fake, Tokens, at, home_in, ident, iso
from test_llm import WithCopilot

from daily_tracker import costs, flows
from daily_tracker.errors import DtError
from daily_tracker.flows import chat_summary
from daily_tracker.harness import collect, condense, registry, usage
from daily_tracker.harness.adapter import Session, Usage, marked_private
from daily_tracker.llm import guard

MONDAY = dt.date(2026, 12, 21)
BUNDLED = ["claude-code", "codex", "copilot", "opencode", "gemini-cli", "antigravity"]
# Not shaped like any real key: the point is that dt's redaction recognises it.
TOKEN = "ghp_" + "a1B2" * 9

PLUGIN = '''
from pathlib import Path

from daily_tracker.harness.adapter import Detection, Session, parse_time

Path(__file__).with_suffix(".imported").write_text("yes")


class Adapter:
    id = "mine"
    name = "My Agent"
    surfaces = frozenset({"cli"})
    platforms = frozenset({"darwin", "linux", "win32"})

    def default_paths(self, os_name):
        return []

    def detect(self, place):
        return Detection(True, [], None)

    def iter_sessions(self, place, window):
        session = Session("s1", self.id, "cli", cwd="/home/dev/code/mine")
        session.note_first("from a plugin")
        session.saw(window.start)
        yield session
'''


class Base(Sandbox):
    def setUp(self):
        super().setUp()
        home_in(self.root)
        self.init()

    def setting(self, scope: str, key: str, value: str) -> None:
        code, output = self.dt("settings", "set", "--scope", scope, "--key", key,
                               f"--value={value}")
        self.assertEqual(code, 0, output)

    def agent(self, kind=fixtures.Codex, folder: str = "") -> fixtures.Builder:
        """A builder, with `dt` told to look where it writes."""
        builder = kind(self.root / (folder or kind.adapter))
        self.setting("device", f"harness.adapters.{kind.adapter}.path", str(builder.path()))
        return builder

    def usual(self, name: str = "one", **options) -> Fake:
        model = options.pop("model", "gpt-6.2-sol")
        return (Fake(name, model=model, **options)
                .user("21 09:00", f"{name}: make the retry test stable")
                .run("21 09:06", "pytest -k retry")
                .agent("21 09:20", "The test passes now", Tokens(1000, 20_000, 0, 500)))

    def gather(self) -> collect.Collected:
        return collect.collect(self.ctx(), MONDAY)


class Words(unittest.TestCase):
    def test_what_marks_a_session_private(self):
        for text in ("#private", "see #Private please", "nolog", "NOLOG: taxes", "(nolog)"):
            self.assertTrue(marked_private(text), text)
        for text in ("#privateer", "a#private", "nologin", "analog", "private notes", "", None):
            self.assertFalse(marked_private(text), text)

    def test_folders_from_any_platform(self):
        self.assertTrue(collect.under(r"C:\Users\dev\work\shop", ["C:/Users/dev/work"]))
        self.assertTrue(collect.under("/Users/dev/work", ["/Users/dev/work/"]))
        self.assertTrue(collect.under("/anything", ["/"]))
        self.assertFalse(collect.under(r"C:\Users\dev\workshop", [r"C:\Users\dev\work"]))
        self.assertFalse(collect.under("", ["/"]))
        self.assertFalse(collect.under("/home/dev", ["", "  "]))

    def test_a_worktree_belongs_to_its_repository(self):
        self.assertEqual(collect.repo_of("/x/payments-api/.claude/worktrees/odd-name-1a2b"),
                         "payments-api")
        self.assertEqual(collect.repo_of(r"C:\code\shop" + "\\"), "shop")
        self.assertEqual(collect.repo_of(""), "")
        # A folder from another platform is not looked up from where dt happens to run.
        self.assertEqual(collect.repo_of("relative/project"), "project")

    def test_a_folder_that_says_nothing_gets_no_label(self):
        self.assertEqual(collect.repo_of(str(Path.home())), "")
        self.assertEqual(collect.repo_of(str(Path.home()) + "/"), "")
        self.assertEqual(collect.repo_of("/x/chats/0f8e6a1c-5b2d-4c9e-8a37-1d4b6f90c2e5"), "")
        self.assertEqual(collect.repo_of("C:\\chats\\0F8E6A1C5B2D4C9E8A371D4B6F90C2E5"), "")
        self.assertEqual(collect.repo_of("/x/cafe-1234"), "cafe-1234")

    def test_one_name_for_a_model(self):
        for spelled in ("claude-sonnet-5.6", "us.anthropic.claude-sonnet-5-6",
                        "anthropic/claude-sonnet-5-6-20261101", "Claude-Sonnet-5-6[1m]"):
            self.assertEqual(usage.canonical(spelled), "claude-sonnet-5-6", spelled)
        self.assertEqual(usage.canonical("openai/gpt-6.2-sol"), "gpt-6.2-sol")
        self.assertEqual(usage.canonical("models/gemini-3.8-flash"), "gemini-3.8-flash")


class Condense(unittest.TestCase):
    def session(self, number: int, messages: int = 2, size: int = 100) -> Session:
        session = Session(f"s{number:03}", "codex", "cli", cwd="/home/dev/code/app", repo="app")
        session.note_first(f"task number {number}: " + "please " * 3)
        for index in range(messages):
            when = at("21 09:00") + dt.timedelta(minutes=number + index)
            session.saw(when)
            session.say("user", f"ask {index} of {number} " + "u" * size, when)
            session.say("assistant", f"answer {index} of {number} " + "a" * size, when)
        return session

    def test_one_session_stays_under_its_cap(self):
        session = self.session(1, messages=200, size=1000)
        for index in range(60):
            session.ran(f"command {index} " + "x" * 300)
            session.edited(f"/home/dev/code/app/src/module_{index}.py")
        session.add_artifact("plan " * 2000)
        [digest], left = condense.digests([session], {"codex": "Codex"})
        self.assertLessEqual(costs.tokens(digest.text), condense.SESSION_TOKENS + 1)
        self.assertEqual(left, [])
        self.assertIn("ask 0 of 1", digest.text)  # what it was about
        self.assertIn("answer 199 of 1", digest.text)  # and how it ended
        self.assertIn("more messages", digest.text)
        self.assertIn("src/module_0.py", digest.text)
        self.assertNotIn("/home/dev", digest.text)

    def test_a_busy_day_stays_under_its_cap_and_keeps_the_longest_whole(self):
        sessions = [self.session(n, messages=6, size=600) for n in range(20)]
        sessions.append(self.session(99, messages=30, size=400))
        found, left = condense.digests(sessions, {"codex": "Codex"})
        self.assertLessEqual(sum(costs.tokens(d.text) for d in found), condense.DAY_TOKENS)
        self.assertEqual((len(found), left), (21, []))
        longest = next(d for d in found if d.session.id == "s099")
        self.assertIn("ask 2 of 99", longest.text)
        self.assertIn("answer 29 of 99", longest.text)
        before, after = longest.text.split("more messages …")
        self.assertIn("ask 0 of 99", before)
        self.assertIn("answer 29 of 99", after)
        shortest = min(found, key=lambda d: len(d.text))
        self.assertIn("answer 5 of", shortest.text)  # its last answer
        self.assertNotIn("ask 1 of", shortest.text)  # and not what lay between
        self.assertEqual([d.ref for d in found], [f"S{n}" for n in range(1, 22)])
        self.assertTrue(all(d.text.startswith(f"[{d.ref}] ") for d in found))

    def test_past_the_most_it_will_read_sessions_are_left_out(self):
        sessions = [self.session(n) for n in range(condense.MAX_SESSIONS + 5)]
        found, left = condense.digests(sessions, {})
        self.assertEqual((len(found), len(left)), (condense.MAX_SESSIONS, 5))

    def test_secrets_are_redacted(self):
        session = self.session(1)
        session.say("user", f"use the token {TOKEN} here", at("21 10:00"))
        session.ran(f"GH_TOKEN={TOKEN} gh pr list")
        session.note_title(f"rotate {TOKEN}")
        [digest], _ = condense.digests([session], {})
        self.assertNotIn(TOKEN, digest.text)
        self.assertNotIn(TOKEN, condense.title_of(session))


class Registry(Base):
    def folder(self, name: str = "Notes") -> Path:
        return super().folder(name)

    def put(self, name: str, text: str, folder: Path | None = None) -> Path:
        folder = folder or registry.plugin_dir()
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / name
        path.write_text(text, encoding="utf-8")
        return path

    def test_the_six_bundled_sources(self):
        found = registry.sources(self.ctx())
        self.assertEqual([s.id for s in found], BUNDLED)
        self.assertTrue(all(s.enabled and s.origin == "bundled" and s.adapter for s in found))

    def test_a_plugin_is_not_read_until_it_is_turned_on(self):
        path = self.put("mine.py", PLUGIN)
        source = registry.source(self.ctx(), "mine")
        self.assertEqual((source.origin, source.enabled, source.adapter), ("plugin", False, None))
        self.assertEqual(self.gather().sessions, [])
        self.assertFalse(path.with_suffix(".imported").exists())
        self.setting("device", "harness.adapters.mine.enabled", "true")
        self.assertEqual([s.first_message for s in self.gather().sessions], ["from a plugin"])
        self.assertTrue(path.with_suffix(".imported").exists())

    def test_a_plugin_never_takes_a_bundled_name(self):
        self.put("codex.py", "raise SystemExit('should not run')")
        self.setting("device", "harness.adapters.codex.enabled", "true")
        self.assertEqual(registry.source(self.ctx(), "codex").origin, "bundled")

    def test_a_broken_plugin_is_a_warning_and_the_others_still_read(self):
        self.put("mine.py", "raise RuntimeError('boom')")
        self.setting("device", "harness.adapters.mine.enabled", "true")
        self.agent().write(self.usual())
        found = self.gather()
        self.assertEqual(len(found.sessions), 1)
        self.assertEqual(found.warnings, ["mine logs couldn't be read; run `dt harness test mine`"])
        self.assertIn("boom", found.problems["mine"])

    def test_a_bad_spec_says_what_is_wrong(self):
        spec = self.put("half.yaml", "id: half\nname: Half\n", self.root / "specs")
        code, output = self.dt_json("harness", "add-spec", str(spec))
        self.assertEqual((code != 0, output["error"]["code"]), (True, "bad_spec"), output)
        self.assertFalse((registry.spec_dir() / "half.yaml").exists())

    def test_add_spec_keeps_a_copy_on_this_device(self):
        source = Path(__file__).parent / "fixtures" / "harness" / "example-agent.yaml"
        code, output = self.dt_json("harness", "add-spec", str(source))
        self.assertEqual(code, 0, output)
        self.assertEqual((registry.spec_dir() / "example-agent.yaml").read_bytes(),
                         source.read_bytes())
        self.assertEqual(registry.source(self.ctx(), "example-agent").origin, "spec")
        self.assertEqual(self.snapshot().keys() & {"harnesses", "example-agent.yaml"}, set())
        taken = self.put("codex.yaml", source.read_text(encoding="utf-8")
                         .replace("id: example-agent", "id: codex"), self.root / "specs")
        code, output = self.dt_json("harness", "add-spec", str(taken))
        self.assertEqual(output["error"]["code"], "taken", output)

    def test_an_unknown_id(self):
        with self.assertRaises(DtError) as caught:
            registry.source(self.ctx(), "nothing")
        self.assertEqual(caught.exception.code, "unknown_adapter")


class Commands(Base):
    def test_list_and_detect(self):
        self.agent().write(self.usual())
        code, listed = self.dt_json("harness", "list")
        self.assertEqual((code, [s["id"] for s in listed["sources"]]), (0, BUNDLED))
        code, found = self.dt_json("harness", "detect")
        self.assertEqual(code, 0)
        self.assertEqual((found["include_paths"], found["exclude_paths"]), ([], []))
        codex = next(s for s in found["sources"] if s["id"] == "codex")
        self.assertEqual((codex["found"], codex["surfaces"], codex["version"], codex["problem"]),
                         (True, ["cli"], "0.166.0", None))
        self.assertEqual(codex["last_activity"], "2026-12-21T10:20:00+01:00")
        self.assertEqual([s["id"] for s in found["sources"] if s["found"]], ["codex"])

    def test_test_shows_a_days_sessions_and_writes_nothing(self):
        builder = self.agent()
        builder.write(self.usual(title="Fix the retry test"),
                      self.usual("two", title="#private"))
        before = self.snapshot()
        code, output = self.dt_json("harness", "test", "codex", "--day", "2026-12-21")
        self.assertEqual(code, 0, output)
        [session] = output["sessions"]
        self.assertEqual((session["title"], session["repo"], session["minutes"],
                          session["tokens"]), ("Fix the retry test", "payments-api", 20, 21_500))
        self.assertEqual(output["left_out"], 1)
        self.assertGreater(output["usage"]["usd"], 0)
        code, text = self.dt("harness", "test", "codex", "--day", "2026-12-21")
        self.assertIn("Codex: 1 session on 2026-12-21, 21.5k tokens", text)
        self.assertEqual(self.snapshot(), before)

    def test_test_reads_a_source_that_is_off(self):
        self.agent().write(self.usual())
        self.setting("device", "harness.adapters.codex.enabled", "false")
        self.assertEqual(self.gather().sessions, [])
        code, output = self.dt_json("harness", "test", "codex", "--day", "2026-12-21")
        self.assertEqual((code, output["enabled"], len(output["sessions"])), (0, False, 1))

    def test_doctor_warns_when_a_format_changes(self):
        builder = self.agent()
        builder.write(self.usual())
        _, before = self.dt_json("doctor")
        check = next(c for c in before["checks"] if c["name"] == "agents")
        self.assertEqual((check["status"], check["detail"]), ("ok", "codex"))
        builder.break_format()
        _, after = self.dt_json("doctor")
        check = next(c for c in after["checks"] if c["name"] == "agents")
        self.assertEqual(check["status"], "warn")
        self.assertIn("dt harness test codex", check["detail"])


class Helpers(Base):
    """The commands in `integrations/` are real commands (plan §10.10)."""

    FOLDER = Path(__file__).resolve().parent.parent / "integrations"

    def test_every_example_runs(self):
        files = sorted(p for p in self.FOLDER.rglob("*.md") if p.name != "README.md")
        self.assertEqual(len(files), 5)
        for path in files:
            blocks = re.findall(r"(?ms)^```sh\n(.*?)^```", path.read_text(encoding="utf-8"))
            commands = [line for block in blocks for line in block.splitlines()]
            self.assertEqual(len(commands), 1 if path.name == "recall.md" else 5, path.name)
            for command in commands:
                words = shlex.split(command.split(" < ")[0].replace("<agent>", "codex"))
                self.assertEqual(words[0], "dt")
                code, output = self.dt(*words[1:], stdin="print('hi')\n" if "<" in command
                                       else None)
                self.assertEqual(code, 0, f"{path.name}: {command}\n{output}")


class CodexDetails(Base):
    def rollout(self, *records) -> None:
        folder = self.root / "codex" / "sessions" / "2026" / "12" / "21"
        folder.mkdir(parents=True, exist_ok=True)
        self.setting("device", "harness.adapters.codex.path", str(self.root / "codex"))
        meta = {"timestamp": iso(at("21 08:00")), "type": "session_meta",
                "payload": {"id": ident("x"), "cwd": "/home/dev/code/app", "originator": "codex-tui"}}
        path = folder / f"rollout-2026-12-21T08-00-00-{ident('x')}.jsonl"
        path.write_bytes(b"".join(json.dumps(r).encode() + b"\n" for r in (meta, *records)))
        os.utime(path, (at("21 12:00").timestamp(),) * 2)

    def test_running_totals_when_there_are_no_usage_records(self):
        def total(when, input, cached, output):
            return {"timestamp": iso(at(when)), "type": "event_msg", "payload": {
                "type": "token_count", "info": {"total_token_usage": {
                    "input_tokens": input, "cached_input_tokens": cached,
                    "output_tokens": output}}}}

        said = {"timestamp": iso(at("21 08:01")), "type": "response_item", "payload": {
            "type": "message", "role": "user",
            "content": [{"type": "input_text", "text": "hello"}]}}
        # Yesterday's part of the running total is not today's.
        self.rollout(said, total("20 22:00", 100, 0, 10), total("21 09:00", 400, 200, 30),
                     total("21 09:05", 900, 600, 70))
        [session] = self.gather().sessions
        used = session.usage
        self.assertEqual((used.input, used.cached, used.output), (200, 600, 60))


class AntigravityDetails(Base):
    def test_a_conversation_with_no_transcript_is_still_read(self):
        builder = self.agent(fixtures.AntigravityNoTranscript)
        builder.write(self.usual())
        [session] = self.gather().sessions
        self.assertEqual([t.text for t in session.turns], ["one: make the retry test stable"])
        self.assertIn("The test passes now", session.artifacts_md[0])
        self.assertIsNone(session.usage_by_model)

    def test_the_shortened_log_is_read_when_there_is_no_full_one(self):
        builder = self.agent(fixtures.Antigravity)
        builder.write(self.usual().edit("21 09:10", "/home/dev/code/payments-api/retry.py"))
        for path in builder.path().rglob("*"):
            if path.is_file() and "transcript_full" in path.as_posix():
                path.unlink()
        [session] = self.gather().sessions
        self.assertEqual(session.commands, ["pytest -k retry"])
        self.assertEqual(session.files, ["/home/dev/code/payments-api/retry.py"])
        self.assertEqual([t.role for t in session.turns], ["user", "assistant"])


class CopilotDetails(Base):
    def test_an_edit_that_names_a_path_is_counted_too(self):
        builder = self.agent(fixtures.Copilot)
        builder.write(self.usual())
        [path] = builder.written
        edit = {"timestamp": iso(at("21 09:10")), "type": "tool.execution_start",
                "data": {"toolName": "edit", "arguments": {"path": "/home/dev/code/app/a.py"}}}
        with path.open("ab") as handle:
            handle.write(json.dumps(edit).encode() + b"\n")
        os.utime(path, (at("21 12:00").timestamp(),) * 2)
        [session] = self.gather().sessions
        self.assertEqual(session.files, ["/home/dev/code/app/a.py"])


class Big(Base):
    """A log far larger than what is kept in memory (plan §10.4).

    `DT_BIG_TESTS=1` makes it 1 GB; otherwise it is large enough to show the same thing.
    """

    SIZE = 1024**3 if os.environ.get("DT_BIG_TESTS") else 48 * 1024**2
    CEILING = 48 * 1024**2

    def test_a_huge_codex_log_is_read_with_bounded_memory(self):
        builder = self.agent()
        builder.write(self.usual())
        [path] = builder.written

        def item(kind, payload):
            return json.dumps({"timestamp": iso(at("21 10:00")), "type": kind,
                               "payload": payload}).encode() + b"\n"

        output = item("response_item", {"type": "function_call_output", "output": "o" * 60_000})
        answer = item("response_item", {"type": "message", "role": "assistant", "content": [
            {"type": "output_text", "text": "still working " * 200}]})
        enormous = item("response_item", {"type": "function_call_output",
                                          "output": "o" * (9 * 1024**2)})
        block = output * 16 + answer * 16
        with path.open("ab") as handle:
            handle.write(enormous)
            while handle.tell() < self.SIZE:
                handle.write(block)
            handle.write(enormous)
        os.utime(path, (at("21 12:00").timestamp(),) * 2)
        self.assertGreaterEqual(path.stat().st_size, self.SIZE)

        ctx = self.ctx()
        tracemalloc.start()
        try:
            found = collect.collect(ctx, MONDAY)
            _, peak = tracemalloc.get_traced_memory()
        finally:
            tracemalloc.stop()
        path.unlink()
        self.assertEqual((len(found.sessions), found.warnings), (1, []))
        self.assertLess(peak, self.CEILING, f"{peak / 1024**2:.0f} MB")


class Usage_(Base):
    def lines(self) -> list[dict]:
        from daily_tracker import ledger

        records, bad = ledger.read(self.ctx(), "costs", "2026-12")
        self.assertEqual(bad, 0)
        return records

    def test_list_prices(self):
        million = Usage(1_000_000, 1_000_000, 1_000_000, 1_000_000)
        rate = usage.rates("claude-sonnet-5-6", MONDAY)
        self.assertAlmostEqual(usage.price("claude-sonnet-5.6", million, MONDAY),
                               rate["input"] + rate["cached_input"] + rate["cache_write"]
                               + rate["output"])
        hour = Usage(0, 0, 1_000_000, 0, None, 1_000_000)
        self.assertAlmostEqual(usage.price("claude-sonnet-5-6", hour, MONDAY),
                               rate["cache_write_long"])
        self.assertEqual(usage.price("anything", Usage(5, 0, 0, 5, 0.25), MONDAY), 0.25)
        self.assertIsNone(usage.price("some-local-model", million, MONDAY))

    def test_a_price_change_applies_from_its_day(self):
        changed = [(name, entry) for name, entry in costs.table()["agent_models"].items()
                   if entry.get("changes")]
        self.assertTrue(changed, "pricing.yaml has a dated change to check")
        name, entry = changed[0]
        from_day = dt.date.fromisoformat(str(entry["changes"][0]["from"]))
        self.assertEqual(usage.rates(name, from_day)["input"], entry["changes"][0]["input"])
        self.assertEqual(usage.rates(name, from_day - dt.timedelta(days=1))["input"],
                         entry["input"])

    def test_recording_a_day_twice_counts_it_once(self):
        from daily_tracker import ledger

        self.agent().write(self.usual())
        ctx = self.ctx()
        ledger.append(ctx, "costs", {"category": "ask", "model": "claude-haiku-5.5",
                                     "est_usd": 0.001, "input_tokens": 10})
        for _ in range(2):
            usage.record(ctx, self.gather())
        lines = self.lines()
        self.assertEqual(len(lines), 2, lines)
        [mine] = [line for line in lines if line.get("kind") == "harness"]
        self.assertEqual((mine["adapter"], mine["surface"], mine["model"], mine["sessions"],
                          mine["input_tokens"], mine["cached_tokens"], mine["output_tokens"],
                          mine["usage_source"]),
                         ("codex", "cli", "gpt-6.2-sol", 1, 1000, 20_000, 500, "estimated"))
        report = costs.report(ctx, MONDAY, MONDAY)
        self.assertAlmostEqual(report["agents"]["codex"]["usd"], mine["est_usd"])
        self.assertAlmostEqual(report["usd"], 0.001)  # never mixed with dt's own

    def test_logs_that_are_gone_keep_their_old_line(self):
        builder = self.agent()
        builder.write(self.usual())
        ctx = self.ctx()
        usage.record(ctx, self.gather())
        builder.written[0].unlink()
        usage.record(ctx, self.gather())
        self.assertEqual(len(self.lines()), 1)

    def test_no_recorded_usage_is_a_session_count(self):
        builder = self.agent(fixtures.AntigravityNoTranscript)
        builder.write(self.usual())
        usage.record(self.ctx(), self.gather())
        [line] = self.lines()
        self.assertEqual((line["sessions"], line["est_usd"], line["usage_source"]),
                         (1, None, "none"))
        code, text = self.dt("cost", "--day", "2026-12-21")
        self.assertEqual(code, 0, text)
        self.assertIn("antigravity", text.lower())


class Summary(WithCopilot):
    def setUp(self):
        super().setUp()
        home_in(self.root)
        self.codex = fixtures.Codex(self.root / "codex")
        self.claude = fixtures.ClaudeCode(self.root / "claude-code")
        for builder in (self.codex, self.claude):
            self.assertEqual(self.dt(
                "settings", "set", "--scope", "device", "--key",
                f"harness.adapters.{builder.adapter}.path", "--value", str(builder.path()))[0], 0)

    def section(self) -> str:
        return chat_summary.section(flows.Session(self.ctx(), MONDAY, flows.Options(), "first"))

    def session(self, name: str, text: str, **options) -> Fake:
        return (Fake(name, **options).user("21 09:00", text)
                .agent("21 09:30", "Done, and the tests pass", Tokens(100, 0, 0, 20)))

    def answer(self, *items, themes=("testing",)) -> str:
        return json.dumps({"sessions": [
            {"id": ref, "goal": goal, "outcome": outcome, "open": open_}
            for ref, goal, outcome, open_ in items], "themes": list(themes)})

    def test_one_call_and_a_line_per_session_grouped_by_agent(self):
        self.codex.write(self.session("a", "stabilise the retry test", model="gpt-6.2-sol",
                                      title="Retry test"))
        self.claude.write(self.session("b", "write the release notes", cwd="/home/dev/code/site",
                                       title="Release notes", model="claude-sonnet-5-6")
                          .edit("21 09:10", "/home/dev/code/site/NOTES.md"))
        self.fake.answer(self.answer(("S1", "Release notes", "[ ] Drafted <!-- dt:x -->",
                                      "publish them"),
                                     ("S2", "Stabilise the test", "It passes", "")))
        text = self.section()
        self.assertEqual(len(self.fake.calls()), 1)
        self.assertIn("### Claude Code\n- **Release notes** (site, CLI, 10:00–10:30)", text)
        self.assertIn("### Codex\n- **Retry test** (payments-api, CLI, 10:00–10:30)", text)
        self.assertIn("  - Open: publish them", text)
        self.assertIn("Themes: testing", text)
        self.assertNotIn("<!--", text)
        self.assertNotRegex(text, r"(?m)^\s*[-*] \[[ xX]?\]")  # never a todo
        [line] = [line for line in self.lines() if line.get("category") == "chat_summary"]
        self.assertEqual(line["model"], "claude-haiku-5.5")
        self.assertEqual(len([x for x in self.lines() if x.get("kind") == "harness"]), 2)

    def test_private_sessions_never_reach_the_model(self):
        self.codex.write(self.session("a", "an ordinary task"),
                         self.session("b", "#private my salary review"),
                         self.session("c", "hidden words", title="nolog"))
        self.fake.answer(self.answer(("S1", "g", "o", "")))
        self.section()
        [call] = self.fake.calls()
        self.assertIn("an ordinary task", call["prompt"])
        for secret in ("salary", "hidden words"):
            self.assertNotIn(secret, call["prompt"])

    def test_no_sessions_means_no_call(self):
        self.assertEqual(self.section(), "- No agent sessions.")
        self.assertEqual(self.fake.calls(), [])

    def test_a_broken_format_is_a_line_in_the_summary_not_a_failure(self):
        self.codex.write(self.session("a", "an ordinary task", title="Ordinary"))
        self.claude.write(self.session("b", "another"))
        self.claude.break_format()
        self.fake.answer(self.answer(("S1", "g", "o", ""), themes=()))
        text = self.section()
        self.assertIn("**Ordinary**", text)
        self.assertTrue(text.endswith(
            "> Claude Code logs couldn't be read; run `dt harness test claude-code`"), text)
        self.codex.break_format()
        self.assertTrue(self.section().startswith("- No agent sessions.\n\n> "))

    def test_an_answer_that_skips_a_session_is_asked_again_then_refused(self):
        self.codex.write(self.session("a", "first"), self.session("b", "second"))
        short = self.answer(("S1", "g", "o", ""))
        self.fake.answer(short, short)
        with self.assertRaises(guard.StepFailed):
            self.section()
        self.assertEqual(len(self.fake.calls()), 2)


if __name__ == "__main__":
    unittest.main()
