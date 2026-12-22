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
  once; AI, Agents and the updater are not built yet and say so.
- The app and `dt` now speak `api_version` 2, so update both together. New for it:
  `dt conflicts`; `choices` in `dt settings schema --json`; `vault_values` and
  `device_values` in `dt settings get --json`; `base_hash` and `warnings` from
  `settings set` and `unset`; devices and the hotkey bind in `dt vault show`;
  `next_holiday` in `dt status`.
- Changing `launch_at_login` adds or removes an installed app's sign-in entry at once, and
  `dt app install` follows the setting unless told `--login` or `--no-login`.
- `dt settings set` refuses a check-in end at or before the start, and says what a bad
  value should look like.
