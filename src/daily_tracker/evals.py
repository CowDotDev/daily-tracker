"""`dt eval`: the flows on made-up notes, against the real model (plan §18).

Every case gets its own throwaway vault, config and state, so your notes, settings
and ledger are never read or written. What code does is checked exactly; what the
model writes is checked by property.
"""

from __future__ import annotations

import contextlib
import dataclasses
import datetime as dt
import os
import re
import tempfile
from pathlib import Path

from . import device_config, init_vault, ledger, markdown, resources, settings, yamlio
from .clock import FixedClock
from .ctx import Ctx, Vault, device_from
from .errors import DtError

FLOWS = ("plan",)
TODAY = dt.date(2026, 3, 9)
_WORDS = 220  # in what the model wrote, headings aside
_REFERENCE = re.compile(r"\b[A-Z]{2,}-\d+\b|(?<![\w&])#\d+\b")
_FOLDERS = ("DT_CONFIG_DIR", "DT_STATE_DIR", "DT_LOG_DIR", "DT_DATA_DIR")


def cases(flow: str) -> list[dict]:
    if flow not in FLOWS:
        raise DtError("unknown_flow", f"there is an eval for: {', '.join(FLOWS)}")
    path = resources.folder("evals") / f"{flow}.yaml"
    return yamlio.plain(yamlio.load(path.read_text(encoding="utf-8")))


@contextlib.contextmanager
def _apart(folder: Path):
    """Point dt's own folders into `folder` for as long as a case runs."""
    before = {name: os.environ.get(name) for name in (*_FOLDERS, "DT_VAULT")}
    try:
        os.environ.pop("DT_VAULT", None)
        for name in _FOLDERS:
            os.environ[name] = str(folder / name.lower())
        yield
    finally:
        for name, value in before.items():
            os.environ.pop(name, None)
            if value is not None:
                os.environ[name] = value


def _note(sections: dict[str, str], kind: str, day: str, eol: str) -> str:
    body = "".join(f"## {name}\n{text.rstrip()}\n\n" for name, text in sections.items())
    return f"---\ntype: {kind}\ndate: {day}\n---\n{body}".replace("\n", eol)


def _vault(folder: Path, case: dict, copilot: str | None) -> Ctx:
    root = folder / "vault"
    root.mkdir()
    with device_config.editing() as config:
        settings.change(config["settings"], "device", "backup.mode", "none")
        if copilot:
            settings.change(config["settings"], "device", "copilot.path", copilot)
    made = init_vault.init(str(root))
    eol = "\r\n" if case.get("crlf") else "\n"
    for day, sections in case.get("daily", {}).items():
        path = root / "Daily" / day[:4] / f"{day}.md"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(_note(sections, "daily", day, eol).encode("utf-8"))
    for name, sections in case.get("meetings", {}).items():
        path = root / "Meetings" / name[:4] / f"{name}.md"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(_note(sections, "meeting", name[:10], eol).encode("utf-8"))
    config = device_config.load()
    ctx = Ctx(Vault(root, made["vault_id"], made["name"]), device_from(config), FixedClock(
        dt.datetime.now(dt.timezone.utc)))
    today = dt.date.fromisoformat(case.get("today", TODAY.isoformat()))
    return dataclasses.replace(ctx, clock=FixedClock(ctx.calendar().at(today, "09:00")))


def problems(case: dict, briefing: str, standup: str) -> list[str]:
    """What is wrong with a written briefing and standup, for one case."""
    from .flows import plan

    lines = briefing.split("\n")
    heads = lines[lines.index("### Heads-up") + 1:] if "### Heads-up" in lines else []
    heads = heads[:next((i for i, line in enumerate(heads) if line.startswith("#")), len(heads))]
    parts = plan.parse(standup)
    said = [*heads, *(line for name in plan.PARTS for line in parts.get(name, []))]
    own = "\n".join(said).casefold()
    everything = f"{briefing}\n{standup}".casefold()
    given = yamlio.dump({k: case.get(k, {}) for k in ("daily", "meetings")})

    def says(text: str, choices: str) -> bool:
        return any(choice.casefold() in text for choice in choices.split("|"))

    found = [f"standup has nothing under {name.title()}" for name in plan.PARTS
             if not parts.get(name)]
    found += [f"not listed word for word: {item}" for item in case.get("listed", ())
              if not any(line == f"- {item}" or line.startswith(f"- {item} (") for line in lines)]
    found += [f"should not be there: {item}" for item in case.get("unlisted", ())
              if item.casefold() in everything]
    found += [f"does not mention: {item}" for item in case.get("mentions", ())
              if not says(own, item)]
    found += [f"must not say: {item}" for item in case.get("never", ())
              if item.casefold() in own]
    blockers = "\n".join(parts.get("blockers", [])).casefold()
    if "blocked" in case and not says(blockers, case["blocked"]):
        found.append(f"blocker missing: {case['blocked']}")
    if case.get("unblocked") and not blockers.startswith("- none"):
        found.append(f"made up a blocker: {blockers}")
    found += [f"made up {item}" for item in sorted(set(_REFERENCE.findall("\n".join(said))))
              if item not in given]
    words = len(own.split())
    if words > _WORDS:
        found.append(f"too long: {words} words")
    return found


def _run_case(ctx: Ctx, case: dict) -> dict:
    from . import flows
    from .flows import plan

    day = ctx.calendar().today()
    result = flows.execute(ctx, "plan", day)
    if result["status"] != "ran":
        if result.get("class") == "account" or result["status"] == "unavailable":
            raise DtError("cannot_eval", result["message"])  # every case would say the same
        return {"problems": [f"{result['status']}: {result.get('message')}"]}
    found = problems(case, plan.briefing(ctx, day), plan.standup(ctx, day)[1])
    flagged = markdown.read_frontmatter(
        (ctx.vault.root / result["path"]).read_text(encoding="utf-8")).get("plan_done")
    if flagged is not True:
        found.append("plan_done is not set")
    return {"problems": found}


def run(flow: str = "plan", *, only: str | None = None, copilot: str | None = None,
        parent: Path | None = None) -> dict:
    """Run a flow's cases. `copilot` is the configured program, if it is not on PATH."""
    chosen = [case for case in cases(flow) if only in (None, case["name"])]
    if not chosen:
        raise DtError("no_such_case", f"no case called {only!r}")
    results, usd, calls, sent, answered = [], 0.0, 0, 0, 0
    for case in chosen:
        with tempfile.TemporaryDirectory(dir=parent, ignore_cleanup_errors=True) as folder, \
                _apart(Path(folder)):
            ctx = _vault(Path(folder), case, copilot)
            outcome = _run_case(ctx, case)
            month = f"{ctx.calendar().today():%Y-%m}"
            records = [r for r in ledger.read(ctx, "costs", month)[0] if r.get("kind") == "tracker"]
        if "calls" in case and len(records) != case["calls"]:
            outcome["problems"].append(f"made {len(records)} calls, not {case['calls']}")
        calls += len(records)
        usd += sum(r.get("est_usd") or 0 for r in records)
        sent += sum(r.get(key, 0) for r in records
                    for key in ("input_tokens", "cached_tokens", "cache_write_tokens"))
        answered += sum(r.get("output_tokens", 0) for r in records)
        results.append({"name": case["name"], "passed": not outcome["problems"], **outcome,
                        "calls": len(records)})
    passed = sum(r["passed"] for r in results)
    return {"flow": flow, "passed": passed, "total": len(results), "cases": results,
            "calls": calls, "input_tokens": sent, "output_tokens": answered,
            "usd": round(usd, 6)}
