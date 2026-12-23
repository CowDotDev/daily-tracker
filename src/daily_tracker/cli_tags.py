"""`dt tags list|accept|alias|rebuild` (plan §5.6).

The vocabulary lives in `vault.md`, which you may also be editing in Obsidian, so
every change is made to the file as it is at that moment. `--base-hash` refuses
instead. `cli.py` registers these.
"""

from __future__ import annotations

from typing import Annotated, Optional

import typer

from . import settings, tagging, yamlio
from .errors import DtError

Json = Annotated[bool, typer.Option("--json", help="Print one JSON object.")]
BaseHash = Annotated[Optional[str], typer.Option(
    "--base-hash", help="Refuse if vault.md changed since `tags list`.")]


def _held(tree, key: str, empty):
    return yamlio.plain(settings.lookup(tree, key, empty)) or empty


def _without(tags: list[str], name: str) -> list[str]:
    return [t for t in tags if str(t).lstrip("#").casefold() != name.casefold()]


def _name(text: str) -> str:
    tag = tagging.sanitize(text)
    if not tag:
        raise DtError("bad_value", f"{text!r} cannot be a tag: use letters, digits, - and /")
    return tag


def _listing(ctx) -> dict:
    values = ctx.settings()
    return {"vocabulary": list(values["tags.vocabulary"]), "aliases": values["tags.aliases"],
            "suggestions": tagging.suggestions(ctx), "base_hash": ctx.vault.marker().sha}


def register(app: typer.Typer, responding, change_vault) -> None:
    tags_app = typer.Typer(no_args_is_help=True, help="The tags summaries may use.")
    app.add_typer(tags_app, name="tags")

    @tags_app.command("list")
    def listing(as_json: Json = False) -> None:
        """The vocabulary, and what was suggested lately."""
        with responding(as_json) as response:
            data = _listing(response.open())
            lines = ["vocabulary: " + (", ".join(data["vocabulary"]) or "empty")]
            lines += [f"alias: {name} → {tag}" for name, tag in data["aliases"].items()]
            lines += [f"suggested: {s['tag']} ({s['count']}); `dt tags accept {s['tag']}`"
                      for s in data["suggestions"]]
            response.send(data, lines)

    @tags_app.command("accept")
    def accept(tag: str, base_hash: BaseHash = None, as_json: Json = False) -> None:
        """Add a tag to the vocabulary."""
        with responding(as_json) as response:
            ctx = response.open()
            tag = _name(tag)

            def change(tree) -> bool:
                held = _held(tree, "tags.vocabulary", [])
                if any(str(t).lstrip("#").casefold() == tag.casefold() for t in held):
                    return False
                settings.change(tree, "vault", "tags.vocabulary", [*held, tag])
                aliases = _held(tree, "tags.aliases", {})
                for name in [n for n in aliases if n.casefold() == tag.casefold()]:
                    settings.unset(tree, "vault", f"tags.aliases.{name}")
                return True

            change_vault(ctx, change, base_hash)
            response.send(_listing(ctx), [f"Added #{tag}. `dt tags rebuild` tags earlier days."])

    @tags_app.command("alias")
    def alias(name: str, tag: str, base_hash: BaseHash = None, as_json: Json = False) -> None:
        """Treat NAME as another word for TAG, which is in the vocabulary."""
        with responding(as_json) as response:
            ctx = response.open()
            name, tag = _name(name), _name(tag)

            def change(tree) -> bool:
                held = _held(tree, "tags.vocabulary", [])
                known = next((str(t).lstrip("#") for t in held
                              if str(t).lstrip("#").casefold() == tag.casefold()), None)
                if known is None:
                    raise DtError("unknown_tag",
                                  f"{tag} is not in the vocabulary; `dt tags accept {tag}` first")
                if name.casefold() == known.casefold():
                    raise DtError("bad_value", "a tag cannot be an alias of itself")
                if _without(held, name) != held:
                    settings.change(tree, "vault", "tags.vocabulary", _without(held, name))
                settings.change(tree, "vault", f"tags.aliases.{name}", known)
                return True

            change_vault(ctx, change, base_hash)
            response.send(_listing(ctx), [f"{name} now counts as #{tag}."])

    @tags_app.command("rebuild")
    def rebuild(as_json: Json = False) -> None:
        """Write every day's tag index again from the rules as they are now. Free."""
        with responding(as_json) as response:
            data = tagging.rebuild(response.open())
            count = len(data["changed"])
            response.send(data, [f"{count} day{'s' * (count != 1)} updated",
                                 *(f"warning: {w}" for w in data["warnings"])])
