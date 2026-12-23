# Contributing

Issues and pull requests are welcome. Security reports go through
[SECURITY.md](SECURITY.md), not a public issue.

## Never include real data

This repository is public. No real notes, agent session logs, work material, names,
hostnames or paths, in code, tests, commit messages, issues or pull requests. Examples
use placeholders such as `<owner>` and `~/Notes`. Test data is synthetic; every file
under a `fixtures` folder has a `.provenance` file beside it.

## Working on it

See [README](README.md#development) for setup. Before a pull request:

```sh
uv run python -m unittest discover -s tests
cargo fmt --check
cargo clippy --locked --workspace --all-targets -- -D warnings
cargo test --locked --workspace
python3 scripts/sync_version.py --check
```

- Add a line to `CHANGELOG.md` under Unreleased. Do not change `VERSION`; releases are
  made by the maintainer.
  - **Application Changes** is for what someone sees in the desktop app: plain words,
    what they can now do. **CLI Changes** is for `dt`, the installers and anything
    technical.
  - One top-level bullet per change. An edge release lists only the bullets that are new
    or reworded since the build before; a stable one lists all since the last stable.
- The app has no business logic and never writes the vault; `dt` does. A change to what
  they say to each other raises `api_version` on both sides.
- A change to the vault's format is a forward-only, idempotent migration with a test.
- Tests never touch a real vault, a real home folder or a real release.
- OS-specific code lives in `src/daily_tracker/platform/` or behind `cfg` in Rust.
- UI follows `design/`; propose differences in `design/decisions.md`.
- `design/render-screens.sh --check` compares every screen with the approved renders, and
  `app/tests/snapshots/editor.sh` the picture of the editor's Markdown styles (`--update`
  rewrites it). Run them on the machine that made them: CI does not.
- A test or command must not open a window on the desktop: render headlessly.
