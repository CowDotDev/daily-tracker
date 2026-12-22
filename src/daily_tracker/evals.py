"""`dt eval`: the flows on made-up notes and sessions, against the real model (plan §18).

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

FLOWS = ("plan", "chat_summary", "wrapup")
TODAY = dt.date(2026, 3, 9)
_WORDS = 220  # in what the model wrote, headings aside
_POINTS, _POINT_WORDS = 5, 22  # under each wrap-up heading
_VOCABULARY = ("auth", "flaky-tests", "ci", "release", "performance", "oncall")
_PRECISION, _WRONG_PER_10, _FOUND = 0.8, 1.0, 0.5  # the tagging targets (plan §18)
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


def _says(text: str, choices: str) -> bool:
    return any(choice.casefold() in text for choice in choices.split("|"))


def summary_problems(case: dict, section: str) -> list[str]:
    """What is wrong with a written Agent Chat Summary, for one case."""
    text = section.casefold()
    opens = "\n".join(line for line in text.split("\n") if line.strip().startswith("- open:"))
    found = [f"session missing: {s['title']}" for s in case["sessions"]
             if s["title"].casefold() not in text]
    found += [f"does not mention: {item}" for item in case.get("mentions", ())
              if not _says(text, item)]
    found += [f"must not say: {item}" for item in case.get("never", ()) if item.casefold() in text]
    if "opens" in case and not _says(opens, case["opens"]):
        found.append(f"nothing left open about: {case['opens']}")
    given = yamlio.dump(case["sessions"])
    found += [f"made up {item}" for item in sorted(set(_REFERENCE.findall(section)))
              if item not in given]
    words = len(section.split())
    most = _WORDS + 50 * len(case["sessions"])
    if words > most:
        found.append(f"too long: {words} words")
    return found


def _summary_case(ctx: Ctx, case: dict) -> dict:
    from . import flows
    from .flows import chat_summary
    from .harness import collect, condense
    from .harness.adapter import Session
    from .llm import guard

    day = ctx.calendar().today()
    start = ctx.calendar().at(day, "09:00")
    names = {"codex": "Codex", "claude-code": "Claude Code", "copilot": "Copilot",
             "opencode": "OpenCode"}
    sessions = []
    for number, given in enumerate(case["sessions"]):
        session = Session(f"s{number}", given["agent"], "cli", repo=given["repo"],
                          cwd=f"/work/{given['repo']}")
        session.note_title(given["title"])
        for who, text in given["turns"]:
            role = "user" if who == "you" else "assistant"
            if role == "user":
                session.note_first(text)
            session.say(role, text, start)
        for path in given.get("files", ()):
            session.edited(path)
        for command in given.get("commands", ()):
            session.ran(command)
        session.saw(start + dt.timedelta(minutes=number * 40))
        session.saw(start + dt.timedelta(minutes=number * 40 + 25))
        sessions.append(session)
    digests, left = condense.digests(sessions, names)
    try:
        answer = flows.Session(ctx, day, flows.Options(), "first").step(
            chat_summary.step_for(digests))
    except guard.StepFailed as error:
        if error.klass == "account":
            raise DtError("cannot_eval", error.message) from None
        return {"problems": [f"failed: {error.message}"], "written": error.raw}
    found = collect.Collected(day, sessions, names=names)
    section = chat_summary.render(found, digests, answer.data, left)
    return {"problems": summary_problems(case, section), "written": section}


def wrapup_problems(case: dict, written: str) -> list[str]:
    """What is wrong with a written Wrap-Up, for one case."""
    under: dict[str, list[str]] = {}
    title = ""
    for line in written.split("\n"):
        if line.startswith("### "):
            title = line[4:]
            under[title] = []
        elif title and line.startswith("- "):
            under[title].append(line[2:])

    def said(heading: str) -> str:
        return "\n".join(under.get(heading, [])).casefold()

    text = written.casefold()
    found = [f"{heading} lacks: {item}"
             for key, heading in (("done", "Accomplishments"), ("progress", "In progress"),
                                  ("tomorrow", "Candidates for tomorrow"))
             for item in case.get(key, ()) if not _says(said(heading), item)]
    found += [f"Accomplishments claims: {item}" for item in case.get("not_done", ())
              if _says(said("Accomplishments"), item)]
    found += [f"In progress still has: {item}" for item in case.get("settled", ())
              if _says(said("In progress"), item)]
    found += [f"must not say: {item}" for item in case.get("never", ()) if item.casefold() in text]
    given = yamlio.dump({k: case.get(k, {}) for k in ("daily", "meetings", "summary")})
    found += [f"made up {item}" for item in sorted(set(_REFERENCE.findall(written)))
              if item not in given]
    for heading, points in under.items():
        if len(points) > _POINTS:
            found.append(f"{heading}: {len(points)} points")
        found += [f"{heading}: a point of {len(point.split())} words" for point in points
                  if len(point.split()) > _POINT_WORDS]
    return found


def tag_score(wanted: dict[str, list[str]], texts: dict[str, str],
              picked: dict[str, list[str]]) -> dict:
    """The topics picked for each entry against the ones that are right for it."""
    score = {"entries": len(texts), "picked": 0, "right": 0, "wanted": 0, "found": 0,
             "wrong": []}
    for ident, text in texts.items():
        right = {tag for words, tags in wanted.items() if words.casefold() in text.casefold()
                 for tag in tags}
        chosen = set(picked.get(ident, ()))
        score["picked"] += len(chosen)
        score["right"] += len(chosen & right)
        # An entry with two right topics counts as found with either of them.
        score["wanted"] += bool(right)
        score["found"] += bool(chosen & right)
        said = " ".join(text.split())[:50]
        score["wrong"] += [f"#{tag} on “{said}”" for tag in sorted(chosen - right)]
    return score


def tag_targets(scores: list[dict]) -> dict:
    total = {key: sum(score[key] for score in scores)
             for key in ("entries", "picked", "right", "wanted", "found")}
    wrong = total["picked"] - total["right"]
    total |= {"precision": round(total["right"] / total["picked"], 3) if total["picked"] else 1.0,
              "wrong_per_10": round(wrong * 10 / total["entries"], 2) if total["entries"] else 0.0,
              "recall": round(total["found"] / total["wanted"], 3) if total["wanted"] else 1.0}
    total["passed"] = (total["precision"] >= _PRECISION and total["wrong_per_10"] <= _WRONG_PER_10
                       and total["recall"] >= _FOUND)
    return total


def _wrapup_case(ctx: Ctx, case: dict) -> dict:
    """The wrap-up's one call. Agent logs are never read here."""
    from . import flows, tagging, todos
    from .flows import wrapup
    from .llm import guard

    day = ctx.calendar().today()
    rule = tagging.rules({"tags.vocabulary": case.get("vocabulary", _VOCABULARY),
                          "tags.aliases": {}, "tags.repos": {}, "tags.patterns": [],
                          "tags.keywords": {}})
    found = tagging.read_day(ctx, day)
    mine = [f"- {todo.text}" for todo in todos.scan(ctx)]
    step = wrapup.step_for(found, rule, case.get("summary", "").strip(), mine)
    try:
        data = flows.Session(ctx, day, flows.Options(), "first").step(step).data
    except guard.StepFailed as error:
        if error.klass == "account":
            raise DtError("cannot_eval", error.message) from None
        return {"problems": [f"failed: {error.message}"], "written": error.raw}
    written = wrapup.tidy(data["wrapup_md"])
    texts = {entry.id: entry.text for entry in found.entries}
    texts |= {note.id: f"{note.title}\n{note.text}" for note in found.notes}
    picked = {item["id"]: [t for t in map(rule.topic, item["tags"]) if t]
              for key in ("entry_tags", "note_tags") for item in data[key]}
    return {"problems": wrapup_problems(case, written), "written": written,
            "tags": tag_score(case.get("tags", {}), texts, picked)}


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
            outcome = {"chat_summary": _summary_case, "wrapup": _wrapup_case}.get(
                flow, _run_case)(ctx, case)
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
    extra = {}
    scores = [r["tags"] for r in results if "tags" in r]
    if scores:  # judged over all the cases, not one by one
        extra["tags"] = targets = tag_targets(scores)
        said = (f"precision {targets['precision']:.0%} (at least {_PRECISION:.0%}), "
                f"{targets['wrong_per_10']} wrong per 10 entries (at most {_WRONG_PER_10:g}), "
                f"{targets['recall']:.0%} found (at least {_FOUND:.0%})")
        wrong = [item for score in scores for item in score["wrong"]]
        results.append({"name": f"tags: {said}", "passed": targets["passed"], "calls": 0,
                        "problems": [] if targets["passed"] else wrong})
    passed = sum(r["passed"] for r in results)
    return {"flow": flow, "passed": passed, "total": len(results), "cases": results,
            "calls": calls, "input_tokens": sent, "output_tokens": answered,
            "usd": round(usd, 6), **extra}
