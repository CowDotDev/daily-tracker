"""YAML 1.2, as Obsidian reads it.

PyYAML follows YAML 1.1, where `10:00` is the number 600 and the country code
`NO` is false. Both appear in vault settings, so ruamel.yaml is used instead.
"""

from __future__ import annotations

import copy
import datetime as dt
import functools
import io

from ruamel.yaml import YAML
from ruamel.yaml.comments import CommentedMap, CommentedSeq
from ruamel.yaml.error import YAMLError
from ruamel.yaml.scalarstring import ScalarString

from .errors import DtError


def _round_trip() -> YAML:
    yaml = YAML()
    yaml.preserve_quotes = True
    yaml.width = 4096
    yaml.indent(mapping=2, sequence=4, offset=2)
    return yaml


def plain(value):
    """Ordinary dicts and lists, with dates as ISO strings."""
    if isinstance(value, dict):
        return {str(key): plain(item) for key, item in value.items()}
    if isinstance(value, list):
        return [plain(item) for item in value]
    if isinstance(value, (dt.date, dt.datetime)):
        return value.isoformat()
    for kind in (bool, int, float, str):
        if isinstance(value, kind):
            return kind(value)
    return value


def load(text: str):
    """Parse to plain Python values."""
    return copy.deepcopy(_parse(text))


@functools.lru_cache(maxsize=32)
def _parse(text: str):
    # Keyed on the text itself: files are still read again every time, but one
    # capture reads the same settings many times and the parser is slow.
    try:
        return plain(YAML(typ="safe", pure=True).load(text))
    except (YAMLError, ValueError) as error:
        raise DtError("bad_yaml", f"not valid YAML: {_first_line(error)}") from None


def load_editable(text: str):
    """Parse keeping comments, order and quoting, for rewriting."""
    try:
        return _round_trip().load(text)
    except (YAMLError, ValueError) as error:
        raise DtError("bad_yaml", f"not valid YAML: {_first_line(error)}") from None


def keep_style(old, new):
    """Write `new` the way `old` was written: inline collections, quoted strings."""
    if isinstance(old, ScalarString) and isinstance(new, str):
        return type(old)(new)
    inline = isinstance(old, (CommentedMap, CommentedSeq)) and old.fa.flow_style()
    if inline and isinstance(new, (dict, list)):
        fresh = CommentedMap(new) if isinstance(new, dict) else CommentedSeq(new)
        fresh.fa.set_flow_style()
        return fresh
    return new


def dump(data) -> str:
    """Block style, "\\n" line endings."""
    stream = io.StringIO()
    yaml = _round_trip()
    yaml.default_flow_style = False
    yaml.allow_unicode = True
    yaml.dump(data, stream)
    return stream.getvalue()


def _first_line(error: Exception) -> str:
    # Parser messages quote the file, which may hold private notes: keep it short.
    return str(error).split("\n", 1)[0]
