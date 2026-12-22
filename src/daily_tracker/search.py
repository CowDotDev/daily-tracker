"""Which notes a question's words point at: BM25 over the vault, in memory (plan §17).

No index is kept. The notes are read for each question, so there is nothing to keep in
step with what Sync brings. A word counts for more the fewer notes have it, a hit in a
title or a tag counts for more than one in the text, and a word that no note has is
taken for a typo of the closest one that some note does.
"""

from __future__ import annotations

import difflib
import math
import re
from collections import Counter
from collections.abc import Iterable

_WORD = re.compile(r"[^\W_]+")  # "retry_times" and "token-refresh" are two words each
_K1, _B = 1.2, 0.75  # the usual BM25 constants
_HEADING_WEIGHT = 3  # a hit in a title or tag, against one in the text
_CLOSE = 0.84  # how alike a typo and its word must be: "gatway" is, "state"/"stats" is not
_TYPO_LENGTH = 5  # a shorter word has too many neighbours to guess at


def words(text: str) -> list[str]:
    return _WORD.findall(text.casefold())


def stem(word: str) -> str:
    """Enough of a word to find its other forms: "retries" and "retry" both give "retr"."""
    for ending, shortest in (("ies", 5), ("ing", 6), ("ed", 5), ("es", 5), ("s", 4), ("y", 4)):
        if word.endswith(ending) and len(word) >= shortest:
            return word[:-len(ending)]
    return word


def matcher(wanted: Iterable[str]) -> re.Pattern | None:
    """Finds any of the words, in any of their forms."""
    stems = [re.escape(stem(word.casefold())) for word in wanted if word.strip()]
    return re.compile(rf"(?<![^\W_])(?:{'|'.join(stems)})", re.IGNORECASE) if stems else None


def _numbered(word: str) -> bool:
    return any(char.isdigit() for char in word)


class Corpus:
    """The notes as bags of words. `documents` gives (key, text, titles and tags)."""

    def __init__(self, documents: Iterable[tuple[str, str, Iterable[str]]]):
        self._notes: dict[str, tuple[Counter, Counter, int]] = {}
        for key, text, headings in documents:
            body = words(text)
            self._notes[key] = (Counter(body), Counter(words(" ".join(headings))), len(body))
        self._vocabulary = sorted(set().union(*(body | head for body, head, _
                                                in self._notes.values())))
        self._average = sum(n for *_, n in self._notes.values()) / (len(self._notes) or 1) or 1

    def _forms(self, word: str) -> list[str]:
        start = stem(word)
        return [known for known in self._vocabulary if known.startswith(start)]

    def corrected(self, word: str) -> str:
        """The word, or the closest one in the notes when none of them has it.

        A number is never corrected: "PR 412" is not a typo of "PR 413".
        """
        if len(word) < _TYPO_LENGTH or _numbered(word) or self._forms(word):
            return word
        near = [known for known in self._vocabulary
                if abs(len(known) - len(word)) <= 2 and not _numbered(known)]
        found = difflib.get_close_matches(word, near, 1, _CLOSE)
        return found[0] if found else word

    def terms(self, wanted: Iterable[str]) -> dict[str, tuple[list[str], float]]:
        """{stem: (the forms in the notes, how much a hit on it counts)}."""
        found = {}
        for word in wanted:
            forms = self._forms(word)
            having = sum(any(form in body or form in head for form in forms)
                         for body, head, _ in self._notes.values())
            rarity = math.log(1 + (len(self._notes) - having + 0.5) / (having + 0.5))
            found[stem(word)] = (forms, rarity)
        return found

    def scores(self, terms: dict) -> dict[str, float]:
        """{key: BM25 score} of the notes that have any of the terms."""
        found = {}
        for key, (body, head, length) in self._notes.items():
            norm = _K1 * (1 - _B + _B * length / self._average)
            score = 0.0
            for forms, rarity in terms.values():
                hits = sum(body[f] + _HEADING_WEIGHT * head[f] for f in forms)
                if hits:
                    score += rarity * hits * (_K1 + 1) / (hits + norm)
            if score:
                found[key] = score
        return found


def weight(terms: dict, line: str) -> float:
    """How much one line has of what is looked for."""
    said = words(line)
    return sum(rarity for start, (_, rarity) in terms.items()
               if any(word.startswith(start) for word in said))
