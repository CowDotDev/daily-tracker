# daily-tracker

https://github.com/user-attachments/assets/313dec68-eb7c-4aa3-b3f4-9f99a720e632

A personal note-taking system on top of an Obsidian vault (or any folder of Markdown
files): a Python `dt` CLI and a small desktop app for macOS, Linux and Windows.

You jot things down through the day, from the tray or a terminal, and it can ask you at
set times. GitHub Copilot writes the morning briefing and standup, the wrap-up (with a
summary of your AI agents' sessions and automatic tags) and the weekly rollup, and `dt`
keeps count of what that costs. Your notes stay ordinary Markdown, and capture never
waits for a model.

**Status: early development.** It has been used mostly on Linux. **macOS and Windows have
had only a quick try by hand, not the full [smoke test](docs/smoke-test.md)**, so expect
rough edges there.
Only some agents have been tried against real logs
([docs/harness-specs.md](docs/harness-specs.md), [docs/findings.md](docs/findings.md)).

- [Set up a computer](#set-up-a-computer)
- [Set up your notes](#set-up-your-notes)
- [Everyday use](#everyday-use)
- [Check-ins and summaries](#check-ins-and-summaries)
- [Sync and backups](#sync-and-backups)
- [Coding agents](#coding-agents)
- [Updating and removing](#updating-and-removing)
- [Development](#development)

## Set up a computer

### 1. Prerequisites

There are builds for Linux (x86_64), macOS (Apple silicon) and Windows (x86_64), not for
Intel Macs or Linux on ARM.

| | |
|---|---|
| macOS | `brew install git` |
| Windows | `winget install Git.Git` |
| Linux | `git`, from your package manager (Arch: `sudo pacman -S git`). For `dt snip --clip`: `wl-clipboard` (Wayland), or `xclip` or `xsel` (X11) |

The installer adds [`uv`](https://docs.astral.sh/uv/) if you have none. You also want:

- **[GitHub Copilot CLI](https://docs.github.com/en/copilot)**, for the summaries and
  `dt ask`: install it, run `copilot` and `/login`; `dt` uses the account signed in
  there. The account needs a plan with AI credits and access to Claude Haiku 5.5. Without
  it, capture, check-ins and backups still work. `dt` turns session sync off for its own
  calls; your own Copilot sessions follow your own settings. On a work computer, check
  your employer's policy on sending work notes through Copilot.
- **[Obsidian](https://obsidian.md)**, to read and browse your notes. The app's editor
  opens one note at a time; it has no note list or search window. `dt` and the app also
  work on a plain folder of Markdown without it.

### 2. Install

Replace `<owner>` with the account that publishes the copy you want.

Linux and macOS:

```sh
curl -fsSL https://github.com/<owner>/daily-tracker/releases/latest/download/install.sh | sh
```

Windows (PowerShell):

```sh
irm https://github.com/<owner>/daily-tracker/releases/latest/download/install.ps1 | iex
```

That is the latest numbered release. For the edge channel, which gets a build of the main
branch as changes are merged, use `releases/download/edge/` in place of
`releases/latest/download/`.

The installer needs no administrator rights and no GitHub account. It puts `dt` and the
app in your user folders, starts the app and has it start when you sign in, asks where your notes are
(press Enter to do that yourself, [below](#set-up-your-notes)), and ends with
`dt doctor`. The download is checked against a build attestation before it is used.

On Linux and macOS `dt` goes in `~/.local/bin` (or `$XDG_BIN_HOME`). If your shell does
not search that folder, as on a new Mac, the installer ends with the line to add to your
shell's startup file.

Once there are notes, a fallback job is also set up (by the installer or by `dt init`):
it writes summaries and backs up when the app is closed. `dt schedule uninstall` removes
it.

To run from a clone of this repository instead, see [Development](#development).

### 3. Finish

```sh
dt doctor               # what works and what to do about the rest (one tiny Copilot call)
```

What your system may ask for:

- **Linux, Hyprland or another Wayland desktop.** An app cannot take a global key by
  itself there. `dt doctor` prints the line to add to your config for **Ctrl+Alt+N**, and
  on Hyprland the line that starts the app at sign-in if your session does not do that
  by itself.
- **GNOME.** The tray needs the AppIndicator extension; without a tray the app is a small
  window.
- **macOS.** Allow notifications and the login item when asked. The app is signed
  ad hoc, so a managed Mac may refuse it.
- **Windows.** SmartScreen may warn on first run: the app is not code-signed.

## Set up your notes

The vault is a folder that already exists: your Obsidian vault, or any folder you make
for it. Then:

```sh
dt init --vault ~/Notes                          # personal (the default)
dt init --vault ~/Work --preset work --name Work
```

This adds a `daily-tracker/` folder (its settings, note types and templates, all plain
Markdown you can edit) and the note folders. In an Obsidian vault it also points Daily
notes at the right folder and hides the bookkeeping files. One computer has one vault;
keep two areas of life in two vaults on two computers.

| Preset | Check-ins | Holidays | Briefing, wrap-up, weekly rollup |
|---|---|---|---|
| `personal` | off | none | on |
| `work` | hourly, Monday to Friday, 09:00 to 17:00 | US | on |

A preset is only where you start. Change anything in **Settings…** (tray) or from a
terminal:

```sh
dt settings schema                                                    # every setting
dt settings set --scope vault --key calendar.holidays --value GB
dt settings set --scope vault --key checkins.days --value "[mon, tue, wed, thu]"
dt settings set --scope device --key checkins.enabled --value false   # not on this computer
```

**Vault** settings travel with the notes to your other computers. **Device** settings
(the hotkey, appearance, backups, updates) stay on this one.

A folder that already has `daily-tracker/` is adopted: this computer is added to it and
nothing shared is changed.

## Everyday use

```sh
dt "fixed the flaky test #tests"        # a log entry; also: t: th: m: n: s:
dt todo "send the notes" --due friday   # then: dt todo list, dt todo done 1
dt thought "the retry policy feels wrong"
dt meeting "Sprint planning"
dt snip "retry wrapper" --file retry.py # or --clip, or pipe the code in
dt edit                                 # today's note
dt plan                                 # the morning briefing; then: dt standup
dt wrap                                 # the evening wrap-up and tags
dt week                                 # the weekly rollup; also: dt week --week last
dt ask "what did I do yesterday?"       # an answer from your notes, with links
dt context "when did I work on #auth?"  # only the notes, for a coding agent to answer from
dt cost --week this                     # what the model calls cost
dt status
```

The app does the same from the tray and the quick-capture window, and opens notes in its
own editor, which shows Markdown as it reads and keeps the file byte for byte. Things
that look like secrets are redacted as you save.

## Check-ins and summaries

A check-in is a small card in a corner asking what you are working on. It does not take
your keyboard: click its field or press the hotkey to answer. The first of the day asks
for your plan and shows the briefing; the last asks if there is anything else and writes
the wrap-up.

| Setting | What it does |
|---|---|
| `checkins.days`, `checkins.start`, `checkins.end`, `checkins.every_minutes` | When to ask |
| `checkins.times` | Exact times instead, such as `["10:00", "14:00"]` |
| `calendar.holidays`, `calendar.extra_holidays`, `calendar.work_anyway` | Days off, and days you work all the same |
| `checkins.skip_if_logged_within_minutes`, `checkins.skip_when_idle` | When not to interrupt |

`dt pause --for 1h` (or `--today`, or `--off`) silences them for a while.

With several computers on one vault, each summary is written **once**: the computer that
runs first (**Settings › Flows**; the one that set the vault up) goes at the time, and
the others step in only if it has not after `flows.grace_minutes`. A summary that fails
shows under **Needs attention** (`dt issues`), and nothing is retried on a stronger,
dearer model unless you say so.

## Sync and backups

Everything another computer needs is a Markdown file in an ordinary folder of the vault,
so Obsidian Sync, or anything else that syncs files, carries it.

- **Set the second computer up after its vault has synced**, then run `dt init` on it, so
  it adopts the setup instead of making a new one.
- Leave Obsidian Sync's conflict setting on **Automatically merge**. If conflict copies
  appear, `dt doctor` lists them; nothing merges them for you.
- Each computer writes only its own cost and capture ledgers, under
  `daily-tracker/ledgers/`.
- How real Obsidian Sync merges two computers' edits to one note has not been tested.

**Backups** are commits in a git repository inside the vault, made once a day after the
wrap-up time and by `dt backup`. It is set per computer (`backup.mode`):

| Mode | For | |
|---|---|---|
| `git-local` (default) | any vault | Commits on this computer. `.git` does not sync, so each has its own history |
| `git-remote` | a vault with a private remote | Also pushes: add the remote with `git remote add origin <url>` in the vault |
| `none` | you rely on Sync's version history | |

On a vault that Obsidian Sync also carries, only one computer may use `git-remote`.

## Coding agents

The wrap-up includes an **Agent Chat Summary** of the day's sessions with Claude Code,
Codex, GitHub Copilot, OpenCode, Gemini CLI and Antigravity. `dt` only reads their logs.
**Settings › Agents** chooses which, and which folders to leave out; a session that says
`#private` or `nolog` is left out altogether.

```sh
dt harness detect                  # what is on this computer
dt harness test codex --day today  # what would be read; writes nothing
```

To let an agent add notes or answer from them when you ask, copy a file from
[`integrations/`](integrations/README.md).

### Adding an agent

For an agent that logs JSON or JSONL, write a short YAML spec; for anything else, a
Python plugin. Both stay on your computer:
[docs/harness-specs.md](docs/harness-specs.md).

To add one to `dt` itself, put the adapter in `src/daily_tracker/harness/adapters/`,
describe the format in [docs/formats.md](docs/formats.md) and how far it has been checked,
add a builder for synthetic logs to `tests/harness_fixtures.py`, and run the contract kit
on it from `tests/test_harness_adapters.py`. Never commit a real session log.

## Updating and removing

The app checks for a newer build every few hours and offers it in the tray; **Settings ›
Updates** chooses the channel and whether updates install themselves.

```sh
dt version
dt update check
dt update apply
dt update rollback      # back to the version before
```

An update is used only if it was built by this repository's release workflow (a build
attestation, checked on your computer) and its checksums match. The new version is
installed beside the old one; if it does not pass its health check, the old one comes
back.

`dt schedule uninstall` and `dt app uninstall` remove the fallback job and the app. Your
notes and settings stay.

## Development

You need `git`, `uv`, the Rust toolchain in `rust-toolchain.toml`, and for commits
`gitleaks` and a private denylist file kept outside this repository
([CONTRIBUTING.md](CONTRIBUTING.md)).

```sh
git config core.hooksPath .githooks
git config dailytracker.denylist /path/to/denylist.txt
uv sync
uv run python -m unittest discover -s tests
cargo test --locked --workspace
uv run dt --help
```

To run your checkout as the installed version, and update it with `git pull` from the
tray:

```sh
uv run dt dev link .    # dt dev reload after a change; dt dev unlink goes back to releases
```

`uv run dt app install` builds and installs only the app. Before a release, go through
[docs/smoke-test.md](docs/smoke-test.md) on each system.

MIT licensed.
