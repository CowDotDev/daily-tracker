"""`dt ask` and `dt context` (plan §6.1, §17). `cli.py` registers them."""

from __future__ import annotations

from typing import Annotated, List, Optional

import typer

Json = Annotated[bool, typer.Option("--json", help="Print one JSON object.")]
Question = Annotated[Optional[List[str]], typer.Argument(help="The question, in your words.")]
Deep = Annotated[bool, typer.Option(
    "--deep", help="Read much more of your notes. A bigger call costs more.")]


def register(app: typer.Typer, responding) -> None:
    @app.command("ask")
    def ask(words: Question = None, deep: Deep = False, as_json: Json = False) -> None:
        """Answer a question from your notes, with links to them. Costs a little."""
        from . import ask as asking

        with responding(as_json) as response:
            data = asking.ask(response.open(), " ".join(words or []), deep=deep)
            if data["omitted"] and not response.json:  # beside the answer, not in it
                typer.echo("dt: some notes were left out for size"
                           + ("" if deep else "; --deep reads more"), err=True)
            response.send(data, [data["answer"]])

    @app.command("context")
    def context(words: Question = None, deep: Deep = False, as_json: Json = False) -> None:
        """Print the notes that bear on a question, for an agent to answer from."""
        from . import ask as asking

        with responding(as_json) as response:
            data = asking.context(response.open(), " ".join(words or []), deep=deep)
            response.send(data, [data["context"]])
