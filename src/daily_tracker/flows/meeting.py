"""`dt meeting --tidy`: one call that rewrites rough notes (plan §5.7).

This is on the capture path, so whatever goes wrong your own notes are saved.
"""

from __future__ import annotations

from .. import llm, markdown, redact, resources
from ..ctx import Ctx
from ..errors import DtError

_TIMEOUT = 30.0


def tidy(ctx: Ctx, title: str, notes: str) -> tuple[str, list[str]]:
    """(the notes to save, warnings)."""
    if not notes.strip():
        return notes, []
    try:
        clean, found = redact.redact(notes)
        prompt = (resources.folder("prompts") / "meeting_tidy.md").read_text(encoding="utf-8")
        prompt = prompt.replace("{title}", title).replace("{notes}", clean)
        answer = llm.complete(ctx, prompt, category="meeting_tidy", timeout=_TIMEOUT).text.strip()
    except (DtError, OSError) as error:
        return notes, [f"notes saved as you wrote them, not tidied: {error}"]
    if not answer:
        return notes, ["notes saved as you wrote them, not tidied: the answer was empty"]
    removed = sum(found.values())
    warnings = [f"{removed} secret(s) redacted before tidying"] if removed else []
    return markdown.contain(answer), warnings
