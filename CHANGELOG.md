# Changelog

## Unreleased

### Application Changes

### CLI Changes

## 0.1.0 - 2026-12-24

### Application Changes

- **New desktop app.** daily-tracker now sits in your system tray, where you can quickly jot down a log entry, todo, thought, meeting, snippet or note. Your draft is kept until you save it.
- **Check-ins.** A small card asks what you're working on, at the times and days you choose. It won't take over your keyboard until you click into it.
- **Light and dark looks**, or let it follow your system.
- **No tray? No problem.** A window with the same actions is there instead.
- **Fixed on a Mac:** what's in a window no longer runs under its close, minimise and zoom buttons.
- **A smaller quick capture window** on Mac and Windows. It is only as big as what's in it, without the empty border around it.
- **Settings window.** Open it from the tray (**Settings…**), or press `Ctrl+,` (`⌘,` on a Mac) in quick capture. Changes apply right away.
- **Updates.** The tray tells you when a new version is ready and shows what's new. Under **Settings › Updates** you can check or update now, choose how updates arrive, or go back to the previous version. If an update doesn't work, the previous version is restored.
- **Nothing lost during upgrades.** If another device has upgraded your notes, anything you capture here is held and saved once this device updates.
- **AI settings.** The **AI** tab shows whether GitHub Copilot is ready, lets you pick the model and a daily limit, and shows what you've spent.
- **Morning briefing.** Start your day with your open todos, meeting follow-ups and a standup from your last workday, then type your plan. Find it under **Plan my day**.
- **Choose your agents.** The **Agents** tab controls which AI coding assistants (such as Claude Code, Codex or Copilot) are included in your daily summary, and which folders to leave out.
- **End-of-day wrap-up.** Choose **Save and wrap up** on your last check-in to get a summary of your day, including what you worked on with your AI assistants.
- **Automatic tags.** Your wrap-up tags the day for you, using your own list of tags. New tag ideas wait under **Settings › Tags** for you to accept.
- **Needs attention.** If a summary fails, you'll see a red dot and a notification, and can try again, with a stronger model if you like.
- **Weekly summary.** On your last working day of the week, you get highlights, what you accomplished by project, open todos, costs and ready-made brag bullets. Use **Regenerate ▸ Weekly** to write it again. If a week ends without one, it appears under **Needs attention**, where you can write it or dismiss it.
- **Fixed:** setting **Close prompt after** to 0 now keeps a check-in card open.
- **Fixed:** the wrap-up and morning briefing can tell which AI assistant session came later, so work finished later in the day shouldn't be listed as still open. Each session in the **Agent Chat Summary** now shows when it ran.
- **Note editor.** **Today's note** and new meetings now open in the app. Headings, bold, links and code look the way they read, and the Markdown marks appear on the line you are editing. Click a checkbox to tick it, and tags complete as you type.
- **Paste that tidies up.** Text copied from a web page arrives as Markdown, code offers to become a code block, and things that look like secrets are redacted.
- **Fixed:** opening a new snippet in the editor from quick capture (`Ctrl+Shift+E`) now keeps the copied code, and the **Note** tab shows the shortcut too.
- **Safe saving.** If the note changed elsewhere (Obsidian or sync) you are told, and can reload, overwrite or save a copy. Unsaved text is kept when you close the window.
- **Generated sections** are marked in the editor. **Regenerate** writes one again, and one that failed has **Retry** right there.

### CLI Changes

- Fixed: on a Mac, Copilot could show as signed out although you had run `/login`. `dt`'s own Copilot folder is now told which account your `copilot` is signed in to; your token is not copied.
- Edge builds wait until nothing new has been merged for 15 minutes, so changes merged close together arrive as one update.
- Setup and settings: `dt init` (create or adopt a vault), `dt vault show`, `dt settings schema|get|set|unset`, `dt registry`, `dt migrate` and `dt doctor`, all with `--json`.
- Vault writes are locked, atomic and keep line endings. A vault in a newer format is read-only.
- Capture: `dt "text"`, `log`, `todo` (with `--due`, `list`, `done`), `thought`, `meeting`, `note`, `snip` and `add`, plus the `t:` `th:` `m:` `s:` `n:` prefixes. Captures are logged in the vault's capture ledger, and things that look like secrets are redacted.
- `dt "back from lunch"` and similar are no longer mistaken for a mistyped command.
- `dt edit`, `dt read` and `dt write` (saves only if the file has not changed).
- Note types can declare `prefix`, `body: code` and `clipboard`. A vault set up earlier keeps its registry, so add those keys to get the `m:` `s:` `n:` prefixes.
- Check-ins: `dt due`, `dt ack`, `dt pause` and `dt status`, following the vault's days, times, holidays and time zone.
- `dt backup` commits the vault to git, and pushes it in `git-remote` mode. Only one device may push a vault that Obsidian Sync also carries.
- `dt schedule install|uninstall|status`: a fallback job (systemd, cron, launchd or Task Scheduler) for when the app is not running. `--if-changed` is new.
- `dt capture [kind]` opens quick capture in the running app, for a compositor key bind. `dt doctor` prints the Hyprland bind.
- `dt app install|uninstall`: builds the app, installs it for this user and starts it at sign-in (`--login`, `--no-login`). So far only run on Linux.
- `dt settings set` refuses a check-in end at or before the start, and says what a bad value should look like.
- `install.sh` and `install.ps1` install without the repository, side by side in version folders behind stable paths.
- **Fixed:** if your shell will not find `dt`, `install.sh` now ends with the line to add and the file to add it to. It used to say nothing when it had to look for or install `uv`, which is the usual case on a new Mac.
- **Fixed:** the installers no longer stop with "nothing was installed" when they have to install `uv` and `XDG_BIN_HOME`, `XDG_DATA_HOME`, `UV_INSTALL_DIR` or `UV_UNMANAGED_INSTALL` is set.
- `dt update check|apply|rollback|status` and `dt version`. A download is used only with a build attestation and matching checksums; a version that fails its health check is put back.
- `dt dev link|unlink|reload` runs a device from a checkout and updates it with `git pull`. A checkout is never pulled on its own.
- `dt doctor --quick`; `dt status --json` adds `now`, `entries_today`, `read_only`, `upgraded_by` and `queued`.
- `dt llm status|test`: whether Copilot is installed, signed in and has your model. `dt doctor` makes one tiny Copilot call and warns when prices are over 60 days old.
- `dt cost [--day|--week] [--device]`: what `dt`'s model calls cost over all devices, and apart from that what your agents used at list prices. Prices are in `pricing.yaml`; `--json` adds `by_day`.
- `dt meeting … --tidy` has Claude Haiku 5.5 tidy the notes. If that fails, your own notes are saved.
- `dt issues [show|retry|dismiss]`: what a summary does when it fails. Dismissing one marks that day's plan or wrap-up as done. `dt issues retry --json` adds `usd`.
- `dt plan` writes `## Morning Briefing` and `## Standup`, then asks for your plan; `dt standup` shows Yesterday, Today and Blockers.
- Agent sources: `dt` reads the session logs of Claude Code, Codex, GitHub Copilot, OpenCode, Gemini CLI and Antigravity, read-only. Gemini CLI, the Antigravity desktop app and IDE, and most other desktop apps and IDE extensions have not been tried against real logs. Sessions marked `#private` or `nolog`, `dt`'s own calls and excluded folders are left out.
- `dt harness list|detect|test|add-spec`. Another agent that logs JSON can be described in a YAML file or read by a plugin ([docs/harness-specs.md](docs/harness-specs.md)).
- [`integrations/`](integrations/README.md): optional files that let an agent add notes when you ask it to.
- `dt wrap` writes `## Agent Chat Summary`, `## Wrap-Up`, `## Tags` and `## Cost`, then marks the day wrapped up. Your entries are never changed. `--refresh` or `--only` writes again.
- `dt tags list|accept|alias|rebuild`, the `tags.aliases` setting, and tag rules (`tags.patterns`, `tags.keywords`, `tags.repos`) that need no model. A tag is what Obsidian reads as one, so no dots.
- `dt week [--week YYYY-Www|this|last|latest] [--date D] [--refresh]` writes `Weekly/YYYY/YYYY-Www.md`. If no wrap-up ran, the schedule writes it after the grace period. `flows.weekly_rollup` turns it off. `dt week --dismiss --week W` drops the alert for a missed week, and `dt status --json` adds `missed_weeks`.
- `dt eval plan|chat_summary|wrapup|weekly` checks a prompt over made-up data, with real, small calls.
- `dt ask "…"` answers a question from your notes, with links to them, in one small Claude Haiku 5.5 call (two if it first has to work out where to look). It understands dates such as "yesterday" (your last working day), "last week" or "since March", and your tags. When there is too much to send, the notes that best match your words are kept, and small typos are forgiven. `--deep` reads much more. Check it with `dt eval ask`.
- `dt context "…"` prints the notes that bear on a question, secrets redacted, for a coding agent to answer from. It calls no model. The files in [`integrations/`](integrations/README.md) now tell an agent to use it.
- `dt doctor` no longer asks for ripgrep: nothing uses it.
- `dt doctor` now says whether the app is running and reachable, whether its tray and hotkey work, whether cards can be shown over other windows, and on Hyprland the line that starts the app at sign-in.
- The fallback job, which writes summaries and backs up when the app is closed, is now set up for you: by the installer, `dt app install`, `dt dev link`, or `dt init` if you set up your notes later.
- The installers now start the app when they finish, and the new `dt app start` starts it if it is not running.
- New [README](README.md) with setup for each system, vault presets, check-ins and sync, and a [manual smoke test](docs/smoke-test.md).
- New dependency: `sigstore`, to check attestations without `gh`.
- `dt edit`, `dt note --editor`, `dt snip --editor` and `dt meeting` open notes in the app's editor, starting the app if it is not running. Without a desktop, or for a vault the app is not on, your own editor opens.
- `dt write --copy` saves beside a note under a free name, `dt redact` takes secrets out of text, and `dt read --json` adds the note's properties, generated sections, open issues and tags.
- The app and `dt` now speak `api_version` 10, so update them together.
- **Fixed:** changing a property no longer breaks the line endings of a Windows-style note that has comments in its frontmatter.
