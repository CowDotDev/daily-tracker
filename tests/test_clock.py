import datetime as dt
import unittest

import support  # noqa: F401  (puts src on the path, skips without dependencies)

from daily_tracker import templates
from daily_tracker.clock import FixedClock, VaultCalendar, iso_week, known_country

D = dt.date


def calendar(moment="2026-12-21T12:00+00:00", **options) -> VaultCalendar:
    return VaultCalendar(FixedClock(dt.datetime.fromisoformat(moment)), **options)


class TimeZones(unittest.TestCase):
    def test_today_depends_on_the_vault_time_zone(self):
        late = "2026-12-21T23:30+00:00"
        self.assertEqual(calendar(late, timezone="Asia/Tokyo").today(), D(2026, 12, 22))
        self.assertEqual(calendar(late, timezone="America/New_York").today(), D(2026, 12, 21))

    def test_skipped_time_moves_forward(self):
        spring = calendar(timezone="Europe/Berlin").at(D(2027, 3, 28), "02:30")
        self.assertEqual((spring.hour, spring.minute), (3, 30))
        self.assertEqual(spring.utcoffset(), dt.timedelta(hours=2))

    def test_repeated_time_means_the_first(self):
        autumn = calendar(timezone="Europe/Berlin").at(D(2027, 10, 31), "02:30")
        self.assertEqual(autumn.utcoffset(), dt.timedelta(hours=2))

    def test_working_hours_keep_their_wall_time_across_the_change(self):
        berlin = calendar(timezone="Europe/Berlin")
        self.assertEqual(berlin.at(D(2027, 3, 26), "09:00").hour, 9)
        self.assertEqual(berlin.at(D(2027, 3, 29), "09:00").hour, 9)


class Workdays(unittest.TestCase):
    def test_yesterday_on_monday_is_friday(self):
        self.assertEqual(calendar().last_workday(), D(2026, 12, 18))

    def test_holiday_week(self):
        us = calendar("2026-12-28T12:00+00:00", holidays="US")
        self.assertTrue(us.is_holiday(D(2026, 12, 25)))
        self.assertEqual(us.last_workday(), D(2026, 12, 24))
        self.assertTrue(us.is_last_workday_of_week(D(2026, 12, 24)))
        self.assertFalse(us.is_last_workday_of_week(D(2026, 12, 23)))
        self.assertFalse(us.is_last_workday_of_week(D(2026, 12, 25)))

    def test_saturday_holidays_are_the_vaults_choice(self):
        # 4 July 2026 is a Saturday; 1 January 2028 is too, across a year boundary.
        for friday in (D(2026, 7, 3), D(2027, 12, 31)):
            with self.subTest(friday=friday):
                self.assertFalse(calendar(holidays="US").is_holiday(friday))
                self.assertTrue(calendar(holidays="US",
                                         observe_saturday_on_friday=True).is_holiday(friday))

    def test_sunday_holidays_move_to_monday(self):
        self.assertTrue(calendar(holidays="US").is_holiday(D(2027, 7, 5)))

    def test_no_country_means_no_holidays(self):
        self.assertFalse(calendar().is_holiday(D(2026, 12, 25)))

    def test_extra_holidays_and_work_anyway(self):
        custom = calendar(holidays="US", extra_holidays=["2026-12-24"],
                          work_anyway=["2026-12-25", "2026-12-26"])
        self.assertFalse(custom.is_workday(D(2026, 12, 24)))
        self.assertTrue(custom.is_workday(D(2026, 12, 25)))
        self.assertTrue(custom.is_workday(D(2026, 12, 26)))

    def test_no_working_days(self):
        self.assertIsNone(calendar(days=[]).last_workday())

    def test_iso_week(self):
        self.assertEqual(iso_week(D(2026, 12, 31)), "2026-W53")
        self.assertEqual(iso_week(D(2027, 1, 4)), "2027-W01")

    def test_country_codes(self):
        for good in ("US", "NO", "DE"):
            self.assertTrue(known_country(good), good)
        for bad in ("XX", "us", "Germany", "__class__", ""):
            self.assertFalse(known_country(bad), bad)


class Templates(unittest.TestCase):
    def test_obsidian_fields(self):
        moment = dt.datetime(2027, 1, 1, 15, 5, 9)
        rendered = templates.render(
            "{{title}}|{{date}}|{{time}}|{{date:dddd, MMMM D YYYY}}|{{ date:GGGG-[W]WW }}"
            "|{{time:h:mm a}}|{{other}}", moment, "Name")
        self.assertEqual(rendered, "Name|2027-01-01|15:05|Friday, January 1 2027|2026-W53"
                                   "|3:05 pm|{{other}}")


if __name__ == "__main__":
    unittest.main()
