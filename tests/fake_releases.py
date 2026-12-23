"""Stand-ins for the update tests: a release server, the programs in a release, and
the running app.

The server is real HTTP on this machine, laid out like GitHub's download URLs.
The "binaries" are small JSON files that say how they behave, so the same tests
run on every system.
"""

from __future__ import annotations

import hashlib
import io
import json
import tarfile
import threading
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from subprocess import CompletedProcess

from daily_tracker import updates
from daily_tracker.platform import ipc, layout, processes

REPO = "someone/daily-tracker"
_REAL_RUN = processes.run


class Server:
    def __init__(self):
        self.files: dict[str, bytes] = {}
        self.requests: list[tuple[str, dict]] = []
        self.status: int | None = None  # answer everything with this
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):  # noqa: N802 (the name http.server calls)
                outer.requests.append((self.path, dict(self.headers)))
                body = outer.files.get(self.path)
                if outer.status:
                    self.send_response(outer.status)
                    self.send_header("Retry-After", "3600")
                    self.end_headers()
                    return
                if body is None:
                    self.send_error(404)
                    return
                etag = f'"{hashlib.sha256(body).hexdigest()[:16]}"'
                if self.headers.get("If-None-Match") == etag:
                    self.send_response(304)
                    self.end_headers()
                    return
                self.send_response(200)
                self.send_header("ETag", etag)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()

    def asked(self, suffix: str) -> list[dict]:
        return [headers for path, headers in self.requests if path.endswith(suffix)]

    def publish(self, version: str, *, channel: str = "stable", repo: str = REPO,
                api: int = ipc.API_VERSION, app: dict | None = None, core: dict | None = None,
                attested: bool = True, corrupt: str | None = None, **fields) -> dict:
        """One release. `app` and `core` change how its programs behave."""
        app_says = {"version": version, "api": api, "starts": True, "dt_ok": True} | (app or {})
        core_says = {"version": version, "api": api, "healthy": True} | (core or {})
        wheel = f"daily_tracker-{version.replace('-dev.', '.dev').split('+')[0]}-py3-none-any.whl"
        files = {
            "wheel": (wheel, json.dumps(core_says).encode()),
            "constraints": ("constraints.txt", b"typer==1\n"),
            f"app-{updates.platform_key()}": _archive(version, json.dumps(app_says).encode()),
        }
        tag = f"v{version}" if channel == "stable" else f"edge-{version.split('.')[-1].split('+')[0]}"
        manifest = {
            "schema": 1, "version": version, "channel": channel, "tag": tag, "api_version": api,
            "min_vault_schema": 1, "max_vault_schema": 1, "requires_migration": False,
            "notes": f"- Changes in {version}",
            "artifacts": {key: {"name": name, "size": len(data),
                                "sha256": hashlib.sha256(data).hexdigest()}
                          for key, (name, data) in files.items()},
        } | fields
        base = f"/{repo}/releases/download/{tag}"
        for name, data in files.values():
            self.files[f"{base}/{name}"] = data + b"!" if corrupt == name else data
        raw = json.dumps(manifest).encode()
        if attested:
            covered = [hashlib.sha256(data).hexdigest() for _, data in files.values()]
            covered.append(hashlib.sha256(raw).hexdigest())
            self.files[f"{base}/attestation.sigstore.json"] = json.dumps(
                {"repo": repo, "covers": covered}).encode()
        where = "latest/download" if channel == "stable" else f"download/{channel}"
        self.files[f"/{repo}/releases/{where}/manifest.json"] = raw
        return manifest


def _archive(version: str, program: bytes) -> tuple[str, bytes]:
    key = updates.platform_key()
    inner = ("daily-tracker.app/Contents/MacOS/daily-tracker-app" if layout.mac()
             else "daily-tracker-app.exe" if layout.windows() else "daily-tracker-app")
    buffer = io.BytesIO()
    if layout.windows():
        with zipfile.ZipFile(buffer, "w") as bundle:
            bundle.writestr(inner, program)
            for stub in layout.WINDOWS_STUBS:
                bundle.writestr(stub, b"stub")
        return f"daily-tracker-{version}-{key}.zip", buffer.getvalue()
    with tarfile.open(fileobj=buffer, mode="w:gz") as bundle:
        member = tarfile.TarInfo(inner)
        member.size, member.mode = len(program), 0o755
        bundle.addfile(member, io.BytesIO(program))
    return f"daily-tracker-{version}-{key}.tar.gz", buffer.getvalue()


def fake_attest(files: list[Path], bundle: Path, repo: str) -> None:
    """Stands for gh and sigstore: the bundle must cover every file, for this repository."""
    from daily_tracker import attest

    if not bundle.is_file():
        raise attest.Refused("the release has no attestation")
    said = json.loads(bundle.read_text())
    missing = [f.name for f in files if hashlib.sha256(f.read_bytes()).hexdigest()
               not in said["covers"]]
    if said["repo"] != repo or missing:
        raise attest.Refused("not built by this repository")


def behind_stub(path: Path) -> Path:
    """What a Windows launcher starts: the program of the version `current.txt` names."""
    if layout.windows() and path.is_file() and path.read_bytes() == b"stub":
        folder = Path((path.parent / "current.txt").read_text(encoding="utf-8"))
        return layout.core_dt(folder) if path.stem.startswith("dt") else layout.app_binary(folder)
    return path


class Programs:
    """Answers for `uv`, the installed `dt` and the app binary; anything else really runs."""

    def __init__(self):
        self.ran: list[list[str]] = []
        self.environments: list[dict] = []

    def run(self, command, environment, *, timeout, cwd=None):
        name = Path(command[0]).name
        if name.startswith("git"):
            return _REAL_RUN(command, environment, timeout=timeout, cwd=cwd)
        self.ran.append(list(command))
        self.environments.append(environment or {})

        def done(out="", code=0, error=""):
            return CompletedProcess(command, code, out, error)

        if name.startswith("uv"):
            return self._uv(command, environment, done)
        if name.startswith("xattr") or name.startswith("codesign"):
            return done()
        try:
            says = json.loads(behind_stub(Path(command[0])).read_bytes())
        except (OSError, ValueError) as error:
            return done(code=127, error=str(error))
        if "--version" in command:
            if not says.get("starts", True):
                return done(code=134, error="boom")
            return done(f"daily-tracker-app {says['version']} api {says['api']}\n")
        if "doctor" in command:
            healthy = says.get("healthy", True)
            if "checkout" in says:
                healthy = not (Path(says["checkout"]) / "broken-core").exists()
            return done(json.dumps({"ok": True, "healthy": healthy, "version": says["version"],
                                    "api_version": says["api"]}) + "\n", 0 if healthy else 1)
        return done('{"ok": true}\n')

    def _uv(self, command, environment, done):
        if "tool" not in command:
            return done()  # uv sync
        target = Path(environment["UV_TOOL_BIN_DIR"]) / ("dt.exe" if layout.windows() else "dt")
        target.parent.mkdir(parents=True, exist_ok=True)
        if "--editable" in command:
            # Editable: what runs is whatever is in the checkout at the time.
            says = {"version": "0.1.0", "api": ipc.API_VERSION, "checkout": command[-1]}
            target.write_text(json.dumps(says))
        else:
            target.write_bytes(Path(command[-1]).read_bytes())
        return done()

    def dt_calls(self, *words: str) -> list[list[str]]:
        return [c for c in self.ran if c[1:1 + len(words)] == list(words)]


class App:
    """The running app, as the update sees it over its socket."""

    def __init__(self):
        self.running: dict | None = None
        self.started: list[str] = []
        self.busy: list[str] = []  # each `hello` takes one off the front
        self.stays = False

    def start(self, command: list[str], unit: str = "") -> None:
        says = json.loads(behind_stub(Path(command[0])).read_bytes())
        self.started.append(says["version"])
        self.running = says if says.get("starts_running", True) else None

    def send(self, cmd: str, **_) -> dict:
        if self.running is None:
            raise ipc.NotRunning()
        if cmd == "quit":
            if not self.stays:
                self.running = None
            return {"ok": True}
        return {"ok": True, "version": self.running["version"], "api_version": self.running["api"],
                "dt_ok": self.running.get("dt_ok", True), "pid": None,
                "busy": self.busy.pop(0) if self.busy else None}
