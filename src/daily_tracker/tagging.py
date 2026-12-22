"""Tags for a day, into frontmatter and the `## Tags` index (plan §5.6).

Rules come from the vault's `tags:` settings and are applied by code. The wrap-up
call adds topic tags from your vocabulary; anything outside it is only ever
suggested. Your entry lines are read and never written.
"""

from __future__ import annotations

import datetime as dt
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path

from . import capture_log, ledger, markdown, registry, vault
from .ctx import Ctx
from .errors import DtError

SECTION = "Tags"
SUGGESTED = "Suggested (not applied)"
SUGGESTION_DAYS = 7  # how long a suggestion that is not accepted stays listed
_EXCERPT = 40
_NOTE_CHARS = 2000
_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")
# A dot counts between two parts (#release/1.4.2), never at the end of a sentence.
_TAG = r"[\w/-]+(?:\.[\w/-]+)*"
_TYPED = re.compile(rf"(?<![^\s(\[{{,;>\"'])#({_TAG})")
_CODE = re.compile(r"(`+).*?\1", re.DOTALL)
_WIKILINK = re.compile(r"!?\[\[([^\]|]*)(?:\|([^\]]*))?\]\]")
_MDLINK = re.compile(r"\[([^\]]*)\]\([^)]*\)")
_URL = re.compile(r"\b[a-z][a-z0-9+.-]*://\S+")
_COMMENT = re.compile(r"<!--.*?-->", re.DOTALL)
_ITEM = re.compile(r"^(?:(?:[-*+]|\d{1,9}[.)])(?:[ \t]+|$)(?:\[[ xX]?\](?:[ \t]+|$))?)?")
_TIME = re.compile(r"^(\d{1,2}:\d{2})[ \t]+")
_REF = re.compile(r"\[\[.*?\]\]|“[^”]*”|\d{1,2}:\d{2}")


# --- the rules -----------------------------------------------------------------------


def sanitize(tag: str) -> str | None:
    """A tag without its `#`, cleaned up, or None.

    Dots are kept for version tags, though Obsidian itself ends a tag at one.
    """
    tag = re.sub(r"\s+", "-", str(tag).strip().lstrip("#").strip())
    tag = re.sub(r"[^\w/.-]", "", tag)
    tag = re.sub(r"([/.])[/.]+", r"\1", tag).strip("/.-")
    if not tag or re.sub(r"[/.]", "", tag).isdigit() or len(tag) > 60:
        return None
    return tag


@dataclass(frozen=True)
class Rules:
    vocabulary: tuple[str, ...]
    aliases: Mapping[str, str]  # lowercase name -> the tag it stands for
    repos: Mapping[str, str]
    patterns: tuple[tuple[re.Pattern, str], ...]
    keywords: tuple[tuple[re.Pattern, str], ...]

    def canonical(self, tag: str) -> str | None:
        """The one spelling of a tag: aliases followed, vocabulary's capitals."""
        tag = sanitize(tag)
        seen: set[str] = set()
        while tag and tag.casefold() in self.aliases and tag.casefold() not in seen:
            seen.add(tag.casefold())
            tag = sanitize(self.aliases[tag.casefold()])
        if not tag:
            return None
        return next((known for known in self.vocabulary if known.casefold() == tag.casefold()), tag)

    def topic(self, tag: str) -> str | None:
        """The vocabulary tag this names, or None if it is not one."""
        found = self.canonical(tag)
        return found if found in self.vocabulary else None


def rules(values) -> Rules:
    vocabulary = tuple(dict.fromkeys(filter(None, map(sanitize, values["tags.vocabulary"]))))
    aliases = {sanitize(name).casefold(): target
               for name, target in values["tags.aliases"].items() if sanitize(name)}
    patterns = tuple((re.compile(p["regex"]), p["tag"]) for p in values["tags.patterns"])
    keywords = tuple((re.compile(rf"(?<!\w)(?:{words})(?!\w)", re.IGNORECASE), name)
                     for name, words in values["tags.keywords"].items() if words.strip())
    return Rules(vocabulary, aliases, dict(values["tags.repos"]), patterns, keywords)


def readable(text: str) -> str:
    """The words of a line: link labels, not link targets."""
    text = _COMMENT.sub("", text)
    text = _WIKILINK.sub(lambda m: m[2] or m[1].rsplit("/", 1)[-1], text)
    return _MDLINK.sub(r"\1", text)


def _prose(text: str) -> str:
    """`text` without code, where a `#word` or a `ABC-1` is not about your day."""
    lines = markdown.split_lines(text)
    for first, last, _ in reversed(markdown.code_blocks(lines)):
        del lines[first:last + 1]
    return _CODE.sub(" ", "".join(lines))


def typed_tags(text: str) -> list[str]:
    """The `#tags` you typed yourself."""
    text = _URL.sub(" ", _WIKILINK.sub(" ", _COMMENT.sub("", _prose(text))))
    return list(dict.fromkeys(filter(None, map(sanitize, _TYPED.findall(text)))))


def rule_tags(rule: Rules, text: str) -> list[str]:
    """What your patterns and keywords say about some text."""
    text = readable(text)
    found = []
    for pattern, template in rule.patterns:
        for match in pattern.finditer(text):
            try:
                tag = re.sub(r"\$(\d)", lambda m: match.group(int(m[1])) or "", template)
            except IndexError:  # "$2" with one group: the rule names nothing
                continue
            found.append(tag)
    found += [name for words, name in rule.keywords if words.search(text)]
    return list(dict.fromkeys(filter(None, map(rule.canonical, found))))


# --- the day -------------------------------------------------------------------------


@dataclass
class Entry:
    id: str  # E1, E2 …: how the model names it
    section: str
    text: str  # without its bullet, box and time
    time: str = ""

    @property
    def ref(self) -> str:
        """How the index points at it."""
        if self.time:
            return self.time
        words = readable(self.text.split("\n", 1)[0])
        words = re.sub(r"📅\s*\d{4}-\d{2}-\d{2}", "", words)
        words = " ".join(_TYPED.sub(r"\1", words).replace("“", '"').replace("”", '"').split())
        words = words.replace("[[", "[").replace("]]", "]")
        if len(words) > _EXCERPT:
            words = words[:_EXCERPT - 1].rstrip() + "…"
        return f"“{words}”"


@dataclass
class Note:
    id: str  # N1, N2 …
    path: str
    type: str
    title: str
    text: str  # without frontmatter
    tags: list[str] = field(default_factory=list)  # already in its frontmatter

    @property
    def ref(self) -> str:
        label = re.sub(r"[\[\]|]", "", self.title).strip() or self.path
        return f"[[{self.path.removesuffix('.md')}|{label}]]"


@dataclass
class Day:
    day: dt.date
    path: str  # the daily note
    entries: list[Entry] = field(default_factory=list)
    notes: list[Note] = field(default_factory=list)
    captured: dict[str, str] = field(default_factory=dict)  # entry hash or note path -> repo
    sections: dict[str, str] = field(default_factory=dict)  # generated sections as they are


def _is_link(text: str) -> bool:
    """A line that only points at a note, which is listed by itself."""
    if not _WIKILINK.search(text):
        return False
    rest = _WIKILINK.sub("", text)
    return not re.sub(r"^\w+:|\([\w+#.-]*\)", "", rest.strip()).strip()


def _entries(lines: list[str], section: str) -> list[tuple[str, str]]:
    """(time, text) of each list item or paragraph of a section."""
    span = markdown.find_section(lines, section)
    if not span:
        return []
    found: list[list] = []
    body = [line.rstrip("\r\n") for line in lines[span[0] + 1:span[1]]]
    open_item = fenced = False
    for line in body:
        indented = line[:1] in (" ", "\t")
        if line.lstrip().startswith(("```", "~~~")):
            fenced = not fenced
        if not line.strip():
            open_item = open_item and fenced
            continue
        if open_item and (indented or fenced):
            found[-1][1] += "\n" + line.removeprefix("  ")
            continue
        if line.startswith(("#", "<!--", ">")) and not _TYPED.match(line):
            open_item = False
            continue
        text = line.strip()
        marker = _ITEM.match(text)
        text = text[marker.end():]
        time = _TIME.match(text)
        if time:
            text = text[time.end():]
        found.append([time[1] if time else "", text])
        open_item = True
    return [(time, text) for time, text in found if text.strip()]


def _date_of(path: str, text: str) -> str:
    try:
        return str(markdown.read_frontmatter(text).get("date") or "")[:10]
    except DtError:
        return ""


def _notes(ctx: Ctx, types: registry.Registry, day: dt.date) -> list[Note]:
    """Meetings, snippets, notes and the like made for that day."""
    titled = [(t.folder.split("{")[0].rstrip("/").casefold(), t.name)
              for t in types.note_types.values() if t.uses_title]
    found = []
    for path in vault.note_files(ctx):
        kind = next((name for base, name in titled
                     if base and path.casefold().startswith(base + "/")), None)
        if kind is None:
            continue
        name = path.rsplit("/", 1)[-1].removesuffix(".md")
        dated = _DATE.search(name)
        if dated and dated[0] != day.isoformat():
            continue
        try:
            text = vault.read(ctx, path)
        except (DtError, OSError):
            continue
        if text is None or (not dated and _date_of(path, text) != day.isoformat()):
            continue
        try:
            front = markdown.read_frontmatter(text)
        except DtError:
            front = {}
        tags = front.get("tags")
        tags = tags if isinstance(tags, list) else [tags] if tags else []
        lines = markdown.split_lines(text)
        body = "".join(lines[markdown.frontmatter_end(lines):]).replace("\r\n", "\n").strip()
        found.append(Note(f"N{len(found) + 1}", path, kind, name.replace(day.isoformat(), "").strip(),
                          body[:_NOTE_CHARS], [t for t in map(sanitize, tags) if t and t != kind]))
    return found


def _captured(ctx: Ctx, day: dt.date) -> dict[str, str]:
    """Which repository each captured entry and note came from, by the ledger."""
    found = {}
    for line in ledger.read(ctx, "capture", f"{day:%Y-%m}")[0]:
        repo = line.get("repo")
        if not repo or str(line.get("ts", ""))[:10] != day.isoformat():
            continue
        if line.get("entry_hash"):
            found[str(line["entry_hash"])] = str(repo)
        if line.get("section") is None and line.get("note"):
            found[str(line["note"])] = str(repo)
    return found


def daily_path(ctx: Ctx, day: dt.date) -> str:
    types = registry.load(ctx.vault.root)
    return vault.locate(ctx, registry.note_path(types, "daily", day))


def read_day(ctx: Ctx, day: dt.date) -> Day:
    """Your entries and notes of a day. Nothing generated is read as yours."""
    types = registry.load(ctx.vault.root)
    daily = types.note_type("daily")
    path = vault.locate(ctx, registry.note_path(types, "daily", day))
    text = vault.read(ctx, path) or ""
    lines = markdown.split_lines(text)
    generated = {name.casefold() for name in daily.generated_sections}
    found = Day(day, path, notes=_notes(ctx, types, day), captured=_captured(ctx, day))
    for name in daily.generated_sections:
        span = markdown.find_section(lines, name)
        if span:
            found.sections[name] = "".join(lines[span[0] + 1:span[1]]).replace("\r\n", "\n").strip()
    mine = [s for s in daily.sections if s.casefold() not in generated]
    todos: set[str] = set()
    # Todos first: a plan line that is also a todo is one thing, not two.
    for section in sorted(mine, key=lambda s: s.casefold() != "todos"):
        for time, body in _entries(lines, section):
            if _is_link(body):
                continue
            if section.casefold() == "todos":
                todos.add(body.strip())
            elif section.casefold() == "plan" and body.strip() in todos:
                continue
            found.entries.append(Entry("", section, body, time))
    order = {name.casefold(): rank for rank, name in enumerate(mine)}
    found.entries.sort(key=lambda e: order[e.section.casefold()])
    for number, entry in enumerate(found.entries, 1):
        entry.id = f"E{number}"
    return found


def session_repos(sessions, rule: Rules) -> list[str]:
    """Repositories the agents worked in. A folder that is no repository is left out."""
    found = []
    for session in sessions:
        cwd = (session.cwd or "").replace("\\", "/")
        if not session.repo:
            continue
        if (session.repo in rule.repos or "/.claude/worktrees/" in cwd
                or (cwd and Path(session.cwd).is_absolute() and _repo_at(session.cwd))):
            found.append(session.repo)
    return found


def _repo_at(cwd: str) -> str | None:
    try:
        return capture_log.repo_name(Path(cwd))
    except OSError:
        return None


# --- putting it together --------------------------------------------------------------


@dataclass
class Tagged:
    index: dict[str, list[str]] = field(default_factory=dict)  # tag -> where
    suggested: dict[str, list[str]] = field(default_factory=dict)  # name -> where
    topics: list[str] = field(default_factory=list)
    projects: list[str] = field(default_factory=list)
    note_tags: dict[str, list[str]] = field(default_factory=dict)  # path -> tags to add

    def add(self, tag: str, ref: str | None = None) -> None:
        tag = next((known for known in self.index if known.casefold() == tag.casefold()), tag)
        refs = self.index.setdefault(tag, [])
        if ref and ref not in refs:
            refs.append(ref)

    def suggest(self, name: str, ref: str | None = None) -> None:
        refs = self.suggested.setdefault(name, [])
        if ref and ref not in refs:
            refs.append(ref)


def build(rule: Rules, found: Day, repos: list[str] = (), answer: dict | None = None) -> Tagged:
    """Rule tags and the tags you typed, plus what the model picked from the vocabulary."""
    result = Tagged()
    answer = answer or {}

    def picked(key: str) -> dict[str, list[str]]:
        return {item["id"]: [t for t in map(rule.topic, item["tags"]) if t]
                for item in answer.get(key, ())}

    by_entry, by_note = picked("entry_tags"), picked("note_tags")
    projects = list(repos)
    for entry in found.entries:
        tags = [*typed_tags(entry.text), *rule_tags(rule, entry.text), *by_entry.get(entry.id, ())]
        repo = found.captured.get(capture_log.entry_hash(entry.text))
        if repo:
            projects.append(repo)
            tags.append(rule.canonical(rule.repos.get(repo, "")) or "")
        for tag in filter(None, tags):
            result.add(tag, entry.ref)
    for note in found.notes:
        text = f"{note.title}\n{note.text}"
        added = [*rule_tags(rule, _prose(text)), *by_note.get(note.id, ())]
        repo = found.captured.get(note.path)
        if repo:
            projects.append(repo)
            added.append(rule.canonical(rule.repos.get(repo, "")) or "")
        added = list(dict.fromkeys(filter(None, added)))
        have = {t.casefold() for t in note.tags}
        result.note_tags[note.path] = [t for t in added if t.casefold() not in have]
        for tag in [*note.tags, *typed_tags(note.text), *added]:
            result.add(tag, note.ref)
    for repo in dict.fromkeys(repos):
        tag = rule.canonical(rule.repos.get(repo, ""))
        if tag:
            result.add(tag)
    for tag in filter(None, map(rule.topic, answer.get("day_topics", ()))):
        result.add(tag)
        result.topics.append(tag)
    refs = {item.id: item.ref for item in [*found.entries, *found.notes]}
    used = {tag.casefold() for tag in result.index}
    for item in answer.get("suggested_new_tags", ())[:5]:
        name = rule.canonical(item["tag"])
        if not name or name in rule.vocabulary or name.casefold() in used:
            continue
        result.suggest(name)
        for ident in item.get("ids", ()):
            if ident in refs:
                result.suggest(name, refs[ident])
    result.topics = sorted(dict.fromkeys(result.topics), key=str.casefold)
    result.projects = sorted(dict.fromkeys(projects), key=str.casefold)
    return result


# --- the index -----------------------------------------------------------------------


def _place(ref: str) -> tuple[int, str]:
    """Times in clock order, then entries without one, then notes."""
    if ref.startswith("[["):
        return 2, ""
    return (1, "") if ref.startswith("“") else (0, ref.zfill(5))


def render(tagged: Tagged) -> str:
    """The `## Tags` section. Suggestions carry no `#`, so they are not tags."""
    def line(start: str, refs: list[str]) -> str:
        return f"- {start}" + (f" → {', '.join(sorted(refs, key=_place))}" if refs else "")

    blocks = []
    if tagged.index:
        blocks.append("\n".join(line(f"#{tag}", tagged.index[tag])
                                for tag in sorted(tagged.index, key=str.casefold)))
    if tagged.suggested:
        blocks.append("\n".join([f"### {SUGGESTED}", *(line(name, refs) for name, refs
                                                      in tagged.suggested.items())]))
    return "\n\n".join(blocks) or "- no tags"


def parse(body: str) -> tuple[dict[str, list[str]], dict[str, list[str]]]:
    """(tag -> refs, suggestion -> refs) of a `## Tags` section."""
    index: dict[str, list[str]] = {}
    suggested: dict[str, list[str]] = {}
    target = index
    for line in body.split("\n"):
        line = line.strip()
        if line.startswith("### "):
            target = suggested if line[4:] == SUGGESTED else {}
            continue
        found = re.match(rf"^- (#?)({_TAG})(?: → (.*))?$", line)
        if not found or (target is index) != bool(found[1]):
            continue
        target[found[2]] = _REF.findall(found[3] or "")
    return index, suggested


# --- writing -------------------------------------------------------------------------


def daily_frontmatter(tagged: Tagged) -> dict:
    """`tags` only ever gains; `projects` and `topics` are code's."""
    return {"tags": sorted(tagged.index, key=str.casefold), "projects": tagged.projects,
            "topics": tagged.topics}


def tag_note(ctx: Ctx, path: str, tags: list[str]) -> list[str]:
    """Add tags to a note's frontmatter. Its body is not touched. Returns warnings."""
    if not tags:
        return []
    try:
        return vault.set_frontmatter(ctx, path, {"tags": tags}).warnings
    except DtError as error:
        if error.code not in ("bad_yaml", "bad_frontmatter"):
            raise
        return [f"{path}: tags not added, its frontmatter cannot be read"]


# --- vocabulary ----------------------------------------------------------------------


def suggestions(ctx: Ctx) -> list[dict]:
    """Suggested tags of the last days that are not yet in the vocabulary."""
    rule = rules(ctx.settings())
    today = ctx.calendar().today()
    found: dict[str, dict] = {}
    for back in range(SUGGESTION_DAYS):
        day = today - dt.timedelta(days=back)
        lines = markdown.split_lines(vault.read(ctx, daily_path(ctx, day)) or "")
        span = markdown.find_section(lines, SECTION)
        if not span:
            continue
        _, named = parse("".join(lines[span[0] + 1:span[1]]).replace("\r\n", "\n"))
        for name, refs in named.items():
            known = rule.canonical(name)
            if not known or known in rule.vocabulary:
                continue
            item = found.setdefault(known.casefold(), {"tag": known, "count": 0})
            item["count"] += max(len(refs), 1)
    return sorted(found.values(), key=lambda item: (-item["count"], item["tag"].casefold()))


def merge_earlier(rule: Rules, tagged: Tagged, old: str) -> None:
    """Keep what only an earlier wrap-up knew: its topic tags and its suggestions."""
    index, suggested = parse(old)
    for tag, refs in index.items():
        known = rule.topic(tag)
        if known:
            for ref in refs or [None]:
                tagged.add(known, ref)
    for name, refs in suggested.items():
        known = rule.canonical(name)
        if not known:
            continue
        for ref in refs or [None]:
            if known in rule.vocabulary:  # accepted since
                tagged.add(known, ref)
            else:
                tagged.suggest(known, ref)


def rebuild(ctx: Ctx) -> dict:
    """Write every day's tag index again from the rules as they are now. No model."""
    types = registry.load(ctx.vault.root)
    rule = rules(ctx.settings())
    base = types.note_type("daily").folder.split("{")[0].rstrip("/")
    changed, warnings = [], []
    for path in vault.note_files(ctx):
        name = path.rsplit("/", 1)[-1]
        dated = _DATE.search(name)
        if not dated or (base and not path.casefold().startswith(base.casefold() + "/")):
            continue
        try:
            day = dt.date.fromisoformat(dated[0])
            if daily_path(ctx, day) != path:
                continue
            found = read_day(ctx, day)
            old = found.sections.get(SECTION)
            if not old:
                continue
            tagged = build(rule, found)
            merge_earlier(rule, tagged, old)
            with vault.write_lock(ctx):
                note = types.note_type("daily")
                written = vault.replace_generated(ctx, path, note, SECTION, render(tagged))
                front = markdown.read_frontmatter(vault.read(ctx, path))
                topics = front.get("topics") if isinstance(front.get("topics"), list) else []
                update = {"tags": daily_frontmatter(tagged)["tags"]}
                if topics:
                    update["topics"] = sorted({rule.canonical(t) or str(t) for t in topics},
                                              key=str.casefold)
                marked = vault.set_frontmatter(ctx, path, update)
                refs = {note_.ref: note_.path for note_ in found.notes}
                extra = {p: list(t) for p, t in tagged.note_tags.items()}
                for tag, where in tagged.index.items():
                    for ref in where:
                        if ref in refs and rule.topic(tag):
                            extra.setdefault(refs[ref], []).append(tag)
                for note_ in found.notes:
                    have = {t.casefold() for t in note_.tags}
                    warnings += tag_note(ctx, note_.path, [
                        t for t in dict.fromkeys(extra.get(note_.path, ()))
                        if t.casefold() not in have])
            if written.changed or marked.changed:
                changed.append(path)
        except (DtError, OSError, ValueError) as error:
            warnings.append(f"{path}: {error}")
    return {"changed": changed, "warnings": warnings}

