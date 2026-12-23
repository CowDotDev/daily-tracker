"""The only LLM backend: the GitHub Copilot CLI, run with every tool off (plan §8.1).

The prompt goes in on stdin, the answer comes out on stdout, and what it used is
read from a file Copilot writes. Failures are sorted into those that waiting can
fix (transient) and those only you can fix (account).
"""

from __future__ import annotations

import json
import os
import re
import secrets
from dataclasses import dataclass
from pathlib import Path

from .. import costs
from ..errors import DtError
from ..platform import processes, system

# Variables that would send the call elsewhere, or change what it may do.
_DROPPED = ("COPILOT_ALLOW_ALL", "COPILOT_ASSISTED_APPROVAL", "COPILOT_MODEL", "COPILOT_OFFLINE",
            "COPILOT_CUSTOM_INSTRUCTIONS_DIRS", "COPILOT_AUTO_TIER")
_FLAGS = ("-s", "--available-tools=", "--no-custom-instructions", "--disable-builtin-mcps",
          "--no-ask-user", "--no-auto-update", "--sync-session=off", "--reasoning-effort", "low",
          "--context", "default")

# First match wins. "No AI credits" has not been seen for real, so it is a guess.
_FAILURES = (
    ("account", "signed_out",
     r"no authentication information|not (logged|signed) in|authentication (failed|required)"
     r"|bad credentials|\b401\b|unauthori[sz]ed"),
    ("account", "model_unavailable",
     r"model .{0,80}(is )?not (available|supported|enabled|found)|model_not_supported"
     r"|not enabled for your (organization|account|plan)|disabled by (your )?(organization )?policy"),
    ("transient", "rate_limited", r"\b429\b|rate.?limit"),
    ("account", "no_credits",
     r"\b402\b|quota|ai credits|out of credits|premium requests? (limit|allowance)|billing"),
    ("transient", "unreachable",
     r"ECONNREFUSED|ECONNRESET|ENOTFOUND|ETIMEDOUT|EAI_AGAIN|could not connect|connect error"
     r"|error sending request|network|failed to load models|\b50[0-9]\b"),
)


class CopilotError(DtError):
    def __init__(self, klass: str, code: str, message: str, usage: dict | None = None,
                 usd: float | None = None):
        super().__init__(code, message)
        self.klass = klass  # "transient" or "account"
        self.usage = usage
        self.usd = usd


@dataclass(frozen=True)
class Reply:
    text: str
    usage: dict
    usd: float | None
    source: str  # "reported" by Copilot, or "estimated" from the price table


def find(configured: str | None) -> str | None:
    """The copilot program, or None."""
    return system.find_program("copilot", configured)


def version(program: str) -> str | None:
    done = processes.run([program, "--version"], None, timeout=15)
    found = re.search(r"\d+\.\d+\.\d+", done.stdout)
    return found.group(0) if found and done.returncode == 0 else None


def message_for(code: str, model: str, detail: str = "") -> str:
    return {
        "not_installed": "GitHub Copilot CLI is not installed",
        "signed_out": "Copilot is signed out. Run `copilot`, then /login",
        "no_credits": "Copilot has no AI credits left",
        "model_unavailable": f"{costs.label(model)} isn't available on this Copilot account",
        "rate_limited": "Copilot is rate limiting requests",
        "unreachable": "Couldn't reach Copilot",
        "timeout": "Copilot did not answer in time",
    }.get(code) or f"Copilot failed{': ' + detail if detail else ''}"


def classify(said: str, model: str) -> tuple[str, str, str]:
    """(class, code, message) for what Copilot printed when it failed."""
    for klass, code, pattern in _FAILURES:
        if re.search(pattern, said, re.IGNORECASE):
            return klass, code, message_for(code, model)
    first = next((line.strip() for line in said.splitlines() if line.strip()), "")
    return "transient", "failed", message_for("failed", model, first[:200])


def _count(value) -> int:
    return value if isinstance(value, int) and not isinstance(value, bool) else 0


def read_usage(path: Path, model: str) -> tuple[dict, float | None]:
    """(tokens, USD) from `--usage-output-file`. Empty if nothing was used."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        usage = {}
        for name, metrics in data.get("modelMetrics", {}).items():
            raw = metrics.get("usage", {})
            cached, written = _count(raw.get("cacheReadTokens")), _count(raw.get("cacheWriteTokens"))
            # inputTokens counts the cached ones too.
            found = {"input_tokens": max(_count(raw.get("inputTokens")) - cached - written, 0),
                     "cached_tokens": cached, "cache_write_tokens": written,
                     "output_tokens": _count(raw.get("outputTokens"))}
            usage = {key: usage.get(key, 0) + value for key, value in found.items()}
        nano = data.get("totalNanoAiu")
    except (OSError, ValueError, AttributeError):
        return {}, None
    if not any(usage.values()):
        return {}, None
    reported = nano * costs.USD_PER_NANO_AIU if isinstance(nano, (int, float)) and nano else None
    return usage, reported


def _estimated(usage: dict, model: str) -> float | None:
    return costs.price(model, input=usage["input_tokens"], cached=usage["cached_tokens"],
                       cache_write=usage["cache_write_tokens"], output=usage["output_tokens"])


def _guess(prompt: str, answer: str = "") -> dict:
    return {"input_tokens": 0, "cached_tokens": 0,
            "cache_write_tokens": costs.tokens(prompt) + costs.OVERHEAD_TOKENS,
            "output_tokens": costs.tokens(answer) if answer else 0}


def call(program: str, prompt: str, *, model: str, work: Path, home: Path,
         timeout: float) -> Reply:
    environment = {key: value for key, value in os.environ.items()
                   if key not in _DROPPED and not key.startswith("COPILOT_PROVIDER")}
    environment.update(COPILOT_HOME=str(home), COPILOT_AUTO_UPDATE="false")
    report = work / f"usage-{secrets.token_hex(6)}.json"
    command = [program, "--model", model, *_FLAGS, "--usage-output-file", str(report)]
    try:
        code, out, err = processes.run_tree(command, environment, cwd=work,
                                            input=prompt, timeout=timeout)
        usage, reported = read_usage(report, model)
    except OSError as error:
        raise CopilotError("account", "not_installed",
                           f"{message_for('not_installed', model)}: {error.strerror}") from None
    finally:
        report.unlink(missing_ok=True)

    answer = out.strip()
    if code != 0:
        if code is None:
            klass, kind, message = "transient", "timeout", message_for("timeout", model)
            usage = usage or _guess(prompt)  # it may well have been billed
        else:
            klass, kind, message = classify(f"{err}\n{out}", model)
        usd = reported if reported is not None else _estimated(usage, model) if usage else None
        raise CopilotError(klass, kind, message, usage or None, usd)
    if reported is not None:
        return Reply(answer, usage, reported, "reported")
    usage = usage or _guess(prompt, answer)
    return Reply(answer, usage, _estimated(usage, model), "estimated")
