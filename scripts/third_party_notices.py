#!/usr/bin/env python3
"""Collect the licences the app binary has to carry (plan §16.11.6).

    third_party_notices.py --out dist-notices/THIRD_PARTY_NOTICES.txt

Covers the Rust crates built into the app, what Rune bundles (fonts, cursor images) and
the fonts in our theme. The Python packages are not redistributed: `uv` installs them
from PyPI, each with its own licence. Needs `cargo` and the crates fetched; standard
library only.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
_LICENCE_NAMES = ("license", "licence", "copying", "unlicense", "notice")


def licence_files(folder: Path) -> list[Path]:
    return sorted(p for p in folder.iterdir()
                  if p.is_file() and p.name.lower().startswith(_LICENCE_NAMES))


def shared_folder(crate: Path) -> Path | None:
    """For a crate without its own licence: the repository it was taken from."""
    for folder in crate.parents[:3]:
        if (folder / "THIRD_PARTY_NOTICES.md").is_file():
            return folder
    return None


def collect(metadata: dict) -> str:
    ours = set(metadata["workspace_members"])
    listed: list[str] = []
    texts: dict[str, list[str]] = {}  # licence text -> who it covers
    repositories: set[Path] = set()

    def keep(text: str, who: str) -> None:
        texts.setdefault(text.replace("\r\n", "\n").strip(), []).append(who)

    for package in sorted(metadata["packages"], key=lambda p: (p["name"], p["version"])):
        if package["id"] in ours:
            continue
        name = f"{package['name']} {package['version']}"
        declared = package.get("license") or "see its licence file"
        listed.append(f"{name}: {declared}")
        crate = Path(package["manifest_path"]).parent
        found = licence_files(crate)
        for path in found:
            keep(path.read_text(encoding="utf-8", errors="replace"), name)
        shared = shared_folder(crate)
        if shared:
            repositories.add(shared)
    for folder in sorted(repositories):
        for path in [*licence_files(folder), folder / "THIRD_PARTY_NOTICES.md"]:
            keep(path.read_text(encoding="utf-8", errors="replace"), "Rune and what it bundles")
    for path in sorted((ROOT / "themes/daily-tracker/assets").glob("*LICENSE*")):
        keep(path.read_text(encoding="utf-8", errors="replace"),
             path.name.replace("-LICENSE.txt", " font"))

    out = ["Third-party software and fonts in the daily-tracker app", "",
           "daily-tracker itself is MIT licensed (see LICENSE).", "", "Crates:", "", *listed]
    for text, covered in texts.items():
        out += ["", "=" * 78, "For: " + ", ".join(dict.fromkeys(covered)), "=" * 78, "", text]
    return "\n".join(out) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", required=True)
    args = parser.parse_args()
    metadata = json.loads(subprocess.run(
        ["cargo", "metadata", "--locked", "--format-version", "1"], cwd=ROOT, check=True,
        capture_output=True, encoding="utf-8").stdout)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(collect(metadata), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
