"""Check what the model answered, and decide what to do when it is wrong (plan §8.4).

One repair retry on the same model. A pricier model runs only if you asked for it
(`--model`) or turned `llm.escalation: auto_once` on, and then only under the cap.
A step that passed is kept, so a rerun redoes only what failed and what follows.
"""

from __future__ import annotations

import datetime as dt
import json
import re
from collections.abc import Callable
from dataclasses import dataclass

from .. import costs, redact
from ..ctx import Ctx
from ..platform import fs
from . import CopilotError, complete, model_for

_KEEP_DAYS = 14
_RAW_EXCERPT = 4000


@dataclass(frozen=True)
class Answer:
    text: str
    data: dict | None = None  # the parsed object, for a step with a schema


@dataclass(frozen=True)
class Check:
    name: str  # as the issue shows it
    passes: Callable[[Answer], bool]


@dataclass(frozen=True)
class Step:
    name: str  # the cost category, and the key in llm.flow_models
    prompt: str
    checks: tuple[Check, ...] = ()
    schema: dict | None = None
    max_words: int = 600


class StepFailed(Exception):
    def __init__(self, step: str, klass: str, code: str, message: str, *, model: str,
                 attempts: int, usd: float, input_tokens: int,
                 checks: list[tuple[str, bool]] = (), raw: str = "", prompt: str = ""):
        super().__init__(message)
        self.step, self.klass, self.code, self.message = step, klass, code, message
        self.model, self.attempts, self.usd = model, attempts, usd
        self.input_tokens, self.checks = input_tokens, list(checks)
        self.raw, self.prompt = raw, prompt


def heading(title: str, field: str | None = None) -> Check:
    """A heading with this title is in the answer, or in one field of its object."""
    pattern = re.compile(rf"^#{{1,6}}[ \t]+{re.escape(title)}\b", re.IGNORECASE | re.MULTILINE)

    def passes(answer: Answer) -> bool:
        text = answer.text if field is None else (answer.data or {}).get(field, "")
        return isinstance(text, str) and bool(pattern.search(text))

    return Check(f"“{title}” heading present", passes)


def parse_json(text: str) -> dict | None:
    """The one object in the answer, with or without a code fence around it."""
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end < start:
        return None
    try:
        data = json.loads(text[start:end + 1])
    except ValueError:
        return None
    return data if isinstance(data, dict) else None


def evaluate(step: Step, text: str) -> tuple[Answer, list[tuple[str, bool]]]:
    """The answer and every check with whether it passed."""
    results = [("Not empty", bool(text.strip()))]
    data = None
    if step.schema is not None:
        import jsonschema

        data = parse_json(text)
        results.append(("Answers in the format asked for", data is not None
                        and jsonschema.Draft202012Validator(step.schema).is_valid(data)))
    answer = Answer(text, data)
    results.append(("Under the word limit", len(text.split()) <= step.max_words))
    results.append(("No redaction mark in the answer", redact.MARK not in text))
    for check in step.checks:
        try:
            passed = bool(check.passes(answer))
        except Exception:  # an answer of the wrong shape must fail, not crash
            passed = False
        results.append((check.name, passed))
    return answer, results


def _failed(results: list[tuple[str, bool]]) -> list[str]:
    return [name for name, passed in results if not passed]


def _repair_prompt(prompt: str, failed: list[str]) -> str:
    return (f"{prompt}\n\nYour previous answer was not accepted. It failed these checks: "
            f"{'; '.join(failed)}. Answer again in full, fixing them. Return only the answer.")


# --- kept results ------------------------------------------------------------------


def _digest(step: Step) -> str:
    return fs.digest(json.dumps([step.prompt, step.schema], sort_keys=True).encode("utf-8"))


def _checkpoint(ctx: Ctx, step: Step, day: dt.date):
    return ctx.state_dir / "checkpoints" / f"{day.isoformat()}-{step.name}.json"


def kept(ctx: Ctx, step: Step, day: dt.date) -> Answer | None:
    try:
        saved = json.loads(_checkpoint(ctx, step, day).read_text(encoding="utf-8"))
        if saved["hash"] != _digest(step):
            return None
        return Answer(saved["text"], saved["data"])
    except (OSError, ValueError, KeyError, TypeError):
        return None


def _keep(ctx: Ctx, step: Step, day: dt.date, answer: Answer) -> None:
    path = _checkpoint(ctx, step, day)
    saved = {"hash": _digest(step), "text": answer.text, "data": answer.data}
    fs.atomic_write(path, json.dumps(saved).encode("utf-8"))
    oldest = (ctx.calendar().today() - dt.timedelta(days=_KEEP_DAYS)).isoformat()
    for old in path.parent.glob("*.json"):
        if old.name[:10] < oldest and old != path:
            old.unlink(missing_ok=True)


def forget(ctx: Ctx, day: dt.date, steps: tuple[str, ...] = ()) -> None:
    """Drop a day's kept results, of these steps or of all: they are to be asked for again."""
    for path in (ctx.state_dir / "checkpoints").glob(f"{day.isoformat()}-*.json"):
        if not steps or path.stem[11:] in steps:
            path.unlink(missing_ok=True)


# --- running a step -----------------------------------------------------------------


def run(ctx: Ctx, step: Step, *, day: dt.date, model: str | None = None,
        attempt: str = "first", issue_id: str | None = None,
        default: bool = False) -> Answer:
    """Run one step, or raise `StepFailed`. A kept result is returned as it is."""
    saved = kept(ctx, step, day)
    if saved is not None:
        return saved
    values = ctx.settings()
    approved = values["llm.model"] if default else model_for(values, step.name)
    spent, calls, size = 0.0, 0, costs.tokens(step.prompt)

    def ask(chosen: str, prompt: str, label: str):
        nonlocal spent, calls
        calls += 1
        try:
            done = complete(ctx, prompt, category=step.name, model=chosen, attempt=label,
                            issue_id=issue_id)
        except CopilotError as error:
            raise StepFailed(step.name, error.klass, error.code, error.message, model=chosen,
                             attempts=calls, usd=spent + (error.usd or 0), input_tokens=size,
                             prompt=step.prompt) from None
        spent += done.usd or 0
        return evaluate(step, done.text)

    chosen = model or approved
    pricier = chosen != approved
    answer, results = ask(chosen, step.prompt, "escalated" if pricier else attempt)
    if _failed(results):
        answer, results = ask(chosen, _repair_prompt(step.prompt, _failed(results)),
                              "escalated" if pricier else "repair")
    used = chosen
    escalate = values["llm.escalation_model"]
    if (_failed(results) and model is None and values["llm.escalation"] == "auto_once"
            and escalate != approved
            and costs.spent(ctx)["escalated_today"] < values["llm.escalation_daily_cap_usd"]):
        used = escalate
        answer, results = ask(escalate, step.prompt, "escalated")
    if _failed(results):
        missing = "; ".join(_failed(results))
        raise StepFailed(step.name, "quality", "checks_failed",
                         f"The answer failed its checks ({missing}) after a repair retry "
                         f"({costs.label(used)}).",
                         model=used, attempts=calls, usd=spent, input_tokens=size,
                         checks=results, raw=answer.text[:_RAW_EXCERPT], prompt=step.prompt)
    _keep(ctx, step, day, answer)
    return answer
