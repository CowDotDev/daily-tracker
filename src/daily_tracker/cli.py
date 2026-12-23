"""The `dt` command. It parses arguments and prints; the work is in the modules.

With --json every response is one object with `ok` and `vault_id`.
"""

from __future__ import annotations

import contextlib
import difflib
import io
import json
import os
import re
import sys
from pathlib import Path
from typing import Annotated, List, Optional

import typer
from typer.core import TyperGroup

from . import device_config, discovery, markdown, settings, vault, yamlio
from . import cli_ask, cli_harness, cli_llm, cli_tags, cli_updates
from .ctx import Ctx, configured_vaults, open_ctx
from .errors import DtError

class _CaptureByDefault(TyperGroup):
    """`dt "text"` captures: an unknown first word is the start of the text."""

    def resolve_command(self, ctx, args):
        if args and not args[0].startswith("-") and self.get_command(ctx, args[0]) is None:
            args = ["quick", *args]
        return super().resolve_command(ctx, args)


app = typer.Typer(
    cls=_CaptureByDefault, add_completion=False, no_args_is_help=True,
    pretty_exceptions_enable=False,
    help='daily-tracker: notes on top of an Obsidian vault. `dt "text"` adds a log entry; '
         '"t: ", "th: ", "m: ", "n: " and "s: " pick another kind.')
vault_app = typer.Typer(no_args_is_help=True, help="The vault on this device.")
settings_app = typer.Typer(no_args_is_help=True, help="Read and change settings.")
schedule_app = typer.Typer(no_args_is_help=True,
                           help="The system job that runs when the app does not.")
app.add_typer(vault_app, name="vault")
app.add_typer(settings_app, name="settings")
app.add_typer(schedule_app, name="schedule")
app_app = typer.Typer(no_args_is_help=True, help="The desktop app.")
app.add_typer(app_app, name="app")

_options = {"vault": None, "json": False}

Json = Annotated[bool, typer.Option("--json", help="Print one JSON object.")]
Scope = Annotated[Optional[str], typer.Option("--scope", help="vault or device")]


@app.callback()
def _global(
    selector: Annotated[Optional[str], typer.Option("--vault", help="Vault ID or name.")] = None,
    as_json: Json = False,
) -> None:
    _options.update(vault=selector, json=as_json)


def _known_vault_id() -> str | None:
    """The vault to name in a response that did not need to open one."""
    with contextlib.suppress(DtError, OSError):
        config = device_config.load()
        return config and config["active_vault"]
    return None


class _Response:
    def __init__(self, as_json: bool):
        self.json = as_json or _options["json"]
        self.vault_id: str | None = None

    def open(self) -> Ctx:
        ctx = open_ctx(_options["vault"])
        self.vault_id = ctx.vault.vault_id
        return ctx

    def send(self, data: dict, lines: list[str]) -> None:
        if self.json:
            vault_id = data.get("vault_id") or self.vault_id or _known_vault_id()
            _print_json({"ok": True, **data, "vault_id": vault_id})
        else:
            for line in lines:
                typer.echo(line)


def _print_json(data: dict) -> None:
    typer.echo(json.dumps(data, ensure_ascii=False))


@contextlib.contextmanager
def _responding(as_json: bool):
    response = _Response(as_json)
    try:
        yield response
    except (DtError, OSError) as error:
        if isinstance(error, DtError):
            code, message, vault_id = error.code, error.message, error.vault_id
        else:
            text = f"{error.strerror}: {error.filename}" if error.strerror else str(error)
            code, message, vault_id = "io_error", text, None
        if response.json:
            vault_id = vault_id or response.vault_id or _known_vault_id()
            _print_json({"ok": False, "vault_id": vault_id,
                         "error": {"code": code, "message": message}})
        else:
            typer.echo(f"dt: {message}", err=True)
        raise typer.Exit(1) from None


def _shown(value) -> str:
    return value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)


# --- init, vault, registry, migrate, doctor ---------------------------------


@app.command()
def init(
    path: Annotated[Optional[str], typer.Option("--vault", help="The vault folder.")] = None,
    name: Annotated[Optional[str], typer.Option(help="Vault name; default: folder name.")] = None,
    preset: Annotated[Optional[str], typer.Option(help="work or personal (default).")] = None,
    as_json: Json = False,
) -> None:
    """Set up a vault on this device, or adopt one that synced here."""
    from . import init_vault
    from .platform import layout

    with _responding(as_json) as response:
        result = init_vault.init(path, name=name, preset=preset)
        if layout.managed():  # installed, so the job can name a dt that stays where it is
            _install_fallback_job(result["changes"], result["warnings"])
        lines = [f"{result['action'].capitalize()} vault {result['name']} at {result['path']}"]
        lines += [f"  {change}" for change in result["changes"]]
        lines += [f"  warning: {warning}" for warning in result["warnings"]]
        response.send(result, lines)


def _install_fallback_job(changes: list[str], warnings: list[str]) -> None:
    """The job that runs what is due when the app does not (§15.2)."""
    from .platform import scheduler

    try:
        done = scheduler.install()
    except (DtError, OSError) as error:
        warnings.append(f"the fallback job was not installed: {error}")
    else:
        if done["changed"]:
            changes.append(f"installed the fallback job ({done['backend']})")


@vault_app.command("show")
def vault_show(as_json: Json = False) -> None:
    """The vault this device uses."""
    with _responding(as_json) as response:
        ctx = response.open()
        marker = ctx.vault.marker()
        devices = discovery.list_devices(ctx.vault.root)
        names = {d["device_id"]: d.get("name") or d["device_id"] for d in devices}
        values = ctx.settings()
        primary = values["flows.primary_device"]
        from .platform import hotkey

        data = {
            "name": marker.name,
            "path": str(ctx.vault.root),
            "schema_version": marker.schema_version,
            "read_only": marker.read_only,
            "device": {"device_id": ctx.device.device_id, "name": ctx.device.name,
                       "os": ctx.device.os},
            "primary_device": primary,
            "devices": [{"device_id": d["device_id"], "name": names[d["device_id"]],
                         "os": d.get("os"),
                         "last_seen": str(d["last_seen"]) if d.get("last_seen") else None}
                        for d in devices],
            # What to add to the desktop so the capture key works, where it must be.
            "hotkey_hint": hotkey.hint(values["hotkey"]),
        }
        response.send(data, [
            f"{marker.name}  {ctx.vault.root}",
            f"  id          {ctx.vault.vault_id}",
            f"  format      {marker.schema_version}" + (" (read only)" if marker.read_only else ""),
            f"  this device {ctx.device.name} ({ctx.device.device_id})",
            f"  flows run on {names.get(primary, primary or 'no device')}",
        ])


@app.command("registry")
def show_registry(as_json: Json = False) -> None:
    """Note types and entry kinds of the vault."""
    from . import discovery, markdown, registry, vault

    with _responding(as_json) as response:
        ctx = response.open()
        types = registry.load(ctx.vault.root)
        data = types.as_json()
        # What a template lays out, for the app to say before the note is made.
        for name, note in types.note_types.items():
            text = vault.read(ctx, f"{discovery.TEMPLATES}/{note.template}") or ""
            data["note_types"][name]["headings"] = [
                line[3:].strip() for line in markdown.split_lines(text) if line.startswith("## ")]
        response.send(data, [
            "note types:  " + ", ".join(types.note_types),
            "entry kinds: " + ", ".join(types.entry_kinds),
        ])


@app.command()
def migrate(as_json: Json = False) -> None:
    """Upgrade an older vault to the current format."""
    from . import migrate as migrations

    with _responding(as_json) as response:
        result = migrations.migrate(response.open())
        done = f"upgraded from {result['from']}" if result["applied"] else "nothing to migrate"
        response.send(result, [f"Vault format {result['to']}: {done}."])


@app.command()
def doctor(
    quick: Annotated[bool, typer.Option(
        "--quick", help="Only whether this dt works; the check an update runs.")] = False,
    as_json: Json = False,
) -> None:
    """Check tools, settings and the vault."""
    from . import doctor as checks

    with _responding(as_json) as response:
        result = checks.quick() if quick else checks.run(_options["vault"])
        response.send(result, [
            f"{c['status']:4}  {c['name']}: {c['detail']}" for c in result["checks"]])
    if not result["healthy"]:
        raise typer.Exit(1)


# --- settings -----------------------------------------------------------------


def _check_scope(scope: str | None, required: bool = False) -> None:
    if (scope is None and required) or (scope is not None and scope not in settings.SCOPES):
        raise DtError("bad_scope", "--scope must be vault or device")


@settings_app.command("schema")
def settings_schema(as_json: Json = False) -> None:
    """Every setting, with its type, default and label."""
    with _responding(as_json) as response:
        # Choices are long lists, so only a program that reads JSON gets them.
        extra = {"choices": settings.choices()} if response.json else {}
        response.send({"schema": settings.schema(), **extra}, [
            f"{key}  [{', '.join(rule['x-scopes'])}]  default {_shown(rule['default'])}"
            for key, rule in settings.definitions().items()])


@settings_app.command("get")
def settings_get(
    scope: Scope = None,
    key: Annotated[Optional[str], typer.Option("--key")] = None,
    as_json: Json = False,
) -> None:
    """Effective values, or with --scope only what that scope sets."""
    with _responding(as_json) as response:
        _check_scope(scope)
        ctx = response.open()
        marker = ctx.vault.marker()
        if scope is None:
            merged = ctx.settings()
            values, sources, problems = merged.values, merged.sources, merged.problems
        else:
            tree = marker.settings if scope == "vault" else ctx.device.settings
            values, problems = settings.scope_values(tree, scope)
            sources = dict.fromkeys(values, scope)
        data = {"base_hash": marker.sha, "problems": problems}
        if scope is None:
            # What each scope sets by itself, for a window that shows them apart.
            data["vault_values"] = settings.scope_values(marker.settings, "vault")[0]
            data["device_values"] = settings.scope_values(ctx.device.settings, "device")[0]
        if key is None:
            data |= {"values": values, "sources": sources}
            lines = [f"{k} = {_shown(v)}  ({sources[k]})" for k, v in values.items()]
        else:
            base, inner = settings.resolve_key(key)
            value = values.get(base)
            for part in inner:
                value = value.get(part) if isinstance(value, dict) else None
            data |= {"key": key, "value": value, "source": sources.get(base)}
            lines = [_shown(value)]
        response.send(data, lines + [f"warning: {p}" for p in problems])


def _change_vault(ctx: Ctx, change, base_hash: str | None) -> None:
    """Rewrite the settings block of vault.md, keeping its comments."""
    def rewrite(text: str, eol: str) -> str:
        if base_hash and discovery.text_digest(text) != base_hash:
            raise DtError("changed", "vault.md changed since you read it; read it again")
        block = markdown.read_block(text)
        if block is None:
            text = f"{text.rstrip()}{eol}{eol}```{markdown.VAULT_BLOCK}{eol}```{eol}"
            block = ""
        tree = yamlio.load_editable(block)
        tree = {} if tree is None else tree
        if not change(tree):
            return text
        return markdown.replace_block(text, yamlio.dump(tree) if tree else "", eol)

    vault.edit(ctx, discovery.MARKER, rewrite)


def _change_settings(response: _Response, scope: str | None, key: str, change,
                     base_hash: str | None) -> tuple[Ctx, list[str]]:
    """Make one change; returns the context and what to warn about."""
    _check_scope(scope, required=True)
    ctx = response.open()
    if scope == "vault":
        _change_vault(ctx, change, base_hash)
        if settings.lookup(ctx.device.settings, key, None) is not None:
            return ctx, [f"this device overrides {key}, so the change does not apply here"]
    else:
        if base_hash:
            raise DtError("bad_scope", "--base-hash only applies to --scope vault")
        announces = key in ("backup", "backup.mode")
        with device_config.editing() as config:
            change(config["settings"])
            if announces and settings.lookup(config["settings"], "backup.mode", None) \
                    == "git-remote":
                from . import backup

                backup.refuse_second_pusher(ctx)  # raising leaves the config as it was
        if announces:
            from . import backup

            backup.publish_mode(response.open())
        if key == "launch_at_login":
            return ctx, _apply_login(response.open())
    return ctx, []


def _apply_login(ctx: Ctx) -> list[str]:
    """Add or remove the sign-in entry of an installed app at once."""
    from .platform import app_install

    if app_install.set_login(ctx.settings()["launch_at_login"]):
        return []
    return ["the app is not installed here yet; this applies when it is"]


BaseHash = Annotated[Optional[str], typer.Option(
    "--base-hash", help="Refuse if vault.md changed since `settings get`.")]


@settings_app.command("set")
def settings_set(
    key: Annotated[str, typer.Option("--key")],
    value: Annotated[str, typer.Option("--value")],
    scope: Scope = None,
    base_hash: BaseHash = None,
    as_json: Json = False,
) -> None:
    """Set one value. Lists and maps are written as [a, b] and {k: v}."""
    with _responding(as_json) as response:
        parsed = settings.parse_value(key, value)

        def change(tree) -> bool:
            settings.change(tree, scope, key, parsed)
            return True

        ctx, warnings = _change_settings(response, scope, key, change, base_hash)
        response.send({"scope": scope, "key": key, "value": parsed, "warnings": warnings,
                       # Lets the next change check against what this one wrote.
                       "base_hash": ctx.vault.marker().sha},
                      [f"{key} = {_shown(parsed)}  ({scope})"]
                      + [f"warning: {w}" for w in warnings])


@settings_app.command("unset")
def settings_unset(
    key: Annotated[str, typer.Option("--key")],
    scope: Scope = None,
    base_hash: BaseHash = None,
    as_json: Json = False,
) -> None:
    """Remove a value, so the next one applies."""
    with _responding(as_json) as response:
        removed = []

        def change(tree) -> bool:
            removed[:] = [settings.unset(tree, scope, key)]
            return removed[0]

        ctx, warnings = _change_settings(response, scope, key, change, base_hash)
        was = bool(removed and removed[0])
        response.send({"scope": scope, "key": key, "removed": was, "warnings": warnings,
                       "base_hash": ctx.vault.marker().sha},
                      [f"{key} removed from {scope}" if was else f"{key} was not set"])


# --- capture ------------------------------------------------------------------

Words = Annotated[Optional[List[str]], typer.Argument(help="The text; quotes are optional.")]
FromStdin = Annotated[bool, typer.Option("--stdin", help="Read the text from standard input.")]
Due = Annotated[Optional[str], typer.Option(help="2027-01-15, today, friday, +3d.")]
Via = Annotated[str, typer.Option(
    "--via", envvar="DT_VIA", help="Who is capturing: app, cli, prompt or harness:<name>.")]
Open = Annotated[Optional[str], typer.Option("--open", help="app, obsidian or none.")]


def _input_bytes() -> bytes:
    from .capture import MAX_INPUT

    data = sys.stdin.buffer.read(MAX_INPUT * 4 + 1)
    if len(data) > MAX_INPUT * 4:
        raise DtError("too_large", "the input is too large for a note")
    return data


def _input_text(data: bytes | None = None) -> str:
    try:
        return (_input_bytes() if data is None else data).decode("utf-8-sig")
    except UnicodeDecodeError:
        raise DtError("not_utf8", "the input is not UTF-8 text") from None


def _text(words: list[str] | None, stdin: bool) -> str:
    if words and stdin:
        raise DtError("bad_option", "give the text or --stdin, not both")
    return _input_text() if stdin else " ".join(words or [])


def _origin(via: str):
    from .capture_log import Origin

    try:
        cwd = Path.cwd()
    except OSError:  # the folder was deleted under us
        cwd = None
    return Origin(via, cwd)


def _captured(response: _Response, result, extra: dict | None = None) -> None:
    data = result.as_json() | (extra or {})
    if result.queued:
        lines = [f"Queued: written after you update ({result.queued} waiting)"]
    elif result.section:
        lines = [f"Saved to {result.section} · {result.time}"]
    else:
        lines = [f"Created {result.path}" + (" (linked)" if result.linked_in else "")]
    if result.redactions:
        found = ", ".join(f"{r['count']} {r['kind']}" for r in result.redactions)
        lines.append(f"Redacted: {found}")
    lines += [f"warning: {w}" for w in data["warnings"]]
    response.send(data, lines)


def _entry(kind: str, words, stdin: bool, due: str | None, via: str, as_json: bool) -> None:
    from . import capture

    with _responding(as_json) as response:
        text = _text(words, stdin)
        ctx = response.open()
        _captured(response, capture.capture_entry(ctx, kind, text, due=due, origin=_origin(via)))


def _opener(how: str):
    if how not in ("app", "obsidian", "none"):
        raise DtError("bad_option", "--open must be app, obsidian or none")
    return how


def _open(ctx: Ctx, path: str, how: str) -> tuple[str | None, list[str]]:
    """Open a note; a failure is only a warning."""
    if how == "none":
        return None, []
    from .platform import launch

    target = ctx.vault.root / path
    warnings = []
    try:
        if how == "obsidian":
            return launch.open_obsidian(target), []
        try:
            if _open_in_app(ctx, path):
                return "app", []
        except DtError as error:
            warnings.append(error.message)
        return launch.open_editor(target), warnings
    except DtError as error:
        return None, [*warnings, error.message]


def _open_in_app(ctx: Ctx, path: str) -> bool:
    """Show a note in the app's editor, starting the app if it is not running.

    False when there is no app to use, so that your own editor opens instead.
    """
    from .platform import ipc, launch

    try:
        ipc.send("open_editor", vault_id=ctx.vault.vault_id, path=path)
    except ipc.NotRunning:
        # A second vault is not the app's: it would not find the note.
        if ctx.vault.vault_id != _known_vault_id():
            return False
        return launch.start_app("--open", "editor", "--path", path)
    return True


def _note(type_name: str, words, *, via: str, as_json: bool, body=None, open_how=None,
          auto_open: bool = False, tidy: bool = False, **options) -> None:
    """Create a titled note. `body` is read only after the vault opened."""
    from . import capture
    from .platform import launch

    with _responding(as_json) as response:
        ctx = response.open()
        how = _opener(open_how) if open_how else None
        extra = body() if body else {}
        title, warned = " ".join(words or []), []
        if tidy:
            from .flows import meeting as notes

            extra["body"], warned = notes.tidy(ctx, title, extra.get("body", ""))
        result = capture.capture_note(ctx, type_name, title,
                                      origin=_origin(via), **options, **extra)
        result.warnings += warned
        if how is None and auto_open and not response.json and launch.interactive():
            how = ctx.settings()["meeting.open_in"]
        opened, warnings = _open(ctx, result.path, how or "none")
        result.warnings += warnings
        _captured(response, result, {"opened": opened})


@app.command("quick", hidden=True)
def quick(words: Words = None, via: Via = "cli", as_json: Json = False) -> None:
    """`dt "text"`: a log entry, or what the prefix says."""
    from . import capture, registry
    from .platform import clipboard

    with _responding(as_json) as response:
        words = words or []
        meant = _mistyped(words[0]) if words else None
        if meant:
            raise DtError("unknown_command",
                          f"no command {words[0]!r}; did you mean `dt {meant}`? "
                          "To log these words, use `dt log`.")
        ctx = response.open()
        types = registry.load(ctx.vault.root)
        text = " ".join(words)
        kind, rest = capture.split_prefix(types, text)
        if kind is None:
            kind, rest = capture.default_kind(types), text
        if kind in types.entry_kinds:
            result = capture.capture_entry(ctx, kind, rest, origin=_origin(via))
        else:
            body = ""
            if types.note_type(kind).clipboard and rest:
                body = clipboard.read_text()
            result = capture.capture_note(ctx, kind, rest, body=body, origin=_origin(via))
        _captured(response, result)


@app.command("log")
def log(words: Words = None, stdin: FromStdin = False, via: Via = "cli",
        as_json: Json = False) -> None:
    """Add a log entry to today's note (short: l)."""
    _entry("log", words, stdin, None, via, as_json)


@app.command("thought")
def thought(words: Words = None, stdin: FromStdin = False, via: Via = "cli",
            as_json: Json = False) -> None:
    """Add a thought (short: th)."""
    _entry("thought", words, stdin, None, via, as_json)


_TODO_REF = re.compile(r"\d{1,7}|[0-9a-f]{12}")


@app.command("todo")
def todo(words: Words = None, due: Due = None, stdin: FromStdin = False, via: Via = "cli",
         as_json: Json = False) -> None:
    """Add a todo (short: t). `todo list` shows open ones, `todo done 2` ticks one."""
    words = words or []
    refs = words[1:] if words[:1] == ["done"] else []
    if not stdin and words in ([], ["list"]):
        _todo_list(as_json)
    elif words == ["done"] or (refs and all(_TODO_REF.fullmatch(r) for r in refs)):
        _todo_done(refs, as_json)
    else:
        _entry("todo", words, stdin, due, via, as_json)


def _todo_list(as_json: bool) -> None:
    from . import todos

    with _responding(as_json) as response:
        found = todos.list_todos(response.open())
        lines = []
        for item in found:
            due = f"  (due {item.due}{', overdue' if item.overdue else ''})" if item.due else ""
            text = item.text if not item.due else item.text.replace(f"📅 {item.due}", "").rstrip()
            lines.append(f"{item.number:3}  {text}{due}")
        response.send({"todos": [t.as_json() for t in found]}, lines or ["No open todos."])


def _todo_done(refs: list[str], as_json: bool) -> None:
    from . import todos

    with _responding(as_json) as response:
        if not refs:
            raise DtError("bad_option", "which one? `dt todo done <number>`, see `dt todo list`")
        ctx = response.open()
        ticked = [todos.done(ctx, ref) for ref in refs]
        lines = [f"Done: {item['text']}" for item in ticked]
        lines += [f"warning: {w}" for item in ticked for w in item["warnings"]]
        response.send({"done": ticked}, lines)


@app.command("meeting")
def meeting(
    words: Words = None,
    notes: Annotated[Optional[str], typer.Option(help="Text for Notes; - reads stdin.")] = None,
    tidy: Annotated[bool, typer.Option(
        "--tidy", help="Have the model tidy the notes (one small paid call).")] = False,
    open_how: Open = None,
    via: Via = "cli",
    as_json: Json = False,
) -> None:
    """Start a meeting note and link it from today (short: m)."""
    def body() -> dict:
        text = _input_text() if notes == "-" else notes or ""
        return {"body": text, "section": "Notes"}

    _note("meeting", words, via=via, as_json=as_json, body=body, open_how=open_how,
          auto_open=True, tidy=tidy)


@app.command("note")
def note(
    words: Words = None,
    stdin: FromStdin = False,
    file: Annotated[Optional[Path], typer.Option(help="Take the text from a file.")] = None,
    editor: Annotated[bool, typer.Option("--editor", help="Open it to write.")] = False,
    via: Via = "cli",
    as_json: Json = False,
) -> None:
    """Save a longer note and link it from today."""
    def body() -> dict:
        if sum((stdin, file is not None, editor)) > 1:
            raise DtError("bad_option", "choose one of --stdin, --file and --editor")
        if file is not None:
            return {"body": _input_text(_file_bytes(file))}
        return {"body": _input_text()} if stdin else {}

    _note("note", words, via=via, as_json=as_json, body=body,
          open_how="app" if editor else None)


def _file_bytes(file: Path) -> bytes:
    from .capture import MAX_INPUT

    try:
        with file.expanduser().open("rb") as handle:
            data = handle.read(MAX_INPUT * 4 + 1)
    except OSError as error:
        raise DtError("no_file", f"cannot read {file}: {error.strerror}") from None
    if len(data) > MAX_INPUT * 4:
        raise DtError("too_large", f"{file.name} is too large for a note")
    if b"\0" in data:
        raise DtError("not_utf8", f"{file.name} is not a text file")
    return data


@app.command("snip")
def snip(
    words: Words = None,
    lang: Annotated[Optional[str], typer.Option(help="Default: from the file name.")] = None,
    file: Annotated[Optional[Path], typer.Option(help="Take the code from a file.")] = None,
    clip: Annotated[bool, typer.Option("--clip", help="Take it from the clipboard.")] = False,
    source: Annotated[Optional[str], typer.Option(help="Where the code came from.")] = None,
    editor: Annotated[bool, typer.Option("--editor", help="Open it to write.")] = False,
    via: Via = "cli",
    as_json: Json = False,
) -> None:
    """Save a code snippet (from stdin unless said otherwise)."""
    def body() -> dict:
        if sum((clip, file is not None, editor)) > 1:
            raise DtError("bad_option", "choose one of --file, --clip and --editor")
        found = {"lang": lang or "", "source": source or ""}
        if file is not None:
            from .capture import language_of

            found["lang"] = lang or language_of(file.name)
            found["source"] = source or file.name
            code = _input_text(_file_bytes(file))
        elif clip:
            from .platform import clipboard

            code = clipboard.read_text()
        elif sys.stdin is not None and not sys.stdin.isatty():
            code = _input_text()
        else:
            code = ""
        if editor:  # code that was piped in goes in; without any, you write it there
            return found | ({"body": code} if code.strip() else {})
        if not code.strip():
            raise DtError("empty", "no code: pipe it in, or use --file, --clip or --editor")
        return found | {"body": code}

    _note("snippet", words, via=via, as_json=as_json, body=body,
          open_how="app" if editor else None)


@app.command("add")
def add(
    kind: Annotated[str, typer.Argument(help="An entry kind or note type of the vault.")],
    words: Words = None,
    due: Due = None,
    stdin: FromStdin = False,
    via: Via = "cli",
    as_json: Json = False,
) -> None:
    """Capture any kind the vault defines, including ones you added."""
    from . import capture, registry

    with _responding(as_json) as response:
        ctx = response.open()
        types = registry.load(ctx.vault.root)
        if kind in types.entry_kinds:
            result = capture.capture_entry(ctx, kind, _text(words, stdin), due=due,
                                           origin=_origin(via))
        elif kind in types.note_types:
            if due:
                raise DtError("bad_option", "--due only applies to todos")
            result = capture.capture_note(ctx, kind, " ".join(words or []),
                                          body=_input_text() if stdin else "",
                                          origin=_origin(via))
        else:
            known = ", ".join([*types.entry_kinds, *types.note_types])
            raise DtError("unknown_kind", f"no kind called {kind!r}. Known: {known}")
        _captured(response, result)


for _short, _function in (("l", log), ("t", todo), ("th", thought), ("m", meeting)):
    app.command(_short, hidden=True)(_function)


# --- whole notes ------------------------------------------------------------

NotePath = Annotated[str, typer.Option("--path", help="Vault-relative path of the note.")]


@app.command("edit")
def edit(
    what: Annotated[Optional[str], typer.Argument(
        help="today (default), yesterday, a path, or words from the title.")] = None,
    open_how: Open = None,
    as_json: Json = False,
) -> None:
    """Open a note to write in it."""
    from . import notes

    with _responding(as_json) as response:
        ctx = response.open()
        how = _opener(open_how or "app")
        path = notes.find(ctx, what or "today")
        opened, warnings = _open(ctx, path, how)
        response.send({"path": path, "opened": opened, "warnings": warnings},
                      [path] + [f"warning: {w}" for w in warnings])


@app.command("read")
def read(path: NotePath, as_json: Json = False) -> None:
    """Print a note exactly; with --json also the hash `write` needs."""
    from . import notes

    with _responding(as_json) as response:
        ctx = response.open()
        result = notes.read(ctx, path)
        if response.json:
            from . import editing

            response.send(result | editing.describe(ctx, result), [])
        else:
            sys.stdout.flush()
            sys.stdout.buffer.write(result["content"].encode("utf-8"))
            sys.stdout.buffer.flush()


@app.command("write")
def write(
    path: NotePath,
    base_hash: Annotated[Optional[str], typer.Option(
        "--base-hash", help="From `dt read`; `new` for a file that must not exist.")] = None,
    copy: Annotated[bool, typer.Option(
        "--copy", help="Save beside --path, under a free name.")] = False,
    stdin: FromStdin = False,
    as_json: Json = False,
) -> None:
    """Save a whole note (the editor's save)."""
    from . import notes

    with _responding(as_json) as response:
        if not stdin:
            raise DtError("bad_option", "write reads the new contents with --stdin")
        if copy == bool(base_hash):
            raise DtError("bad_option", "give --base-hash, or --copy")
        data = _input_bytes()
        ctx = response.open()
        result = (notes.write_copy(ctx, path, data) if copy
                  else notes.write(ctx, path, data, base_hash))
        response.send(result, [f"Saved {result['path']}"]
                      + [f"warning: {w}" for w in result["warnings"]])


@app.command("redact")
def redact_text(stdin: FromStdin = False, as_json: Json = False) -> None:
    """Take secrets out of text before it is pasted into a note."""
    from . import editing

    with _responding(as_json) as response:
        if not stdin:
            raise DtError("bad_option", "redact reads the text with --stdin")
        text = _input_bytes()
        ctx = response.open()
        result = editing.clean_paste(ctx, _input_text(text))
        response.send(result, [result["text"]])


@app.command("frontmatter", hidden=True)
def frontmatter(
    change: Annotated[str, typer.Option("--set", help="tags=… or, for a snippet, lang=…")],
    stdin: FromStdin = False,
    as_json: Json = False,
) -> None:
    """Change a property in a frontmatter block. Nothing is written (the editor's)."""
    from . import editing

    with _responding(as_json) as response:
        key, separator, value = change.partition("=")
        if not stdin or not separator:
            raise DtError("bad_option", "give --set key=value and the frontmatter with --stdin")
        data = _input_bytes()
        response.open()
        try:
            front = data.decode("utf-8")  # a byte order mark stays
        except UnicodeDecodeError:
            raise DtError("not_utf8", "the input is not UTF-8 text") from None
        result = editing.set_property(front, key, value)
        response.send(result, [result["front"]])


# --- the app ------------------------------------------------------------------


@app.command("capture")
def open_capture(
    kind: Annotated[Optional[str], typer.Argument(help="Which tab: log, todo, meeting, …")] = None,
    as_json: Json = False,
) -> None:
    """Open the app's quick-capture window. Bind a key to this on Wayland."""
    from .platform import ipc

    with _responding(as_json) as response:
        fields = {"kind": kind} if kind else {}
        ipc.send("open_capture", vault_id=_known_vault_id(), **fields)
        response.send({"opened": "capture"}, [])


@app.command("clipboard", hidden=True)
def clipboard_text(as_json: Json = False) -> None:
    """The text on the clipboard: what the app previews before saving a snippet."""
    from .platform import clipboard

    with _responding(as_json) as response:
        text = clipboard.read_text()
        response.send({"text": text}, [text])


@app_app.command("install")
def app_install_command(
    binary: Annotated[Optional[Path], typer.Option(
        help="An app already built; default: build this checkout with cargo.")] = None,
    login: Annotated[Optional[bool], typer.Option(
        help="Start the app when you sign in; default: the launch_at_login setting.")] = None,
    as_json: Json = False,
) -> None:
    """Build and install the app for this user."""
    from .platform import app_install

    with _responding(as_json) as response:
        config = device_config.load()
        if login is None:
            chosen = config and settings.lookup(config["settings"], "launch_at_login", None)
            login = chosen is not False
        result = app_install.install(binary=binary, login=login)
        changes: list[str] = []
        if config and config["vaults"]:  # without one, `dt init` installs the job
            _install_fallback_job(changes, result["warnings"])
        response.send(result, [f"Installed {result['version']} at {result['app']}"]
                      + [f"  {path}" for path in result["files"]]
                      + [f"  {change}" for change in changes]
                      + [f"warning: {w}" for w in result["warnings"]])


@app_app.command("uninstall")
def app_uninstall_command(as_json: Json = False) -> None:
    """Remove the installed app. Notes and settings stay."""
    from .platform import app_install

    with _responding(as_json) as response:
        result = app_install.uninstall()
        response.send(result, [f"Removed {path}" for path in result["removed"]]
                      or ["The app was not installed"])


@app_app.command("start")
def app_start_command(as_json: Json = False) -> None:
    """Start the installed app, if it is not running."""
    from .platform import processes

    with _responding(as_json) as response:
        started = processes.open_app()
        response.send({"started": started}, [
            "Started daily-tracker" if started else "daily-tracker is already running"])


def _command_names() -> list[str]:
    visible = [c.name or c.callback.__name__ for c in app.registered_commands if not c.hidden]
    return visible + [group.name for group in app.registered_groups]


# Everyday words that are close to a command ("ask", "context").
_WORDS = frozenset({"task", "tasks", "content", "contest"})


def _mistyped(word: str) -> str | None:
    """The command a first word was probably meant to be.

    Ordinary words that are close to one are not typos: "noted", "meetings",
    "back". The commands only programs call are left out.
    """
    if not re.fullmatch(r"[A-Za-z-]+", word):
        return None
    word = word.lower()
    names = [n for n in _command_names() if n not in ("ack", "due")]
    if word in _WORDS or any(word in (n + "d", n + "ed", n + "s") for n in names):
        return None
    close = difflib.get_close_matches(word, names, 1, 0.81)
    return close[0] if close else None


# --- check-ins, flows and backup ------------------------------------------------


@app.command("due")
def due(
    idle_seconds: Annotated[Optional[float], typer.Option(
        help="How long the computer has been idle, if you know.")] = None,
    headless: Annotated[bool, typer.Option(
        "--headless", help="Run what is scheduled; no prompts. The fallback job.")] = False,
    as_json: Json = False,
) -> None:
    """What should happen now. The app asks this every minute."""
    with _responding(as_json) as response:
        if headless:
            _due_headless(response)
        else:
            _due_prompts(response, idle_seconds)


def _vault_contexts() -> list[Ctx]:
    """The chosen vault, or every one this device knows (one in v1)."""
    if _options["vault"]:
        return [open_ctx(_options["vault"])]
    first = open_ctx()
    return [Ctx(each, first.device, first.clock)
            for each in configured_vaults(device_config.load())]


def _due_prompts(response: _Response, idle_seconds: float | None) -> None:
    from . import coordination, schedule

    due_now, flows, skipped, lines = [], [], [], []
    for ctx in _vault_contexts():
        name = {"vault_id": ctx.vault.vault_id, "vault": ctx.vault.marker().name}
        found = schedule.due(ctx, idle_seconds)
        if "kind" in found:
            due_now.append(name | found)
            lines.append(f"{found['kind']} at {found['slot']}")
        else:
            skipped.append(name | found)
        flows += [name | flow for flow in coordination.flows_due(ctx)]
    names = {"wrapup": "wrap-up", "weekly": "weekly rollup"}
    lines += [f"{names.get(flow['kind'], flow['kind'])} is due to be written" for flow in flows]
    if not lines:
        lines = [f"nothing due ({', '.join(s['reason'] for s in skipped)})"]
    response.send({"due": due_now, "flows": flows, "skipped": skipped}, lines)


def _due_headless(response: _Response) -> None:
    from . import coordination

    vaults, lines = [], []
    for ctx in _vault_contexts():
        result = coordination.run_headless(ctx)
        vaults.append({"vault_id": ctx.vault.vault_id, **result})
        lines += [f"{flow['kind']}: {flow['status'].replace('_', ' ')}"
                  for flow in result["flows"]]
        backed_up = result["backup"] or {}
        if "error" in backed_up:
            lines.append(f"backup failed: {backed_up['error']['message']}")
        elif backed_up.get("committed") or backed_up.get("pushed"):
            lines.append("backup done")
    # Silent when there is nothing to say: this runs four times an hour.
    response.send({"vaults": vaults}, lines)
    if any("error" in (v["backup"] or {}) for v in vaults):
        raise typer.Exit(1)


@app.command("ack")
def ack(
    slot: Annotated[str, typer.Option(help="The slot `dt due` gave, such as 09:00.")],
    result: Annotated[str, typer.Option(help="shown, saved, ignored or declined.")],
    date: Annotated[Optional[str], typer.Option(help="The date `dt due` gave.")] = None,
    as_json: Json = False,
) -> None:
    """Record what happened to a prompt, so it is not asked again."""
    from . import schedule

    with _responding(as_json) as response:
        done = schedule.ack(response.open(), slot, result, date)
        response.send(done, [f"{done['slot']} on {done['date']}: {result}"])


@app.command("pause")
def pause(
    for_: Annotated[Optional[str], typer.Option("--for", help="30m, 1h, 1h30m.")] = None,
    today: Annotated[bool, typer.Option("--today", help="The default.")] = False,
    off: Annotated[bool, typer.Option("--off", help="Resume.")] = False,
    as_json: Json = False,
) -> None:
    """Silence check-ins on this device for a while."""
    from . import schedule

    with _responding(as_json) as response:
        until = schedule.pause(response.open(), for_, today=today, off=off)
        shown = until and until.isoformat(timespec="seconds")
        if off:
            line = "Check-ins resumed"
        elif for_:
            line = f"Check-ins paused until {until:%H:%M}"
        else:
            line = "Check-ins paused for today"
        response.send({"paused_until": shown}, [line])


@app.command("status")
def status(as_json: Json = False) -> None:
    """Today: check-ins, what was written, the last backup."""
    from . import backup, capture_queue, device_state, issues, schedule
    from .platform import ipc

    with _responding(as_json) as response:
        ctx = response.open()
        waiting = capture_queue.flush(ctx)
        data = schedule.status(ctx)
        marker = ctx.vault.marker()
        data["read_only"] = marker.read_only
        data["upgraded_by"] = marker.upgraded_by
        data["queued"] = len(capture_queue.items(ctx))
        data["warnings"] += waiting
        data["api_version"] = ipc.API_VERSION
        data["backup"] = backup.state(ctx)
        data["fallback_ran"] = device_state.load(ctx, "headless").get("at")
        holiday = ctx.calendar().next_holiday()
        data["next_holiday"] = holiday and {"date": holiday[0].isoformat(), "name": holiday[1]}
        try:
            from .flows import weekly

            data["missed_weeks"] = weekly.missed(ctx)
        except (DtError, OSError) as error:
            data["missed_weeks"] = []
            data["warnings"].append(f"weekly rollups not checked: {error}")
        try:
            data["issues"] = [issue.as_json() for issue in issues.scan(ctx)]
        except (DtError, OSError) as error:
            data["issues"] = []
            data["warnings"].append(f"could not look for problems: {error}")
        response.send(data, _status_lines(data))


def _status_lines(data: dict) -> list[str]:
    lines = [f"{data['date']}" + ("" if data["workday"] else " (not a working day)")]
    if not data["checkins_enabled"]:
        lines.append("check-ins: off")
    elif data["paused_until"]:
        lines.append(f"check-ins: paused until {data['paused_until'][11:16]}")
    else:
        upcoming = data["next"]
        when = "" if not upcoming else f", next {upcoming['slot']} {upcoming['kind']}" + (
            "" if upcoming["date"] == data["date"] else f" on {upcoming['date']}")
        lines.append(f"check-ins: on{when}")
    lines.append(f"plan: {'done' if data['plan_done'] else 'not yet'}, "
                 f"wrap-up: {'done' if data['wrapup_done'] else 'not yet'}")
    saved = data["backup"]
    last = saved["last_success"]
    lines.append(f"backup: {saved['mode']}"
                 + (f", last {last[:16].replace('T', ' ')}" if last else ""))
    if saved["last_error"]:
        lines.append(f"backup problem: {saved['last_error']}")
    if data.get("issues"):
        lines.append(f"needs attention: {len(data['issues'])} (`dt issues`)")
    if data.get("missed_weeks"):
        weeks = ", ".join(missed["week"] for missed in data["missed_weeks"])
        lines.append(f"no weekly rollup for: {weeks} (`dt week --week …`)")
    return lines + [f"warning: {w}" for w in data["warnings"]]


@app.command("conflicts")
def conflicts(as_json: Json = False) -> None:
    """Copies that sync made of notes it could not merge. dt never touches them."""
    with _responding(as_json) as response:
        found = vault.conflict_files(response.open())
        response.send({"conflicts": found}, found or ["No conflict copies."])


@app.command("backup")
def run_backup(as_json: Json = False) -> None:
    """Commit the vault to git, and push it if backup.mode is git-remote."""
    from . import backup

    with _responding(as_json) as response:
        result = backup.run(response.open())
        if result["mode"] == "none":
            line = "backup.mode is none: nothing to do"
        elif not result["committed"]:
            line = "Nothing new to commit" + (" · pushed" if result["pushed"] else "")
        else:
            line = "Committed" + (" and pushed" if result["pushed"] else "")
        response.send(result, [line])


@schedule_app.command("install")
def schedule_install(
    dry_run: Annotated[bool, typer.Option(
        "--dry-run", help="Show what would be written; change nothing.")] = False,
    if_changed: Annotated[bool, typer.Option(
        "--if-changed", help="Only rewrite a job that is installed and out of date.")] = False,
    as_json: Json = False,
) -> None:
    """Install the fallback job for this user."""
    from .platform import scheduler

    with _responding(as_json) as response:
        response.open()  # a job without a vault would only fail
        if dry_run:
            name = scheduler.backend_name()
            files = scheduler.definitions(name)
            response.send({"backend": name, "files": files},
                          [f"# {path}\n{text}" for path, text in files.items()])
            return
        if if_changed:
            found = scheduler.status()
            if not found["installed"] or found["current"]:
                response.send({"backend": found["backend"], "changed": False},
                              ["Nothing to change"])
                return
        result = scheduler.install()
        response.send(result, [
            f"Fallback job installed ({result['backend']})" if result["changed"]
            else f"Fallback job is already installed ({result['backend']})"])


@schedule_app.command("uninstall")
def schedule_uninstall(as_json: Json = False) -> None:
    """Remove the fallback job."""
    from .platform import scheduler

    with _responding(as_json) as response:
        result = scheduler.uninstall()
        response.send(result, [
            "Fallback job removed" if result["changed"] else "There was no fallback job"])


@schedule_app.command("status")
def schedule_status(as_json: Json = False) -> None:
    """Whether the fallback job is in place."""
    from .platform import scheduler

    with _responding(as_json) as response:
        result = scheduler.status()
        if not result["installed"]:
            line = "not installed; run `dt schedule install`"
        elif not result["active"]:
            line = "installed but not running; run `dt schedule install`"
        else:
            line = "installed" + ("" if result["current"] else
                                  ", out of date; run `dt schedule install`")
        response.send(result, [f"{result['backend']}: {line}"])


cli_updates.register(app, _responding)
cli_llm.register(app, _responding)
cli_ask.register(app, _responding)
cli_harness.register(app, _responding)
cli_tags.register(app, _responding, _change_vault)


def main() -> None:
    # pythonw, which the Windows task uses, has no streams at all.
    for name in ("stdout", "stderr"):
        if getattr(sys, name) is None:
            setattr(sys, name, open(os.devnull, "w", encoding="utf-8"))  # noqa: SIM115
    for stream in (sys.stdout, sys.stderr):
        # A Windows pipe defaults to a code page that cannot hold every note title.
        if isinstance(stream, io.TextIOWrapper):
            stream.reconfigure(encoding="utf-8")
    app()
