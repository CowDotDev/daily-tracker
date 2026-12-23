"""Synthetic agent logs, written from a neutral description of a session.

Everything here is made up. The shapes follow docs/formats.md, which says for each
agent whether they were seen in real logs, read in the agent's source or only in
public write-ups. Nothing is copied from a real session.
"""

from __future__ import annotations

import datetime as dt
import json
import os
import sqlite3
import uuid
from dataclasses import dataclass, field
from pathlib import Path


def home_in(root: Path) -> None:
    """Keep a test's idea of home inside its sandbox, on top of the test guard."""
    os.environ["HOME"] = os.environ["USERPROFILE"] = str(root / "home")


def at(text: str) -> dt.datetime:
    """`21 09:15` is 2026-12-21 09:15 UTC."""
    day, clock = text.split()
    hour, minute = clock.split(":")
    return dt.datetime(2026, 12, int(day), int(hour), int(minute), tzinfo=dt.timezone.utc)


def iso(when: dt.datetime) -> str:
    return when.strftime("%Y-%m-%dT%H:%M:%S.000Z")


def ms(when: dt.datetime) -> int:
    return int(when.timestamp() * 1000)


def ident(name: str) -> str:
    return str(uuid.uuid5(uuid.NAMESPACE_URL, name))


@dataclass(frozen=True)
class Tokens:
    input: int = 0  # neither read from nor written to a cache
    cached: int = 0
    write: int = 0
    output: int = 0


@dataclass
class Fake:
    """One session to write: `events` are (time, kind, text[, tokens])."""

    name: str
    events: list = field(default_factory=list)
    cwd: str = "/home/dev/code/payments-api"
    title: str = ""
    parent: str | None = None  # the `name` of the session that started it
    model: str = "model-a"

    def user(self, when: str, text: str) -> Fake:
        self.events.append((at(when), "user", text, None))
        return self

    def agent(self, when: str, text: str, tokens: Tokens | None = None) -> Fake:
        self.events.append((at(when), "assistant", text, tokens))
        return self

    def edit(self, when: str, path: str) -> Fake:
        self.events.append((at(when), "edit", path, None))
        return self

    def run(self, when: str, command: str) -> Fake:
        self.events.append((at(when), "run", command, None))
        return self


def _lines(path: Path, records: list, *, when: dt.datetime | None = None) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"".join(json.dumps(r).encode("utf-8") + b"\n" for r in records))
    return _stamp(path, when)


def _stamp(path: Path, when: dt.datetime | None) -> Path:
    if when:
        os.utime(path, (when.timestamp(), when.timestamp()))
    return path


def _last(fake: Fake) -> dt.datetime:
    return max(event[0] for event in fake.events)


def _patch(path: str) -> str:
    return f"*** Begin Patch\n*** Update File: {path}\n@@\n-a\n+b\n*** End Patch"


class Builder:
    """Writes sessions the way one agent does, under `root` (its data folder)."""

    adapter = ""
    surface: str | None = None
    subagents = True
    usage = True
    cache_write = True
    titles = True
    dated_answers = True  # each answer carries its own time
    extra = {"a_field_from_the_future": {"nested": [1, 2, 3]}}

    def __init__(self, root: Path, surface: str | None = None):
        self.root = root
        if surface is not None:
            self.surface = surface
        self.written: list[Path] = []
        self.unknown = False  # add record types and fields nobody has heard of

    def write(self, *fakes: Fake) -> None:
        for fake in fakes:
            self.written.append(self.one(fake, {f.name: f for f in fakes}))

    def one(self, fake: Fake, others: dict) -> Path:
        raise NotImplementedError

    def path(self) -> Path:
        """Where `dt` should be told to look."""
        return self.root

    def break_format(self) -> None:
        """What an agent update that changes everything would leave behind."""
        for path in self.written:
            when = dt.datetime.fromtimestamp(path.stat().st_mtime, dt.timezone.utc)
            _lines(path, [{"kind": "v99", "blob": "AAAA"}] * 5, when=when)


class Codex(Builder):
    adapter = "codex"
    surface = "cli"
    ORIGINATORS = {"cli": "codex-tui", "desktop": "Codex Desktop", "ide": "codex_vscode"}

    def one(self, fake, others):
        start = fake.events[0][0]
        meta = {"id": ident(fake.name), "session_id": ident(fake.name), "cwd": fake.cwd,
                "originator": self.ORIGINATORS[self.surface], "source": "cli",
                "cli_version": "0.166.0"}
        if fake.parent:
            meta |= {"parent_thread_id": ident(fake.parent), "session_id": ident(fake.parent),
                     "source": {"subagent": {"other": "worker"}}}

        def record(when, kind, payload):
            found = {"timestamp": iso(when), "ordinal": 0, "type": kind, "payload": payload}
            return found | self.extra if self.unknown else found

        def message(when, role, text):
            return record(when, "response_item", {
                "type": "message", "role": role,
                "content": [{"type": "input_text", "text": text}]})

        records = [record(start, "session_meta", meta),
                   message(start, "user", "<environment_context>\n  nolog\n</environment_context>"),
                   record(start, "turn_context", {"cwd": fake.cwd, "collaboration_mode": {
                       "settings": {"model": fake.model}}})]
        for when, kind, text, tokens in fake.events:
            if kind in ("user", "assistant"):
                records.append(message(when, kind, text))
            elif kind == "edit":
                records.append(record(when, "response_item", {
                    "type": "custom_tool_call", "name": "apply_patch",
                    "input": f"*** Begin Patch\n*** Update File: {text}\n*** End Patch"}))
            else:
                records.append(record(when, "event_msg", {
                    "type": "item_completed", "item": {"command": ["bash", "-lc", text]}}))
            if tokens:
                records.append(record(when, "token_usage_record", {"usage": {
                    "input_tokens": tokens.input + tokens.cached + tokens.write,
                    "cached_input_tokens": tokens.cached,
                    "cache_write_input_tokens": tokens.write, "output_tokens": tokens.output}}))
            if self.unknown:
                records.append(record(when, "a_new_record_type", {"anything": True}))
        if fake.title:
            index = self.root / "session_index.jsonl"
            index.parent.mkdir(parents=True, exist_ok=True)
            with index.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps({"id": ident(fake.name),
                                         "thread_name": fake.title}) + "\n")
        name = f"rollout-{start:%Y-%m-%dT%H-%M-%S}-{ident(fake.name)}.jsonl"
        return _lines(self.root / "sessions" / f"{start:%Y/%m/%d}" / name, records,
                      when=_last(fake))


class ClaudeCode(Builder):
    adapter = "claude-code"
    surface = "cli"
    ENTRYPOINTS = {"cli": "cli", "desktop": "claude-desktop", "ide": "claude-vscode"}

    def one(self, fake, others):
        session = ident(fake.parent or fake.name)

        def line(when, kind, message, **extra):
            found = {"type": kind, "timestamp": iso(when), "cwd": fake.cwd, "sessionId": session,
                     "uuid": str(uuid.uuid4()), "entrypoint": self.ENTRYPOINTS[self.surface],
                     "isSidechain": bool(fake.parent), "message": message, **extra}
            return found | self.extra if self.unknown else found

        start = fake.events[0][0]
        records = [line(start, "user", {"role": "user", "content": "nolog"}, isMeta=True)]
        if fake.title:
            records.append({"type": "custom-title", "customTitle": fake.title,
                            "sessionId": session})
        for number, (when, kind, text, tokens) in enumerate(fake.events):
            if kind == "user":
                records.append(line(when, "user", {"role": "user", "content": text}))
                continue
            message = {"role": "assistant", "id": f"msg_{fake.name}_{number}", "model": fake.model}
            if tokens:
                message["usage"] = {"input_tokens": tokens.input, "output_tokens": tokens.output,
                                    "cache_read_input_tokens": tokens.cached,
                                    "cache_creation_input_tokens": tokens.write}
            blocks = {"assistant": {"type": "text", "text": text},
                      "edit": {"type": "tool_use", "name": "Edit", "input": {"file_path": text}},
                      "run": {"type": "tool_use", "name": "Bash", "input": {"command": text}}}
            block = blocks[kind]
            # One line for each block, each repeating the message's usage.
            thinking = {"type": "thinking", "thinking": "not for the summary"}
            records.append(line(when, "assistant", {**message, "content": [thinking]}))
            records.append(line(when, "assistant", {**message, "content": [block]}))
            if block["type"] == "tool_use":
                records.append(line(when, "user", {"role": "user", "content": [
                    {"type": "tool_result", "content": "SECRET TOOL OUTPUT"}]}))
            if self.unknown:
                records.append({"type": "a-new-bookkeeping-line", "sessionId": session})
        folder = self.root / "projects" / "-home-dev-code"
        if fake.parent:
            path = folder / session / "subagents" / f"agent-{fake.name}.jsonl"
        else:
            path = folder / f"{session}.jsonl"
        return _lines(path, records, when=_last(fake))


class Copilot(Builder):
    adapter = "copilot"
    surface = "cli"
    subagents = False  # they are events of the same session
    CLIENTS = {"cli": "github/cli", "desktop": "github/copilot-app",
               "ide": "vscode-agent-host"}

    def one(self, fake, others):
        folder = self.root / "session-state" / ident(fake.name)
        folder.mkdir(parents=True, exist_ok=True)
        lines = [f"id: {ident(fake.name)}", f"cwd: {json.dumps(fake.cwd)}",
                 f"client_name: {self.CLIENTS[self.surface]}"]
        if fake.title:
            lines.append(f"name: {json.dumps(fake.title)}")
        if self.unknown:
            lines.append("a_new_key: {a: 1}")
        (folder / "workspace.yaml").write_text("\n".join(lines) + "\n", encoding="utf-8")

        def event(when, kind, data):
            found = {"id": str(uuid.uuid4()), "timestamp": iso(when), "type": kind, "data": data}
            return found | self.extra if self.unknown else found

        records = [event(fake.events[0][0], "session.start", {
            "context": {"cwd": fake.cwd}, "selectedModel": fake.model,
            "copilotVersion": "1.0.129"})]
        for when, kind, text, tokens in fake.events:
            if kind == "user":
                records.append(event(when, "user.message", {"content": text}))
            elif kind == "assistant":
                records.append(event(when, "assistant.message", {
                    "content": text, "model": fake.model,
                    "outputTokens": tokens.output if tokens else 0}))
            else:
                name, given = (("apply_patch", _patch(text)) if kind == "edit"
                               else ("bash", {"command": text}))
                records.append(event(when, "tool.execution_start", {
                    "toolName": name, "arguments": given}))
            if tokens:
                records.append(event(when, "session.usage_record", {"usage": {
                    "model": fake.model,
                    "inputTokens": tokens.input + tokens.cached + tokens.write,
                    "cacheReadTokens": tokens.cached, "cacheWriteTokens": tokens.write,
                    "outputTokens": tokens.output}}))
            if self.unknown:
                records.append(event(when, "a.new.event", {}))
        return _lines(folder / "events.jsonl", records, when=_last(fake))


class OpenCode(Builder):
    """The current database: `session_v2` and `session_message`."""

    adapter = "opencode"
    surface = None

    def database(self) -> sqlite3.Connection:
        self.root.mkdir(parents=True, exist_ok=True)
        return sqlite3.connect(self.root / "opencode.db")

    def assistant(self, kind: str, text: str, tokens: Tokens | None, model: str) -> dict:
        if kind == "assistant":
            content = [{"type": "reasoning", "text": "not for the summary"},
                       {"type": "text", "text": text}]
        else:
            name, key = ("edit", "filePath") if kind == "edit" else ("bash", "command")
            content = [{"type": "tool", "name": name, "state": {"input": {key: text}}}]
        data = {"content": content, "model": {"id": model, "providerID": "x"}, "cost": 0}
        if tokens:
            data["tokens"] = {"input": tokens.input, "output": tokens.output - tokens.output // 2,
                              "reasoning": tokens.output // 2,
                              "cache": {"read": tokens.cached, "write": tokens.write}}
        return data

    def one(self, fake, others):
        db = self.database()
        with db:
            db.execute("CREATE TABLE IF NOT EXISTS session_v2 (id TEXT, parent_id TEXT, "
                       "directory TEXT, title TEXT, version TEXT, time_created INTEGER, "
                       "time_updated INTEGER)")
            db.execute("CREATE TABLE IF NOT EXISTS session_message (id TEXT, session_id TEXT, "
                       "type TEXT, seq INTEGER, time_created INTEGER, data TEXT)")
            db.execute("INSERT INTO session_v2 VALUES (?, ?, ?, ?, ?, ?, ?)",
                       (ident(fake.name), fake.parent and ident(fake.parent), fake.cwd,
                        fake.title, "2.2.7", ms(fake.events[0][0]), ms(_last(fake))))
            for number, (when, kind, text, tokens) in enumerate(fake.events):
                if kind == "user":
                    role, data = "user", {"text": text}
                else:
                    role, data = "assistant", self.assistant(kind, text, tokens, fake.model)
                if self.unknown:
                    data |= self.extra
                    db.execute("INSERT INTO session_message VALUES (?, ?, ?, ?, ?, ?)",
                               (f"x{number}", ident(fake.name), "a-new-type", number, ms(when),
                                "{}"))
                db.execute("INSERT INTO session_message VALUES (?, ?, ?, ?, ?, ?)",
                           (f"{fake.name}-{number:04}", ident(fake.name), role, number, ms(when),
                            json.dumps(data)))
        db.close()
        return self.root / "opencode.db"

    def break_format(self):
        db = self.database()
        with db:
            db.execute("ALTER TABLE session_message RENAME TO session_event")
        db.close()


class OpenCodeSessionParts(OpenCode):
    """The database from 2.6: an answer's text and tool calls are rows of `session_part`."""

    def assistant(self, kind, text, tokens, model):
        data = super().assistant(kind, text, tokens, model)
        if kind != "assistant":
            name, given = (("patch", {"patchText": _patch(text)}) if kind == "edit"
                           else ("shell", {"command": text}))
            data["content"] = [{"type": "tool", "name": name, "state": {"input": given}}]
        return data

    def one(self, fake, others):
        path = super().one(fake, others)
        db = self.database()
        with db:
            db.execute("CREATE TABLE IF NOT EXISTS session_part (message_id TEXT, "
                       "session_id TEXT, ordinal INTEGER, type TEXT, data TEXT)")
            rows = db.execute("SELECT id, data FROM session_message WHERE session_id = ? "
                              "AND type = 'assistant'", (ident(fake.name),)).fetchall()
            for message, data in rows:
                data = json.loads(data)
                for ordinal, part in enumerate(data["content"]):
                    db.execute("INSERT INTO session_part VALUES (?, ?, ?, ?, ?)",
                               (message, ident(fake.name), ordinal, part["type"],
                                json.dumps(part)))
                data["content"] = []
                db.execute("UPDATE session_message SET data = ? WHERE id = ?",
                           (json.dumps(data), message))
        db.close()
        return path


class OpenCodeParts(OpenCode):
    """The database before that: `session`, `message` and `part`."""

    def one(self, fake, others):
        db = self.database()
        with db:
            db.execute("CREATE TABLE IF NOT EXISTS session (id TEXT, parent_id TEXT, "
                       "directory TEXT, title TEXT, version TEXT, time_updated INTEGER)")
            db.execute("CREATE TABLE IF NOT EXISTS message (id TEXT, session_id TEXT, "
                       "time_created INTEGER, data TEXT)")
            db.execute("CREATE TABLE IF NOT EXISTS part (id TEXT, message_id TEXT, data TEXT)")
            db.execute("INSERT INTO session VALUES (?, ?, ?, ?, ?, ?)",
                       (ident(fake.name), fake.parent and ident(fake.parent), fake.cwd,
                        fake.title, "1.2.0", ms(_last(fake))))
            for number, (when, kind, text, tokens) in enumerate(fake.events):
                message = f"{fake.name}-{number:04}"
                if kind == "user":
                    data, parts = {"role": "user"}, [{"type": "text", "text": text}]
                else:
                    data = self.assistant(kind, text, tokens, fake.model)
                    parts = data.pop("content")
                    data |= {"role": "assistant", "modelID": fake.model}
                    del data["model"]
                if self.unknown:
                    data |= self.extra
                db.execute("INSERT INTO message VALUES (?, ?, ?, ?)",
                           (message, ident(fake.name), ms(when), json.dumps(data)))
                for index, part in enumerate(parts):
                    db.execute("INSERT INTO part VALUES (?, ?, ?)",
                               (f"{message}-{index}", message, json.dumps(part)))
        db.close()
        return self.root / "opencode.db"

    def break_format(self):
        db = self.database()
        with db:
            db.execute("ALTER TABLE part RENAME TO blocks")
        db.close()


class OpenCodeFiles(OpenCode):
    """The oldest store: JSON files under `storage/`."""

    def one(self, fake, others):
        storage = self.root / "storage"
        session = ident(fake.name)

        def save(path: Path, data: dict, when: dt.datetime) -> Path:
            if self.unknown:
                data = data | self.extra
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(data), encoding="utf-8")
            return _stamp(path, when)

        for number, (when, kind, text, tokens) in enumerate(fake.events):
            message = f"{fake.name}-{number:04}"
            if kind == "user":
                data, parts = {"role": "user"}, [{"type": "text", "text": text}]
            else:
                data = self.assistant(kind, text, tokens, fake.model)
                parts = data.pop("content")
                del data["model"]
                data |= {"role": "assistant", "modelID": fake.model}
            data |= {"id": message, "time": {"created": ms(when)}}
            save(storage / "message" / session / f"{message}.json", data, when)
            for index, part in enumerate(parts):
                save(storage / "part" / message / f"{index}.json", part, when)
        return save(storage / "session" / "p1" / f"{session}.json", {
            "id": session, "parentID": fake.parent and ident(fake.parent),
            "directory": fake.cwd, "title": fake.title,
            "time": {"created": ms(fake.events[0][0]), "updated": ms(_last(fake))}}, _last(fake))

    def break_format(self):
        for path in (self.root / "storage" / "message").rglob("*.json"):
            when = dt.datetime.fromtimestamp(path.stat().st_mtime, dt.timezone.utc)
            path.write_text('{"v": 99}', encoding="utf-8")
            _stamp(path, when)


class GeminiCli(Builder):
    adapter = "gemini-cli"
    surface = "cli"
    cache_write = False

    def records(self, fake) -> tuple[dict, list]:
        session = ident(fake.name)
        header = {"sessionId": session, "projectHash": "0" * 64,
                  "startTime": iso(fake.events[0][0]), "lastUpdated": iso(_last(fake)),
                  "kind": "subagent" if fake.parent else "main"}
        messages = []
        for number, (when, kind, text, tokens) in enumerate(fake.events):
            message = {"id": f"m{number}", "timestamp": iso(when)}
            if kind == "user":
                message |= {"type": "user", "content": [{"text": text}]}
            else:
                message |= {"type": "gemini", "model": fake.model, "content": "", "toolCalls": []}
                if kind == "assistant":
                    message["content"] = text
                else:
                    name, key = (("replace", "file_path") if kind == "edit"
                                 else ("run_shell_command", "command"))
                    message["toolCalls"] = [{"name": name, "args": {key: text}}]
                if tokens:
                    thoughts = tokens.output // 2
                    message["tokens"] = {
                        "input": tokens.input + tokens.cached, "cached": tokens.cached,
                        "output": tokens.output - thoughts, "thoughts": thoughts, "tool": 0}
            if self.unknown:
                message |= self.extra
            messages.append(message)
        return header, messages

    def folder(self, fake) -> Path:
        slug = fake.cwd.replace("\\", "/").rsplit("/", 1)[-1].lower() or "project"
        folder = self.root / "tmp" / slug
        folder.mkdir(parents=True, exist_ok=True)
        (folder / ".project_root").write_text(fake.cwd, encoding="utf-8")
        chats = folder / "chats"
        return chats / ident(fake.parent) if fake.parent else chats

    def file_name(self, fake) -> str:
        if fake.parent:
            return ident(fake.name)
        return f"session-{fake.events[0][0]:%Y-%m-%dT%H-%M}-{ident(fake.name)[:8]}"

    def one(self, fake, others):
        header, messages = self.records(fake)
        records = [header]
        for message in messages:
            # A message is written again when its tokens arrive.
            records += [{**message, "tokens": None}, message]
        if fake.title:
            records.append({"$set": {"summary": fake.title}})
        if self.unknown:
            records.append({"$aNewKindOfUpdate": {}})
        return _lines(self.folder(fake) / f"{self.file_name(fake)}.jsonl", records,
                      when=_last(fake))


class GeminiCliLegacy(GeminiCli):
    """One JSON object per session."""

    def one(self, fake, others):
        header, messages = self.records(fake)
        if fake.title:
            header["summary"] = fake.title
        path = self.folder(fake) / f"{self.file_name(fake)}.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({**header, "messages": messages}), encoding="utf-8")
        return _stamp(path, _last(fake))

    def break_format(self):
        for path in self.written:
            when = dt.datetime.fromtimestamp(path.stat().st_mtime, dt.timezone.utc)
            path.write_text('{"version": 99, "turns": []}', encoding="utf-8")
            _stamp(path, when)


class Antigravity(Builder):
    """The transcript under `brain/`, in pieces and whole, and the history beside it."""

    adapter = "antigravity"
    surface = "desktop"
    subagents = False
    cache_write = False
    transcript = True
    FOLDERS = {"desktop": "antigravity", "ide": "antigravity-ide", "cli": "antigravity-cli"}

    def path(self):
        return self.root / self.FOLDERS[self.surface]

    def records(self, fake, *, short: bool = False) -> list:
        def encoded(value):  # the shortened log stores each argument as JSON text
            return json.dumps(value) if short else value

        found = []

        def step(when, source, kind, **more):
            record = {"step_index": len(found), "source": source, "type": kind,
                      "status": "DONE", "created_at": iso(when)} | more
            found.append(record | self.extra if self.unknown else record)

        for when, kind, text, tokens in fake.events:
            if kind == "user":
                step(when, "USER_EXPLICIT", "USER_INPUT", content=(
                    f"<USER_REQUEST>\n{text}\n</USER_REQUEST>\n"
                    "<ADDITIONAL_METADATA>\nnot for the summary\n</ADDITIONAL_METADATA>"))
                continue
            more = {"model": fake.model}
            if kind == "assistant":
                more["content"] = text
            else:
                name, key = (("write_file", "Path") if kind == "edit"
                             else ("run_command", "CommandLine"))
                more["tool_calls"] = [{"name": name, "args": {key: encoded(text)}}]
            if tokens:
                more |= {"input_tokens": tokens.input, "cache_read_tokens": tokens.cached,
                         "output_tokens": tokens.output}
            step(when, "MODEL", "PLANNER_RESPONSE", **more)
            if kind != "assistant":
                step(when, "MODEL", "GENERIC", content="SECRET TOOL OUTPUT", exit_code=0)
            if self.unknown:
                step(when, "SYSTEM", "A_NEW_KIND", payload={"a": 1})
        return found

    def one(self, fake, others):
        base, session = self.path(), ident(fake.name)
        history = base / "history.jsonl"
        base.mkdir(parents=True, exist_ok=True)
        asked = [{"display": "/model", "timestamp": ms(fake.events[0][0]), "type": "slash_command",
                  "workspace": fake.cwd, "conversationId": session}]
        asked += [{"display": text, "timestamp": ms(when), "workspace": fake.cwd,
                   "conversationId": session}
                  for when, kind, text, _ in fake.events if kind == "user"]
        latest = _last(fake)
        with history.open("ab") as handle:
            handle.write(b"".join(json.dumps(r).encode() + b"\n" for r in asked))
        _stamp(history, latest)
        if fake.title:
            note = base / "annotations" / f"{session}.pbtxt"
            note.parent.mkdir(parents=True, exist_ok=True)
            quoted = fake.title.replace("\\", "\\\\").replace('"', '\\"')
            note.write_text(f'title: "{quoted}"\nlast_user_view_time {{ seconds: 1 }}\n',
                            encoding="utf-8")
        if not self.transcript:  # only what was asked, and the agent's own write-up
            walkthrough = base / "brain" / session / "walkthrough.md"
            walkthrough.parent.mkdir(parents=True, exist_ok=True)
            walkthrough.write_text("# Walkthrough\n" + "\n".join(
                text for _, kind, text, _ in fake.events if kind == "assistant"), encoding="utf-8")
            _stamp(walkthrough, latest)
            return history
        logs = base / "brain" / session / ".system_generated" / "logs"
        records = self.records(fake)
        _lines(logs / "chunks" / "transcript_full" / "00000000.jsonl", records, when=latest)
        _lines(logs / "transcript.jsonl", self.records(fake, short=True), when=latest)
        return _lines(logs / "transcript_full.jsonl", records, when=latest)

    def break_format(self):
        for path in self.path().rglob("*.jsonl"):
            when = dt.datetime.fromtimestamp(path.stat().st_mtime, dt.timezone.utc)
            _lines(path, [{"kind": "v99"}] * 3, when=when)


class AntigravityNoTranscript(Antigravity):
    transcript = False
    usage = False


class Declarative(Builder):
    """An agent only a YAML spec knows about (fixtures/harness/example-agent.yaml)."""

    adapter = "example-agent"
    surface = "cli"

    def one(self, fake, others):
        records = []
        for number, (when, kind, text, tokens) in enumerate(fake.events):
            record = {"sid": ident(fake.name), "ts": iso(when), "cwd": fake.cwd}
            if fake.parent:
                record["parent"] = ident(fake.parent)
            if fake.title:
                record["title"] = fake.title
            if kind in ("user", "assistant"):
                record |= {"type": "message", "role": {"user": "human", "assistant": "bot"}[kind],
                           "content": [{"type": "text", "text": text}]}
            else:
                name, key = ("write", "path") if kind == "edit" else ("sh", "command")
                record |= {"type": "tool_call", "tool": {"name": name, "args": {key: text}}}
            if tokens:
                record["usage"] = {
                    "id": f"{fake.name}-{number}", "model": fake.model,
                    "input_tokens": tokens.input + tokens.cached + tokens.write,
                    "cache_read": tokens.cached, "cache_write": tokens.write,
                    "output_tokens": tokens.output}
            if self.unknown:
                record |= self.extra
            records.append(record)
        return _lines(self.root / f"{ident(fake.name)}.jsonl", records, when=_last(fake))
