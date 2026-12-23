"""The programs an update talks to: commands it runs, and the running app.

Every call that starts something goes through here, so tests can stand in for it.
"""

from __future__ import annotations

import contextlib
import os
import shutil
import signal
import subprocess
import sys
import time
import uuid
from pathlib import Path

from ..errors import DtError
from . import ipc, layout

_APP_ID = "dev.dailytracker.app"


def run(command: list[str], environment: dict | None, *, timeout: float,
        cwd: Path | None = None) -> subprocess.CompletedProcess:
    options = {}
    if sys.platform == "win32":
        options["creationflags"] = subprocess.CREATE_NO_WINDOW
    try:
        return subprocess.run(command, env=environment, cwd=cwd, capture_output=True,
                              encoding="utf-8", errors="replace", timeout=timeout,
                              stdin=subprocess.DEVNULL, **options)
    except subprocess.TimeoutExpired:
        return subprocess.CompletedProcess(command, 124, "", f"{command[0]} did not finish")
    except OSError as error:
        return subprocess.CompletedProcess(command, 127, "", str(error))


def _kill_tree(process: subprocess.Popen) -> None:
    if sys.platform == "win32":
        run(["taskkill", "/T", "/F", "/PID", str(process.pid)], None, timeout=10)
        return
    with contextlib.suppress(OSError):
        os.killpg(process.pid, signal.SIGKILL)


def run_tree(command: list[str], environment: dict, *, cwd: Path, input: str,
             timeout: float) -> tuple[int | None, str, str]:
    """Run with `input` on stdin. (exit code, stdout, stderr); the code is None on timeout.

    On a timeout everything it started goes too, or a child could keep the pipes open.
    """
    options: dict = {}
    if sys.platform == "win32":
        options["creationflags"] = subprocess.CREATE_NO_WINDOW
    else:
        options["start_new_session"] = True
    process = subprocess.Popen(command, env=environment, cwd=cwd, stdin=subprocess.PIPE,
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                               encoding="utf-8", errors="replace", **options)
    try:
        out, err = process.communicate(input, timeout=timeout)
    except subprocess.TimeoutExpired:
        _kill_tree(process)
        try:
            out, err = process.communicate(timeout=5)
        except (subprocess.TimeoutExpired, ValueError, OSError):
            out, err = "", ""
        return None, out, err
    except BaseException:
        _kill_tree(process)
        raise
    return process.returncode, out, err


def _own_unit(name: str) -> list[str]:
    """On Linux, a systemd scope of its own.

    The app may run as a unit that takes its children down with it, and an update
    started from the app has to outlive it. The name also tells the desktop
    portal which app a restarted one is.
    """
    if sys.platform != "linux" or os.environ.get("DT_TEST_ROOT"):
        return []
    systemd = shutil.which("systemd-run")
    if not systemd or run(["systemctl", "--user", "show-environment"], None,
                          timeout=10).returncode:
        return []
    return [systemd, "--user", "--scope", "--quiet", "--collect",
            f"--unit={name}-{uuid.uuid4().hex[:8]}", "--"]


def detach(command: list[str], unit: str) -> None:
    """Start something that carries on after this process and its parent end."""
    options: dict = {}
    if sys.platform == "win32":
        options["creationflags"] = (subprocess.DETACHED_PROCESS
                                    | subprocess.CREATE_NEW_PROCESS_GROUP)
    else:
        options["start_new_session"] = True
    subprocess.Popen([*_own_unit(unit), *command], stdin=subprocess.DEVNULL,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **options)


# --- the running app ------------------------------------------------------------


def hello() -> dict | None:
    """What the running app says about itself, or None if none answers."""
    if os.environ.get("DT_TEST_ROOT") and not os.environ.get("DT_SOCKET"):
        return None  # a test must never reach the app on your desktop
    try:
        return ipc.send("hello", timeout=2.0)
    except DtError:
        return None


def app_busy() -> str | None:
    """Why the app cannot be restarted right now."""
    found = hello()
    return str(found["busy"]) if found and found.get("busy") else None


def quit_app(timeout: float, *, force: bool = False) -> bool:
    """Ask a running app to close. True if one was running."""
    found = hello()
    if found is None:
        return False
    try:
        ipc.send("quit")
    except DtError:
        if not force:
            raise DtError("app_stays", "the running app would not close; quit it and retry") \
                from None
    deadline = time.monotonic() + timeout
    pid = found.get("pid")
    while time.monotonic() < deadline:
        if hello() is None and not _alive(pid):
            return True
        time.sleep(0.1)
    if force:
        return True
    raise DtError("app_stays", "the running app would not close; quit it and retry")


def _alive(pid) -> bool:
    if not isinstance(pid, int) or pid <= 0 or sys.platform == "win32":
        return False  # Windows: the pipe closing is the sign
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def start_app() -> None:
    launcher = layout.stable_app_binary()
    if not launcher.exists():
        return
    detach([str(launcher), "--dt", str(layout.stable_dt())], f"app-{_APP_ID}")


def open_app(timeout: float = 10) -> bool:
    """Start the installed app unless one is running. True if this started it."""
    if hello() is not None:
        return False
    if not layout.stable_app_binary().exists():
        raise DtError("no_app", "the app is not installed")
    if sys.platform.startswith("linux") and not (os.environ.get("DISPLAY")
                                                 or os.environ.get("WAYLAND_DISPLAY")):
        raise DtError("no_desktop", "there is no desktop session here; "
                                    "the app starts when you sign in")
    start_app()
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if hello() is not None:  # so that `dt doctor`, run next, finds it
            return True
        time.sleep(0.2)
    raise DtError("app_not_started", "the app did not start; run daily-tracker-app to see why")


def await_app(version: str, timeout: float) -> None:
    """The handshake: the new app is up, is that version, and can talk to its dt."""
    deadline = time.monotonic() + timeout
    found = None
    while time.monotonic() < deadline:
        found = hello()
        if found and found.get("dt_ok") is not None:
            if found.get("version") != version:
                raise DtError("unhealthy",
                              f"{version} didn't pass its health check: another version started.")
            if found["dt_ok"] is False:
                raise DtError("unhealthy", f"{version} didn't pass its health check: "
                                           "the app and dt couldn't connect.")
            return
        time.sleep(0.2)
    why = "the app didn't start" if found is None else "the app and dt couldn't connect"
    raise DtError("unhealthy", f"{version} didn't pass its health check: {why}.")


# --- the stable paths, to put back ------------------------------------------------


def links() -> dict:
    """What the stable paths point at now."""
    if layout.windows():
        current = layout.bin_dir() / "current.txt"
        return {str(current): current.read_text(encoding="utf-8") if current.is_file() else None}
    return {str(link): os.readlink(link) if link.is_symlink() else None
            for link in (layout.stable_dt(), layout.stable_app())}


def restore_links(before: dict) -> None:
    for path, target in before.items():
        link = Path(path)
        if layout.windows():
            if target is not None:
                link.write_text(target, encoding="utf-8")
            continue
        if target is None:
            if link.is_symlink():
                link.unlink()
            aside = link.with_name(f"{link.name}.old")
            if aside.is_dir() and not link.exists():  # the macOS bundle that was moved away
                os.replace(aside, link)
            continue
        temporary = link.with_name(f".{link.name}.back")
        temporary.unlink(missing_ok=True)
        temporary.symlink_to(target)
        os.replace(temporary, link)
