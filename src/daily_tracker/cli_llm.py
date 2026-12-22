"""`dt llm …`, `dt cost` and `dt issues …` (plan §6.1, §8). `cli.py` registers them."""

from __future__ import annotations

import datetime as dt
import re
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


def _day(text: str | None, today: dt.date) -> dt.date:
    if text in (None, "today"):
        return today
    if text == "yesterday":
        return today - dt.timedelta(days=1)
    try:
        return dt.date.fromisoformat(text)
    except ValueError:
        raise DtError("bad_date", "--day is YYYY-MM-DD, today or yesterday") from None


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
    for title, groups in (("by category", data["by_category"]), ("by device", data["by_device"]),
                          ("agents", data["agents"])):
        if groups:
            lines.append(title)
            lines += [f"  {group.get('name', key):16} {calls(group['calls']):9} {usd(group['usd'])}"
                      for key, group in groups.items()]
    if data["extra"]:
        lines.append("of which")
        lines += [f"  {x['attempt']}: {calls(x['calls'])} · {x['model']} · {usd(x['usd'])}"
                  for x in data["extra"]]
    if data["unpriced"]:
        lines.append(f"{data['unpriced']} call(s) on a model with no known price")
    if data["unreadable"]:
        lines.append(f"warning: {data['unreadable']} unreadable ledger line(s)")
    return lines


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


def register(app: typer.Typer, responding) -> None:
    llm_app = typer.Typer(no_args_is_help=True, help="GitHub Copilot, which writes summaries.")
    issues_app = typer.Typer(help="Summaries that need attention.")
    app.add_typer(llm_app, name="llm")
    app.add_typer(issues_app, name="issues")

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
        from . import discovery, issues

        with responding(as_json) as response:
            ctx = response.open()
            issue = issues.get(ctx, issue_id)
            names = {d["device_id"]: d.get("name")
                     for d in discovery.list_devices(ctx.vault.root)}
            details = issues.details(ctx, issue.id)
            estimates = _estimates(issue, ctx.settings())
            data = {"issue": issue.as_json(), "details": details,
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
        from . import flows, issues

        with responding(as_json) as response:
            ctx = response.open()
            issue = issues.get(ctx, issue_id)
            result = flows.execute(
                ctx, issue.flow, dt.date.fromisoformat(issue.date),
                flows.Options(model=model, issue_id=issue.id, step=issue.step))
            if result["status"] != "ran":
                raise DtError("still_failing", result["message"])
            response.send(result, [f"Done: {result['path']}"])

    @issues_app.command("dismiss")
    def dismiss(issue_id: str, as_json: Json = False) -> None:
        """Remove the placeholder and write the section yourself."""
        from . import flows

        with responding(as_json) as response:
            issue = flows.dismiss(response.open(), issue_id)
            response.send({"issue": issue.as_json()}, [f"Dismissed: {issue.path}"])
