"""The few ways to write a due date, and the dates a question can name (plan §17)."""

from __future__ import annotations

import calendar as months_
import datetime as dt
import re
from dataclasses import dataclass

from .clock import WEEKDAYS, VaultCalendar
from .errors import DtError


def due_date(text: str, today: dt.date) -> dt.date:
    """YYYY-MM-DD, today, tomorrow, a weekday (the next one), +3d or +2w."""
    word = text.strip().lower()
    if word == "today":
        return today
    if word == "tomorrow":
        return today + dt.timedelta(days=1)
    if word[:3] in WEEKDAYS and word in (word[:3], _LONG[WEEKDAYS.index(word[:3])]):
        ahead = (WEEKDAYS.index(word[:3]) - today.weekday()) % 7 or 7
        return today + dt.timedelta(days=ahead)
    offset = re.fullmatch(r"\+(\d{1,3})([dw])", word)
    if offset:
        days = int(offset.group(1)) * (7 if offset.group(2) == "w" else 1)
        return today + dt.timedelta(days=days)
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", word):
        try:
            return dt.date.fromisoformat(word)
        except ValueError:
            pass
    raise DtError("bad_date", f"not a date: {text!r} (try 2027-01-15, friday or +3d)")


_LONG = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")


# --- dates named in a question ---------------------------------------------------------

_MONTHS = ("january", "february", "march", "april", "may", "june", "july", "august",
           "september", "october", "november", "december")
_COUNTS = {"a": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7,
           "eight": 8, "nine": 9, "ten": 10, "couple of": 2, "few": 5}
_DAY_NAME = rf"(?:{'|'.join(_LONG)})"
_MONTH_NAME = rf"(?:{'|'.join(_MONTHS)}|jan|feb|mar|apr|jun|jul|aug|sept|sep|oct|nov|dec)"
_COUNT = rf"(?:\d{{1,3}}|{'|'.join(_COUNTS)})"
_RECENT = 5  # working days that "recently" and "the last few days" mean


@dataclass(frozen=True)
class Period:
    first: dt.date
    last: dt.date
    rest: str  # the question without the words that named the dates


def _month(name: str) -> int:
    return next(n for n, full in enumerate(_MONTHS, 1) if full.startswith(name[:3]))


def _whole_month(year: int, month: int) -> tuple[dt.date, dt.date]:
    return dt.date(year, month, 1), dt.date(year, month, months_.monthrange(year, month)[1])


def _workdays_back(calendar: VaultCalendar, count: int) -> dt.date:
    day = calendar.today()
    for _ in range(count):
        day = calendar.last_workday(day) or day
    return day


def _date(year: int, month: int, day: int) -> dt.date | None:
    try:
        return dt.date(year, month, day)
    except ValueError:
        return None


def period(text: str, calendar: VaultCalendar) -> Period | None:
    """The days a question is about, by the vault's calendar, or None if it names none.

    "yesterday" is the last working day, and so "the last N days" counts working days
    up to ten. Several phrases ("Monday and Tuesday", "from 1 to 5 December") cover
    everything from the earliest to the latest; "since …" runs to today.
    """
    today = calendar.today()
    monday = today - dt.timedelta(days=today.weekday())
    week = dt.timedelta(days=7)

    def one(day: dt.date | None):
        return (day, day) if day else None

    def counted(match):
        number = match["count"] or "few"
        count = int(number) if number.isdigit() else _COUNTS[number]
        unit = match["unit"]
        if unit.startswith(("work", "business")) or (unit.startswith("day") and count <= 10):
            return _workdays_back(calendar, count), today
        days = count * {"d": 1, "w": 7, "m": 30}[unit[0]]
        return today - dt.timedelta(days=max(days - 1, 0)), today

    def iso_week(match):
        year = int(match["year"] or today.isocalendar().year)
        try:
            first = dt.date.fromisocalendar(year, int(match["week"]), 1)
        except ValueError:
            return None
        return first, first + dt.timedelta(days=6)

    def written(match):
        month, day = _month(match["month"]), int(match["day"])
        year = int(match["year"] or today.year)
        found = _date(year, month, day)
        if found and not match["year"] and found > today:
            found = _date(year - 1, month, day)
        return one(found)

    def weekday(match):
        index = _LONG.index(match["name"])
        if match["which"] == "this":
            return one(monday + dt.timedelta(days=index))
        return one(today - dt.timedelta(days=(today.weekday() - index) % 7 or 7))

    def month_named(match):
        month = _month(match["month"])
        year = int(match["year"]) if match["year"] else today.year - (month > today.month)
        return _whole_month(year, month)

    def year(match):
        number = int(match["year"])
        return dt.date(number, 1, 1), dt.date(number, 12, 31)

    def last_month():
        end = today.replace(day=1) - dt.timedelta(days=1)
        return end.replace(day=1), end

    # The longer phrase first: what it matched is taken out before the shorter one looks.
    rules = (
        (r"\bday before yesterday\b", lambda m: one(_workdays_back(calendar, 2))),
        (r"\byesterday(?:'s)?\b", lambda m: one(calendar.last_workday())),
        (r"\b(?:today(?:'s)?|this (?:morning|afternoon|evening))\b", lambda m: one(today)),
        (r"\bthis week(?:'s)?\b", lambda m: (monday, today)),
        (r"\b(?:last|previous) week(?:'s)?\b", lambda m: (monday - week, monday - dt.timedelta(1))),
        (r"\bthis month(?:'s)?\b", lambda m: (today.replace(day=1), today)),
        (r"\b(?:last|previous) month(?:'s)?\b", lambda m: last_month()),
        (r"\bthis year(?:'s)?\b", lambda m: (dt.date(today.year, 1, 1), today)),
        (r"\b(?:last|previous) year(?:'s)?\b",
         lambda m: (dt.date(today.year - 1, 1, 1), dt.date(today.year - 1, 12, 31))),
        (rf"\b(?:last|past|previous) (?:(?P<count>{_COUNT}) )?"
         r"(?P<unit>(?:work(?:ing)? ?|business )?days|weeks|months)\b", counted),
        (r"\b(?:the )?past week\b", lambda m: (today - dt.timedelta(days=6), today)),
        (r"\b(?:recently|lately)\b", lambda m: (_workdays_back(calendar, _RECENT), today)),
        (r"\b(?:(?P<year>\d{4})-w|week )(?P<week>\d{1,2})\b", iso_week),
        (r"\b\d{4}-\d{2}-\d{2}\b",
         lambda m: one(_date(*map(int, m[0].split("-"))))),
        (rf"\b(?P<day>\d{{1,2}})(?:st|nd|rd|th)?(?: of)? (?P<month>{_MONTH_NAME})\b"
         r"(?: (?P<year>\d{4}))?", written),
        (rf"\b(?P<month>{_MONTH_NAME}) (?P<day>\d{{1,2}})(?:st|nd|rd|th)?\b"
         r"(?:,? (?P<year>\d{4}))?", written),
        (rf"\b(?:(?P<which>last|this|on) )?(?P<name>{_DAY_NAME})(?:'s)?\b", weekday),
        (rf"\b(?:in|during|since|of|from|to|until|through|between|last) "
         rf"(?P<month>{_MONTH_NAME})\b(?: (?P<year>\d{{4}}))?", month_named),
        (rf"\b(?P<month>{'|'.join(_MONTHS)}) (?P<year>\d{{4}})\b", month_named),
        (r"\b(?:in|during|since) (?P<year>20\d{2})\b", year),
    )
    rest = " ".join(text.lower().replace("\u2019", "'").split())
    since = bool(re.search(r"\bsince\b", rest))
    found: list[tuple[dt.date, dt.date]] = []
    for pattern, days in rules:
        def take(match, days=days):
            span = days(match)
            if span is None or span[0] is None:
                return match[0]
            found.append(span)
            return " "

        rest = re.sub(pattern, take, rest)
    if not found:
        return None
    first = min(span[0] for span in found)
    last = max(span[1] for span in found)
    return Period(first, max(last, today) if since else last, " ".join(rest.split()))
