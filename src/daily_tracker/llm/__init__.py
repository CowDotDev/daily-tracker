"""Every model call goes through `complete()` (plan §20 rule 9).

It redacts, keeps the input under the price tier, runs Copilot in the sandbox and
writes the ledger line. Checks, retries and escalation are in `guard`.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass

from .. import costs, device_state, discovery, redact
from ..ctx import Ctx
from ..errors import DtError
from . import copilot, sandbox
from .copilot import CopilotError

TIMEOUT = 120.0
TEST_TIMEOUT = 25.0  # the app waits 30 seconds for dt
MAX_INPUT_TOKENS = 100_000  # above this Haiku 5.5 costs five times as much
_ROOM = MAX_INPUT_TOKENS - costs.OVERHEAD_TOKENS


@dataclass(frozen=True)
class Completion:
    text: str
    model: str
    usd: float | None
    input_tokens: int  # what we sent, without Copilot's own overhead


def fit(head: str, items: list[str], tail: str = "", tokens: int = _ROOM) -> str:
    """Join them, leaving out the oldest items (the first) until it fits."""
    kept = list(items)
    while True:
        text = "\n".join(part for part in (head, *kept, tail) if part)
        if costs.tokens(text) <= tokens or not kept:
            return text
        kept.pop(0)


def model_for(values, category: str) -> str:
    return values["llm.flow_models"].get(category) or values["llm.model"]


def program(ctx: Ctx) -> str | None:
    return copilot.find(ctx.settings()["copilot.path"])


def _remember(ctx: Ctx, model: str, error: CopilotError | None) -> None:
    """What the last call showed about the account, for `dt llm status` and the app."""
    default = ctx.settings()["llm.model"]
    with device_state.editing(ctx, "copilot") as state:
        if error is None:
            state["signed_in"] = True
            if model == default:
                state["model"], state["model_available"] = model, True
            state.pop("error", None)
        elif error.code == "signed_out":
            state.update(signed_in=False, model_available=None)
        elif error.code == "model_unavailable":
            state["signed_in"] = True
            if model == default:
                state["model"], state["model_available"] = model, False
        if error is not None:
            state["error"] = {"code": error.code, "message": error.message}
        state["checked_at"] = ctx.calendar().now().isoformat(timespec="seconds")


def complete(ctx: Ctx, prompt: str, *, category: str, model: str | None = None,
             attempt: str = "first", issue_id: str | None = None,
             timeout: float = TIMEOUT) -> Completion:
    """One call. Raises `CopilotError`; the caller decides what happens next."""
    marker = ctx.vault.marker()
    if marker.read_only:  # the cost could not be written down
        raise discovery.too_new(marker)
    model = model or model_for(ctx.settings(), category)
    prompt, _ = redact.redact(prompt)
    size = costs.tokens(prompt)
    if size > _ROOM:
        raise DtError("too_large", "that is too much to send to the model in one call")
    found = program(ctx)
    if found is None:
        raise CopilotError("account", "not_installed",
                           copilot.message_for("not_installed", model))
    work, home = sandbox.folders(ctx)
    sandbox.prune(home)
    sandbox.share_account(home)
    try:
        reply = copilot.call(found, prompt, model=model, work=work, home=home, timeout=timeout)
    except CopilotError as error:
        if error.usage:
            costs.record(ctx, category=category, model=model, usage=error.usage, usd=error.usd,
                         source="estimated", attempt=attempt, issue_id=issue_id)
        _remember(ctx, model, error)
        raise
    costs.record(ctx, category=category, model=model, usage=reply.usage, usd=reply.usd,
                 source=reply.source, attempt=attempt, issue_id=issue_id)
    _remember(ctx, model, None)
    return Completion(reply.text, model, reply.usd, size)


# --- status --------------------------------------------------------------------------


def status(ctx: Ctx) -> dict:
    """What is known without calling the model. Only `test` can tell who you are."""
    values = ctx.settings()
    model = values["llm.model"]
    found = program(ctx)
    state = device_state.load(ctx, "copilot")
    checked = state if found else {}
    return {
        "installed": bool(found),
        "path": found,
        "version": copilot.version(found) if found else None,
        "signed_in": checked.get("signed_in"),
        # Only an answer about the model that is set now counts.
        "model_available": checked.get("model_available") if checked.get("model") == model
                           else None,
        "model": model,
        "model_label": costs.label(model),
        "error": checked.get("error"),
        "checked_at": checked.get("checked_at"),
        "models": [{"id": key, "label": value["label"]}
                   for key, value in costs.table()["models"].items()],
        "spent": costs.spent(ctx),
    }


def test(ctx: Ctx) -> dict:
    """One tiny real call on the default model, and what came of it."""
    started = dt.datetime.now()
    answered, error, usd = False, None, None
    try:
        done = complete(ctx, "Reply with the single word OK.", category="test",
                        model=ctx.settings()["llm.model"], timeout=TEST_TIMEOUT)
        answered, usd = True, done.usd
    except CopilotError as failure:
        error = {"code": failure.code, "message": failure.message}
    seconds = round((dt.datetime.now() - started).total_seconds(), 1)
    return status(ctx) | {"passed": answered, "seconds": seconds, "usd": usd, "error": error}
