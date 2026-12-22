"""Obsidian's core Templates syntax: {{title}}, {{date}}, {{time}}, {{date:FORMAT}}.

Names are in English; Obsidian would use the app's language.
"""

from __future__ import annotations

import datetime as dt
import re

_FIELD = re.compile(r"\{\{\s*(title|date|time)\s*(?::([^{}]*?))?\s*\}\}", re.IGNORECASE)
_TOKEN = re.compile(r"\[([^\]]*)\]|GGGG|YYYY|YY|MMMM|MMM|MM|M|DD|D|dddd|ddd|WW|W|HH|H|hh|h|mm|ss|A|a")

_DAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
_MONTHS = ("January", "February", "March", "April", "May", "June", "July", "August",
           "September", "October", "November", "December")


def format_moment(moment: dt.datetime, pattern: str) -> str:
    """The subset of Moment.js formats that note templates use."""
    iso_year, iso_week, _ = moment.isocalendar()
    hour12 = moment.hour % 12 or 12
    values = {
        "GGGG": f"{iso_year:04d}", "YYYY": f"{moment.year:04d}", "YY": f"{moment.year % 100:02d}",
        "MMMM": _MONTHS[moment.month - 1], "MMM": _MONTHS[moment.month - 1][:3],
        "MM": f"{moment.month:02d}", "M": str(moment.month),
        "DD": f"{moment.day:02d}", "D": str(moment.day),
        "dddd": _DAYS[moment.weekday()], "ddd": _DAYS[moment.weekday()][:3],
        "WW": f"{iso_week:02d}", "W": str(iso_week),
        "HH": f"{moment.hour:02d}", "H": str(moment.hour),
        "hh": f"{hour12:02d}", "h": str(hour12),
        "mm": f"{moment.minute:02d}", "ss": f"{moment.second:02d}",
        "A": "AM" if moment.hour < 12 else "PM", "a": "am" if moment.hour < 12 else "pm",
    }
    return _TOKEN.sub(
        lambda m: m.group(1) if m.group(1) is not None else values[m.group(0)], pattern)


def render(template: str, moment: dt.datetime, title: str = "") -> str:
    def field(match: re.Match) -> str:
        name = match.group(1).lower()
        if name == "title":
            return title
        default = "YYYY-MM-DD" if name == "date" else "HH:mm"
        return format_moment(moment, match.group(2) or default)

    return _FIELD.sub(field, template)
