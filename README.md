# daily-tracker

A personal note-taking system on top of an Obsidian vault: a Python `dt` CLI and a
small desktop app for macOS, Linux and Windows.

**Status: early development.** The `dt` command can set up a vault, capture into it,
work out when to check in and back it up. The app has a tray menu, quick capture and
check-ins; it has only run on Linux, its editor does not exist yet, and there are no
releases. See
[docs/findings.md](docs/findings.md).

```sh
dt init --vault ~/Notes
dt "fixed the flaky test #tests"        # a log entry; also: t: th: m: n: s:
dt todo "send the notes" --due friday   # then: dt todo list, dt todo done 1
dt meeting "Sprint planning"
dt snip "retry wrapper" --file retry.py # or --clip, or pipe the code in
dt edit                                 # today's note
dt status                               # also: dt pause --for 1h, dt backup
dt schedule install                     # the fallback job for when the app is closed
```

## The app

It needs the Rust toolchain in `rust-toolchain.toml`. This builds it, installs it for
your user and starts it when you next sign in:

```sh
uv run dt app install          # --no-login to leave sign-in alone
uv run dt doctor               # on Hyprland, prints the bind for Ctrl+Alt+N
uv run dt app uninstall        # notes and settings stay
```

Start it from your app launcher. A check-in appears in a corner and leaves the keyboard
where it was; click its field or press the hotkey to answer.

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
