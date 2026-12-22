"""`dt harness …`: the agent sources (plan §10). `cli.py` registers them."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated, Optional

import typer

from .cli_llm import Json, _day, short_count, usd


def _when(value: str | None) -> str:
    return value[:16].replace("T", " ") if value else "-"


def _test_lines(data: dict) -> list[str]:
    name, day = data["name"], data["day"]
    if data["problem"]:
        return [f"{name}: can't read these logs: {data['problem']}"]
    count = len(data["sessions"])
    said = f"{name}: {count} session{'s' * (count != 1)} on {day}"
    total = data["usage"]
    if total and total["recorded"]:
        tokens = sum(total[key] for key in ("input_tokens", "cached_tokens",
                                            "cache_write_tokens", "output_tokens"))
        said += f", {short_count(tokens)} tokens, {usd(total['usd'])} at list prices"
        if total["unpriced"]:
            said += f" (no price for {', '.join(total['unpriced'])})"
    elif count:
        said += ", usage not recorded"
    lines = [said]
    lines += [f"  {s['started'][11:16]}  {s['repo'] or '-':20}  {s['title']}"
              + (f"  ({s['surface']})" if s["surface"] else "") for s in data["sessions"]]
    if data["left_out"]:
        lines.append(f"  {data['left_out']} left out (marked private, or by your folder rules)")
    return lines


def register(app: typer.Typer, responding) -> None:
    harness_app = typer.Typer(no_args_is_help=True,
                              help="Your AI agents' session logs, for the chat summary.")
    app.add_typer(harness_app, name="harness")

    @harness_app.command("list")
    def listing(as_json: Json = False) -> None:
        """Every agent source, on or off, and where it looks."""
        from .harness import report

        with responding(as_json) as response:
            found = report.listing(response.open())
            lines = []
            for source in found:
                lines.append(f"{source['id']:14} {'on ' if source['enabled'] else 'off'}  "
                             f"{source['name']}  [{source['origin']}]")
                if source["problem"]:
                    lines.append(f"{'':20}{source['problem']}")
                lines += [f"{'':20}{path}" for path in source.get("paths", [])]
            response.send({"sources": found}, lines)

    @harness_app.command("detect")
    def detect(as_json: Json = False) -> None:
        """Which agents have sessions here, and whether their logs can be read."""
        from .harness import report

        with responding(as_json) as response:
            ctx = response.open()
            found = report.detect(ctx)
            values = ctx.settings()
            lines = []
            for source in found:
                if not source["found"]:
                    continue
                where = f" ({', '.join(source['surfaces'])})" if source["surfaces"] else ""
                lines.append(f"{source['name']}{where}: last written "
                             f"{_when(source['last_activity'])}"
                             + ("" if source["enabled"] else ", off"))
                if source["problem"]:
                    lines.append(f"  can't read these logs: {source['problem']}")
            data = {"sources": found, "include_paths": values["harness.include_paths"],
                    "exclude_paths": values["harness.exclude_paths"]}
            response.send(data, lines or ["No agent sessions found on this device."])

    @harness_app.command("test")
    def test(
        adapter: Annotated[str, typer.Argument(help="An id from `dt harness list`.")],
        day: Annotated[Optional[str], typer.Option(help="YYYY-MM-DD, today or yesterday.")] = None,
        as_json: Json = False,
    ) -> None:
        """Show what one source gives for a day. Writes nothing and calls no model."""
        from .harness import report

        with responding(as_json) as response:
            ctx = response.open()
            data = report.test(ctx, adapter, _day(day, ctx.calendar().today()))
            response.send(data, _test_lines(data))
        if data["problem"]:
            raise typer.Exit(1)

    @harness_app.command("add-spec")
    def add_spec(
        file: Annotated[Path, typer.Argument(help="A YAML spec; see docs/harness-specs.md.")],
        as_json: Json = False,
    ) -> None:
        """Read another agent's JSON or JSONL logs, without writing code."""
        from .harness import declarative, registry

        with responding(as_json) as response:
            ctx = response.open()
            taken = {s.id for s in registry.sources(ctx) if s.origin != "spec"}
            spec, target = declarative.add(file, registry.spec_dir(), taken)
            response.send({"id": spec["id"], "name": spec["name"], "file": str(target)},
                          [f"Added {spec['name']}. Kept on this device in {target}",
                           f"Try it: dt harness test {spec['id']}"])
