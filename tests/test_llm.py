"""The Copilot backend, what it costs and how failures are told apart (plan §8)."""

from __future__ import annotations

import datetime as dt
import json
import os
import unittest

from support import MONDAY, Sandbox

from daily_tracker import costs, ledger, llm
from daily_tracker.llm import copilot
from fake_copilot import NO_MODEL, NO_NETWORK, SIGNED_OUT, FakeCopilot

SECRET = "ghp_" + "a1" * 18


class WithCopilot(Sandbox):
    def setUp(self):
        super().setUp()
        self.fake = FakeCopilot(self.root / "bin")
        self.init()
        self.use_copilot()

    def use_copilot(self):
        self.assertEqual(self.dt("settings", "set", "--scope", "device", "--key", "copilot.path",
                                 "--value", str(self.fake.path))[0], 0)

    def lines(self) -> list[dict]:
        records, bad = ledger.read(self.ctx(), "costs", "2026-12")
        self.assertEqual(bad, 0)
        return records


class Calls(WithCopilot):
    def test_a_call_is_sandboxed_toolless_and_ledgered(self):
        self.fake.answer("Hello")
        os.environ["COPILOT_PROVIDER_BASE_URL"] = "http://elsewhere.invalid"
        done = llm.complete(self.ctx(), "Say hello, café", category="wrapup")
        self.assertEqual((done.text, done.model), ("Hello", "claude-haiku-5.5"))
        [call] = self.fake.calls()
        self.assertIn("--available-tools=", call["args"])
        self.assertNotIn("-p", call["args"])
        self.assertEqual(call["prompt"], "Say hello, café")
        self.assertTrue(call["cwd"].endswith("llm-sandbox"))
        self.assertTrue(call["home"].endswith("copilot-home"))
        self.assertEqual(call["provider"], [])
        [line] = self.lines()
        self.assertEqual(
            (line["category"], line["attempt"], line["usage_source"], line["input_tokens"],
             line["cached_tokens"], line["cache_write_tokens"], line["output_tokens"]),
            ("wrapup", "first", "reported", 4, 1700, 2300, 10))
        self.assertEqual(line["est_usd"], 0.00031104)

    def test_secrets_never_reach_the_model(self):
        llm.complete(self.ctx(), f"token {SECRET}", category="ask")
        self.assertNotIn(SECRET, self.fake.calls()[0]["prompt"])

    def test_the_price_table_stands_in_for_a_missing_cost(self):
        self.fake.answer({"text": "x", "nano": None})
        llm.complete(self.ctx(), "hi", category="ask")
        [line] = self.lines()
        self.assertEqual(line["usage_source"], "estimated")
        self.assertAlmostEqual(line["est_usd"], (4 * 0.1 + 1700 * 0.01 + 2300 * 0.125 + 10 * 0.5)
                               / 1e6, places=8)

    def test_too_much_is_refused_before_anything_is_sent(self):
        with self.assertRaisesRegex(Exception, "too much"):
            llm.complete(self.ctx(), "x" * 400_000, category="ask")
        self.assertEqual(self.fake.calls(), [])
        fitted = llm.fit("head", ["old " * 50, "newer", "newest"], "tail", tokens=10)
        self.assertEqual(fitted, "head\nnewer\nnewest\ntail")

    def test_failures_are_told_apart(self):
        for said, expected in (
                (SIGNED_OUT, ("account", "signed_out")),
                (NO_MODEL, ("account", "model_unavailable")),
                (NO_NETWORK, ("transient", "unreachable")),
                ("429 Too Many Requests: rate limit exceeded", ("transient", "rate_limited")),
                ("402 You have no quota left", ("account", "no_credits")),
                ("something nobody has seen", ("transient", "failed"))):
            with self.subTest(said=said):
                self.assertEqual(copilot.classify(said, "claude-haiku-5.5")[:2], expected)

    def test_a_timeout_is_transient_and_counted_as_an_estimate(self):
        self.fake.answer({"sleep": 30, "text": "late"})
        with self.assertRaises(llm.CopilotError) as raised:
            llm.complete(self.ctx(), "hi", category="ask", timeout=1)
        self.assertEqual((raised.exception.klass, raised.exception.code), ("transient", "timeout"))
        self.assertEqual(self.lines()[0]["usage_source"], "estimated")

    def test_signed_out_costs_nothing_and_is_remembered(self):
        self.fake.answer({"exit": 1, "stderr": SIGNED_OUT})
        code, data = self.dt_json("llm", "test")
        self.assertEqual((code, data["passed"], data["signed_in"]), (1, False, False))
        self.assertIn("/login", data["error"]["message"])
        self.assertEqual(self.lines(), [])
        # Capture does not care.
        self.assertEqual(self.dt("still works")[0], 0)

    def test_test_and_status(self):
        code, before = self.dt_json("llm", "status")
        self.assertEqual((code, before["installed"], before["version"], before["signed_in"]),
                         (0, True, "1.0.129", None))
        self.assertEqual(self.fake.calls(), [])
        code, data = self.dt_json("llm", "test")
        self.assertEqual((code, data["passed"], data["signed_in"], data["model_available"]),
                         (0, True, True, True))
        self.assertEqual(data["spent"]["today"], 0.00031104)
        self.dt("settings", "set", "--scope", "vault", "--key", "llm.model", "--value", "other")
        self.assertIsNone(self.dt_json("llm", "status")[1]["model_available"])

    def test_without_copilot_only_the_model_is_missing(self):
        self.dt("settings", "set", "--scope", "device", "--key", "copilot.path",
                "--value", str(self.root / "nowhere"))
        data = self.dt_json("llm", "status")[1]
        self.assertFalse(data["installed"])
        self.assertIn("not installed", self.dt("llm", "test")[1])
        self.assertEqual(self.dt("a log line")[0], 0)

    def test_a_test_cannot_run_the_real_copilot(self):
        self.dt("settings", "unset", "--scope", "device", "--key", "copilot.path")
        self.assertIsNone(llm.program(self.ctx()))


class SignIn(WithCopilot):
    """dt's own Copilot folder is told which account yours is signed in to."""

    ME = {"host": "https://github.com", "login": "someone"}
    OTHER = {"host": "https://github.com", "login": "someone-else"}

    def config(self, folder, **data):
        folder.mkdir(parents=True, exist_ok=True)
        text = "// This file is managed automatically.\n" + json.dumps(data, indent=2)
        (folder / "config.json").write_text(text, encoding="utf-8")

    def yours(self):
        return self.root / "home" / ".copilot"

    def ours(self):
        return self.ctx().state_dir / "copilot-home"

    def call(self) -> dict | None:
        llm.complete(self.ctx(), "hi", category="ask")
        path = self.ours() / "config.json"
        if not path.exists():
            return None
        lines = path.read_text(encoding="utf-8").splitlines()
        return json.loads("\n".join(x for x in lines if not x.startswith("//")))

    def test_only_who_you_are_is_copied(self):
        self.config(self.yours(), lastLoggedInUser=self.ME | {"extra": "no"},
                    loggedInUsers=[self.ME], copilotTokens={"someone": "not-a-real-token"},
                    trustedFolders=["somewhere"])
        self.assertEqual(self.call(), {"lastLoggedInUser": self.ME, "loggedInUsers": [self.ME]})

    def test_it_follows_you_and_keeps_what_copilot_wrote(self):
        self.config(self.ours(), firstLaunchAt="2026-12-01", lastLoggedInUser=self.ME)
        self.config(self.yours(), lastLoggedInUser=self.OTHER)
        self.assertEqual(self.call(),
                         {"firstLaunchAt": "2026-12-01", "lastLoggedInUser": self.OTHER})

    def test_copilot_home_says_where_yours_is(self):
        os.environ["COPILOT_HOME"] = str(self.root / "elsewhere")
        self.config(self.root / "elsewhere", last_logged_in_user=self.ME)
        self.assertEqual(self.call(), {"last_logged_in_user": self.ME})

    def test_a_token_kept_in_our_folder_keeps_its_account(self):
        own = {"lastLoggedInUser": self.OTHER, "copilotTokens": {"x": "not-a-real-token"}}
        self.config(self.ours(), **own)
        self.config(self.yours(), lastLoggedInUser=self.ME)
        self.assertEqual(self.call(), own)

    def test_nothing_usable_changes_nothing(self):
        self.assertIsNone(self.call())  # no config of yours at all
        self.yours().mkdir(parents=True)
        for text in ("not json", "[]", '{"lastLoggedInUser": "someone"}'):
            with self.subTest(text=text):
                (self.yours() / "config.json").write_text(text, encoding="utf-8")
                self.assertIsNone(self.call())


class Tidy(WithCopilot):
    def meeting(self, *options) -> str:
        code, data = self.dt_json("meeting", "Planning", "--notes", "- ship it friday", *options)
        self.assertEqual(code, 0)
        self.warnings = data["warnings"]
        return self.read(data["path"])

    def test_tidied_notes_are_saved(self):
        self.fake.answer("- Ship on Friday")
        self.assertIn("- Ship on Friday", self.meeting("--tidy"))
        self.assertEqual(self.lines()[0]["category"], "meeting_tidy")

    def test_a_failure_saves_what_you_wrote(self):
        self.fake.answer({"exit": 1, "stderr": NO_NETWORK})
        self.assertIn("- ship it friday", self.meeting("--tidy"))
        self.assertIn("not tidied", self.warnings[0])

    def test_without_the_option_no_model_is_asked(self):
        self.meeting()
        self.assertEqual(self.fake.calls(), [])


class Costs(WithCopilot):
    def test_prices_and_tiers(self):
        self.assertAlmostEqual(costs.price("claude-haiku-5.5", input=4, cached=1739,
                                           cache_write=2330, output=4), 0.00031104, places=7)
        self.assertAlmostEqual(costs.price("claude-haiku-5.5", input=200_000), 0.1)
        self.assertIsNone(costs.price("unknown", input=1))
        checked = dt.date.fromisoformat(str(costs.table()["last_verified"]))
        self.assertIsNone(costs.stale(checked + dt.timedelta(days=60)))
        self.assertEqual(costs.stale(checked + dt.timedelta(days=61)), 61)

    def test_a_report_adds_up_every_device(self):
        llm.complete(self.ctx(), "one", category="plan")
        llm.complete(self.ctx(), "two", category="wrapup", attempt="repair")
        first = self.ctx().device.device_id
        self.use_device("second")
        self.init()
        self.use_copilot()
        llm.complete(self.ctx(), "three", category="wrapup")
        code, data = self.dt_json("cost")
        self.assertEqual((code, data["calls"], len(data["by_device"])), (0, 3, 2))
        self.assertAlmostEqual(data["usd"], 3 * 0.00031104)
        self.assertEqual(data["by_category"]["wrapup"]["calls"], 2)
        self.assertEqual([(x["attempt"], x["calls"]) for x in data["extra"]], [("repair", 1)])
        self.assertEqual(self.dt_json("cost", "--device", first)[1]["calls"], 2)
        self.assertEqual(self.dt_json("cost", "--day", "yesterday")[1]["calls"], 0)
        self.clock.moment = MONDAY + dt.timedelta(days=9)  # next month and year's week 01
        self.assertEqual(self.dt_json("cost", "--week", "last")[1]["calls"], 3)
        self.assertEqual(self.dt("cost", "--week", "2026-W52")[0], 0)
        self.assertEqual(self.dt("cost", "--week", "soon")[0], 1)


if __name__ == "__main__":
    unittest.main()
