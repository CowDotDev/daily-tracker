"""Settings, defined once in schema.json (plan §7).

Keys are dotted paths. A value comes from the device if it has one, else from
the vault, else from the built-in default.
"""

from __future__ import annotations

import copy
import datetime as dt
import functools
import json
import re
from dataclasses import dataclass
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from .. import clock, yamlio
from ..errors import DtError

SCOPES = ("vault", "device")
_MISSING = object()


@functools.cache
def schema() -> dict:
    return json.loads(Path(__file__).with_name("schema.json").read_text(encoding="utf-8"))


def definitions() -> dict:
    return schema()["properties"]


def resolve_key(key: str) -> tuple[str, list[str]]:
    """Split `llm.flow_models.wrapup` into the setting and the entry inside it."""
    known = definitions()
    if key in known:
        return key, []
    parts = key.split(".")
    for cut in range(len(parts) - 1, 0, -1):
        base = ".".join(parts[:cut])
        if base in known:
            if known[base].get("x-widget") == "map" and all(parts[cut:]):
                return base, parts[cut:]
            break
    raise DtError("unknown_setting", f"unknown setting: {key}")


def _format_checker():
    import jsonschema

    checker = jsonschema.FormatChecker(formats=())

    @checker.checks("timezone")
    def timezone(value):
        if not isinstance(value, str):
            return True
        try:
            ZoneInfo(value)
        except (ZoneInfoNotFoundError, ValueError, OSError):
            return False
        return True

    @checker.checks("holiday-country")
    def country(value):
        return (not isinstance(value, str) or value.lower() == "none"
                or clock.known_country(value))

    @checker.checks("iso-date")
    def date(value):
        if not isinstance(value, str):
            return True
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
            return False
        try:
            dt.date.fromisoformat(value)
        except ValueError:
            return False
        return True

    @checker.checks("regex")
    def regex(value):
        if not isinstance(value, str):
            return True
        try:
            re.compile(value)
        except re.error:
            return False
        return True

    return checker


def validate(key: str, value) -> None:
    """Raise unless `value` is acceptable for the whole setting `key`."""
    import jsonschema

    validator = jsonschema.Draft202012Validator(definitions()[key], format_checker=_format_checker())
    error = next(iter(validator.iter_errors(value)), None)
    if error:
        where = "".join(f"[{part!r}]" for part in error.absolute_path)
        rule = definitions()[key]
        raise DtError("bad_value", f"{key}{where}: invalid value. {_expected(rule, error)}")


def _expected(rule: dict, error) -> str:
    """What to say about a refused value. The app shows this under the field."""
    if error.validator == "pattern" and rule.get("x-widget") in ("time", "list") \
            and "[0-5][0-9]" in str(error.validator_value):
        return "Use a time such as 09:00."
    if error.validator == "format" and error.validator_value == "iso-date":
        return "Use a date such as 2026-03-20."
    if error.validator == "type" and error.validator_value in ("integer", "number"):
        return "Use a whole number." if error.validator_value == "integer" else "Use a number."
    if error.validator in ("minimum", "maximum"):
        low, high = error.schema.get("minimum"), error.schema.get("maximum")
        return f"Use a number from {low} to {high}." if high is not None \
            else f"Use {low} or more."
    expected = rule["description"]
    if error.validator == "enum":
        expected += f" Allowed: {', '.join(map(str, error.validator_value))}."
    return expected


def choices() -> dict:
    """What can be picked where the schema only names a format."""
    import holidays
    from zoneinfo import available_timezones

    zones = sorted(z for z in available_timezones() if "/" in z or z == "UTC")
    return {"timezone": zones,
            "calendar.holidays": ["none", *sorted(holidays.list_supported_countries())]}


def _check_window(tree, key: str, value) -> None:
    """The check-in window has to run forwards within a day."""
    if key not in ("checkins.start", "checkins.end"):
        return
    other = "checkins.end" if key == "checkins.start" else "checkins.start"
    held = lookup(tree, other, definitions()[other]["default"])
    start, end = (value, held) if key == "checkins.start" else (held, value)
    if isinstance(held, str) and end <= start:
        raise DtError("bad_value", f"{key}: invalid value. End must be after start.")


def parse_value(key: str, text: str):
    """Read a command-line value according to the setting's type."""
    base, inner = resolve_key(key)
    rule = definitions()[base]
    for _ in inner:
        rule = rule.get("additionalProperties") or rule.get("properties", {}).get(inner[-1], {})
    kinds = rule.get("type", [])
    kinds = [kinds] if isinstance(kinds, str) else kinds
    if "null" in kinds and text in ("null", "none", ""):
        return None
    if "string" in kinds:
        return text
    return yamlio.load(text)


# --- nested mappings as they are stored ---------------------------------------


def lookup(tree, key: str, default=_MISSING):
    node = tree
    for part in key.split("."):
        if not isinstance(node, dict) or part not in node:
            return default
        node = node[part]
    return node


def put(tree, parts: list[str], value) -> None:
    for part in parts[:-1]:
        if not isinstance(tree.get(part), dict):
            tree[part] = {}
        tree = tree[part]
    tree[parts[-1]] = yamlio.keep_style(tree.get(parts[-1]), value)


def remove(tree, parts: list[str]) -> bool:
    """Delete a key, and any mapping that this leaves empty."""
    if parts[0] not in tree:
        return False
    if len(parts) == 1:
        del tree[parts[0]]
        return True
    child = tree[parts[0]]
    if not isinstance(child, dict) or not remove(child, parts[1:]):
        return False
    if not child:
        del tree[parts[0]]
    return True


# --- effective values ---------------------------------------------------------


@dataclass(frozen=True)
class Settings:
    """Effective values for one vault on one device."""

    values: dict
    sources: dict
    problems: list[str]

    def __getitem__(self, key: str):
        base, inner = resolve_key(key)
        value = self.values[base]
        for part in inner:
            value = value[part]
        return value


def scope_values(tree: dict, scope: str) -> tuple[dict, list[str]]:
    """The valid settings stored in one scope, and complaints about the rest."""
    found, problems = {}, []
    for key, rule in definitions().items():
        value = lookup(tree, key)
        if value is _MISSING:
            continue
        if scope not in rule["x-scopes"]:
            problems.append(f"{key} cannot be set for the {scope}; ignored")
            continue
        try:
            validate(key, value)
        except DtError as error:
            problems.append(f"{scope} {error.message} (using the next value)")
            continue
        found[key] = value
    return found, problems


def merge(vault_tree: dict, device_tree: dict) -> Settings:
    vault, vault_problems = scope_values(vault_tree, "vault")
    device, device_problems = scope_values(device_tree, "device")
    values, sources = {}, {}
    for key, rule in definitions().items():
        if key in device:
            values[key], sources[key] = device[key], "device"
        elif key in vault:
            values[key], sources[key] = vault[key], "vault"
        else:
            values[key], sources[key] = copy.deepcopy(rule["default"]), "default"
    return Settings(values, sources, vault_problems + device_problems)


def change(tree, scope: str, key: str, value) -> None:
    """Validate and store one value in a vault or device mapping."""
    base, inner = resolve_key(key)
    if scope not in definitions()[base]["x-scopes"]:
        allowed = " or ".join(definitions()[base]["x-scopes"])
        raise DtError("wrong_scope", f"{base} is a {allowed} setting")
    if inner:
        whole = yamlio.plain(lookup(tree, base, {}))
        whole = copy.deepcopy(whole) if isinstance(whole, dict) else {}
        put(whole, inner, value)
        validate(base, whole)
    else:
        validate(base, value)
    if scope == "vault":
        _check_window(tree, base, value)
    put(tree, key.split("."), value)


def unset(tree, scope: str, key: str) -> bool:
    base, _ = resolve_key(key)
    if scope not in definitions()[base]["x-scopes"]:
        raise DtError("wrong_scope", f"{base} cannot be set for the {scope}")
    return remove(tree, key.split("."))
