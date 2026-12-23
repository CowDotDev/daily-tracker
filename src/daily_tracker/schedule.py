"""When to prompt: slots, acks, pause and the rules of plan §9.1. No model.

Every comparison is made in UTC. Python compares two times of the same zone by
their wall clock, which goes wrong in the hour that happens twice.
"""

from __future__ import annotations

import datetime as dt
import re
from dataclasses import dataclass

from . import device_state, discovery, markdown, registry, vault
from .clock import VaultCalendar
from .ctx import Ctx
from .errors import DtError

STALE_AFTER = dt.timedelta(minutes=20)
IDLE_SECONDS = 10 * 60
# Another device's clock may run a little ahead of this one.
CLOCK_SKEW = dt.timedelta(minutes=5)
# "declined" is **Not now** on the wrap-up card: this device leaves that day's wrap-up be.
RESULTS = ("shown", "saved", "ignored", "declined")
FLAGS = ("plan_done", "wrapup_done")
_KEEP_DAYS = 14
_LOG_LINE = re.compile(r"^[-*+][ \t]+([01]?\d|2[0-3]):([0-5]\d)\b")
_DURATION = re.compile(r"^(?:(\d{1,3})h)?(?:(\d{1,4})m)?$")
_MAX_PAUSE = dt.timedelta(days=7)


@dataclass(frozen=True)
class Slot:
    day: dt.date
    time: str  # HH:MM on the vault's clock
    at: dt.datetime  # the same moment in UTC
    kind: str  # plan, wrapup or checkin


def _minutes(text: str) -> int:
    return int(text[:2]) * 60 + int(text[3:])


def utc_now(calendar: VaultCalendar) -> dt.datetime:
    return calendar.clock.now().astimezone(dt.timezone.utc)


def moment(calendar: VaultCalendar, day: dt.date, clock_time: str) -> dt.datetime:
    return calendar.at(day, clock_time).astimezone(dt.timezone.utc)


def prompt_time(values, name: str) -> str:
    """When the plan or wrapup prompt sits; "start" and "end" follow the window."""
    at = values[f"checkins.{name}_prompt.at"]
    return values[f"checkins.{at}"] if at in ("start", "end") else at


def slot_times(values) -> list[str]:
    """Custom times if set, else start to end every N minutes."""
    if values["checkins.times"]:
        return sorted(set(values["checkins.times"]))
    first, last = _minutes(values["checkins.start"]), _minutes(values["checkins.end"])
    return [f"{m // 60:02d}:{m % 60:02d}"
            for m in range(first, last + 1, values["checkins.every_minutes"])]


def slots(values, calendar: VaultCalendar, day: dt.date) -> list[Slot]:
    """The prompts of one day, earliest first."""
    kinds = dict.fromkeys(slot_times(values), "checkin")
    for name in ("wrapup", "plan"):  # plan wins if both are set to one time
        if values[f"checkins.{name}_prompt.enabled"]:
            kinds[prompt_time(values, name)] = name
    found: dict[dt.datetime, Slot] = {}
    for time, kind in sorted(kinds.items()):
        at = moment(calendar, day, time)
        # When clocks jump forward, two wall times can be one moment.
        if at not in found or found[at].kind == "checkin":
            found[at] = Slot(day, time, at, kind)
    return [found[at] for at in sorted(found)]


# --- what the notes say ----------------------------------------------------------


def _note(ctx: Ctx, types: registry.Registry, type_name: str, day: dt.date) -> str | None:
    path = vault.locate(ctx, registry.note_path(types, type_name, day))
    return vault.read(ctx, path)


def day_flags(ctx: Ctx, day: dt.date) -> tuple[dict, list[str]]:
    """plan_done and wrapup_done of the daily note, which sync between devices."""
    flags = dict.fromkeys(FLAGS, False)
    types = registry.load(ctx.vault.root)
    if "daily" not in types.note_types:
        return flags, []
    try:
        text = _note(ctx, types, "daily", day)
        front = markdown.read_frontmatter(text) if text else {}
    except DtError as error:
        return flags, [f"cannot read today's note: {error.message}"]
    return {name: front.get(name) is True for name in FLAGS}, []


def logged_within(ctx: Ctx, calendar: VaultCalendar, minutes: int) -> bool:
    """Whether the Log section has an entry from the last `minutes`.

    This is what stops a second device from asking what you just answered.
    """
    if minutes <= 0:
        return False
    types = registry.load(ctx.vault.root)
    kind = next((k for k in types.entry_kinds.values() if k.default), None)
    if kind is None:
        return False
    now, today = utc_now(calendar), calendar.today()
    try:
        text = _note(ctx, types, kind.note, today)
    except DtError:
        return False
    lines = markdown.split_lines(text or "")
    span = markdown.find_section(lines, kind.section)
    for line in lines[span[0] + 1:span[1]] if span else []:
        entry = _LOG_LINE.match(line)
        if entry:
            age = now - moment(calendar, today, f"{int(entry[1]):02d}:{entry[2]}")
            if -CLOCK_SKEW <= age <= dt.timedelta(minutes=minutes):
                return True
    return False


def entries_today(ctx: Ctx, calendar: VaultCalendar) -> int:
    """Lines in today's Log, for the tray's "Today: N entries"."""
    types = registry.load(ctx.vault.root)
    kind = next((k for k in types.entry_kinds.values() if k.default), None)
    if kind is None:
        return 0
    try:
        text = _note(ctx, types, kind.note, calendar.today())
    except DtError:
        return 0
    lines = markdown.split_lines(text or "")
    span = markdown.find_section(lines, kind.section)
    return sum(bool(_LOG_LINE.match(line)) for line in lines[span[0] + 1:span[1]]) if span else 0


def planned(ctx: Ctx, day: dt.date) -> bool:
    """Whether the day's Plan already says something, here or on another device."""
    types = registry.load(ctx.vault.root)
    if "daily" not in types.note_types:
        return False

    def lines_of(text: str | None) -> set[str]:
        lines = markdown.split_lines(text or "")
        span = markdown.find_section(lines, "Plan")
        body = lines[span[0] + 1:span[1]] if span else []
        return {line.strip() for line in body if line.strip(" \t\r\n-*")}

    try:
        written = lines_of(_note(ctx, types, "daily", day))
        # What your template puts there is not a plan.
        template = f"{discovery.TEMPLATES}/{types.note_type('daily').template}"
        return bool(written - lines_of(vault.read(ctx, template)))
    except DtError:
        return False


# --- acks and pause: this device only ----------------------------------------------


def acked(ctx: Ctx, slot_day: dt.date, time: str) -> str | None:
    entry = device_state.load(ctx, "acks").get(slot_day.isoformat(), {}).get(time)
    return entry.get("result") if isinstance(entry, dict) else None


def declined(ctx: Ctx, day: dt.date) -> bool:
    """Whether **Not now** was chosen on this device's wrap-up card for that day."""
    found = device_state.load(ctx, "acks").get(day.isoformat(), {})
    return any(isinstance(entry, dict) and entry.get("result") == "declined"
               for entry in found.values())


def _record(ctx: Ctx, calendar: VaultCalendar, day: dt.date, time: str, result: str) -> None:
    oldest = (calendar.today() - dt.timedelta(days=_KEEP_DAYS)).isoformat()
    with device_state.editing(ctx, "acks") as data:
        for key in [k for k in data if k < oldest]:
            del data[key]
        data.setdefault(day.isoformat(), {})[time] = {
            "result": result, "at": calendar.now().isoformat(timespec="seconds")}


def ack(ctx: Ctx, time: str, result: str, day: str | None = None) -> dict:
    """What happened to a prompt. A slot with any ack is not asked again."""
    if not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", time):
        raise DtError("bad_slot", "--slot is a time such as 09:00")
    if result not in RESULTS:
        raise DtError("bad_result", f"--result must be one of: {', '.join(RESULTS)}")
    calendar = ctx.calendar()
    if day:
        try:
            date = dt.date.fromisoformat(day)
        except ValueError:
            raise DtError("bad_date", "--date is YYYY-MM-DD") from None
    else:
        date = calendar.today()
        # A time well ahead of the clock can only be a prompt from yesterday.
        if moment(calendar, date, time) > utc_now(calendar) + CLOCK_SKEW:
            date -= dt.timedelta(days=1)
    _record(ctx, calendar, date, time, result)
    return {"date": date.isoformat(), "slot": time, "result": result}


def paused_until(ctx: Ctx, calendar: VaultCalendar) -> dt.datetime | None:
    """The end of a pause that is still running, on the vault's clock."""
    try:
        until = dt.datetime.fromisoformat(device_state.load(ctx, "pause")["until"])
        if until <= utc_now(calendar):
            return None
    except (KeyError, TypeError, ValueError):
        return None
    return until.astimezone(calendar.zone)


def pause(ctx: Ctx, duration: str | None = None, *, today: bool = False,
          off: bool = False) -> dt.datetime | None:
    """Silence check-ins on this device. With nothing said: the rest of today."""
    if sum((duration is not None, today, off)) > 1:
        raise DtError("bad_option", "choose one of --for, --today and --off")
    calendar = ctx.calendar()
    until = None
    if duration is not None:
        match = _DURATION.match(duration.strip().lower())
        length = dt.timedelta(hours=int(match[1] or 0), minutes=int(match[2] or 0)) if match \
            else dt.timedelta()
        if not dt.timedelta() < length <= _MAX_PAUSE:
            raise DtError("bad_duration", "--for is a length such as 30m, 1h or 1h30m")
        until = utc_now(calendar) + length
    elif not off:
        until = moment(calendar, calendar.today() + dt.timedelta(days=1), "00:00")
    with device_state.editing(ctx, "pause") as data:
        data.clear()
        if until:
            data["until"] = until.isoformat(timespec="seconds")
    return until and until.astimezone(calendar.zone)


# --- the decision -------------------------------------------------------------------


def due(ctx: Ctx, idle_seconds: float | None = None) -> dict:
    """The one prompt to show now, or why there is none.

    `idle_seconds` is measured by the caller; without it the idle rule is off.
    """
    values = ctx.settings()
    calendar = ctx.calendar()

    def no(reason: str, slot: Slot | None = None) -> dict:
        found = {"reason": reason}
        if slot:
            found |= {"date": slot.day.isoformat(), "slot": slot.time}
        return found

    if not values["checkins.enabled"]:
        return no("disabled")
    if ctx.vault.marker().read_only:  # the answer could not be saved
        return no("read_only")
    today = calendar.today()
    if not calendar.is_workday(today):
        return no("not_workday")
    if paused_until(ctx, calendar):
        return no("paused")

    now = utc_now(calendar)
    passed = [slot for slot in slots(values, calendar, today) if slot.at <= now]
    if not passed:
        return no("no_slot")
    slot = passed[-1]
    if acked(ctx, today, slot.time):
        return no("acked", slot)
    if now - slot.at > STALE_AFTER:  # no backlog after sleep
        _record(ctx, calendar, today, slot.time, "missed")
        return no("missed", slot)
    if (values["checkins.skip_when_idle"] and idle_seconds is not None
            and idle_seconds > IDLE_SECONDS):
        return no("idle", slot)

    flags, warnings = day_flags(ctx, today)
    if slot.kind == "plan" and flags["plan_done"]:
        return no("plan_done", slot)
    if slot.kind == "plan" and planned(ctx, today):
        return no("planned", slot)
    if slot.kind == "wrapup" and flags["wrapup_done"]:
        return no("wrapup_done", slot)
    if slot.kind == "checkin":
        if flags["wrapup_done"] and values["checkins.suppress_after_wrapup"]:
            return no("wrapup_done", slot)
        if logged_within(ctx, calendar, values["checkins.skip_if_logged_within_minutes"]):
            return no("logged_recently", slot)
    return {"kind": slot.kind, "date": today.isoformat(), "slot": slot.time,
            "at": slot.at.astimezone(calendar.zone).isoformat(timespec="seconds"),
            "auto_dismiss_seconds": values["checkins.auto_dismiss_seconds"],
            "warnings": warnings}


def next_slot(ctx: Ctx, values, calendar: VaultCalendar) -> Slot | None:
    """The next prompt time by the schedule alone."""
    if not values["checkins.enabled"]:
        return None
    now = utc_now(calendar)
    pause_end = paused_until(ctx, calendar)
    after = max(now, pause_end.astimezone(dt.timezone.utc)) if pause_end else now
    day = calendar.today()
    for offset in range(_KEEP_DAYS + 1):
        date = day + dt.timedelta(days=offset)
        if calendar.is_workday(date):
            for slot in slots(values, calendar, date):
                if slot.at > after:
                    return slot
    return None


def status(ctx: Ctx) -> dict:
    """What the tray and `dt status` show."""
    values = ctx.settings()
    calendar = ctx.calendar()
    today = calendar.today()
    workday = calendar.is_workday(today)
    until = paused_until(ctx, calendar)
    flags, warnings = day_flags(ctx, today)
    upcoming = next_slot(ctx, values, calendar)
    today_slots = slots(values, calendar, today) if values["checkins.enabled"] and workday else []
    return {
        "date": today.isoformat(),
        "now": calendar.now().isoformat(timespec="seconds"),
        "entries_today": entries_today(ctx, calendar),
        "workday": workday,
        "checkins_enabled": values["checkins.enabled"],
        "paused_until": until and until.isoformat(timespec="seconds"),
        "slots": [{"slot": s.time, "kind": s.kind, "result": acked(ctx, today, s.time)}
                  for s in today_slots],
        "next": upcoming and {"date": upcoming.day.isoformat(), "slot": upcoming.time,
                              "kind": upcoming.kind},
        **flags,
        "warnings": warnings + values.problems,
    }
