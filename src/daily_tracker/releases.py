"""Reading releases: URLs, the manifest, and downloads (plan §16.3, §16.4).

Everything comes from plain download URLs, so no sign-in and no API limit. What a
server says is checked here before anything else uses it.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path

from . import versions
from .errors import DtError

SCHEMA = 1
MANIFEST = "manifest.json"
BUNDLE = "attestation.sigstore.json"
CHANNELS = ("stable", "edge")
_MAX_MANIFEST = 256 * 1024
_MAX_ARTIFACT = 500 * 1024 * 1024
_REPO = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})/(?!\.\.?$)[A-Za-z0-9_.-]{1,100}$")
_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._+-]{0,120}$")
_SHA = re.compile(r"^[0-9a-f]{64}$")
_AGENT = "daily-tracker"


class Offline(DtError):
    def __init__(self, why: str):
        super().__init__("offline", f"could not reach the release server: {why}")


class RateLimited(DtError):
    def __init__(self, retry_after: int | None):
        super().__init__("rate_limited", "the release server asked us to wait")
        self.retry_after = retry_after


class Cancelled(DtError):
    def __init__(self):
        super().__init__("cancelled", "the update was cancelled")


def check_repo(repo: str) -> str:
    if not _REPO.match(repo or ""):
        raise DtError("bad_repo", f"updates.repo should be owner/name, not {repo!r}")
    return repo


def base_url() -> str:
    """github.com. A test may point elsewhere, and only a test."""
    override = os.environ.get("DT_UPDATE_BASE_URL")
    if override and os.environ.get("DT_TEST_ROOT"):
        return override.rstrip("/")
    return "https://github.com"


def manifest_url(repo: str, channel: str) -> str:
    where = "latest/download" if channel == "stable" else f"download/{channel}"
    return f"{base_url()}/{check_repo(repo)}/releases/{where}/{MANIFEST}"


def asset_url(repo: str, tag: str, name: str) -> str:
    return f"{base_url()}/{check_repo(repo)}/releases/download/{tag}/{name}"


@dataclass
class Fetched:
    status: int
    body: bytes = b""
    etag: str | None = None


def _open(url: str, headers: dict, timeout: float):
    request = urllib.request.Request(url, headers={"User-Agent": _AGENT, **headers})
    try:
        return urllib.request.urlopen(request, timeout=timeout)  # noqa: S310 (checked URL)
    except urllib.error.HTTPError as error:
        if error.code in (304, 404):
            return error
        error.close()
        if error.code == 429 or (error.code == 403 and error.headers.get("Retry-After")):
            wait = error.headers.get("Retry-After", "")
            raise RateLimited(int(wait) if wait.isdigit() else None) from None
        raise Offline(f"HTTP {error.code}") from None
    except (urllib.error.URLError, OSError, ValueError) as error:
        raise Offline(str(getattr(error, "reason", error))) from None


def fetch(url: str, *, etag: str | None = None, timeout: float = 15.0,
          limit: int = _MAX_MANIFEST) -> Fetched:
    """A small file. 304 and 404 are answers, not errors."""
    with _open(url, {"If-None-Match": etag} if etag else {}, timeout) as response:
        status = response.getcode()
        if status in (304, 404):
            return Fetched(status, etag=etag)
        try:
            body = response.read(limit + 1)
        except OSError as error:
            raise Offline(str(error)) from None
        if len(body) > limit:
            raise DtError("bad_release", f"{url.rsplit('/', 1)[-1]} is far larger than expected")
        return Fetched(status, body, response.headers.get("ETag"))


def download(url: str, target: Path, size: int, progress=None, cancelled=None) -> None:
    """One artifact, at most as large as the manifest said."""
    target.parent.mkdir(parents=True, exist_ok=True)
    received = 0
    with _open(url, {}, 60.0) as response, open(target, "wb") as out:
        if response.getcode() != 200:
            raise DtError("missing_artifact", f"{target.name} is not in the release")
        while True:
            if cancelled and cancelled():
                raise Cancelled()
            try:
                chunk = response.read(64 * 1024)
            except OSError as error:
                raise Offline(str(error)) from None
            if not chunk:
                break
            received += len(chunk)
            if received > size:
                raise DtError("bad_download", f"{target.name} is larger than the release says")
            out.write(chunk)
            if progress:
                progress(len(chunk))
    if received != size:
        raise DtError("bad_download", f"{target.name} arrived incomplete")


def gh_manifest(repo: str, channel: str) -> bytes | None:
    """The same file through `gh`, only if it is already signed in (§16.4)."""
    gh = shutil.which("gh")
    if not gh or os.environ.get("DT_TEST_ROOT"):
        return None
    tag = [] if channel == "stable" else [channel]
    try:
        found = subprocess.run(
            [gh, "release", "download", *tag, "--repo", check_repo(repo),
             "--pattern", MANIFEST, "--output", "-"],
            capture_output=True, timeout=30, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return found.stdout if found.returncode == 0 and len(found.stdout) <= _MAX_MANIFEST else None


def parse_manifest(data: bytes) -> dict:
    def bad(why: str):
        raise DtError("bad_release", f"the release's manifest is not usable: {why}")

    try:
        manifest = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        bad("it is not JSON")
    if not isinstance(manifest, dict):
        bad("it is not a set of fields")
    if manifest.get("schema") != SCHEMA:
        bad("it was written by a newer release; install that by hand")
    try:
        versions.key(manifest["version"])
    except (KeyError, TypeError, ValueError):
        bad("it names no version")
    if not _NAME.match(str(manifest.get("tag", ""))):
        bad("it names no tag")
    if manifest.get("channel") not in CHANNELS:
        bad("its channel is unknown")
    for field in ("api_version", "min_vault_schema", "max_vault_schema"):
        if not isinstance(manifest.get(field), int) or manifest[field] < 1:
            bad(f"{field} is missing")
    moved = manifest.get("repo_moved_to")
    if moved is not None and not _REPO.match(str(moved)):
        bad("repo_moved_to is not owner/name")
    artifacts = manifest.get("artifacts")
    if not isinstance(artifacts, dict):
        bad("it lists no artifacts")
    for artifact in artifacts.values():
        if not (isinstance(artifact, dict) and _NAME.match(str(artifact.get("name", "")))
                and _SHA.match(str(artifact.get("sha256", "")))
                and isinstance(artifact.get("size"), int)
                and 0 < artifact["size"] <= _MAX_ARTIFACT):
            bad("an artifact is not fully described")
    for needed in ("wheel", "constraints"):
        if needed not in artifacts:
            bad(f"it has no {needed}")
    manifest["notes"] = str(manifest.get("notes") or "")[:20_000]
    manifest["requires_migration"] = bool(manifest.get("requires_migration"))
    return manifest
