#!/usr/bin/env python3
# /// script
# requires-python = ">=3.9"
# ///
"""Phase 0A checks for macOS and Windows (it also runs on Linux).

Prints a JSON report to paste back. The report holds versions, yes/no answers and
counts: no names, paths or file contents. Work files go in a temporary folder that
is removed afterwards. See docs/os-checks.md.
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from pathlib import Path

MODEL = "claude-haiku-5.5"
TOOLS = ("uv", "git", "rg", "copilot", "cargo", "rustc")
# Agent name -> (override variable, directory under the home folder)
STORES = {
    "codex": ("CODEX_HOME", ".codex/sessions"),
    "claude-code": ("CLAUDE_CONFIG_DIR", ".claude/projects"),
    "copilot": ("COPILOT_HOME", ".copilot/session-state"),
    "opencode": ("OPENCODE_DATA_DIR", ".local/share/opencode"),
    "gemini-cli": (None, ".gemini/tmp"),
    "antigravity": (None, ".gemini/antigravity"),
    "antigravity-ide": (None, ".gemini/antigravity-ide"),
    "antigravity-cli": (None, ".gemini/antigravity-cli"),
}
KNOWN_SUFFIXES = (".jsonl", ".json", ".db", ".sqlite", ".pb", ".yaml")


def run(args, timeout=30, **kwargs):
    return subprocess.run(args, capture_output=True, text=True, errors="replace", timeout=timeout, **kwargs)


def tool_versions(work: Path) -> dict:
    env = {**os.environ, "COPILOT_HOME": str(work / "copilot-version")}
    found = {}
    for name in TOOLS:
        exe = shutil.which(name)
        if not exe:
            found[name] = None
            continue
        try:
            done = run([exe, "--version"], env=env, stdin=subprocess.DEVNULL)
            match = re.search(r"\d+\.\d+(\.\d+)?", done.stdout + done.stderr)
            found[name] = match.group(0) if match else "present"
        except (OSError, subprocess.SubprocessError) as error:
            found[name] = type(error).__name__
    return found


def agent_stores(home: Path, limit: int = 20000) -> dict:
    report = {}
    for agent, (variable, relative) in STORES.items():
        folder = home / relative
        entry = {"default_folder": folder.is_dir(), "override_set": bool(variable and os.environ.get(variable))}
        if entry["default_folder"]:
            counts, seen = {}, 0
            for _, _, files in os.walk(folder):
                for name in files:
                    suffix = Path(name).suffix.lower()
                    key = suffix if suffix in KNOWN_SUFFIXES else "other"
                    counts[key] = counts.get(key, 0) + 1
                    seen += 1
                if seen >= limit:
                    entry["truncated"] = True
                    break
            entry["files"] = counts
        report[agent] = entry
    return report


def idle_seconds() -> float:
    """Seconds since the last keyboard or mouse input (macOS and Windows)."""
    import ctypes

    if sys.platform == "darwin":
        quartz = ctypes.CDLL("/System/Library/Frameworks/ApplicationServices.framework/ApplicationServices")
        read = quartz.CGEventSourceSecondsSinceLastEventType
        read.restype, read.argtypes = ctypes.c_double, [ctypes.c_int32, ctypes.c_uint32]
        return read(0, 0xFFFFFFFF)

    class LastInput(ctypes.Structure):
        _fields_ = [("size", ctypes.c_uint), ("tick", ctypes.c_uint)]

    last = LastInput(ctypes.sizeof(LastInput), 0)
    if not ctypes.windll.user32.GetLastInputInfo(ctypes.byref(last)):
        raise OSError("GetLastInputInfo failed")
    return ((ctypes.windll.kernel32.GetTickCount() - last.tick) & 0xFFFFFFFF) / 1000


def idle_check(wait: float = 3.0) -> dict:
    if sys.platform not in ("darwin", "win32"):
        return {"skipped": "Linux uses the Wayland or X11 API from the app"}
    print(f"Idle check: leave the keyboard and mouse alone for {wait:.0f} seconds...", file=sys.stderr)
    before = idle_seconds()
    time.sleep(wait)
    after = idle_seconds()
    return {"before_s": round(before, 1), "after_s": round(after, 1), "rises_without_input": after - before > wait - 1}


def appearance() -> str:
    if sys.platform == "darwin":
        done = run(["defaults", "read", "-g", "AppleInterfaceStyle"])
        return "dark" if "Dark" in done.stdout else "light"
    if sys.platform == "win32":
        import winreg

        key = r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize"
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key) as opened:
            return "light" if winreg.QueryValueEx(opened, "AppsUseLightTheme")[0] else "dark"
    return "not checked"


def unix_socket(work: Path, home: Path) -> dict:
    if sys.platform == "win32":
        return {"skipped": "Windows uses a named pipe"}
    path = str(work / "s.sock")
    with socket.socket(socket.AF_UNIX) as server:
        server.bind(path)
        server.listen(1)
        with socket.socket(socket.AF_UNIX) as client:
            client.settimeout(5)
            client.connect(path)
            peer, _ = server.accept()
            with peer:
                client.sendall(b"ping")
                result = {"round_trip": peer.recv(4) == b"ping"}
    if sys.platform == "darwin":
        state = home / "Library/Application Support/daily-tracker"
        # macOS limits a socket path to 104 bytes including the ending zero.
        result["app_sock_path_fits"] = len(os.fsencode(str(state / "app.sock"))) < 104
        result["per_vault_path_fits"] = len(os.fsencode(str(state / str(uuid.uuid4()) / "app.sock"))) < 104
    return result


PIPE_SERVER = """
$pipe = New-Object System.IO.Pipes.NamedPipeServerStream('{name}', [System.IO.Pipes.PipeDirection]::InOut)
[Console]::Out.WriteLine('ready'); [Console]::Out.Flush()
$pipe.WaitForConnection()
$reader = New-Object System.IO.StreamReader($pipe)
$writer = New-Object System.IO.StreamWriter($pipe); $writer.AutoFlush = $true
$writer.WriteLine($reader.ReadLine()); $pipe.WaitForPipeDrain(); $pipe.Dispose()
"""


def named_pipe() -> dict:
    """The way `dt` would talk to the app: open the pipe like a file."""
    if sys.platform != "win32":
        return {"skipped": "not Windows"}
    name = "daily-tracker-probe-" + uuid.uuid4().hex
    server = subprocess.Popen(
        ["powershell", "-NoProfile", "-NonInteractive", "-Command", PIPE_SERVER.format(name=name)],
        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True,
    )
    answer = []

    def talk():
        if server.stdout.readline().strip() != "ready":
            return
        with open("\\\\.\\pipe\\" + name, "r+b", buffering=0) as pipe:
            pipe.write(b"ping\n")
            answer.append(pipe.readline().strip())

    worker = threading.Thread(target=talk, daemon=True)
    try:
        worker.start()
        worker.join(30)
        return {"round_trip": answer == [b"ping"]}
    finally:
        server.kill()
        server.wait()


def replace_over(target: Path, text: str) -> str:
    """Write a sibling file and move it over `target`, as the real app will."""
    fresh = target.with_name(target.name + ".tmp")
    fresh.write_text(text, encoding="utf-8")
    try:
        os.replace(fresh, target)
        return "ok"
    except OSError as error:
        fresh.unlink()
        return type(error).__name__


def filesystem(work: Path) -> dict:
    target = work / "open.md"
    target.write_text("one", encoding="utf-8")
    with open(target, "rb"):
        result = {"replace_while_open_for_reading": replace_over(target, "two")}

    (work / "Note.md").write_text("upper", encoding="utf-8")
    (work / "note.md").write_text("lower", encoding="utf-8")
    result["names_differing_only_in_case_collide"] = (work / "Note.md").read_text(encoding="utf-8") == "lower"

    deep = work
    for _ in range(7):
        deep = deep / ("d" * 40)
    try:
        deep.mkdir(parents=True)
        (deep / "note.md").write_text("x", encoding="utf-8")
        result["path_over_260_chars"] = "ok"
    except OSError as error:
        result["path_over_260_chars"] = type(error).__name__

    if sys.platform == "win32":
        import winreg

        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Control\FileSystem") as key:
            result["long_paths_enabled_in_registry"] = bool(winreg.QueryValueEx(key, "LongPathsEnabled")[0])
    return result


def obsidian_replace(folder: Path, rounds: int = 50, wait=input) -> dict:
    """Optional: replace a throwaway note while Obsidian shows it. Use a scratch vault."""
    note = folder / f"dt-probe-{uuid.uuid4().hex[:8]}.md"
    note.write_text("# daily-tracker probe\n", encoding="utf-8")
    try:
        wait(f"Open '{note.name}' in Obsidian, leave it on screen, then press Enter. ")
        results = {}
        for number in range(rounds):
            outcome = replace_over(note, f"# daily-tracker probe\n\nwrite {number}\n")
            results[outcome] = results.get(outcome, 0) + 1
            time.sleep(0.2)
        return {"replacements": results}
    finally:
        note.unlink()


def mac_security() -> dict:
    """Whether this Mac restricts unsigned apps: Gatekeeper and device management."""
    if sys.platform != "darwin":
        return {"skipped": "not macOS"}
    gatekeeper = run(["spctl", "--status"])
    enrolled = run(["profiles", "status", "-type", "enrollment"]).stdout
    answers = dict(re.findall(r"^(Enrolled via DEP|MDM enrollment):\s*(Yes|No)", enrolled, re.M))
    return {
        "gatekeeper_enabled": "assessments enabled" in gatekeeper.stdout + gatekeeper.stderr,
        "managed_device": answers.get("MDM enrollment"),
        "enrolled_by_organisation": answers.get("Enrolled via DEP"),
        "codesign_available": bool(shutil.which("codesign")),
    }


def llm_call(work: Path) -> dict:
    """One small paid Copilot call, with its own state folder. Off unless --llm is given."""
    exe = shutil.which("copilot")
    if not exe:
        return {"skipped": "copilot not found"}
    usage = work / "usage.json"
    done = run(
        [exe, "-s", "--model", MODEL, "--available-tools=", "--no-custom-instructions",
         "--disable-builtin-mcps", "--no-ask-user", "--no-auto-update", "--sync-session=off",
         "--reasoning-effort", "low", "--usage-output-file", str(usage)],
        input="Reply with the single word OK.", cwd=work, timeout=180,
        env={**os.environ, "COPILOT_HOME": str(work / "copilot-home")},
    )
    result = {"exit_code": done.returncode, "answered": "OK" in done.stdout.upper()}
    if usage.is_file():
        data = json.loads(usage.read_text(encoding="utf-8"))
        result["models"] = sorted(data.get("modelMetrics", {}))
        result["credits"] = data.get("totalNanoAiu", 0) / 1e9
    return result


def os_release() -> str:
    """Version numbers only: a Linux kernel name can carry a distribution or host name."""
    if sys.platform == "darwin":
        return platform.mac_ver()[0]
    text = platform.version() if sys.platform == "win32" else platform.release()
    match = re.match(r"\d+(\.\d+)*", text)
    return match.group(0) if match else "unknown"


def build_report(work: Path, home: Path, llm: bool = False, obsidian: Path | None = None) -> dict:
    checks = {
        "tools": lambda: tool_versions(work),
        "agent_stores": lambda: agent_stores(home),
        "idle": idle_check,
        "appearance": appearance,
        "unix_socket": lambda: unix_socket(work, home),
        "named_pipe": named_pipe,
        "filesystem": lambda: filesystem(work),
        "mac_security": mac_security,
    }
    if llm:
        checks["llm"] = lambda: llm_call(work)
    if obsidian:
        checks["obsidian_replace"] = lambda: obsidian_replace(obsidian)
    report = {
        "probe_version": 1,
        "system": platform.system(),
        "release": os_release(),
        "machine": platform.machine(),
        "python": platform.python_version(),
    }
    for name, check in checks.items():
        try:
            report[name] = check()
        except Exception as error:  # the message could hold a path, so keep the type only
            report[name] = {"error": type(error).__name__}
    return report


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--llm", action="store_true",
                        help="also make one small Copilot call (uses whichever account Copilot is signed in to)")
    parser.add_argument("--obsidian-dir", type=Path, metavar="FOLDER",
                        help="also test replacing a throwaway note that Obsidian has open (use a scratch vault)")
    args = parser.parse_args(argv)
    work = Path(tempfile.mkdtemp(prefix="dtp-"))
    try:
        report = build_report(work, Path.home(), args.llm, args.obsidian_dir)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
