"""A simulated week, end to end (plan §19, Phase 13).

Two devices, `desk` and `laptop`, share one personal vault, as Obsidian Sync would
leave it. A third, `work`, has its own vault with the work preset, in another time
zone. Everything goes through the CLI, as the app and the fallback job do; only the
clock and Copilot are stand-ins.
"""

from __future__ import annotations

import datetime as dt
import json
import os
import unittest

from test_llm import WithCopilot
from test_plan import ANSWER as PLAN
from test_weekly import rollup
from test_wrapup import SUMMARY, wrap

from harness_fixtures import Codex, Fake, Tokens

from daily_tracker import markdown

BERLIN, NEW_YORK = 1, -5  # hours ahead of UTC in December
WEEKLY = "Weekly/2026/2026-W52.md"


def daily(day: int) -> str:
    return f"Daily/2026/2026-12-{day}.md"


class SimulatedWeek(WithCopilot):
    def setUp(self):
        super().setUp()  # its vault and "first" device are not used
        repo = self.folder("payments-api")  # what captures are made from
        (repo / ".git").mkdir()
        before = os.getcwd()
        os.chdir(repo)
        self.addCleanup(os.chdir, before)
        self.vaults = {}
        self.timezone = "Europe/Berlin"
        self.device("desk", "Personal", preset="personal")
        self.codex = Codex(self.root / "desk-codex")
        self.cli("settings", "set", "--scope", "device", "--key", "harness.adapters.codex.path",
                 "--value", str(self.codex.path()))
        self.device("laptop", "Personal")  # the folder has synced, so it adopts
        self.timezone = "America/New_York"
        self.device("work", "Work", preset="work")
        self.timezone = "Europe/Berlin"

    def device(self, name: str, folder: str, **options) -> None:
        self.use_device(name)
        self.vaults[name] = folder
        self.init(folder, **options)
        self.use_copilot()

    def on(self, name: str, day: int, clock: str) -> None:
        """Be at one device at a time on its vault's clock."""
        self.use_device(name)
        self.vault = self.root / self.vaults[name]
        hour, minute = map(int, clock.split(":"))
        ahead = NEW_YORK if name == "work" else BERLIN
        local = dt.datetime(2026, 12, day, hour, minute, tzinfo=dt.timezone.utc)
        self.clock.moment = local - dt.timedelta(hours=ahead)

    def cli(self, *args: str, stdin: str | None = None) -> dict:
        code, data = self.dt_json(*args, stdin=stdin)
        self.assertEqual(code, 0, (args, data))
        return data

    def scheduled(self, *answers: str) -> dict[str, str]:
        """One run of the fallback job, which must ask the model exactly this often."""
        before = len(self.fake.calls())
        self.fake.answer(*answers)
        data = self.cli("due", "--headless")
        flows = {flow["kind"]: flow["status"] for flow in data["vaults"][0]["flows"]}
        self.assertEqual(len(self.fake.calls()) - before, len(answers), flows)
        return flows

    def lines(self, path: str, section: str) -> list[str]:
        lines = markdown.split_lines(self.read(path))
        span = markdown.find_section(lines, section)
        return [line.rstrip("\r\n") for line in lines[span[0] + 1:span[1]] if line.strip()]

    def flags(self, path: str) -> dict:
        return markdown.read_frontmatter(self.read(path))

    # --- the shared vault -------------------------------------------------------------

    def monday(self) -> None:
        self.on("desk", 21, "09:00")
        self.assertEqual(self.scheduled(), {"plan": "ran"})  # an empty vault costs nothing
        self.on("laptop", 21, "09:50")
        self.assertEqual(self.scheduled(), {})  # the desk's flag has synced

        self.on("desk", 21, "10:00")
        self.cli("log", "merged the retry wrapper, see PR #412")
        self.cli("meeting", "Sprint planning", "--notes", "Ship DEMO-142 next week",
                 "--open", "none")
        self.codex.write(Fake("a", title="Retry test")
                         .user("21 10:00", "stabilise the retry test")
                         .agent("21 10:30", "Done, and the tests pass", Tokens(100, 0, 0, 20)))
        self.on("laptop", 21, "11:00")
        self.cli("todo", "write the rollback notes")
        self.cli("thought", "the oauth flow wants a second look")
        self.cli("snip", "retry helper", stdin="def retry(call):\n    return call()\n")

        self.on("desk", 21, "17:00")
        self.assertEqual(self.scheduled(SUMMARY, wrap()), {"wrapup": "ran"})
        self.on("laptop", 21, "17:50")
        self.assertEqual(self.scheduled(), {})

    def tuesday(self) -> None:
        self.on("desk", 22, "09:00")
        self.assertEqual(self.scheduled(PLAN), {"plan": "ran"})
        self.assertIn("write the rollback notes", self.fake.calls()[-1]["prompt"])  # the laptop's
        self.on("laptop", 22, "14:00")
        self.cli("log", "answered the review comments")
        self.on("desk", 22, "17:00")
        self.assertEqual(self.scheduled(wrap()), {"wrapup": "ran"})
        # Half past midnight here is still Tuesday in UTC: the vault's clock decides.
        self.on("laptop", 23, "00:30")
        self.cli("log", "late fix for the alert #oncall")
        self.assertIn("late fix", self.read(daily(23)))

    def wednesday(self) -> None:
        """The desk stays off, so the laptop steps in after the grace period."""
        self.on("laptop", 23, "09:30")
        self.assertEqual(self.scheduled(), {})
        self.on("laptop", 23, "09:45")
        self.assertEqual(self.scheduled(PLAN), {"plan": "ran"})
        self.on("laptop", 23, "17:45")
        self.assertEqual(self.scheduled(wrap()), {"wrapup": "ran"})

    def thursday_and_friday(self) -> None:
        self.on("desk", 24, "09:00")
        self.assertEqual(self.scheduled(PLAN), {"plan": "ran"})
        [left] = self.cli("todo", "list")["todos"]
        self.cli("todo", "done", str(left["number"]))
        self.cli("log", "shipped the rollback notes")
        self.on("desk", 24, "17:00")
        self.assertEqual(self.scheduled(wrap()), {"wrapup": "ran"})

        self.on("desk", 25, "09:00")  # no holidays in a personal vault
        self.assertEqual(self.scheduled(PLAN), {"plan": "ran"})
        self.cli("log", "tidied up before the break")
        self.on("desk", 25, "17:00")
        self.assertEqual(self.scheduled(wrap(), rollup()), {"wrapup": "ran"})
        self.on("laptop", 25, "18:30")
        self.assertEqual(self.scheduled(), {})

    # --- the work vault ---------------------------------------------------------------

    def check_in(self, day: int, clock: str, text: str) -> None:
        self.on("work", day, clock)
        due = self.cli("due")["due"]
        self.assertEqual([(d["kind"], d["slot"]) for d in due], [("checkin", clock)])
        self.cli("log", "--via", "prompt", text)
        self.cli("ack", "--slot", clock, "--date", due[0]["date"], "--result", "saved")
        self.assertEqual(self.cli("due")["due"], [])

    def work_week(self) -> None:
        for day in (21, 22, 23, 24):
            self.on("work", day, "09:00")
            self.assertEqual(self.scheduled(*([PLAN] if day > 21 else [])), {"plan": "ran"})
            self.check_in(day, "10:00", f"work item for the {day}th #ci")
            self.check_in(day, "14:00", f"review for the {day}th")
            self.on("work", day, "17:00")
            # Check-ins come from no repository, so the week has no project to group by.
            other = rollup(accomplishments=[{"project": "Other", "points": ["Reviewed"]}],
                           agent_work=[])
            answers = [wrap()] + ([other] if day == 24 else [])  # Friday is a holiday
            self.assertEqual(self.scheduled(*answers), {"wrapup": "ran"})
        # Half past seven in the evening here is already tomorrow in UTC.
        self.on("work", 24, "19:30")
        self.cli("log", "handover sent")
        self.assertIn("handover sent", self.read(daily(24)))
        self.on("work", 25, "10:00")
        self.assertEqual(self.cli("due")["due"], [])
        self.assertEqual(self.scheduled(), {})
        self.assertFalse((self.vault / daily(25)).exists())

    def test_a_week(self):
        self.monday()
        self.tuesday()
        self.wednesday()
        self.thursday_and_friday()
        personal_calls = len(self.fake.calls())
        self.work_week()

        self.on("desk", 25, "19:00")
        for day in (21, 22, 23, 24, 25):
            with self.subTest(day=day):
                found = self.flags(daily(day))
                self.assertIs(found["plan_done"], True)
                self.assertIs(found["wrapup_done"], True)
                self.assertEqual(len(self.lines(daily(day), "Wrap-Up")),
                                 len(self.lines(daily(21), "Wrap-Up")))  # written once
        # What either device wrote on Monday is in one note, untouched by the flows.
        self.assertIn("- 10:00 merged the retry wrapper, see PR #412",
                      self.lines(daily(21), "Log"))
        self.assertEqual(self.lines(daily(21), "Thoughts"),
                         ["- 11:00 the oauth flow wants a second look"])
        self.assertIn("- [x] write the rollback notes", self.lines(daily(21), "Todos")[0])
        self.assertIn("Retry test", self.read(daily(21)))  # the desk's agent session
        self.assertIs(self.flags(WEEKLY)["weekly_done"], True)
        self.assertEqual(self.cli("status")["missed_weeks"], [])
        self.assertEqual(self.cli("status")["issues"], [])
        self.assertIn("rollback", self.cli("context", "what about the rollback this week")["context"])

        # Each device wrote its own ledgers, and the report adds them up.
        ledgers = {p.name for p in (self.vault / "daily-tracker/ledgers").glob("costs/*/*.md")}
        self.assertEqual(len(ledgers), 2, ledgers)
        spent = self.cli("cost", "--week", "this")
        self.assertEqual(sum(each["calls"] for each in spent["by_device"].values()), personal_calls)
        self.assertEqual(self.vault_text().count("work item"), 0)

        self.on("work", 25, "19:00")
        self.assertIs(self.flags(WEEKLY)["weekly_done"], True)
        self.assertEqual(self.cli("status")["missed_weeks"], [])
        self.assertNotIn("retry wrapper, see PR #412", self.vault_text())
        for call in self.fake.calls()[personal_calls:]:
            self.assertNotIn("oauth flow wants", call["prompt"])

        for name in ("desk", "laptop", "work"):
            with self.subTest(doctor=name):
                self.on(name, 25, "19:00")
                checks = self.cli("doctor")
                self.assertTrue(checks["healthy"], checks)
                warned = {c["name"]: c["detail"] for c in checks["checks"] if c["status"] != "ok"}
                self.assertLessEqual(set(warned), {"app", "clipboard", "overlay", "fallback job"},
                                     warned)

    def vault_text(self) -> str:
        return json.dumps([p.read_text(encoding="utf-8") for p in self.vault.rglob("*.md")])


if __name__ == "__main__":
    unittest.main()
