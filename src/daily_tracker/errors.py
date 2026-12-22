"""One error type with a stable code, so --json output can name the failure."""

from __future__ import annotations


class DtError(Exception):
    def __init__(self, code: str, message: str, *, vault_id: str | None = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.vault_id = vault_id
