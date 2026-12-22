"""The few ways to write a due date."""

from __future__ import annotations

import datetime as dt
import re

from .clock import WEEKDAYS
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
