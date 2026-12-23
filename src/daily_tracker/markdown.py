"""Just enough Markdown to edit frontmatter, sections and fenced blocks.

Every edit keeps the untouched lines byte for byte.
"""

from __future__ import annotations

import re

from . import yamlio
from .errors import DtError

_LINE = re.compile(r"[^\n]*\n|[^\n]+\Z")
_FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")
_HEADING = re.compile(r"^ {0,3}(#{1,6})[ \t]+(.*?)(?:[ \t]+#+)?[ \t]*$")
_COMMENT = re.compile(r"[ \t]*<!--.*?-->[ \t]*$")

VAULT_BLOCK = "yaml daily-tracker"


def split_lines(text: str) -> list[str]:
    """Split on newlines only, keeping them (`str.splitlines` splits on more)."""
    return _LINE.findall(text)


def _bare(line: str) -> str:
    return line.rstrip("\r\n")


def _blank(line: str) -> bool:
    return not line.strip()


def frontmatter_end(lines: list[str]) -> int:
    """Index of the first body line; 0 if there is no frontmatter."""
    if lines and _bare(lines[0]) == "---":
        for index in range(1, len(lines)):
            if _bare(lines[index]) in ("---", "..."):
                return index + 1
    return 0


def _fences(lines: list[str], start: int):
    """Yield (open index, close index, info) for each closed code fence.

    A fence that is never closed is ignored, so that one stray "```" cannot hide
    the headings below it and make code add them a second time.
    """
    index = start
    while index < len(lines):
        opening = _FENCE.match(_bare(lines[index]))
        if opening:
            marker, info = opening.group(1), opening.group(2).strip()
            if not (marker[0] == "`" and "`" in info):
                for end in range(index + 1, len(lines)):
                    closing = _FENCE.match(_bare(lines[end]))
                    if (closing and closing.group(1)[0] == marker[0]
                            and len(closing.group(1)) >= len(marker)
                            and not closing.group(2).strip()):
                        yield index, end, info
                        index = end
                        break
        index += 1


def code_blocks(lines: list[str]) -> list[tuple[int, int, str]]:
    """(first line, last line, info) of every closed code fence in the body."""
    return list(_fences(lines, frontmatter_end(lines)))


def headings(lines: list[str]) -> list[tuple[int, int, str]]:
    """(line index, level, title) of every heading outside code and frontmatter."""
    start = frontmatter_end(lines)
    hidden: set[int] = set()
    for first, last, _ in _fences(lines, start):
        hidden.update(range(first, last + 1))
    found = []
    for index in range(start, len(lines)):
        match = None if index in hidden else _HEADING.match(_bare(lines[index]))
        if match:
            title = _COMMENT.sub("", match.group(2)).strip()
            found.append((index, len(match.group(1)), title))
    return found


def contain(block: str) -> str:
    """Make an entry unable to break the note it is added to.

    A line that would start a new section is escaped, and a code fence left
    open is closed, so that it cannot swallow the headings that follow.
    """
    lines, fence = [], None
    for line in block.split("\n"):
        opening = _FENCE.match(line)
        if fence:
            if (opening and opening.group(1)[0] == fence[0] and len(opening.group(1)) >= len(fence)
                    and not opening.group(2).strip()):
                fence = None
        elif opening and not (opening.group(1)[0] == "`" and "`" in opening.group(2)):
            fence = opening.group(1)
        else:
            heading = _HEADING.match(line)
            if heading and len(heading.group(1)) <= 2:
                line = line.replace("#", "\\#", 1)
        lines.append(line)
    if fence:
        lines.append(f"  {fence}")
    return "\n".join(lines)


def fenced(code: str, lang: str = "") -> str:
    """A code block whose fence is longer than any run of backticks inside."""
    longest = max((len(run) for run in re.findall(r"`+", code)), default=0)
    marker = "`" * max(3, longest + 1)
    return f"{marker}{lang}\n{code}\n{marker}" if code else f"{marker}{lang}\n\n{marker}"


# --- sections -------------------------------------------------------------


def find_section(lines: list[str], name: str) -> tuple[int, int] | None:
    """(heading line, end line) of the level-2 section `name`."""
    wanted = name.strip().casefold()
    every = headings(lines)
    for position, (index, level, title) in enumerate(every):
        if level == 2 and title.casefold() == wanted:
            end = next((i for i, lvl, _ in every[position + 1:] if lvl <= 2), len(lines))
            return index, end
    return None


def _close_line(lines: list[str], index: int, eol: str) -> None:
    if 0 <= index < len(lines) and not lines[index].endswith("\n"):
        lines[index] += eol


def _ensure_section(lines: list[str], name: str, order: list[str], eol: str) -> tuple[int, int]:
    """Find a section, adding it in template order if it is missing."""
    found = find_section(lines, name)
    if found:
        return found
    ranks = {title.casefold(): rank for rank, title in enumerate(order)}
    mine = ranks.get(name.casefold())
    at = len(lines)
    if mine is not None:
        for index, level, title in headings(lines):
            if level == 2 and ranks.get(title.casefold(), -1) > mine:
                at = index
                break
    _close_line(lines, at - 1, eol)
    block = [f"## {name}{eol}"]
    if at > 0 and not _blank(lines[at - 1]):
        block.insert(0, eol)
    if at < len(lines):
        block.append(eol)
    lines[at:at] = block
    return find_section(lines, name)


def append_to_section(text: str, name: str, entry: str, order: list[str], eol: str) -> str:
    """Add `entry` after the last line of the section. Nothing else changes."""
    lines = split_lines(text)
    heading, end = _ensure_section(lines, name, order, eol)
    at = end
    while at - 1 > heading and _blank(lines[at - 1]):
        at -= 1
    _close_line(lines, at - 1, eol)
    added = [part + eol for part in entry.replace("\r\n", "\n").rstrip("\n").split("\n")]
    if at == end and end < len(lines):
        added.append(eol)  # keep a blank line before the next heading
    lines[at:at] = added
    return "".join(lines)


def replace_section(text: str, name: str, content: str, order: list[str], eol: str) -> str:
    """Swap out the whole body of a section."""
    body = content.replace("\r\n", "\n").strip("\n")
    if any(level <= 2 for _, level, _ in headings(split_lines(body))):
        raise DtError("bad_content", "section content may not contain level 1 or 2 headings")
    lines = split_lines(text)
    heading, end = _ensure_section(lines, name, order, eol)
    _close_line(lines, heading, eol)
    fresh = [part + eol for part in body.split("\n")] if body.strip() else []
    if end < len(lines):
        fresh.append(eol)
    lines[heading + 1:end] = fresh
    return "".join(lines)


# --- frontmatter ------------------------------------------------------------


def read_frontmatter(text: str) -> dict:
    lines = split_lines(text.removeprefix("\ufeff"))
    end = frontmatter_end(lines)
    if not end:
        return {}
    data = yamlio.load("".join(lines[1:end - 1]))
    if data is None:
        return {}
    if not isinstance(data, dict):
        raise DtError("bad_frontmatter", "frontmatter is not a set of keys and values")
    return data


def update_frontmatter(text: str, values: dict, eol: str,
                       union: tuple[str, ...] = ("tags",)) -> str:
    """Set code-owned keys. Keys in `union` only ever gain items."""
    current = read_frontmatter(text)  # refuses to touch frontmatter it cannot read
    lines = split_lines(text)
    end = frontmatter_end(lines)
    # Line endings go back below; a "\r" left in a comment would be doubled.
    held = "".join(lines[1:end - 1]).replace("\r\n", "\n")
    data = yamlio.load_editable(held) if end else None
    if data is None:
        data = {}
    changed = False
    for key, value in values.items():
        if key in union:
            old = current.get(key)
            old = [] if old is None else old if isinstance(old, list) else [old]
            value = old + [item for item in value if item not in old]
        if key not in current or current[key] != yamlio.plain(value):
            data[key] = value
            changed = True
    if not changed:
        return text
    block = [line + eol for line in ["---", *yamlio.dump(data).rstrip("\n").split("\n"), "---"]]
    lines[0:end] = block
    return "".join(lines)


# --- fenced settings blocks ---------------------------------------------------


def find_block(lines: list[str], info: str = VAULT_BLOCK) -> tuple[int, int] | None:
    for first, last, found in _fences(lines, frontmatter_end(lines)):
        if found.split() == info.split():
            return first, last
    return None


def read_block(text: str, info: str = VAULT_BLOCK) -> str | None:
    lines = split_lines(text)
    span = find_block(lines, info)
    if not span:
        return None
    return "".join(lines[span[0] + 1:span[1]]).replace("\r\n", "\n")


def replace_block(text: str, body: str, eol: str, info: str = VAULT_BLOCK) -> str:
    lines = split_lines(text)
    span = find_block(lines, info)
    if not span:
        raise DtError("no_block", f"no ```{info} block in the file")
    body = body.rstrip("\n")
    lines[span[0] + 1:span[1]] = [part + eol for part in body.split("\n")] if body else []
    return "".join(lines)
