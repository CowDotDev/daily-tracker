#!/usr/bin/env python3
"""Write one version into every file that names it (plan §16.2).

    sync_version.py                 copy VERSION into the other files
    sync_version.py --check         fail if any of them differs from VERSION
    sync_version.py --set 0.2.0     change VERSION too
    sync_version.py --set 0.2.1-dev.42+abc1234   stamp an edge build (VERSION stays)

Python spells a development version `0.2.1.dev42`; Cargo spells it
`0.2.1-dev.42+abc1234`. Standard library only: the release job runs it first.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
_VERSION = re.compile(r"^(\d+\.\d+\.\d+)(?:-dev\.(\d+))?(?:\+([0-9A-Za-z.]+))?$")
_OURS = ("daily-tracker", "daily-tracker-app", "daily-tracker-theme")


def python_form(version: str) -> str:
    found = _VERSION.match(version)
    if not found:
        raise SystemExit(f"not a version: {version!r}")
    base, dev, _ = found.groups()
    return f"{base}.dev{dev}" if dev else base


def _replace(text: str, pattern: str, version: str, path: str) -> str:
    changed, count = re.subn(pattern, lambda m: f"{m[1]}{version}{m[2]}", text, flags=re.M)
    if not count:
        raise SystemExit(f"{path}: found no version to write")
    return changed


def wanted(version: str) -> dict[str, tuple[str, str]]:
    """Each file, the pattern around its version, and what belongs there."""
    python = python_form(version)
    package = "|".join(_OURS[1:])
    return {
        "pyproject.toml": (r'(\A(?:(?!^\[(?!project\]))[\s\S])*?^version = ")[^"]*(")', python),
        "src/daily_tracker/__init__.py": (r'^(__version__ = ")[^"]*(")', python),
        "Cargo.toml": (r'(^\[workspace\.package\]\r?\n(?:(?!\[)[^\n]*\n)*?version = ")[^"]*(")', version),
        "Cargo.lock": (rf'(^name = "(?:{package})"\r?\nversion = ")[^"]*(")', version),
        "uv.lock": (r'(^name = "daily-tracker"\r?\nversion = ")[^"]*(")', python),
    }


def sync(root: Path, version: str, *, write: bool) -> list[str]:
    """The files that did not say `version`, after writing it if asked."""
    differing = []
    for path, (pattern, value) in wanted(version).items():
        file = root / path
        before = file.read_bytes().decode("utf-8")
        after = _replace(before, pattern, value, path)
        if after != before:
            differing.append(path)
            if write:
                file.write_bytes(after.encode("utf-8"))
    return differing


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--set", metavar="VERSION", dest="new")
    args = parser.parse_args(argv)
    file = ROOT / "VERSION"
    version = args.new or file.read_text(encoding="utf-8").strip()
    python_form(version)  # reject nonsense before anything is written
    if args.new and not args.check and "-" not in version and "+" not in version:
        file.write_text(version + "\n", encoding="utf-8")
    differing = sync(ROOT, version, write=not args.check)
    if args.check and differing:
        print(f"these do not say {version}: {', '.join(differing)}; run scripts/sync_version.py",
              file=sys.stderr)
        return 1
    print(f"{version}: " + (f"updated {', '.join(differing)}" if differing else "all files agree"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
