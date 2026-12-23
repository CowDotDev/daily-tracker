"""Cut a day of sessions down to what one small model call can read (plan §10.6).

For each session: what you asked, the last answer to each, the agent's own write-up
if it left one, and the names of files edited and commands run. Never a tool's
output or the model's reasoning. About 2,000 tokens a session and 15,000 a day;
over that, the longest sessions stay whole and the rest shrink. Redacted.
"""

from __future__ import annotations

from dataclasses import dataclass

from .. import costs, redact
from .adapter import MAX_TURNS, Session, Turn

SESSION_TOKENS = 2000
DAY_TOKENS = 15_000
MAX_SESSIONS = 30  # more than this are named, not summarized
_SURFACES = {"cli": "CLI", "desktop": "desktop", "ide": "IDE"}
_ARTIFACT_TOKENS = 600
_LIST_CHARS = 600


@dataclass(frozen=True)
class Digest:
    ref: str  # S1, S2 …: how the model names it
    session: Session
    text: str


def title_of(session: Session) -> str:
    text = session.title or session.first_message
    if not text:
        text = next((t.text for t in session.turns if t.role == "user"), "")
    text = redact.redact(text)[0]
    text = " ".join(text.split())
    return (text if len(text) <= 70 else text[:69].rstrip() + "…") or "untitled"


def minutes(session: Session) -> int:
    return round((session.ended - session.started).total_seconds() / 60)


def span(session: Session) -> str:
    """When it was active that day, so that a reader can tell later news from earlier."""
    first, last = f"{session.started:%H:%M}", f"{session.ended:%H:%M}"
    return first if first == last else f"{first}–{last}"


def surface_of(session: Session) -> str:
    return _SURFACES.get(session.surface, "")


def _relative(path: str, cwd: str) -> str:
    """Inside the project, the path from it; elsewhere, only the name."""
    plain, base = path.replace("\\", "/"), cwd.replace("\\", "/").rstrip("/")
    if base and plain.startswith(base + "/"):
        return plain[len(base) + 1:]
    if not (plain.startswith(("/", "~")) or plain[1:3] == ":/"):
        return plain
    return plain.rsplit("/", 1)[-1]


def _listed(label: str, values: list[str]) -> str:
    text = f"{label}: {'; '.join(values)}"
    return text if len(text) <= _LIST_CHARS else text[:_LIST_CHARS].rsplit(";", 1)[0] + "; …"


def _head(ref: str, name: str, session: Session) -> str:
    where = " ".join(part for part in (name, surface_of(session)) if part)
    facts = [where, session.repo, title_of(session), span(session),
             f"{minutes(session)} min", ", ".join(session.models[:3])]
    return f"[{ref}] " + " · ".join(part for part in facts if part)


def _turn(turn: Turn) -> str:
    who = "You" if turn.role == "user" else "Agent"
    return f"{who}{' (subagent)' if turn.agent else ''}: {turn.text}"


def _full(ref: str, name: str, session: Session, limit: int) -> str:
    head = _head(ref, name, session)
    tail = []
    if session.artifacts_md:
        text = "\n".join(session.artifacts_md)[:_ARTIFACT_TOKENS * 4]
        tail.append(f"Write-up by the agent:\n{text}")
    if session.files:
        tail.append(_listed("Files edited", [_relative(p, session.cwd) for p in session.files]))
    if session.commands:
        tail.append(_listed("Commands", session.commands))
    # A subagent's "you" is the agent that started it.
    turns = [_turn(t) for t in session.turns if not (t.agent and t.role == "user")]
    if not turns and session.first_message:
        turns = [f"You (before today): {session.first_message}"]
    room = limit * 4 - len(head) - sum(len(part) + 1 for part in tail) - 40  # for the marker
    kept = list(turns)
    dropped = session.skipped_turns
    gap = MAX_TURNS // 4  # where `Session.say` leaves turns out
    # Keep what it was about and how it ended: leave out from the middle.
    while len(kept) > 2 and sum(len(t) + 1 for t in kept) > room:
        gap = len(kept) // 2
        del kept[gap]
        dropped += 1
    if dropped and len(kept) > 1:
        kept.insert(min(gap, len(kept) - 1), f"… {dropped} more messages …")
    return "\n".join([head, *kept, *tail])[:limit * 4]


def _short(ref: str, name: str, session: Session) -> str:
    """Title, the first message and the last answer."""
    first = next((t for t in session.turns if t.role == "user" and not t.agent), None)
    final = next((t for t in reversed(session.turns) if t.role == "assistant"), None)
    lines = [_head(ref, name, session)]
    if first:
        lines.append(_turn(first)[:200])
    if final:
        lines.append(_turn(final)[:300])
    elif session.artifacts_md:
        lines.append(" ".join(session.artifacts_md[0].split())[:300])
    return "\n".join(lines)


def _size(session: Session) -> int:
    return (sum(len(t.text) for t in session.turns) + sum(map(len, session.artifacts_md))
            + minutes(session))


def digests(sessions: list[Session], names: dict[str, str], *, day_tokens: int = DAY_TOKENS
            ) -> tuple[list[Digest], list[Session]]:
    """(what the model reads, sessions left out of it).

    Both come in the order the sessions were last active, the newest news last.
    """
    sessions = sorted(sessions, key=lambda s: (s.ended, s.started))
    chosen = sessions
    if len(sessions) > MAX_SESSIONS:
        largest = {id(s) for s in sorted(sessions, key=_size, reverse=True)[:MAX_SESSIONS]}
        chosen = [s for s in sessions if id(s) in largest]
    refs = {id(s): f"S{n}" for n, s in enumerate(chosen, 1)}

    def build(session: Session, short: bool) -> str:
        args = (refs[id(session)], names.get(session.adapter, session.adapter), session)
        text = _short(*args) if short else _full(*args, SESSION_TOKENS)
        return redact.redact(text)[0]

    texts = {id(s): build(s, False) for s in chosen}
    total = sum(costs.tokens(t) for t in texts.values())
    if total > day_tokens:
        # Longest first: each stays whole while the rest can still fit in their short form.
        short = {id(s): build(s, True) for s in chosen}
        total = sum(costs.tokens(t) for t in short.values())
        whole = set()
        for session in sorted(chosen, key=_size, reverse=True):
            key = id(session)
            extra = costs.tokens(texts[key]) - costs.tokens(short[key])
            if total + extra <= day_tokens:
                total += extra
                whole.add(key)
        texts = {key: text if key in whole else short[key] for key, text in texts.items()}
    while len(chosen) > 1 and sum(costs.tokens(texts[id(s)]) for s in chosen) > day_tokens:
        smallest = min(chosen, key=_size)
        chosen = [s for s in chosen if s is not smallest]
    refs = {id(s): f"S{n}" for n, s in enumerate(chosen, 1)}
    found = [Digest(refs[id(s)], s, _renumber(texts[id(s)], refs[id(s)])) for s in chosen]
    kept = {id(s) for s in chosen}
    return found, [s for s in sessions if id(s) not in kept]


def _renumber(text: str, ref: str) -> str:
    return f"[{ref}]" + text[text.index("]") + 1:]
