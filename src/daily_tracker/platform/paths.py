"""Where device-local files live (plan §3.3).

`DT_CONFIG_DIR`, `DT_STATE_DIR`, `DT_LOG_DIR` and `DT_DATA_DIR` move the folders. `DT_TEST_ROOT`
is the test guard: while it is set, nothing outside it may be opened as a vault
or written to (plan §6.2 rule 8).
"""

from __future__ import annotations

import os
import re
from pathlib import Path

import platformdirs

from ..errors import DtError

APP = "daily-tracker"
_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9-]{0,63}$")


def _real(path) -> Path:
    """`resolve()`, for comparing two paths.

    Windows can leave its `\\?\\` prefix on a file that another process deletes while
    it is being resolved, as a lock file is when it is released.
    """
    real = str(Path(path).resolve())
    if real.startswith("\\\\?\\") and not real.startswith("\\\\?\\UNC\\"):
        real = real[4:]
    return Path(real)


def guard(path: Path) -> Path:
    """Return `path`, unless the test guard forbids touching it."""
    root = os.environ.get("DT_TEST_ROOT")
    if root and not _real(path).is_relative_to(_real(root)):
        raise DtError("outside_test_root", f"test guard: {path} is outside DT_TEST_ROOT")
    return path


def _folder(variable: str, default) -> Path:
    value = os.environ.get(variable)
    return guard(Path(value) if value else Path(default(APP, appauthor=False)))


def config_dir() -> Path:
    return _folder("DT_CONFIG_DIR", platformdirs.user_config_dir)


def log_dir() -> Path:
    return _folder("DT_LOG_DIR", platformdirs.user_log_dir)


def state_dir(vault_id: str | None = None) -> Path:
    base = _folder("DT_STATE_DIR", platformdirs.user_state_dir)
    if vault_id is None:
        return base
    # The ID comes from a synced file, so it must not be able to pick a folder.
    if not _ID.match(vault_id):
        raise DtError("bad_vault_id", "vault_id is not a valid identifier")
    return base / vault_id
