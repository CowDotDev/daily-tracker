"""`dt plan`, `dt wrap`, `dt week`, `dt standup`, `dt llm …`, `dt cost` and `dt issues …` (plan §6.1, §8, §9).

`cli.py` registers them.
"""

from __future__ import annotations

import datetime as dt
import json
import re
import sys
from typing import Annotated, Optional

import typer

from .errors import DtError

Json = Annotated[bool, typer.Option("--json", help="Print one JSON object.")]
Model = Annotated[Optional[str], typer.Option(
    "--model", help="Use this model once. A pricier one costs more.")]


def usd(value: float) -> str:
    return f"${value:.4f}"


def install_hint() -> str:
    from .platform import system

    return {"macos": "brew install copilot-cli",
            "windows": "winget install GitHub.Copilot"}.get(system.os_name(),
                                                            "npm install -g @github/copilot")


def _status_lines(data: dict) -> list[str]:
    if not data["installed"]:
        return [f"Copilot CLI: not installed ({data['install_hint']})"]
    words = {None: "not checked (dt llm test)", True: "yes", False: "no"}
    spent = data["spent"]
    return [f"Copilot CLI: {data['version'] or 'unknown version'} at {data['path']}",
            f"signed in: {words[data['signed_in']]}",
            f"{data['model_label']} available: {words[data['model_available']]}",
            f"spent today {usd(spent['today'])}, this week {usd(spent['week'])}"]


def _day(text: str | None, today: dt.date, option: str = "--day") -> dt.date:
    if text in (None, "today"):
        return today
    if text == "yesterday":
        return today - dt.timedelta(days=1)
    try:
        return dt.date.fromisoformat(text)
    except ValueError:
        raise DtError("bad_date", f"{option} is YYYY-MM-DD, today or yesterday") from None


def _week(text: str, today: dt.date) -> tuple[dt.date, dt.date]:
    monday = today - dt.timedelta(days=today.weekday())
    if text == "last":
        monday -= dt.timedelta(days=7)
    elif text != "this":
        found = re.fullmatch(r"(\d{4})-W(\d{1,2})", text)
        try:
            monday = dt.date.fromisocalendar(int(found[1]), int(found[2]), 1)
        except (TypeError, ValueError):
            raise DtError("bad_date", "--week is YYYY-Www, this or last") from None
    return monday, monday + dt.timedelta(days=6)


def _cost_lines(data: dict) -> list[str]:
    span = data["from"] if data["from"] == data["to"] else f"{data['from']} to {data['to']}"
    calls = lambda n: f"{n} call" + ("" if n == 1 else "s")  # noqa: E731
    lines = [f"{span}: {usd(data['usd'])} ({calls(data['calls'])})"]
    for title, groups in (("by category", data["by_category"]), ("by device", data["by_device"])):
        if groups:
            lines.append(title)
            lines += [f"  {group.get('name', key):16} {calls(group['calls']):9} {usd(group['usd'])}"
                      for key, group in groups.items()]
    if data["agents"]:
        lines.append("your agents (list prices, not part of the total)")
        lines += [_agent_line(key, group) for key, group in data["agents"].items()]
    if data["extra"]:
        lines.append("of which")
        lines += [f"  {x['attempt']}: {calls(x['calls'])} · {x['model']} · {usd(x['usd'])}"
                  for x in data["extra"]]
    if data["unpriced"]:
        lines.append(f"{data['unpriced']} call(s) on a model with no known price")
    if data["unreadable"]:
        lines.append(f"warning: {data['unreadable']} unreadable ledger line(s)")
    return lines


def short_count(value: int) -> str:
    if value < 1000:
        return str(value)
    return f"{value / 1000:.1f}k" if value < 1_000_000 else f"{value / 1_000_000:.1f}M"


def _agent_line(name: str, total: dict) -> str:
    tokens = sum(total[key] for key in
                 ("input_tokens", "cached_tokens", "cache_write_tokens", "output_tokens"))
    sessions = total["sessions"]
    said = f"  {name:16} {sessions} session{'s' * (sessions != 1)}"
    if not tokens:
        return f"{said}, usage not recorded"
    said += f", {short_count(tokens)} tokens, {usd(total['usd'])}"
    if total["unpriced_tokens"]:
        said += f" ({short_count(total['unpriced_tokens'])} tokens with no known price)"
    return said


def _estimates(issue, values) -> dict:
    """What a retry would cost, on the usual model and on the escalation model."""
    from . import costs, llm

    normal = llm.model_for(values, issue.step)
    offer = issue.klass == "quality" and values["llm.escalation"] != "never"
    pricier = values["llm.escalation_model"]
    return {name: None if model is None else
            {"model": model, "label": costs.label(model), "usd": costs.estimate(model, issue.input)}
            for name, model in (("retry", normal),
                                ("escalate", pricier if offer and pricier != normal else None))}


def _issue_line(issue) -> str:
    return f"{issue.id}  {issue.flow} · {issue.klass}  {issue.message}"


_PLAN_QUESTION = "What's the plan today? (; between items, Enter to skip)"
_NOT_WRITTEN = ("issue", "retry_later", "unavailable", "failed")
_WRAP_QUESTION = "Anything else from today? (Enter to skip)"


def _wrap_lines(data: dict, body: str) -> list[str]:
    said = {"ran": f"Wrap-up written: {data['path']}",
            "skipped": "Already written. `dt wrap --refresh` writes it again.",
            "retry_later": f"{data.get('message')}. dt tries again by itself.",
            "issue": f"The wrap-up needs attention: {data.get('message')}"}
    lines = [said.get(data["status"]) or data.get("message") or data["status"]]
    if data["status"] == "ran":
        if body:
            lines += ["", body, ""]
        lines.append(f"{data['sessions']} agent sessions · cost {usd(data['usd'])}")
        weekly = data.get("weekly")
        if weekly:
            lines += _week_lines(weekly)
    return lines + [f"warning: {w}" for w in data.get("warnings", ())]


def _week_lines(data: dict) -> list[str]:
    said = {"ran": f"Weekly rollup written: {data.get('path')}",
            "skipped": "Already written. `dt week --refresh` writes it again.",
            "retry_later": f"{data.get('message')}. dt tries again by itself.",
            "issue": f"The weekly rollup needs attention: {data.get('message')}"}
    lines = [said.get(data["status"]) or data.get("message") or data["status"]]
    if data["status"] == "ran" and data.get("partial"):
        lines.append("The week is not over: it is written again when it is.")
    return lines


def _week_of(response, *, week: str | None, date: str | None, options,
             dismiss: bool = False) -> None:
    from . import costs, flows
    from .flows import weekly

    ctx = response.open()
    today = ctx.calendar().today()
    if week and date:
        raise DtError("bad_option", "choose --week or --date")
    if week == "latest":
        day = weekly.latest(ctx)
    elif week:
        day = _week(week, today)[0]
    else:
        day = _day(date, today, "--date")
    if dismiss:
        name = weekly.dismiss_week(ctx, day)
        response.send({"status": "dismissed", "week": name},
                      [f"Dismissed: {name} is not pointed out again."])
        return
    spent = costs.spent(ctx)["today"]
    result = flows.execute(ctx, "weekly", day, options)
    anchor = weekly.anchor(ctx, day)
    data = result | {"date": anchor.isoformat(),
                     "usd": round(max(costs.spent(ctx)["today"] - spent, 0.0), 6)}
    data.setdefault("week", "{}-W{:02d}".format(*anchor.isocalendar()[:2]))
    response.send(data, _week_lines(data))
    if data["status"] in _NOT_WRITTEN:
        raise typer.Exit(1)


def _progress(event: dict) -> None:
    """One line of JSON as each part starts; the reply is the last line."""
    typer.echo(json.dumps(event))
    sys.stdout.flush()


def _wrap(response, *, date: str | None, options, headless: bool) -> None:
    """At a terminal, ask for a last entry; then write the wrap-up and back up."""
    from . import backup, capture, costs, flows, schedule
    from .capture_log import Origin
    from .flows import wrapup as evening
    from .platform import launch

    ctx = response.open()
    today = ctx.calendar().today()
    day = _day(date, today, "--date")
    if (not headless and not response.json and not options.only and day == today
            and launch.interactive() and not schedule.day_flags(ctx, day)[0]["wrapup_done"]):
        answer = typer.prompt(_WRAP_QUESTION, default="", show_default=False).strip()
        if answer:
            capture.capture_entry(ctx, "log", answer, origin=Origin("cli"))
    spent = costs.spent(ctx)["today"]
    result = flows.execute(ctx, "wrapup", day, options)
    data = result | {"date": day.isoformat(),
                     "usd": round(max(costs.spent(ctx)["today"] - spent, 0.0), 6)}
    data.setdefault("path", evening.tagging.daily_path(ctx, day))
    data.setdefault("sessions", 0)
    if data["status"] == "ran" and not options.only and ctx.settings()["backup.mode"] != "none":
        try:
            backup.run(ctx)
        except (DtError, OSError) as error:
            data["warnings"] = [*data.get("warnings", []), f"not backed up: {error}"]
    response.send(data, _wrap_lines(data, evening.written(ctx, day)))
    if data["status"] in _NOT_WRITTEN:
        raise typer.Exit(1)


def _plan_lines(data: dict, briefing: str, standup: str) -> list[str]:
    said = {"ran": f"Briefing written: {data['path']}",
            "skipped": "Already written. `dt plan --refresh` writes it again.",
            "retry_later": f"{data.get('message')}. dt tries again by itself.",
            "issue": f"The briefing needs attention: {data.get('message')}"}
    lines = [said.get(data["status"]) or data.get("message") or data["status"]]
    if data["status"] == "ran":
        lines += ["", briefing, "", "## Standup", standup]
    return lines


def _plan(response, *, date: str | None, options, headless: bool) -> None:
    """Write the briefing and standup, then ask for the plan at a terminal."""
    from . import capture, flows, schedule
    from .capture_log import Origin
    from .flows import plan as morning
    from .platform import launch

    ctx = response.open()
    today = ctx.calendar().today()
    day = _day(date, today, "--date")
    result = flows.execute(ctx, "plan", day, options)
    path, body, parts = morning.standup(ctx, day)
    data = result | {"date": day.isoformat(), "path": path, "standup": parts}
    response.send(data, _plan_lines(data, morning.briefing(ctx, day), body))
    if (not headless and not response.json and day == today and launch.interactive()
            and not schedule.planned(ctx, day)):
        answer = typer.prompt(_PLAN_QUESTION, default="", show_default=False)
        if capture.plan_items(answer):
            _, count = capture.capture_plan(ctx, answer, origin=Origin("cli"))
            typer.echo(f"Saved to Plan, and {count} todo{'s' * (count > 1)}")
    if result["status"] in _NOT_WRITTEN:
        raise typer.Exit(1)


def register(app: typer.Typer, responding) -> None:
    llm_app = typer.Typer(no_args_is_help=True, help="GitHub Copilot, which writes summaries.")
    issues_app = typer.Typer(help="Summaries that need attention.")
    app.add_typer(llm_app, name="llm")
    app.add_typer(issues_app, name="issues")

    @app.command("plan")
    def plan(
        date: Annotated[Optional[str], typer.Option(help="YYYY-MM-DD, today or yesterday.")] = None,
        refresh: Annotated[bool, typer.Option("--refresh", help="Write it again.")] = False,
        fresh: Annotated[bool, typer.Option("--fresh", help="Ignore kept results.")] = False,
        model: Model = None,
        headless: Annotated[bool, typer.Option("--headless", help="Ask nothing.")] = False,
        if_not_done: Annotated[bool, typer.Option(
            "--if-not-done", help="Nothing to do if the day is already written.")] = False,
        answer: Annotated[bool, typer.Option(
            "--answer", help="Only save your plan, read from stdin. No model.")] = False,
        via: Annotated[str, typer.Option(
            "--via", envvar="DT_VIA", help="Who is answering: cli, prompt or app.")] = "cli",
        as_json: Json = False,
    ) -> None:
        """Write today's briefing and standup, then ask for your plan."""
        from . import capture, flows
        from .capture_log import Origin

        with responding(as_json) as response:
            if answer:
                if refresh or fresh or model or if_not_done or date:
                    raise DtError("bad_option", "--answer only saves today's plan")
                text = sys.stdin.buffer.read(capture.MAX_INPUT * 4 + 1).decode("utf-8-sig",
                                                                               "replace")
                ctx = response.open()
                saved, count = capture.capture_plan(ctx, text, origin=Origin(via))
                said = (f"Queued: written after you update ({saved.queued} waiting)"
                        if saved.queued else
                        f"Saved to Plan, and {count} todo{'s' * (count > 1)}")
                response.send(saved.as_json() | {"todos": count},
                              [said, *(f"warning: {w}" for w in saved.warnings)])
                return
            options = flows.Options(model=model, regenerate=refresh, fresh=fresh,
                                    if_not_done=if_not_done)
            _plan(response, date=date, options=options, headless=headless)

    @app.command("wrap")
    def wrap(
        date: Annotated[Optional[str], typer.Option(help="YYYY-MM-DD, today or yesterday.")] = None,
        refresh: Annotated[bool, typer.Option("--refresh", help="Write it again.")] = False,
        fresh: Annotated[bool, typer.Option("--fresh", help="Ignore kept results.")] = False,
        model: Model = None,
        only: Annotated[Optional[str], typer.Option(
            "--only", help="chat_summary: write just the Agent Chat Summary again.")] = None,
        headless: Annotated[bool, typer.Option("--headless", help="Ask nothing.")] = False,
        if_not_done: Annotated[bool, typer.Option(
            "--if-not-done", help="Nothing to do if the day is already written.")] = False,
        progress: Annotated[bool, typer.Option(
            "--progress", help="Say what is being done, one JSON line each.")] = False,
        as_json: Json = False,
    ) -> None:
        """Write today's wrap-up: agent summary, wrap-up, tags and cost."""
        from . import flows

        with responding(as_json) as response:
            if only not in (None, "chat_summary"):
                raise DtError("bad_option", "--only takes chat_summary")
            if only and if_not_done:
                raise DtError("bad_option", "--only writes a section again; drop --if-not-done")
            options = flows.Options(
                model=model, regenerate=refresh or bool(only), fresh=fresh,
                if_not_done=if_not_done, only=only,
                progress=_progress if progress else None)
            _wrap(response, date=date, options=options, headless=headless)

    @app.command("week")
    def week(
        week: Annotated[Optional[str], typer.Option(
            "--week", help="YYYY-Www, this, last or latest (the newest one written).")] = None,
        date: Annotated[Optional[str], typer.Option(
            help="The week of this day: YYYY-MM-DD, today or yesterday.")] = None,
        refresh: Annotated[bool, typer.Option("--refresh", help="Write it again.")] = False,
        fresh: Annotated[bool, typer.Option("--fresh", help="Ignore kept results.")] = False,
        model: Model = None,
        headless: Annotated[bool, typer.Option("--headless", help="Ask nothing.")] = False,
        if_not_done: Annotated[bool, typer.Option(
            "--if-not-done", help="Nothing to do if the week is already written.")] = False,
        dismiss: Annotated[bool, typer.Option(
            "--dismiss", help="Write nothing: stop saying this week has no rollup.")] = False,
        as_json: Json = False,
    ) -> None:
        """Write the weekly rollup: this week's unless you say otherwise."""
        from . import flows

        with responding(as_json) as response:
            if dismiss and (refresh or fresh or model or not week):
                raise DtError("bad_option", "--dismiss takes --week and nothing to write with")
            options = flows.Options(model=model, regenerate=refresh, fresh=fresh,
                                    if_not_done=if_not_done)
            _week_of(response, week=week, date=date, options=options, dismiss=dismiss)

    @app.command("standup")
    def standup(
        date: Annotated[Optional[str], typer.Option(help="YYYY-MM-DD, today or yesterday.")] = None,
        as_json: Json = False,
    ) -> None:
        """Print the standup `dt plan` wrote."""
        from .flows import plan as morning

        with responding(as_json) as response:
            ctx = response.open()
            day = _day(date, ctx.calendar().today(), "--date")
            path, body, parts = morning.standup(ctx, day)
            if parts is None:
                raise DtError("no_standup", f"no standup for {day.isoformat()}; run `dt plan`")
            response.send({"date": day.isoformat(), "path": path, "standup": parts, "text": body},
                          [body])

    @app.command("eval")
    def evaluate(
        flow: Annotated[str, typer.Argument(help="plan, chat_summary, wrapup, weekly or ask.")] = "plan",
        case: Annotated[Optional[str], typer.Option("--case", help="Only this one.")] = None,
        as_json: Json = False,
    ) -> None:
        """Check the summaries and answers on made-up notes, with real calls. Costs a little."""
        from . import device_config, evals

        with responding(as_json) as response:
            config = device_config.load()
            data = evals.run(flow, only=case,
                             copilot=config and config["settings"].get("copilot.path"))
            lines = []
            for found in data["cases"]:
                lines.append(f"{'ok  ' if found['passed'] else 'FAIL'} {found['name']}")
                lines += [f"       {problem}" for problem in found["problems"]]
            lines.append(f"{data['passed']}/{data['total']} passed · {data['calls']} calls · "
                         f"{data['input_tokens']} tokens in, {data['output_tokens']} out · "
                         f"{usd(data['usd'])}")
            response.send(data, lines)
        if data["passed"] < data["total"]:
            raise typer.Exit(1)

    @llm_app.command("status")
    def status(as_json: Json = False) -> None:
        """Whether Copilot is installed, and what the last call showed. Costs nothing."""
        from . import llm

        with responding(as_json) as response:
            data = llm.status(response.open()) | {"install_hint": install_hint()}
            response.send(data, _status_lines(data))

    @llm_app.command("test")
    def test(as_json: Json = False) -> None:
        """One tiny real call on your model."""
        from . import llm

        with responding(as_json) as response:
            data = llm.test(response.open()) | {"install_hint": install_hint()}
            said = (f"Answered in {data['seconds']} s · {usd(data['usd'] or 0)}" if data["passed"]
                    else data["error"]["message"])
            response.send(data, [*_status_lines(data), said])
        if not data["passed"]:
            raise typer.Exit(1)

    @app.command("cost")
    def cost(
        day: Annotated[Optional[str], typer.Option(help="YYYY-MM-DD, today or yesterday.")] = None,
        week: Annotated[Optional[str], typer.Option(help="YYYY-Www, this or last.")] = None,
        device: Annotated[str, typer.Option(help="all, or a device id.")] = "all",
        as_json: Json = False,
    ) -> None:
        """What the model calls cost, over all devices. Today unless you say otherwise."""
        from . import costs

        with responding(as_json) as response:
            if day and week:
                raise DtError("bad_option", "choose --day or --week")
            ctx = response.open()
            today = ctx.calendar().today()
            first, last = _week(week, today) if week else (_day(day, today),) * 2
            data = costs.report(ctx, first, last, device)
            response.send(data, _cost_lines(data))

    @issues_app.callback(invoke_without_command=True)
    def listing(context: typer.Context, as_json: Json = False) -> None:
        """Open issues in this vault."""
        if context.invoked_subcommand:
            return
        from . import issues

        with responding(as_json) as response:
            found = issues.scan(response.open())
            response.send({"issues": [i.as_json() for i in found]},
                          [_issue_line(i) for i in found] or ["Nothing needs attention."])

    @issues_app.command("show")
    def show(issue_id: str, as_json: Json = False) -> None:
        """What failed. The details are on the device that ran it."""
        from . import costs, discovery, issues

        with responding(as_json) as response:
            ctx = response.open()
            issue = issues.get(ctx, issue_id)
            names = {d["device_id"]: d.get("name")
                     for d in discovery.list_devices(ctx.vault.root)}
            details = issues.details(ctx, issue.id)
            estimates = _estimates(issue, ctx.settings())
            data = {"issue": issue.as_json(), "details": details,
                    # What the attempts ran on, which a changed setting does not rewrite.
                    "model_label": costs.label(issue.model),
                    # **Always use …** is already chosen for this step.
                    "always": ctx.settings()["llm.flow_models"].get(issue.step)
                    == ctx.settings()["llm.escalation_model"],
                    "device_name": names.get(issue.device) or issue.device,
                    "estimates": estimates}
            lines = [_issue_line(issue), f"note: {issue.path}",
                     f"attempts: {issue.attempts} ({issue.model}), cost so far {usd(issue.cost)}"]
            if details:
                lines += [f"  {'ok  ' if passed else 'fail'} {name}"
                          for name, passed in details["checks"]]
                if details["answer"]:
                    lines += ["answer begins:", details["answer"][:500]]
            else:
                lines.append(f"details are on {data['device_name']}")
            for key, words in (("retry", "retry"), ("escalate", "retry with --model")):
                found = estimates[key]
                if found and found["usd"] is not None:
                    lines.append(f"{words} {found['model']}: about {usd(found['usd'])}")
            response.send(data, lines)

    @issues_app.command("retry")
    def retry(issue_id: str, model: Model = None, as_json: Json = False) -> None:
        """Run the failed step and what follows it again."""
        from . import costs, flows, issues

        with responding(as_json) as response:
            ctx = response.open()
            issue = issues.get(ctx, issue_id)
            spent = costs.spent(ctx)["today"]
            result = flows.execute(
                ctx, issue.flow, dt.date.fromisoformat(issue.date),
                flows.Options(model=model, issue_id=issue.id, step=issue.step))
            if result["status"] != "ran":
                raise DtError("still_failing", result["message"])
            result["usd"] = round(max(costs.spent(ctx)["today"] - spent, 0.0), 6)
            response.send(result, [f"Done: {result['path']}"])

    @issues_app.command("dismiss")
    def dismiss(issue_id: str, as_json: Json = False) -> None:
        """Remove the placeholder and write the section yourself."""
        from . import flows

        with responding(as_json) as response:
            issue = flows.dismiss(response.open(), issue_id)
            response.send({"issue": issue.as_json()}, [f"Dismissed: {issue.path}"])
