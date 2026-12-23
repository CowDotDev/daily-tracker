"""`dt`'s end of the channel to the running app (plan §12.6).

One JSON line out, one back. Standard library only, so it starts fast.
`DT_SOCKET` overrides the endpoint; the app reads the same variable.
"""

from __future__ import annotations

import getpass
import json
import os
import socket
import sys
import threading
from pathlib import Path

from ..errors import DtError
from . import paths

API_VERSION = 10
_MAX_REPLY = 64 * 1024


class NotRunning(DtError):
    def __init__(self):
        super().__init__("app_not_running", "the daily-tracker app is not running")


def endpoint() -> str:
    """Must match `ipc::endpoint` in the app."""
    override = os.environ.get("DT_SOCKET")
    if override:
        return override
    if sys.platform == "win32":
        return rf"\\.\pipe\daily-tracker-{getpass.getuser()}"
    runtime = os.environ.get("XDG_RUNTIME_DIR")
    if sys.platform != "darwin" and runtime:
        return str(Path(runtime) / "daily-tracker.sock")
    return str(paths.state_dir() / "app.sock")


def _exchange(path: str, data: bytes, timeout: float) -> bytes:
    if sys.platform != "win32":
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
            sock.settimeout(timeout)
            sock.connect(path)
            sock.sendall(data)
            with sock.makefile("rb") as reader:
                return reader.readline(_MAX_REPLY)
    # A named pipe opens like a file and has no timeout, so wait in a thread.
    result: list = []

    def talk() -> None:
        try:
            with open(path, "r+b", buffering=0) as pipe:
                pipe.write(data)
                result.append(pipe.readline(_MAX_REPLY))
        except OSError as error:
            result.append(error)

    worker = threading.Thread(target=talk, daemon=True)
    worker.start()
    worker.join(timeout)
    if not result:
        raise TimeoutError("the app did not answer")
    if isinstance(result[0], OSError):
        raise result[0]
    return result[0]


def send(cmd: str, *, timeout: float = 2.0, **fields) -> dict:
    message = {"cmd": cmd, "api_version": API_VERSION, **fields}
    try:
        reply = _exchange(endpoint(), (json.dumps(message) + "\n").encode(), timeout)
    except (FileNotFoundError, ConnectionRefusedError):
        raise NotRunning() from None
    except OSError as error:
        raise DtError("app_unreachable", f"could not reach the app: {error}") from None
    try:
        answer = json.loads(reply)
        ok = answer["ok"]
    except (ValueError, KeyError, TypeError):
        raise DtError("app_unreachable", "the app's answer made no sense") from None
    if not ok:
        if answer.get("error") == "api_version":
            raise DtError("update_required", "the app and dt are different versions; update both")
        raise DtError("app_refused", f"the app refused: {answer.get('error')}")
    return answer
