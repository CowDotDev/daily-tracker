# daily-tracker

A personal note-taking system on top of an Obsidian vault: a Python `dt` CLI and a
small desktop app for macOS, Linux and Windows.

**Status: early development.** The `dt` command can set up a vault and capture into it;
the app does not exist yet, and there are no releases. See
[docs/findings.md](docs/findings.md).

```sh
dt init --vault ~/Notes
dt "fixed the flaky test #tests"        # a log entry; also: t: th: m: n: s:
dt todo "send the notes" --due friday   # then: dt todo list, dt todo done 1
dt meeting "Sprint planning"
dt snip "retry wrapper" --file retry.py # or --clip, or pipe the code in
dt edit                                 # today's note
```

## Development

After cloning, turn on the hooks. They need `gitleaks` and a private denylist file
kept outside this repository:

```sh
git config core.hooksPath .githooks
git config dailytracker.denylist /path/to/denylist.txt
uv sync
uv run python -m unittest discover -s tests
uv run dt --help
```

MIT licensed.
