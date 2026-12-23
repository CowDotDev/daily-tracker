#!/usr/bin/env python3
"""What the release workflow does, apart from building and uploading (plan §16.3).

    release.py settle --repo OWNER/NAME --quiet-minutes 15     (prints sha=, empty: none)
    release.py plan --sha SHA --run N [--event push|dispatch] [--bump patch|minor|major]
    release.py bump --version X.Y.Z
    release.py stamp --version V --repo OWNER/NAME --channel stable|edge --commit SHA
    release.py constraints --out dist/constraints.txt
    release.py package --os linux|macos|windows --bin target/release --out dist
    release.py manifest --dist dist --version V --channel C --repo OWNER/NAME
    release.py installers --dist dist --repo OWNER/NAME --tag T --channel C
    release.py checksums --dist dist
    release.py notes --version V      (needs the full history and its tags)
    release.py stale --keep 10        (tags on stdin; prints the edge ones to delete)

Standard library only: it runs before anything is installed.
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import io
import json
import plistlib
import re
import shutil
import subprocess
import sys
import tarfile
import time
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
APP = "daily-tracker-app"
BUNDLE_NAME = "daily-tracker.app"
ARCH = {"linux": "x86_64", "macos": "aarch64", "windows": "x86_64"}
NOTICES = "THIRD_PARTY_NOTICES.txt"
_NOTES_LIMIT = 20_000
_STABLE = re.compile(r"^(\d+)\.(\d+)\.(\d+)$")
_GROUPS = ("### Application Changes", "### CLI Changes")


def parts(version: str) -> tuple[int, int, int]:
    found = _STABLE.match(version)
    if not found:
        raise SystemExit(f"not a release version: {version!r}")
    return tuple(int(n) for n in found.groups())


def bumped(version: str, bump: str) -> str:
    major, minor, patch = parts(version)
    if bump == "major":
        return f"{major + 1}.0.0"
    if bump == "minor":
        return f"{major}.{minor + 1}.0"
    return f"{major}.{minor}.{patch + 1}"


def plan(current: str, tags: list[str], *, sha: str, run: int, event: str = "push",
         bump: str = "none") -> dict:
    """Which release this run makes.

    Stable: asked for with the button, or a push that raised VERSION above the last
    release. The very first stable release is only ever asked for. Else an edge build of
    the version that comes next.
    """
    released = [parts(t[1:]) for t in tags if t.startswith("v") and _STABLE.match(t[1:])]
    taken = f"v{current}" in tags
    if event == "dispatch":
        version = current if bump == "none" else bumped(current, bump)
        if f"v{version}" in tags:
            raise SystemExit(f"v{version} is already released; choose a bump")
        return {"channel": "stable", "version": version, "tag": f"v{version}",
                "bumped": version != current}
    if released and not taken and parts(current) > max(released):
        return {"channel": "stable", "version": current, "tag": f"v{current}", "bumped": False}
    coming = bumped(current, "patch") if taken else current
    return {"channel": "edge", "version": f"{coming}-dev.{run}+{sha[:7]}",
            "tag": f"edge-{run}", "bumped": False}


def settle(quiet: int, *, head, released, passed, button_waiting, now=time.time,
           sleep=time.sleep) -> tuple[str, str]:
    """The commit a push releases once merging stops: (sha, "") or ("", why none).

    Always the head of main, whichever push started the run: CI finishes out of order, and
    GitHub refuses the workflow's token a release of an older commit with other workflows.
    `quiet` is in seconds. `head` gives (sha, when it was committed).
    """
    while True:
        # GitHub keeps one run waiting per group, so this one must not hold it up.
        if button_waiting():
            return "", "a release asked for with the button is waiting; it takes these commits"
        sha, committed = head()
        left = committed + quiet - now()
        if left <= 0:
            break
        sleep(min(left, 60))
    if released(sha):
        return "", f"{sha[:7]} is already released"
    if not passed(sha):
        return "", f"CI has not passed on {sha[:7]}; the run that follows its CI releases it"
    return sha, ""


def stale_edges(tags: list[str], keep: int) -> list[str]:
    edges = [(int(m.group(1)), t) for t in tags if (m := re.match(r"^edge-(\d+)$", t))]
    return [tag for _, tag in sorted(edges, reverse=True)[keep:]]


def released_changelog(text: str, version: str, date: str) -> str:
    """`## Unreleased` becomes this version's section, with an empty one above it."""
    if "## Unreleased\n" not in text:
        raise SystemExit("CHANGELOG.md has no '## Unreleased' section")
    empty = "".join(f"{group}\n\n" for group in _GROUPS)
    return text.replace("## Unreleased\n", f"## Unreleased\n\n{empty}## {version} - {date}\n", 1)


def section(text: str, title: str) -> str:
    found = re.search(rf"^## {re.escape(title)}(?: - [^\n]*)?\n(.*?)(?=^## |\Z)", text,
                      re.MULTILINE | re.DOTALL)
    return found.group(1).strip() if found else ""


def entries(text: str) -> list[tuple[str, str]]:
    """Each top-level bullet, with the `###` heading it sits under."""
    found: list[tuple[str, str]] = []
    group, open_ = "", False
    for line in text.splitlines():
        if line.startswith("#"):
            group, open_ = line if line.startswith("### ") else "", False
        elif line.startswith("- "):
            found.append((group, line))
            open_ = True
        elif open_ and line.startswith(" "):
            found[-1] = (group, f"{found[-1][1]}\n{line}")
        elif line:
            open_ = False
    return found


def notes(text: str, version: str, before: str = "") -> str:
    """What this release changed: the bullets the last one, `before`, did not have."""
    stable = bool(_STABLE.match(version))
    found = (section(text, version) if stable else "") or section(text, "Unreleased")
    seen = {bullet for _, bullet in entries(before)}
    lines: list[str] = []
    last = ""
    for group, bullet in entries(found):
        if bullet in seen:
            continue
        if group != last:
            lines += [""] * bool(lines) + [group, ""]
            last = group
        lines.append(bullet)
    found = "\n".join(lines).strip()
    if len(found) > _NOTES_LIMIT:
        found = found[:_NOTES_LIMIT].rsplit("\n", 1)[0] + "\n- …"
    return found or "No notable changes."


def _git(*args: str) -> str:
    return subprocess.run(["git", *args], cwd=ROOT, check=True, capture_output=True,
                          encoding="utf-8").stdout.strip()


def _gh(path: str, jq: str) -> str:
    return subprocess.run(["gh", "api", path, "--jq", jq], check=True, capture_output=True,
                          encoding="utf-8").stdout.strip()


def _head(repo: str) -> tuple[str, float]:
    sha, date = _gh(f"repos/{repo}/commits/main", '.sha + " " + .commit.committer.date').split()
    return sha, dt.datetime.fromisoformat(date.replace("Z", "+00:00")).timestamp()


def _released(sha: str) -> bool:
    tags = _git("ls-remote", "--tags", "origin").splitlines()
    return any(line.startswith(sha) and re.search(r"refs/tags/(edge-\d+|v\d+\.\d+\.\d+)(\^\{\})?$",
                                                  line) for line in tags)


def _passed(repo: str, sha: str) -> bool:
    path = (f"repos/{repo}/actions/workflows/ci.yml/runs"
            f"?head_sha={sha}&branch=main&event=push&per_page=1")
    return _gh(path, ".workflow_runs[0].conclusion") == "success"


def _button_waiting(repo: str) -> bool:
    path = f"repos/{repo}/actions/workflows/release.yml/runs?event=workflow_dispatch&per_page=10"
    found = _gh(path, ".workflow_runs[].status").split()
    return any(status in ("queued", "pending", "requested", "waiting") for status in found)


def previous_changelog(version: str) -> str:
    """CHANGELOG.md as of the release this one is compared with.

    An edge build follows the nearest release behind it, edge or stable. A stable one
    follows the stable release before it, so it lists everything since then.
    """
    if _git("rev-parse", "--is-shallow-repository") == "true":
        raise SystemExit("release notes need the full history: check out with fetch-depth: 0")
    tags = _git("tag", "--list").split()
    if _STABLE.match(version):
        older = [t for t in tags if t.startswith("v") and _STABLE.match(t[1:])
                 and parts(t[1:]) < parts(version)]
        tag = max(older, key=lambda t: parts(t[1:]), default="")
    else:
        own = f"edge-{re.search(r'-dev\.(\d+)', version).group(1)}"
        behind = [t for t in _git("tag", "--merged", "HEAD").split()
                  if t != own and re.match(r"^(edge-\d+|v\d+\.\d+\.\d+)$", t)]
        # The one with the fewest commits since.
        tag = min(behind, key=lambda t: int(_git("rev-list", "--count", f"{t}..HEAD")),
                  default="")
    return _git("show", f"{tag}:CHANGELOG.md") if tag else ""


def _read(name: str) -> str:
    return (ROOT / name).read_text(encoding="utf-8")


def _found(pattern: str, name: str) -> str:
    found = re.search(pattern, _read(name), re.MULTILINE)
    if not found:
        raise SystemExit(f"{name}: {pattern!r} not found")
    return found.group(1)


def api_version() -> int:
    return int(_found(r"^API_VERSION = (\d+)", "src/daily_tracker/platform/ipc.py"))


def schema_version() -> int:
    return int(_found(r"^SCHEMA_VERSION = (\d+)", "src/daily_tracker/__init__.py"))


def safe_name(version: str) -> str:
    """GitHub rewrites some characters in asset names; `+` is not worth the risk."""
    return version.replace("+", ".")


def sha256(path: Path) -> str:
    with open(path, "rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


# --- building the files of a release ---------------------------------------------


def stamp(version: str, repo: str, channel: str, commit: str) -> None:
    subprocess.run([sys.executable, str(ROOT / "scripts/sync_version.py"), "--set", version],
                   check=True)
    built = {"version": version, "repo": repo, "channel": channel, "commit": commit}
    (ROOT / "src/daily_tracker/_release.json").write_text(json.dumps(built) + "\n",
                                                         encoding="utf-8")


def constraints(out: Path) -> None:
    """The exact versions this release was tested with."""
    out.parent.mkdir(parents=True, exist_ok=True)
    text = subprocess.run(["uv", "export", "--frozen", "--no-dev", "--no-emit-project",
                           "--no-hashes", "--no-header", "--no-annotate"],
                          cwd=ROOT, check=True, capture_output=True, text=True).stdout
    out.write_text(text, encoding="utf-8")


def _carried(notices: Path) -> list[tuple[str, Path]]:
    """Licence files that travel with the binaries."""
    if not notices.is_file():
        raise SystemExit(f"run scripts/third_party_notices.py first: no {notices}")
    return [("LICENSE", ROOT / "LICENSE"), (NOTICES, notices)]


def _tar(out: Path, files: list[tuple[str, bytes, int]]) -> None:
    with tarfile.open(out, "w:gz") as archive:
        for name, data, mode in files:
            member = tarfile.TarInfo(name)
            member.size, member.mode = len(data), mode
            archive.addfile(member, io.BytesIO(data))


def package(system: str, binaries: Path, out: Path, version: str, *,
            notices: Path = ROOT / "dist-notices" / NOTICES, sign: bool = True) -> Path:
    out.mkdir(parents=True, exist_ok=True)
    stem = f"daily-tracker-{safe_name(version)}-{system}-{ARCH[system]}"
    carried = _carried(notices)
    if system == "windows":
        archive = out / f"{stem}.zip"
        with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as bundle:
            for name in (APP, "launcher", "launcher-w"):
                bundle.write(binaries / f"{name}.exe", f"{name}.exe")
            for name, path in carried:
                bundle.write(path, name)
        return archive
    archive = out / f"{stem}.tar.gz"
    program = (binaries / APP).read_bytes()
    if system == "linux":
        _tar(archive, [(APP, program, 0o755),
                       *((name, path.read_bytes(), 0o644) for name, path in carried)])
        return archive
    staging = out / "staging"
    shutil.rmtree(staging, ignore_errors=True)
    contents = staging / BUNDLE_NAME / "Contents"
    (contents / "MacOS").mkdir(parents=True)
    (contents / "Resources").mkdir()
    (contents / "MacOS" / APP).write_bytes(program)
    (contents / "MacOS" / APP).chmod(0o755)
    (contents / "Info.plist").write_bytes(plistlib.dumps({
        "CFBundleIdentifier": "dev.dailytracker.app", "CFBundleName": "daily-tracker",
        "CFBundleExecutable": APP, "CFBundlePackageType": "APPL",
        "CFBundleShortVersionString": version.split("-")[0], "LSUIElement": True}))
    for name, path in carried:
        shutil.copy(path, contents / "Resources" / name)
    if sign and sys.platform == "darwin":  # ad hoc: enough to run, not a developer identity
        subprocess.run(["codesign", "-s", "-", "--force", "--deep",
                        str(staging / BUNDLE_NAME)], check=True)
    with tarfile.open(archive, "w:gz") as bundle:
        bundle.add(staging / BUNDLE_NAME, BUNDLE_NAME)
    shutil.rmtree(staging)
    return archive


def artifacts(dist: Path, version: str) -> dict[str, Path]:
    """The files of this release by the names the updater asks for."""
    found: dict[str, Path] = {}
    wheels = list(dist.glob("*.whl"))
    if len(wheels) != 1:
        raise SystemExit(f"{dist} should hold one wheel, not {len(wheels)}")
    found["wheel"] = wheels[0]
    found["constraints"] = dist / "constraints.txt"
    for system, arch in ARCH.items():
        ending = "zip" if system == "windows" else "tar.gz"
        path = dist / f"daily-tracker-{safe_name(version)}-{system}-{arch}.{ending}"
        if path.is_file():
            found[f"app-{system}-{arch}"] = path
    return found


def manifest(dist: Path, *, version: str, channel: str, repo: str, moved_to: str = "",
             breaking: str = "", partial: bool = False, before: str = "") -> dict:
    files = artifacts(dist, version)
    missing = [s for s, a in ARCH.items() if f"app-{s}-{a}" not in files]
    if missing and not partial:
        raise SystemExit(f"no app build for {', '.join(missing)}")
    schema = schema_version()
    built = {
        "schema": 1,
        "version": version,
        "channel": channel,
        "tag": f"v{version}" if channel == "stable" else
               f"edge-{re.search(r'-dev\.(\d+)', version).group(1)}",
        "api_version": api_version(),
        "min_vault_schema": 1,
        "max_vault_schema": schema,
        "requires_migration": schema > 1,
        "breaking_notes": breaking,
        "notes": notes(_read("CHANGELOG.md"), version, before),
        "artifacts": {key: {"name": path.name, "size": path.stat().st_size,
                            "sha256": sha256(path)} for key, path in files.items()},
    }
    if moved_to:
        built["repo_moved_to"] = moved_to
    (dist / "manifest.json").write_text(json.dumps(built, indent=2) + "\n", encoding="utf-8")
    return built


def installers(dist: Path, *, repo: str, tag: str, channel: str) -> None:
    wheel = next(dist.glob("*.whl"))
    values = {"REPO": repo, "TAG": tag, "CHANNEL": channel, "WHEEL": wheel.name,
              "WHEEL_SHA256": sha256(wheel),
              "CONSTRAINTS_SHA256": sha256(dist / "constraints.txt")}
    for name in ("install.sh", "install.ps1"):
        text = _read(f"installers/{name}")
        for key, value in values.items():
            if not re.match(r"^[A-Za-z0-9_./+-]+$", value):
                raise SystemExit(f"{key} has characters an installer cannot carry: {value!r}")
            text = text.replace(f"@{key}@", value)
        left = re.search(r"@[A-Z][A-Z0-9_]+@", text)
        if left:
            raise SystemExit(f"{name}: {left.group(0)} was not filled in")
        (dist / name).write_bytes(text.encode("utf-8"))


def checksums(dist: Path) -> None:
    lines = [f"{sha256(p)}  {p.name}" for p in sorted(dist.iterdir())
             if p.is_file() and not p.name.startswith(".")
             and p.name not in ("SHA256SUMS", "attestation.sigstore.json")]
    (dist / "SHA256SUMS").write_text("\n".join(lines) + "\n", encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)

    def command(name: str, *options: str):
        added = commands.add_parser(name)
        for option in options:
            added.add_argument(f"--{option}", required=True)
        return added

    command("settle", "repo", "quiet-minutes")
    planned = command("plan", "sha", "run")
    planned.add_argument("--event", default="push", choices=["push", "dispatch"])
    planned.add_argument("--bump", default="none", choices=["none", "patch", "minor", "major"])
    command("bump", "version")
    command("stamp", "version", "repo", "channel", "commit")
    command("constraints", "out")
    command("package", "os", "bin", "out", "version")
    made = command("manifest", "dist", "version", "channel", "repo")
    made.add_argument("--moved-to", default="")
    made.add_argument("--breaking", default="")
    made.add_argument("--partial", action="store_true", help="Not every system (local tries).")
    command("installers", "dist", "repo", "tag", "channel")
    command("checksums", "dist")
    command("notes", "version")
    command("stale", "keep")
    args = parser.parse_args(argv)

    if args.command == "settle":
        repo = args.repo
        sha, why = settle(int(args.quiet_minutes) * 60, head=lambda: _head(repo),
                          released=_released, passed=lambda sha: _passed(repo, sha),
                          button_waiting=lambda: _button_waiting(repo))
        print(f"sha={sha}")
        if why:
            print(f"::notice::No release from this run: {why}", file=sys.stderr)
    elif args.command == "plan":
        tags = subprocess.run(["git", "tag", "--list"], cwd=ROOT, check=True,
                              capture_output=True, text=True).stdout.split()
        found = plan(_read("VERSION").strip(), tags, sha=args.sha, run=int(args.run),
                     event=args.event, bump=args.bump)
        for key, value in found.items():
            print(f"{key}={str(value).lower() if isinstance(value, bool) else value}")
    elif args.command == "bump":
        parts(args.version)
        subprocess.run([sys.executable, str(ROOT / "scripts/sync_version.py"), "--set",
                        args.version], check=True)
        path = ROOT / "CHANGELOG.md"
        today = dt.datetime.now(dt.timezone.utc).date().isoformat()
        path.write_text(released_changelog(path.read_text(encoding="utf-8"), args.version,
                                           today), encoding="utf-8")
    elif args.command == "stamp":
        stamp(args.version, args.repo, args.channel, args.commit)
    elif args.command == "constraints":
        constraints(Path(args.out))
    elif args.command == "package":
        print(package(args.os, Path(args.bin), Path(args.out), args.version))
    elif args.command == "manifest":
        manifest(Path(args.dist), version=args.version, channel=args.channel, repo=args.repo,
                 moved_to=args.moved_to, breaking=args.breaking, partial=args.partial,
                 before=previous_changelog(args.version))
    elif args.command == "installers":
        installers(Path(args.dist), repo=args.repo, tag=args.tag, channel=args.channel)
    elif args.command == "checksums":
        checksums(Path(args.dist))
    elif args.command == "notes":
        print(notes(_read("CHANGELOG.md"), args.version,
                    previous_changelog(args.version)))
    elif args.command == "stale":
        for tag in stale_edges(sys.stdin.read().split(), int(args.keep)):
            print(tag)
    return 0


if __name__ == "__main__":
    sys.exit(main())
