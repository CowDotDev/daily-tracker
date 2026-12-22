#!/usr/bin/env python3
"""Fail if any private denylist term appears in what is about to be published.

The list lives outside this repository. It is read from, in order:
  1. $PUBLIC_DENYLIST      the list itself, one term per line (CI secret)
  2. $DT_DENYLIST          path to a file
  3. git config dailytracker.denylist   path to a file

Matching is a case-insensitive substring match. Output never contains a term,
so it is safe in public CI logs.
"""

from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
from pathlib import Path

ZERO = re.compile(r"^0+$")


def git(*args: str) -> bytes:
    return subprocess.run(["git", *args], check=True, capture_output=True).stdout


def parse_terms(text: str) -> list[str]:
    lines = (line.strip() for line in text.splitlines())
    return [line.casefold() for line in lines if line and not line.startswith("#")]


def load_terms() -> list[str]:
    inline = os.environ.get("PUBLIC_DENYLIST", "")
    if inline.strip():
        return parse_terms(inline)
    path = os.environ.get("DT_DENYLIST", "")
    if not path:
        found = subprocess.run(
            ["git", "config", "--path", "dailytracker.denylist"],
            capture_output=True,
            text=True,
        )
        path = found.stdout.strip()
    if path and Path(path).is_file():
        return parse_terms(Path(path).read_text(encoding="utf-8"))
    return []


def redact(label: str, terms: list[str]) -> str:
    for term in terms:
        label = re.sub(re.escape(term), "***", label, flags=re.IGNORECASE)
    return label


def scan(label: str, data: bytes, terms: list[str]) -> list[str]:
    hits = []
    safe = redact(label, terms)
    for number, line in enumerate(data.decode("utf-8", "replace").splitlines(), 1):
        folded = line.casefold()
        for index, term in enumerate(terms, 1):
            if term in folded:
                hits.append(f"{safe}:{number}: matches denylist entry #{index}")
    return hits


def names(raw: bytes) -> list[str]:
    return [p for p in raw.decode("utf-8", "surrogateescape").split("\0") if p]


def staged_items():
    for path in names(git("diff", "--cached", "--name-only", "-z", "--diff-filter=ACMRT")):
        yield f"path {path}", path.encode("utf-8", "surrogateescape")
        yield path, git("show", f":{path}")


def tree_items():
    """Tracked files plus untracked files that are not ignored."""
    for path in names(git("ls-files", "-z", "--cached", "--others", "--exclude-standard")):
        yield f"path {path}", path.encode("utf-8", "surrogateescape")
        if Path(path).is_file():
            yield path, Path(path).read_bytes()


def commit_items(rev_args: list[str]):
    """Message, author fields and changed files of every commit in the range."""
    for commit in git("rev-list", *rev_args).decode().split():
        short = commit[:12]
        yield f"commit {short} message", git("log", "-1", "--format=%an%n%ae%n%cn%n%ce%n%B", commit)
        changed = git(
            "diff-tree", "-r", "-m", "--root", "--no-commit-id", "--name-only",
            "-z", "--diff-filter=ACMRT", commit,
        )
        for path in sorted(set(names(changed))):
            yield f"commit {short} path {path}", path.encode("utf-8", "surrogateescape")
            yield f"commit {short} {path}", git("show", f"{commit}:{path}")


def pushed_ranges(stdin_text: str) -> list[list[str]]:
    """Turn pre-push hook input into rev-list arguments."""
    ranges = []
    for line in stdin_text.splitlines():
        fields = line.split()
        if len(fields) != 4:
            continue
        local_sha, remote_sha = fields[1], fields[3]
        if ZERO.match(local_sha):
            continue  # branch deletion publishes nothing
        if ZERO.match(remote_sha):
            ranges.append([local_sha, "--not", "--remotes"])
        else:
            ranges.append([f"{remote_sha}..{local_sha}"])
    return ranges


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--staged", action="store_true", help="staged changes")
    mode.add_argument("--tree", action="store_true", help="the working tree")
    mode.add_argument("--message", metavar="FILE", help="a commit message file")
    mode.add_argument("--range", metavar="REVS", help="commits, e.g. origin/main..HEAD")
    mode.add_argument("--pre-push", action="store_true", help="read hook input on stdin")
    mode.add_argument("--text-env", metavar="NAME", help="text held in an env var (PR title/body)")
    parser.add_argument("--allow-missing", action="store_true",
                        help="pass when no list is available (fork PRs)")
    args = parser.parse_args(argv)

    terms = load_terms()
    if not terms:
        print("denylist: no list found. See docs/repo-setup.md.", file=sys.stderr)
        return 0 if args.allow_missing else 2

    if args.staged:
        items = staged_items()
    elif args.tree:
        items = tree_items()
    elif args.message:
        items = [("commit message", Path(args.message).read_bytes())]
    elif args.range:
        items = commit_items([args.range])
    elif args.text_env:
        items = [(args.text_env, os.environ.get(args.text_env, "").encode())]
    else:
        items = (item for revs in pushed_ranges(sys.stdin.read()) for item in commit_items(revs))

    hits = [hit for label, data in items for hit in scan(label, data, terms)]
    for hit in hits:
        print(f"denylist: {hit}", file=sys.stderr)
    return 1 if hits else 0


if __name__ == "__main__":
    sys.exit(main())
