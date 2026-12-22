"""The `dt` command. It parses arguments and prints; the work is in the modules.

With --json every response is one object with `ok` and `vault_id`.
"""

from __future__ import annotations

import contextlib
import difflib
import io
import json
import re
import sys
from pathlib import Path
from typing import Annotated, List, Optional

import typer
from typer.core import TyperGroup

from . import device_config, discovery, markdown, settings, vault, yamlio
from .ctx import Ctx, open_ctx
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
app.add_typer(vault_app, name="vault")
app.add_typer(settings_app, name="settings")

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

    with _responding(as_json) as response:
        result = init_vault.init(path, name=name, preset=preset)
        lines = [f"{result['action'].capitalize()} vault {result['name']} at {result['path']}"]
        lines += [f"  {change}" for change in result["changes"]]
        lines += [f"  warning: {warning}" for warning in result["warnings"]]
        response.send(result, lines)


@vault_app.command("show")
def vault_show(as_json: Json = False) -> None:
    """The vault this device uses."""
    with _responding(as_json) as response:
        ctx = response.open()
        marker = ctx.vault.marker()
        devices = discovery.list_devices(ctx.vault.root)
        names = {d["device_id"]: d.get("name") or d["device_id"] for d in devices}
        primary = ctx.settings()["flows.primary_device"]
        data = {
            "name": marker.name,
            "path": str(ctx.vault.root),
            "schema_version": marker.schema_version,
            "read_only": marker.read_only,
            "device": {"device_id": ctx.device.device_id, "name": ctx.device.name,
                       "os": ctx.device.os},
            "primary_device": primary,
            "devices": [{"device_id": i, "name": n} for i, n in names.items()],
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
    from . import registry

    with _responding(as_json) as response:
        ctx = response.open()
        types = registry.load(ctx.vault.root)
        response.send(types.as_json(), [
            "note types:  " + ", ".join(types.note_types),
            "entry kinds: " + ", ".join(types.entry_kinds),
        ])


@app.command()
def migrate(as_json: Json = False) -> None:
    """Upgrade an older vault to the current format."""
    from . import migrate as migrations

    with _responding(as_json) as response:
        result = migrations.migrate(response.open())
        response.send(result, [f"Vault format {result['to']}: nothing to migrate."])


@app.command()
def doctor(as_json: Json = False) -> None:
    """Check tools, settings and the vault."""
    from . import doctor as checks

    with _responding(as_json) as response:
        result = checks.run(_options["vault"])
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
        response.send({"schema": settings.schema()}, [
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
                     base_hash: str | None) -> list[str]:
    _check_scope(scope, required=True)
    ctx = response.open()
    if scope == "vault":
        _change_vault(ctx, change, base_hash)
        if settings.lookup(ctx.device.settings, key, None) is not None:
            return [f"this device overrides {key}, so the change does not apply here"]
    else:
        if base_hash:
            raise DtError("bad_scope", "--base-hash only applies to --scope vault")
        with device_config.editing() as config:
            change(config["settings"])
    return []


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

        warnings = _change_settings(response, scope, key, change, base_hash)
        response.send({"scope": scope, "key": key, "value": parsed, "warnings": warnings},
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

        _change_settings(response, scope, key, change, base_hash)
        was = bool(removed and removed[0])
        response.send({"scope": scope, "key": key, "removed": was},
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
    if result.section:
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
    """Open a note; a failure is only a warning. There is no app yet."""
    if how == "none":
        return None, []
    from .platform import launch

    target = ctx.vault.root / path
    try:
        if how == "obsidian":
            return launch.open_obsidian(target), []
        return launch.open_editor(target), []
    except DtError as error:
        return None, [error.message]


def _note(type_name: str, words, *, via: str, as_json: bool, body=None, open_how=None,
          auto_open: bool = False, **options) -> None:
    """Create a titled note. `body` is read only after the vault opened."""
    from . import capture
    from .platform import launch

    with _responding(as_json) as response:
        ctx = response.open()
        how = _opener(open_how) if open_how else None
        extra = body() if body else {}
        result = capture.capture_note(ctx, type_name, " ".join(words or []),
                                      origin=_origin(via), **options, **extra)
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
        if words and re.fullmatch(r"[A-Za-z-]+", words[0]):
            close = difflib.get_close_matches(words[0].lower(), _command_names(), 1, 0.8)
            if close:
                raise DtError("unknown_command",
                              f"no command {words[0]!r}; did you mean `dt {close[0]}`? "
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
    open_how: Open = None,
    via: Via = "cli",
    as_json: Json = False,
) -> None:
    """Start a meeting note and link it from today (short: m)."""
    def body() -> dict:
        text = _input_text() if notes == "-" else notes or ""
        return {"body": text, "section": "Notes"}

    _note("meeting", words, via=via, as_json=as_json, body=body, open_how=open_how,
          auto_open=True)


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
        elif editor:
            return found
        elif sys.stdin is not None and not sys.stdin.isatty():
            code = _input_text()
        else:
            code = ""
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
        result = notes.read(response.open(), path)
        if response.json:
            response.send(result, [])
        else:
            sys.stdout.flush()
            sys.stdout.buffer.write(result["content"].encode("utf-8"))
            sys.stdout.buffer.flush()


@app.command("write")
def write(
    path: NotePath,
    base_hash: Annotated[str, typer.Option(
        "--base-hash", help="From `dt read`; `new` for a file that must not exist.")],
    stdin: FromStdin = False,
    as_json: Json = False,
) -> None:
    """Save a whole note (the editor's save)."""
    from . import notes

    with _responding(as_json) as response:
        if not stdin:
            raise DtError("bad_option", "write reads the new contents with --stdin")
        data = _input_bytes()
        result = notes.write(response.open(), path, data, base_hash)
        response.send(result, [f"Saved {result['path']}"]
                      + [f"warning: {w}" for w in result["warnings"]])


def _command_names() -> list[str]:
    visible = [c.name or c.callback.__name__ for c in app.registered_commands if not c.hidden]
    return visible + [group.name for group in app.registered_groups]


def main() -> None:
    for stream in (sys.stdout, sys.stderr):
        # A Windows pipe defaults to a code page that cannot hold every note title.
        if isinstance(stream, io.TextIOWrapper):
            stream.reconfigure(encoding="utf-8")
    app()
