# daily-tracker

A personal note-taking system on top of an Obsidian vault: a Python `dt` CLI and a
small desktop app for macOS, Linux and Windows.

**Status: early development.** The `dt` command can set up a vault, capture into it,
work out when to check in and back it up. The app has a tray menu, quick capture,
check-ins, settings and updates; it has only run on Linux, its editor does not exist
yet, and there is no stable release. The morning briefing and standup, the wrap-up (with
a summary of your AI agents' sessions and automatic tags) and the weekly rollup are
written with GitHub Copilot, with costs tracked. Only some agents have been tried against
real logs (`dt harness detect`, Settings › Agents). See
[docs/findings.md](docs/findings.md) and [docs/harness-specs.md](docs/harness-specs.md).

## Install

Replace `<owner>` with the account that publishes the copy you want. **These work once
there is a first release; there is none yet**, so for now use
[Development](#development).

Linux and macOS:

```sh
curl -fsSL https://github.com/<owner>/daily-tracker/releases/latest/download/install.sh | sh
```

Windows (PowerShell, not yet tried on a Windows machine):

```sh
irm https://github.com/<owner>/daily-tracker/releases/latest/download/install.ps1 | iex
```

The installer needs no administrator rights and no GitHub account. It installs
[`uv`](https://docs.astral.sh/uv/) if you have none, puts `dt` and the app in your user
folders, asks where your notes are, and ends with `dt doctor`. The notes folder is an
ordinary folder of Markdown files, such as an Obsidian vault; `git` must be installed for
backups. Set `DT_CHANNEL=edge` to get every build of the main branch instead of numbered
releases.

## Updating

The app checks for a newer release every few hours and offers it in the tray; Settings ›
Updates chooses the channel and whether updates install themselves. From a terminal:

```sh
dt version
dt update check
dt update apply
dt update rollback      # back to the version before
```

An update is used only if it was built by this repository's release workflow (a build
attestation, checked on your device) and its checksums match. The new version is
installed beside the old one; if it does not pass its health check, the old one comes
back.

## Use

```sh
dt init --vault ~/Notes
dt "fixed the flaky test #tests"        # a log entry; also: t: th: m: n: s:
dt todo "send the notes" --due friday   # then: dt todo list, dt todo done 1
dt plan                                 # the morning briefing; then: dt standup
dt wrap                                 # the evening wrap-up and tags
dt week                                 # the weekly rollup; also: dt week --week last
dt ask "what did I do yesterday?"       # an answer from your notes, with links
dt context "when did I work on #auth?"  # only the notes, for a coding agent to answer from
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

To run your own checkout as the installed version, and update it with `git pull` from
the tray:

```sh
uv run dt dev link .    # dt dev reload after a change; dt dev unlink goes back to releases
```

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
