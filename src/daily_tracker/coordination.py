"""Which device runs a scheduled flow, and when (plan §9.2).

A flow runs once per vault per day, the weekly rollup once per week. Synced flags
in the note it writes say whether it has; the primary device goes first and the
others wait out a grace period. A flow you start yourself does not come through here.

A flow with an open issue is left alone until someone retries or dismisses it, on
any device. One that failed for a passing reason waits its turn (plan §8.4).

Importing `flows` registers the runners. A kind of flow that is due and has none
yet is only reported.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Callable

from . import backup, device_state, issues, registry, schedule
from .ctx import Ctx
from .errors import DtError
from .platform import fs

FLOWS = ("plan", "wrapup")
# Returns nothing when the flow ran, or a dict with a "status" that says otherwise.
Runner = Callable[[Ctx, dt.date], "dict | None"]
RUNNERS: dict[str, Runner] = {}


def is_primary(ctx: Ctx, values) -> bool:
    """With no primary set, every device counts as one."""
    return values["flows.primary_device"] in (None, "", ctx.device.device_id)


def flows_due(ctx: Ctx) -> list[dict]:
    """The flows this device should run now: scheduled ones, and retries whose time came."""
    if ctx.vault.marker().read_only:
        return []
    now = schedule.utc_now(ctx.calendar())
    waiting = {(flow, day): at for flow, day, at in issues.retries(ctx)}
    found = []
    for flow in _scheduled(ctx):
        key = (flow["kind"], dt.date.fromisoformat(flow["date"]))
        if key not in waiting and not issues.for_flow(ctx, *key):
            found.append(flow)
    for (kind, day), at in sorted(waiting.items()):
        if written(ctx, kind, day) or issues.for_flow(ctx, kind, day):
            issues.stop_retrying(ctx, kind, day)  # someone else dealt with it
        elif at <= now:
            found.append({"kind": kind, "date": day.isoformat(), "role": "retry"})
    return found


def written(ctx: Ctx, kind: str, day: dt.date) -> bool:
    """Whether a flow's note says it is written, here or on another device."""
    if kind == "weekly":
        from .flows import weekly

        return weekly.done(ctx, day)
    return schedule.day_flags(ctx, day)[0].get(f"{kind}_done", False)


def _rollup_due(ctx: Ctx, values, calendar, wrapup: dt.datetime) -> bool:
    """The week's last wrap-up writes the rollup. This catches up where none ran."""
    today = calendar.today()
    if not values["flows.weekly_rollup"] or not calendar.is_last_workday_of_week(today):
        return False
    if "weekly" not in registry.load(ctx.vault.root).note_types:
        return False
    # The wrap-up gets the grace period first; other devices wait as long again.
    waits = 1 if is_primary(ctx, values) else 2
    if schedule.utc_now(calendar) < wrapup + waits * dt.timedelta(
            minutes=values["flows.grace_minutes"]):
        return False
    return not written(ctx, "weekly", today)


def _scheduled(ctx: Ctx) -> list[dict]:
    values = ctx.settings()
    calendar = ctx.calendar()
    today = calendar.today()
    if not calendar.is_workday(today):
        return []
    flags, _ = schedule.day_flags(ctx, today)
    now = schedule.utc_now(calendar)
    primary = is_primary(ctx, values)
    grace = dt.timedelta(minutes=0 if primary else values["flows.grace_minutes"])
    at = {name: schedule.moment(calendar, today, schedule.prompt_time(values, name))
          for name in FLOWS}
    found = []
    for name in FLOWS:
        if not values[f"flows.auto_{name}"] or flags[f"{name}_done"] or now < at[name] + grace:
            continue
        if name == "wrapup" and schedule.declined(ctx, today):
            continue
        # By the end of the day a morning briefing has nothing left to say.
        if name == "plan" and at["wrapup"] > at["plan"] and now >= at["wrapup"]:
            continue
        found.append({"kind": name, "date": today.isoformat(),
                      "role": "primary" if primary else "after_grace"})
    if _rollup_due(ctx, values, calendar, at["wrapup"]):
        found.append({"kind": "weekly", "date": today.isoformat(),
                      "role": "primary" if primary else "after_grace"})
    return found


def backup_wanted(ctx: Ctx) -> bool:
    """Once a day, after the wrap-up time; a day that was missed is caught up."""
    values = ctx.settings()
    if values["backup.mode"] == "none":
        return False
    calendar = ctx.calendar()
    now = schedule.utc_now(calendar)
    wrap = schedule.prompt_time(values, "wrapup")
    boundary = schedule.moment(calendar, calendar.today(), wrap)
    if boundary > now:
        boundary = schedule.moment(calendar, calendar.today() - dt.timedelta(days=1), wrap)
    last = backup.last_success(ctx)
    return last is None or last < boundary


def run_headless(ctx: Ctx, runners: dict[str, Runner] | None = None) -> dict:
    """What the scheduler's fallback job does (plan §9.7). No prompts."""
    if runners is None:
        from . import flows  # noqa: F401  registers them

        runners = RUNNERS
    result = {"flows": [], "backup": None}
    try:
        with fs.locked(ctx.state_dir / "flows.lock", timeout=1):
            _run_flows(ctx, runners, result)
    except DtError as error:
        if error.code != "locked":
            raise
        return result | {"busy": True}
    with device_state.editing(ctx, "headless") as data:
        data["at"] = ctx.calendar().now().isoformat(timespec="seconds")
        data["flows"] = result["flows"]
        data["backup"] = result["backup"]
    return result


def _run_flows(ctx: Ctx, runners: dict[str, Runner], result: dict) -> None:
    ran = False
    for flow in flows_due(ctx):
        runner = runners.get(flow["kind"])
        if runner is None:
            result["flows"].append(flow | {"status": "not_available"})
            continue
        date = dt.date.fromisoformat(flow["date"])
        # Read again: the flow before this one, or sync, may have done it.
        if written(ctx, flow["kind"], date):
            continue
        try:
            outcome = runner(ctx, date) or {"status": "ran"}
        except (DtError, OSError) as error:
            result["flows"].append(flow | {"status": "failed", "message": str(error)})
            continue
        ran = ran or outcome["status"] == "ran"
        result["flows"].append(flow | {key: outcome[key] for key in ("status", "message")
                                       if key in outcome})
    if ran or backup_wanted(ctx):
        try:
            result["backup"] = backup.run(ctx)
        except (DtError, OSError) as error:
            code = error.code if isinstance(error, DtError) else "io_error"
            result["backup"] = {"error": {"code": code, "message": str(error)}}
