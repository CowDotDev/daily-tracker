"""Remove things that look like secrets (plan §6.3).

This is a safety net, not a guarantee. Token formats with a fixed shape are
matched anywhere; `name = value` pairs only when the value looks like a real
secret, so that ordinary code is left alone.
"""

from __future__ import annotations

import re
from collections import Counter

MARK = "[REDACTED]"

_PATTERNS = (
    ("private-key", re.compile(
        r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY(?: BLOCK)?-----"
        r".*?(?:-----END [A-Z0-9 ]*PRIVATE KEY(?: BLOCK)?-----|\Z)", re.DOTALL)),
    ("aws-key-id", re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b")),
    ("github-token", re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{40,})")),
    ("api-key", re.compile(r"\bsk-(?=[A-Za-z_-]*[0-9])[A-Za-z0-9_-]{20,}")),
    ("stripe-key", re.compile(r"\b[sr]k_live_[A-Za-z0-9]{16,}")),
    ("google-key", re.compile(r"\bAIza[0-9A-Za-z_-]{35}")),
    ("slack-token", re.compile(r"\bxox[abeoprs]-[A-Za-z0-9-]{10,}")),
    ("npm-token", re.compile(r"\bnpm_[A-Za-z0-9]{36}\b")),
    ("jwt", re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}")),
)

# Only the part in the `secret` group is replaced.
_BEARER = re.compile(r"\b(?:Bearer|Basic)[ \t]+(?P<secret>[A-Za-z0-9._~+/=-]{16,})")
_IN_URL = re.compile(r"\b[a-z][a-z0-9+.-]{0,30}://[^/\s:@'\"]+:(?P<secret>[^/\s@'\"]+)@")
_ASSIGNED = re.compile(
    r"(?i)(?:password|passwd|pwd|secret|token|api[_-]?key|access[_-]?key|private[_-]?key"
    r"|client[_-]?secret)[\"']?[ \t]*(?::|=|:=)[ \t]*"
    r"(?:\"(?P<double>[^\"\n]{8,})\"|'(?P<single>[^'\n]{8,})'|(?P<secret>[^\s\"',;]{8,}))")

_PLACEHOLDER = re.compile(
    r"(?i)^(?:\$|<|\{|%|\*|x{4,}|\.{3}|\[REDACTED\])|example|changeme|placeholder|your[_-]")


def _looks_secret(value: str, quoted: bool) -> bool:
    if _PLACEHOLDER.search(value):
        return False
    if quoted:
        return " " not in value
    # Unquoted text is often code: `token = get_token()` or `key: settings.api_key`.
    return (not any(char in value for char in "()[]{}<>.")
            and any(char.isdigit() for char in value)
            and any(char.isalpha() for char in value))


def redact(text: str) -> tuple[str, dict[str, int]]:
    """The text without secrets, and how many of each kind were removed."""
    found: Counter[str] = Counter()

    for kind, pattern in _PATTERNS:
        text, count = pattern.subn(MARK, text)
        if count:
            found[kind] += count

    def partial(kind: str):
        def replace(match: re.Match) -> str:
            name = next(n for n in ("double", "single", "secret")
                        if n in match.re.groupindex and match.group(n) is not None)
            value = match.group(name)
            if kind == "password" and not _looks_secret(value, name != "secret"):
                return match.group(0)
            if MARK in value or _PLACEHOLDER.search(value):
                return match.group(0)
            found[kind] += 1
            start = match.start(name) - match.start()
            end = match.end(name) - match.start()
            return match.group(0)[:start] + MARK + match.group(0)[end:]

        return replace

    for kind, pattern in (("auth-header", _BEARER), ("url-password", _IN_URL),
                          ("password", _ASSIGNED)):
        text = pattern.sub(partial(kind), text)
    return text, dict(found)
