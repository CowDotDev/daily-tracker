# Changelog

## Unreleased

- Core foundation: `dt init` (create or adopt a vault), `dt vault show`,
  `dt settings schema|get|set|unset`, `dt registry`, `dt migrate` and a first
  `dt doctor`, all with `--json`.
- Vault writes are locked, atomic and keep line endings; a vault in a newer format is
  read-only.
- Capture: `dt "text"`, `log`, `todo` (with `--due`, `list`, `done`), `thought`, `meeting`,
  `note`, `snip` and `add`, plus the `t:` `th:` `m:` `s:` `n:` prefixes. Every capture is
  logged in the vault's capture ledger, and things that look like secrets are redacted.
- `dt edit`, `dt read` and `dt write` (saves only if the file has not changed).
- Note types can declare `prefix`, `body: code` and `clipboard`. A vault set up before
  this keeps its registry, so add those keys to get the `m:` `s:` `n:` prefixes.
- Check-ins: `dt due`, `dt ack`, `dt pause` and `dt status`, following the vault's days,
  times, holidays and time zone.
- `dt backup` commits the vault to git, and pushes it in `git-remote` mode. Only one
  device may push a vault that Obsidian Sync also carries.
- `dt schedule install|uninstall|status`: a fallback job (systemd, cron, launchd or Task
  Scheduler) for when the app is not running. It does backups now; the morning and
  wrap-up summaries it will run do not exist yet.
- `dt "back from lunch"` and similar are no longer mistaken for a mistyped command.
- The desktop app, first version: a tray icon and menu, quick capture (log, todo, thought,
  meeting, snippet, note) that keeps a draft until it is saved, check-in cards that do not
  take the keyboard until you ask, Light / Dark / Auto, and a page to use when there is no
  tray.
- `dt capture [kind]` opens quick capture in the running app, for a compositor key bind.
- `dt app install|uninstall`: builds the app, installs it for this user and starts it at
  sign-in. So far only run on Linux.
- `dt status --json` adds `now`, `entries_today` and `api_version`; `dt registry --json`
  adds each note type's `headings`.
- `dt doctor` prints the Hyprland bind for the hotkey.
- A settings window (tray **Settings…**, `Ctrl+,` or `⌘,` from quick capture, or
  `daily-tracker-app --open settings`), drawn from `dt settings schema`. Changes apply at
  once; AI and Agents are not built yet and say so.
- The app and `dt` now speak `api_version` 2, so update both together. New for it:
  `dt conflicts`; `choices` in `dt settings schema --json`; `vault_values` and
  `device_values` in `dt settings get --json`; `base_hash` and `warnings` from
  `settings set` and `unset`; devices and the hotkey bind in `dt vault show`;
  `next_holiday` in `dt status`.
- Changing `launch_at_login` adds or removes an installed app's sign-in entry at once, and
  `dt app install` follows the setting unless told `--login` or `--no-login`.
- `dt settings set` refuses a check-in end at or before the start, and says what a bad
  value should look like.
- Releases and updates (not yet tried against GitHub: nothing has been released):
  - `install.sh` and `install.ps1` install without the repository, side by side in
    version folders behind stable paths.
  - `dt update check|apply|rollback|status` and `dt version`. A download is used only with
    a build attestation and matching checksums; a version that fails its health check is
    put back.
  - `dt dev link|unlink|reload` runs a device from a checkout and updates it with
    `git pull`. A checkout is never pulled on its own.
  - The tray offers updates, an update window shows progress and release notes, and
    Settings › Updates has Check now, channel, mode, rollback and checkout mode.
  - On a device whose vault another device upgraded, captures are queued and written
    after it updates.
  - `dt doctor --quick`, `dt schedule install --if-changed`; `dt status --json` adds
    `read_only`, `upgraded_by` and `queued`.
  - The release workflow, `VERSION` with `scripts/sync_version.py`, licence notices for
    the app, and CI checks for workflows, licences and fixtures.
- CI keeps the Rust build between runs.
- The app and `dt` now speak `api_version` 3, so update both together.
- New dependency: `sigstore` (and what it needs), to check attestations without `gh`.
- The GitHub Copilot layer and cost tracking (no flow uses it yet, apart from `--tidy`):
  - `dt llm status|test`: whether Copilot is installed, signed in and has your model.
  - `dt cost [--day|--week] [--device]`: what the calls cost, over all devices, from a
    ledger in the vault. Prices are in `pricing.yaml`; the cost Copilot reports is used
    where there is one.
  - `dt meeting … --tidy` has Claude Haiku 5.5 tidy the notes. If that fails, your own
    notes are saved.
  - `dt issues [show|retry|dismiss]`: what a summary does when it fails. Checks, one
    repair retry, a pricier model only if you ask or set `llm.escalation: auto_once`,
    and a placeholder in the note that any device can resolve. Dismissing one marks that
    day's plan or wrap-up as done.
  - `dt doctor` now makes one tiny Copilot call and warns when prices are over 60 days old.
  - Settings has an **AI** tab: Copilot status and Test, the escalation choice, model and
    daily cap, approved per-flow models, and what was spent.
- The app and `dt` now speak `api_version` 4, so update both together.
- The morning flow, the first that writes with Copilot:
  - `dt plan` writes `## Morning Briefing` (your open todos, meeting action items and
    follow-ups as they stand, and a few heads-up points) and `## Standup` from your last
    workday, then asks what the plan is. What you type goes to `## Plan`, and each part
    between `;` or on its own line becomes a todo. The plan is not asked for again that
    day, on any device.
  - `dt standup` shows today's Yesterday, Today and Blockers.
  - In the app, the morning card shows the briefing as it is written, the tray and the
    fallback window have **Plan my day**, and a notification says when a briefing is ready
    without a card open. The primary device writes it first; others step in after the
    grace period. The fallback job writes it when the app is closed.
  - `dt eval plan` runs the prompt over synthetic cases and checks the results. It makes
    real, small calls.
- The app and `dt` now speak `api_version` 5, so update both together.
- Setting **Close prompt after** to 0 now keeps a check-in card open; it closed after 5
  seconds.
- Agent sources, which the wrap-up's **Agent Chat Summary** is written from:
  - `dt` reads the session logs of Claude Code, Codex, GitHub Copilot, OpenCode, Gemini
    CLI and Antigravity, read-only. Gemini CLI, the Antigravity desktop app and IDE, and
    most other desktop apps and IDE extensions have not been tried against real logs.
  - Sessions marked `#private` or `nolog`, `dt`'s own model calls and the folders you
    exclude are left out. Subagents count as part of their session.
  - `dt harness list|detect|test|add-spec`. Another agent that logs JSON can be described
    in a YAML file, or read by a plugin ([docs/harness-specs.md](docs/harness-specs.md)).
  - `dt cost` shows what your agents used, at list prices, apart from what `dt` spent.
  - `dt doctor` warns when an agent's logs can no longer be read.
  - `dt eval chat_summary` checks the summary's prompt on made-up sessions, with real
    calls.
  - Settings has an **Agents** tab: which agents are read, where each keeps its logs, and
    the folders.
  - [`integrations/`](integrations/README.md): optional files that let an agent add notes
    when you ask it to.
- Settings › Updates has **Update now** when a version is on offer, and says what an
  install is doing while it runs, including one that started on its own.
- The app and `dt` now speak `api_version` 6, so update both together.
- The wrap-up and automatic tagging:
  - `dt wrap` writes the day's `## Agent Chat Summary`, `## Wrap-Up`, `## Tags` and
    `## Cost`, then marks the day wrapped up, so no device asks or writes it again. Your
    entries are never changed. With `--refresh` or `--only` it writes again; `--progress`
    says each step as it starts.
  - Tags come from your own `#tags` and from rules (`tags.patterns`, `tags.keywords`,
    `tags.repos`) without a model; the wrap-up adds more, only from your vocabulary. New
    ones are only suggested. `dt tags list|accept|alias|rebuild`, and a new vault setting,
    `tags.aliases`. A tag is what Obsidian reads as one, so no dots: `#release/1-4-2`.
  - In the app: **Save and wrap up** on the last card, with a ⋯ menu for **Not now**;
    **Wrap up** and **Regenerate** in the tray; a red dot, **Needs attention** and one
    notification when a summary fails; a panel to retry it, on a stronger model if you
    choose; and Settings › **Tags** with the suggestions.
  - `dt eval wrapup` checks the prompt and the tagging over synthetic cases. It makes
    real, small calls.
- `dt issues retry --json` adds `usd`, what the retry cost.
- The app and `dt` now speak `api_version` 7, so update both together.
- The weekly rollup:
  - The wrap-up of a week's last working day (holidays counted) writes
    `Weekly/YYYY/YYYY-Www.md`: highlights, accomplishments by project, meetings, open
    todos, agent work, tags, cost by task, day and device with the week before, and brag
    bullets. One model call; the lists and the cost are written by `dt`.
  - If no wrap-up ran, the schedule writes it 45 minutes (`flows.grace_minutes`) after
    the wrap-up time. `flows.weekly_rollup` turns both off.
  - `dt week [--week YYYY-Www|this|last|latest] [--date D] [--refresh]`. One written
    before the week is over is written again when it is.
  - In the app: **Regenerate ▸ Weekly** writes the newest one again. A week that ended
    with no rollup is listed under **Needs attention**, with **Write rollup** and
    **Dismiss** (`dt week --dismiss --week W`; `dt status --json` adds `missed_weeks`).
  - `dt cost --json` adds `by_day`. `dt eval weekly` checks the prompt over synthetic
    weeks, with real, small calls.
- The app and `dt` now speak `api_version` 8, so update both together.
