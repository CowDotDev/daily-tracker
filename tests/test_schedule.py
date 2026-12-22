import datetime as dt
import unittest
from zoneinfo import ZoneInfo

from support import Sandbox

from daily_tracker import schedule

DAILY = "Daily/2026/2026-12-21.md"


class Scheduled(Sandbox):
    """The work preset: weekdays 09:00 to 17:00, hourly, in Europe/Berlin."""

    def setUp(self):
        super().setUp()
        self.init(preset="work")
        self.at("10:00")

    def at(self, time: str, day: str = "2026-12-21", zone: str = "Europe/Berlin", fold=0):
        hour, minute = map(int, time.split(":"))
        self.clock.moment = dt.datetime.combine(
            dt.date.fromisoformat(day), dt.time(hour, minute), ZoneInfo(zone)).replace(fold=fold)

    def set(self, key: str, value: str, scope: str = "vault"):
        code, data = self.dt_json("settings", "set", "--scope", scope,
                                  "--key", key, "--value", value)
        self.assertEqual(code, 0, data)

    def due(self, idle=None) -> dict:
        return schedule.due(self.ctx(), idle)

    def assertPrompt(self, kind: str, slot: str, idle=None):
        found = self.due(idle)
        self.assertEqual((found.get("kind"), found.get("slot")), (kind, slot), found)

    def assertNothing(self, reason: str, idle=None):
        found = self.due(idle)
        self.assertEqual((found.get("kind"), found.get("reason")), (None, reason), found)

    def day(self, date="2026-12-21") -> list[tuple[str, str]]:
        ctx = self.ctx()
        return [(s.time, s.kind) for s in schedule.slots(
            ctx.settings(), ctx.calendar(), dt.date.fromisoformat(date))]

    def note(self, log: str = "", **flags):
        front = "".join(f"{name}: {str(value).lower()}\n" for name, value in flags.items())
        self.write(DAILY, f"---\ntype: daily\n{front}---\n## Todos\n- 09:59 not a log\n"
                          f"## Log\n{log}\n## Thoughts\n- 09:58 not a log either\n")


class Slots(Scheduled):
    def test_the_default_day(self):
        day = self.day()
        self.assertEqual(day[0], ("09:00", "plan"))
        self.assertEqual(day[-1], ("17:00", "wrapup"))
        self.assertEqual([kind for _, kind in day[1:-1]], ["checkin"] * 7)

    def test_frequency(self):
        for minutes, expected in (("30", 17), ("120", 5), ("480", 2)):
            self.set("checkins.every_minutes", minutes)
            self.assertEqual(len(self.day()), expected, minutes)
        self.set("checkins.every_minutes", "45")  # 17:00 is off the grid but still a slot
        self.assertEqual(self.day()[-2:], [("16:30", "checkin"), ("17:00", "wrapup")])

    def test_custom_times_replace_the_grid(self):
        self.set("checkins.times", '["15:00", "11:30"]')
        self.assertEqual(self.day(), [("09:00", "plan"), ("11:30", "checkin"),
                                      ("15:00", "checkin"), ("17:00", "wrapup")])

    def test_prompt_times_and_switches(self):
        self.set("checkins.plan_prompt.at", "09:15")
        self.set("checkins.wrapup_prompt.enabled", "false")
        day = self.day()
        self.assertIn(("09:15", "plan"), day)
        self.assertEqual((day[0], day[-1]), (("09:00", "checkin"), ("17:00", "checkin")))
        self.set("checkins.wrapup_prompt.enabled", "true")
        self.set("checkins.wrapup_prompt.at", "09:15")
        self.assertIn(("09:15", "plan"), self.day())  # plan wins a tie

    def test_end_before_start_gives_no_grid(self):
        # `dt settings set` refuses this; a file edited by hand can still say it.
        marker = self.read("daily-tracker/vault.md")
        marker = marker.replace('start: "09:00"', 'start: "17:00"')
        self.write("daily-tracker/vault.md", marker.replace('end: "17:00"', 'end: "09:00"'))
        self.assertEqual(self.day(), [("09:00", "wrapup"), ("17:00", "plan")])


class Rules(Scheduled):
    def test_each_kind_at_its_slot(self):
        for time, kind, slot in (("09:00", "plan", "09:00"), ("10:05", "checkin", "10:00"),
                                 ("17:00", "wrapup", "17:00")):
            self.at(time)
            self.assertPrompt(kind, slot)
        self.assertEqual(self.due()["auto_dismiss_seconds"], 120)

    def test_disabled_and_the_device_override(self):
        self.set("checkins.enabled", "false", "device")
        self.assertNothing("disabled")
        self.set("checkins.enabled", "false")
        self.set("checkins.enabled", "true", "device")  # the device wins (§7.1)
        self.assertPrompt("checkin", "10:00")

    def test_working_days_and_holidays(self):
        for day in ("2026-12-19", "2026-12-25"):  # a Saturday, Christmas
            self.at("10:00", day)
            self.assertNothing("not_workday")
        self.set("calendar.work_anyway", '["2026-12-25"]')
        self.assertPrompt("checkin", "10:00")
        self.set("calendar.extra_holidays", '["2026-12-21"]')
        self.at("10:00")
        self.assertNothing("not_workday")

    def test_the_vault_time_zone_decides(self):
        self.at("10:00", zone="America/New_York")  # 16:00 in Berlin
        self.assertPrompt("checkin", "16:00")
        self.set("timezone", "America/New_York")
        self.assertPrompt("checkin", "10:00")

    def test_before_the_first_slot(self):
        self.at("08:59")
        self.assertNothing("no_slot")

    def test_a_stale_slot_is_missed_not_queued(self):
        self.at("10:20")
        self.assertPrompt("checkin", "10:00")
        self.at("10:21")
        self.assertNothing("missed")
        self.assertEqual(schedule.acked(self.ctx(), dt.date(2026, 12, 21), "10:00"), "missed")
        self.at("14:30")  # after sleep: only the latest slot, and it is stale too
        self.assertNothing("missed")
        self.assertIsNone(schedule.acked(self.ctx(), dt.date(2026, 12, 21), "11:00"))

    def test_idle(self):
        self.assertNothing("idle", idle=601)
        self.assertPrompt("checkin", "10:00", idle=600)  # not acked while idle
        self.assertPrompt("checkin", "10:00")            # unknown idle time: no rule
        self.set("checkins.skip_when_idle", "false", "device")
        self.assertPrompt("checkin", "10:00", idle=9999)

    def test_ack_silences_the_slot_only(self):
        for result in schedule.RESULTS:
            code, data = self.dt_json("ack", "--slot", "10:00", "--result", result)
            self.assertEqual((code, data["date"]), (0, "2026-12-21"), data)
            self.assertNothing("acked")
        self.at("11:00")
        self.assertPrompt("checkin", "11:00")

    def test_ack_after_midnight_and_bad_values(self):
        self.at("00:05", "2026-12-22")
        self.assertEqual(self.dt_json("ack", "--slot", "23:00", "--result", "shown")[1]["date"],
                         "2026-12-21")
        for args, error in ((("9:00", "shown"), "bad_slot"), (("09:00", "seen"), "bad_result")):
            data = self.dt_json("ack", "--slot", args[0], "--result", args[1])[1]
            self.assertEqual(data["error"]["code"], error)
        data = self.dt_json("ack", "--slot", "09:00", "--result", "shown", "--date", "x")[1]
        self.assertEqual(data["error"]["code"], "bad_date")

    def test_pause(self):
        self.assertEqual(self.dt("pause", "--for", "1h30m")[1],
                         "Check-ins paused until 11:30\n")
        self.assertNothing("paused")
        self.at("11:31")
        self.assertNothing("missed")  # the pause ran out; 11:00 is long past
        self.dt("pause")  # the rest of today
        self.at("16:00")
        self.assertNothing("paused")
        self.at("10:00", "2026-12-22")
        self.assertPrompt("checkin", "10:00")
        self.dt("pause", "--today")
        self.dt("pause", "--off")
        self.assertPrompt("checkin", "10:00")

    def test_bad_pause(self):
        for args in (["--for", "soon"], ["--for", "0m"], ["--for", "999h"], ["--for", ""],
                     ["--today", "--off"]):
            self.assertEqual(self.dt("pause", *args)[0], 1, args)
        self.assertPrompt("checkin", "10:00")

    def test_pause_and_acks_stay_on_this_device(self):
        self.dt("ack", "--slot", "10:00", "--result", "saved")
        self.use_device("second")
        self.init()
        self.assertPrompt("checkin", "10:00")

    def test_done_flags(self):
        self.at("09:00")
        self.note(plan_done=True)
        self.assertNothing("plan_done")
        self.at("17:00")
        self.note(wrapup_done=True)
        self.assertNothing("wrapup_done")
        self.at("10:00")
        self.assertNothing("wrapup_done")
        self.set("checkins.suppress_after_wrapup", "false")
        self.assertPrompt("checkin", "10:00")

    def test_a_recent_log_entry_skips_the_checkin(self):
        self.note("- 09:30 reviewed the queue")
        self.assertNothing("logged_recently")
        self.note("- 09:29 older")
        self.assertPrompt("checkin", "10:00")
        self.note("- 10:04 another device's clock is a little ahead")
        self.assertNothing("logged_recently")
        self.note("- 15:00 standup, written ahead of time\n  - 09:59 a nested line\n"
                  "```\n10:00 in code\n```")
        self.assertPrompt("checkin", "10:00")
        self.set("checkins.skip_if_logged_within_minutes", "0")
        self.note("- 10:00 just now")
        self.assertPrompt("checkin", "10:00")

    def test_a_recent_log_does_not_skip_plan_or_wrapup(self):
        for time, kind in (("09:00", "plan"), ("17:00", "wrapup")):
            self.at(time)
            self.note(f"- {time} just logged")
            self.assertPrompt(kind, time)

    def test_an_answer_on_one_device_skips_the_other(self):
        self.assertEqual(self.dt("log", "answered", "--via", "prompt")[0], 0)
        self.use_device("second")
        self.init()  # adopts the same vault, as after a sync
        self.assertNothing("logged_recently")

    def test_read_only_vault(self):
        self.set_schema_version(2)
        self.assertNothing("read_only")

    def test_broken_daily_note_does_not_stop_the_prompt(self):
        self.write(DAILY, "---\n: [\n---\n")
        self.assertPrompt("checkin", "10:00")
        self.assertIn("cannot read", self.due()["warnings"][0])


class ClockChanges(Scheduled):
    """Europe/Berlin jumps forward on 2026-03-29 and back on 2026-10-25."""

    def setUp(self):
        super().setUp()
        self.set("checkins.days", '["sun"]')
        self.set("checkins.start", "01:00")
        self.set("checkins.end", "04:00")

    def test_the_skipped_hour_is_one_slot(self):
        # 02:00 does not exist: it is the same moment as 03:00, which is what the clock shows.
        self.assertEqual([t for t, _ in self.day("2026-03-29")], ["01:00", "03:00", "04:00"])

    def test_the_repeated_hour_is_asked_once(self):
        self.set("checkins.times", '["02:30"]')
        self.at("02:35", "2026-10-25", fold=0)
        self.assertPrompt("checkin", "02:30")
        self.at("02:10", "2026-10-25", fold=1)  # later, though the wall clock reads less
        self.assertNothing("missed")
        self.assertEqual(schedule.acked(self.ctx(), dt.date(2026, 10, 25), "02:30"), "missed")


class Status(Scheduled):
    def test_next_prompt_and_human_output(self):
        data = self.dt_json("status")[1]
        self.assertEqual(data["next"], {"date": "2026-12-21", "slot": "11:00", "kind": "checkin"})
        self.assertEqual((data["plan_done"], data["paused_until"]), (False, None))
        self.assertEqual(len(data["slots"]), 9)
        self.assertIn("check-ins: on, next 11:00 checkin", self.dt("status")[1])
        self.at("18:00", "2026-12-24")  # Thursday; Christmas and a weekend follow
        self.assertEqual(self.dt_json("status")[1]["next"]["date"], "2026-12-28")
        self.set("checkins.enabled", "false")
        self.assertIsNone(self.dt_json("status")[1]["next"])

    def test_due_command(self):
        code, data = self.dt_json("due", "--idle-seconds", "3")
        self.assertEqual(code, 0, data)
        self.assertEqual([(p["kind"], p["slot"], p["vault"]) for p in data["due"]],
                         [("checkin", "10:00", "Notes")])
        self.assertEqual(data["due"][0]["vault_id"], data["vault_id"])
        self.assertEqual(data["skipped"], [])
        self.assertEqual(self.dt_json("due", "--idle-seconds", "700")[1]["skipped"][0]["reason"],
                         "idle")


class TypoGuard(Scheduled):
    def test_ordinary_words_near_a_command_are_logged(self):
        for first in ("back", "noted", "added", "meetings", "paused", "edited", "stat"):
            code, out = self.dt(first, "something")
            self.assertEqual(code, 0, f"{first}: {out}")

    def test_typos_are_still_refused(self):
        for first in ("doctr", "setting", "meetin", "schedul", "stauts", "bakup"):
            code, out = self.dt(first)
            self.assertEqual(code, 1, f"{first}: {out}")


if __name__ == "__main__":
    unittest.main()
