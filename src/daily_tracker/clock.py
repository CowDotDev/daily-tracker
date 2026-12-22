"""Time, always through an injectable clock and the vault's own calendar."""

from __future__ import annotations

import datetime as dt
import re
from dataclasses import dataclass
from typing import Protocol
from zoneinfo import ZoneInfo

WEEKDAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
_LOOKBACK_DAYS = 400


class Clock(Protocol):
    def now(self) -> dt.datetime:
        """The current moment, timezone-aware."""


class SystemClock:
    def now(self) -> dt.datetime:
        return dt.datetime.now(dt.timezone.utc)


@dataclass
class FixedClock:
    """For tests."""

    moment: dt.datetime

    def now(self) -> dt.datetime:
        return self.moment


def known_country(code: str) -> bool:
    """Loads only that country; listing every supported one is slow."""
    if not re.fullmatch("[A-Z]{2,3}", code):
        return False
    import holidays

    try:
        holidays.country_holidays(code)
    except NotImplementedError:
        return False
    return True


class VaultCalendar:
    """Time zone, working days and holidays of one vault (plan §9.6)."""

    def __init__(self, clock: Clock, *, timezone: str = "UTC", holidays: str = "none",
                 observe_saturday_on_friday: bool = False, extra_holidays=(),
                 work_anyway=(), days=WEEKDAYS[:5]):
        self.clock = clock
        self.zone = ZoneInfo(timezone)
        self.observe_saturday_on_friday = observe_saturday_on_friday
        self.extra_holidays = {dt.date.fromisoformat(day) for day in extra_holidays}
        self.work_anyway = {dt.date.fromisoformat(day) for day in work_anyway}
        self.days = {WEEKDAYS.index(day) for day in days}
        self._country = None if holidays.lower() == "none" else holidays
        self._tables = None

    # --- time ---

    def now(self) -> dt.datetime:
        return self.clock.now().astimezone(self.zone)

    def today(self) -> dt.date:
        return self.now().date()

    def at(self, day: dt.date, clock_time: str) -> dt.datetime:
        """`HH:MM` on a day, across daylight saving changes.

        A time that does not exist moves forward by the length of the gap; a time
        that happens twice means the first one.
        """
        naive = dt.datetime.combine(day, dt.time.fromisoformat(clock_time))
        utc = naive.replace(tzinfo=self.zone, fold=0).astimezone(dt.timezone.utc)
        return utc.astimezone(self.zone)

    # --- days ---

    def _holiday_tables(self):
        if self._tables is None:
            import holidays

            self._tables = (holidays.country_holidays(self._country, observed=True),
                            holidays.country_holidays(self._country, observed=False))
        return self._tables

    def is_holiday(self, day: dt.date) -> bool:
        if day in self.extra_holidays:
            return True
        if not self._country:
            return False
        observed, actual = self._holiday_tables()
        if day.weekday() == 4:  # Friday: the vault decides about Saturday holidays
            if day in actual:
                return True
            saturday = day + dt.timedelta(days=1)
            return self.observe_saturday_on_friday and saturday in actual
        return day in observed

    def is_workday(self, day: dt.date) -> bool:
        if day in self.work_anyway:
            return True
        return day.weekday() in self.days and not self.is_holiday(day)

    def next_holiday(self) -> tuple[dt.date, str | None] | None:
        """The next working day after today lost to a holiday, and what it is called."""
        for ahead in range(1, 371):
            day = self.today() + dt.timedelta(days=ahead)
            if day.weekday() not in self.days or day in self.work_anyway \
                    or not self.is_holiday(day):
                continue
            name = None
            if day not in self.extra_holidays:
                observed, actual = self._holiday_tables()
                saturday = day + dt.timedelta(days=1)
                name = observed.get(day) or actual.get(day) or actual.get(saturday)
            return day, name
        return None

    def last_workday(self, before: dt.date | None = None) -> dt.date | None:
        day = before or self.today()
        for _ in range(_LOOKBACK_DAYS):
            day -= dt.timedelta(days=1)
            if self.is_workday(day):
                return day
        return None

    def is_last_workday_of_week(self, day: dt.date) -> bool:
        if not self.is_workday(day):
            return False
        rest = (day + dt.timedelta(days=n) for n in range(1, 7 - day.weekday()))
        return not any(self.is_workday(other) for other in rest)


def iso_week(day: dt.date) -> str:
    year, week, _ = day.isocalendar()
    return f"{year:04d}-W{week:02d}"
