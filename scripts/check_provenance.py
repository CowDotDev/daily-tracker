#!/usr/bin/env python3
"""Fail on a test fixture that does not say where it came from (plan §16.11.4).

Every file under a `fixtures` folder needs `<file>.provenance` beside it, starting with
`synthetic` or `scrubbed`. Standard library only.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SUFFIX = ".provenance"
KINDS = ("synthetic", "scrubbed")


def problems(root: Path, paths: list[str]) -> list[str]:
    found = []
    for path in paths:
        if "fixtures" not in Path(path).parts[:-1] or path.endswith(SUFFIX):
            continue
        note = root / (path + SUFFIX)
        if not note.is_file():
            found.append(f"{path}: no {Path(path).name}{SUFFIX}")
        elif not note.read_text(encoding="utf-8").strip().lower().startswith(KINDS):
            found.append(f"{path}{SUFFIX}: should start with {' or '.join(KINDS)}")
    return found


def main() -> int:
    listed = subprocess.run(["git", "ls-files", "-z", "--cached", "--others",
                             "--exclude-standard"], cwd=ROOT, check=True, capture_output=True)
    found = problems(ROOT, [p for p in listed.stdout.decode().split("\0") if p])
    for line in found:
        print(line, file=sys.stderr)
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
