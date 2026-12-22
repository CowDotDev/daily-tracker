"""Build provenance: was this file built by this repository's release workflow?

GitHub signs that statement with Sigstore. `gh` checks it where it is installed
and works; otherwise the `sigstore` library does. Both require the same signer:
`.github/workflows/release.yml` of the repository, run from `main` (§16.5).

Neither has been run against a real release: there is none yet.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

from .errors import DtError
from .platform import fs

WORKFLOW = ".github/workflows/release.yml"
REF = "refs/heads/main"
ISSUER = "https://token.actions.githubusercontent.com"


class Refused(DtError):
    def __init__(self, why: str):
        super().__init__("not_attested", f"could not verify where this was built: {why}")


def signer(repo: str) -> str:
    return f"https://github.com/{repo}/{WORKFLOW}@{REF}"


def _with_gh(files: list[Path], bundle: Path, repo: str) -> str | None:
    """None if `gh` vouches for every file, else what it said."""
    gh = shutil.which("gh")
    if not gh:
        return "gh is not installed"
    for file in files:
        try:
            done = subprocess.run(
                [gh, "attestation", "verify", str(file), "--repo", repo, "--bundle", str(bundle),
                 "--cert-identity", signer(repo), "--cert-oidc-issuer", ISSUER],
                capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL)
        except (OSError, subprocess.TimeoutExpired) as error:
            return f"gh did not run: {error}"
        if done.returncode:
            said = (done.stderr or done.stdout).strip().splitlines()
            return f"gh refused {file.name}: {said[-1] if said else 'no reason given'}"
    return None


def _bundles(text: str) -> list[str]:
    """One bundle, or one on each line."""
    try:
        json.loads(text)
    except ValueError:
        return [line for line in text.splitlines() if line.strip()]
    return [text]


def _with_sigstore(files: list[Path], bundle: Path, repo: str) -> str | None:
    try:
        from sigstore.models import Bundle
        from sigstore.verify import Verifier, policy
    except ImportError:
        return "the sigstore library is not installed"
    try:
        found = [Bundle.from_json(line) for line in _bundles(bundle.read_text(encoding="utf-8"))]
    except Exception as error:  # the library raises many kinds for a bad file
        return f"the attestation file is unreadable ({type(error).__name__})"
    wanted = {fs.digest(file.read_bytes()): file.name for file in files}
    try:
        verifier = Verifier.production()
        rule = policy.Identity(identity=signer(repo), issuer=ISSUER)
        for one in found:
            kind, payload = verifier.verify_dsse(one, rule)
            if kind != "application/vnd.in-toto+json":
                continue
            for subject in json.loads(payload).get("subject", []):
                wanted.pop(str(subject.get("digest", {}).get("sha256")), None)
    except Exception as error:
        return f"sigstore refused it: {error}"
    if wanted:
        return f"the attestation does not cover {', '.join(sorted(wanted.values()))}"
    return None


def verify(files: list[Path], bundle: Path, repo: str) -> None:
    """Raise unless every file is covered by an attestation of `repo`'s release build."""
    if not bundle.is_file():
        raise Refused("the release has no attestation")
    first = _with_gh(files, bundle, repo)
    if first is None:
        return
    second = _with_sigstore(files, bundle, repo)
    if second is not None:
        raise Refused(f"{second}; {first}")
