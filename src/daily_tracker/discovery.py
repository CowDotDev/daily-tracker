"""What is inside a vault: the marker, the device registry, the schema version."""

from __future__ import annotations

import datetime as dt
import uuid
from dataclasses import dataclass
from pathlib import Path

from . import SCHEMA_VERSION, markdown, yamlio
from .errors import DtError
from .platform import fs

FOLDER = "daily-tracker"
MARKER = f"{FOLDER}/vault.md"
REGISTRY = f"{FOLDER}/note-types.md"
TEMPLATES = f"{FOLDER}/templates"
DEVICES = f"{FOLDER}/devices"
MARKER_TYPE = "daily-tracker-vault"


@dataclass(frozen=True)
class Marker:
    vault_id: str
    name: str
    schema_version: int
    settings: dict
    sha: str  # digest of vault.md's text, the base hash for settings changes
    upgraded_by: str | None = None  # the device that ran the last migration

    @property
    def read_only(self) -> bool:
        return self.schema_version > SCHEMA_VERSION


def read_marker(root: Path) -> Marker | None:
    """None if there is no marker; an error if there is one that makes no sense."""
    raw = fs.read_bytes(root / MARKER)
    if raw is None:
        return None

    def bad(why: str):
        raise DtError("bad_marker", f"{MARKER}: {why}")

    text = fs.decode(raw)
    front = markdown.read_frontmatter(text)
    if front.get("type") != MARKER_TYPE:
        bad(f"type is not {MARKER_TYPE}")
    try:
        vault_id = str(uuid.UUID(str(front.get("vault_id"))))
    except ValueError:
        bad("vault_id is not a UUID")
    version = front.get("schema_version")
    if not isinstance(version, int) or isinstance(version, bool) or version < 1:
        bad("schema_version must be a positive whole number")
    block = markdown.read_block(text)
    try:
        settings = yamlio.load(block) if block else {}
    except DtError:
        if version <= SCHEMA_VERSION:
            raise
        settings = {}  # a newer format: still report it as read-only
    return Marker(vault_id, str(front.get("name") or root.name), version,
                  settings if isinstance(settings, dict) else {}, text_digest(text),
                  str(front["upgraded_by"]) if front.get("upgraded_by") else None)


def text_digest(text: str) -> str:
    return fs.digest(text.encode("utf-8"))


def too_new(marker: Marker) -> DtError:
    return DtError(
        "read_only",
        f"this vault uses format {marker.schema_version}, newer than this dt understands "
        f"({SCHEMA_VERSION}). Nothing was written. Update daily-tracker.",
        vault_id=marker.vault_id)


# --- device registry ------------------------------------------------------------


def device_file(device_id: str) -> str:
    return f"{DEVICES}/{device_id}.md"


def list_devices(root: Path) -> list[dict]:
    """Frontmatter of every registered device; unreadable files are skipped."""
    found = []
    for path in sorted((root / DEVICES).glob("*.md")):
        if fs.is_conflict_copy(path.name):
            continue
        try:
            front = markdown.read_frontmatter(fs.decode(path.read_bytes()))
        except (DtError, OSError):
            continue
        if front.get("device_id") == path.stem:
            found.append(front)
    return found


def device_entry(current: str | None, *, device_id: str, name: str, os_name: str,
                 dt_version: str, today: dt.date, backup_mode: str, now: str) -> str:
    """New contents of this device's own registry file.

    The name is only filled in once, so a name you edit stays. `last_seen`
    moves at most once a day.
    """
    values = {"type": "daily-tracker-device", "device_id": device_id, "os": os_name,
              "dt_version": dt_version, "last_seen": today, "backup_mode": backup_mode}
    # When this device started pushing: the older claim wins (backup.py).
    since = markdown.read_frontmatter(current).get("git_remote_since") if current else None
    values["git_remote_since"] = (since or now) if backup_mode == "git-remote" else None
    if current is None:
        values |= {"name": name, "app_version": None, "adapters_detected": []}
        current = "A device that uses this vault. You can edit its `name` above.\n"
    eol = fs.detect_eol(current)
    return markdown.update_frontmatter(current, values, eol, union=())
