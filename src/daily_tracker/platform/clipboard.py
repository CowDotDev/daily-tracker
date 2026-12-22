"""Read text from the clipboard with each system's own tool (plan §13)."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys

from ..errors import DtError

_POWERSHELL = ("[Console]::OutputEncoding=[System.Text.Encoding]::UTF8;"
               "Get-Clipboard -Raw")


def command() -> list[str] | None:
    """The command that prints the clipboard, or None if there is no tool."""
    if sys.platform == "darwin":
        candidates = [["pbpaste"]]
    elif sys.platform == "win32":
        candidates = [["powershell", "-NoProfile", "-NonInteractive", "-Command", _POWERSHELL]]
    else:
        candidates = [["xclip", "-selection", "clipboard", "-o"],
                      ["xsel", "--clipboard", "--output"]]
        if os.environ.get("WAYLAND_DISPLAY"):
            candidates.insert(0, ["wl-paste", "--no-newline", "--type", "text"])
    return next((c for c in candidates if shutil.which(c[0])), None)


def read_text() -> str:
    tool = command()
    if tool is None:
        raise DtError("no_clipboard", "no clipboard tool found (wl-paste, xclip or xsel)")
    environment = os.environ | ({"LC_CTYPE": "UTF-8"} if sys.platform == "darwin" else {})
    try:
        run = subprocess.run(tool, capture_output=True, timeout=10, env=environment)
    except (OSError, subprocess.TimeoutExpired):
        raise DtError("no_clipboard", f"{tool[0]} did not answer") from None
    if run.returncode != 0:
        raise DtError("empty_clipboard", "the clipboard holds no text")
    try:
        text = run.stdout.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise DtError("empty_clipboard", "the clipboard does not hold UTF-8 text") from None
    if not text.strip():
        raise DtError("empty_clipboard", "the clipboard is empty")
    return text
