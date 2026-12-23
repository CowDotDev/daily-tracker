# Manual smoke test

The automated tests cannot see the tray, the global hotkey, cards on screen,
notifications, sign-in items, the system's job scheduler, the installers, Obsidian or
real Copilot calls. Go through this by hand on each system before a release.

- Use an empty, throwaway vault, never your real notes.
- Lines marked **$** make real model calls, which cost a little. `dt doctor` is one of
  them: it sends one tiny call.
- When something fails, keep the output of `dt version` and `dt doctor` with the report.

## 1. Install

On an account that never had daily-tracker, if you can.

- [ ] The installer command in the [README](../README.md#2-install) runs without asking
      for an administrator password, asks where your notes are, starts the app (the tray
      icon appears) and ends with `dt doctor`.
- [ ] `dt version` and `daily-tracker-app --version` show the build you installed.
- [ ] `dt schedule status` says the fallback job is installed, without you having run
      anything.
- [ ] Sign out and in: the app starts by itself and the tray icon appears.
- [ ] **$** `dt doctor` has no `fail`, its `app` line is `ok`, and every `warn` is one you
      can explain.

## 2. Set up a vault

- [ ] `dt init --vault <empty folder>` creates `daily-tracker/` and the note folders.
- [ ] Open the folder in Obsidian: today's daily note opens in `Daily/`, and the ledgers
      do not show up in search.
- [ ] Running `dt init --vault <same folder>` again changes no file.

## 3. Capture

- [ ] Tray › **Quick capture** opens with the cursor in the field. Type and press Enter:
      the line is in today's note and the window closes by itself.
- [ ] The hotkey (Ctrl+Alt+N, or ⌥⌘N on macOS) opens it while another app has the
      keyboard.
- [ ] Type something, press Esc, open it again: your text is still there.
- [ ] `t:` turns it into a todo. Copy some code, type `s:`: a snippet holds the clipboard.
- [ ] Ctrl+Shift+E (⌘⇧E) on a snippet opens it in the editor with that code in it.
- [ ] Saving `db password=hunter2hunter2` says a secret was redacted, and the note does
      not contain it.
- [ ] Accented letters, emoji and your input method all arrive as typed.
- [ ] Tray › **New note…**, **New snippet…** and **New meeting…** each make a file, linked
      from today. A meeting named `Plan: Q1 / why?` gets a valid file name.
- [ ] Tray › **Open todos** lists the todo; choosing it ticks it in the note.

## 4. Editor

- [ ] Tray › **Edit today's note** shows headings, checkboxes and links styled.
- [ ] Type and press Ctrl+S (⌘S): only your change differs in the file. A note with
      Windows line endings keeps them.
- [ ] With unsaved text, close the window and open the note again: the text is there.
- [ ] With unsaved text, change the same note in Obsidian, then save: you are told of the
      conflict and neither version is lost.
- [ ] **Open today in Obsidian** opens that note.
- [ ] Switch the system between light and dark: the app follows.

## 5. Check-ins

Turn them on and ask for one a few minutes ahead. A check-in is skipped if you captured
something in the last 30 minutes, so set that to 0 while testing.

```sh
dt settings set --scope device --key checkins.enabled --value true
dt settings set --scope vault --key checkins.days --value "[mon, tue, wed, thu, fri, sat, sun]"
dt settings set --scope vault --key checkins.times --value "['14:00', '14:05', '14:10']"
dt settings set --scope vault --key checkins.skip_if_logged_within_minutes --value 0
```

- [ ] The card appears in a corner and does not take the keyboard from what you are
      typing in.
- [ ] Click its field or press the hotkey, type and press Enter: the answer is logged.
- [ ] Leave the next one alone: it closes by itself after two minutes and logs nothing.
      **Skip** does the same at once.
- [ ] Tray › **Pause check-ins** › **For 1 hour**: the menu says so, and nothing appears.
      **Resume check-ins** brings them back.
- [ ] Lock the screen or suspend across two times: you do not come back to a pile of
      cards.

## 6. Summaries

- [ ] **$** `dt llm test` passes.
- [ ] **$** Tray › **Plan my day** writes the briefing and standup into today's note.
- [ ] **$** Use a coding agent once in a throwaway folder. `dt harness detect` lists it;
      tray › **Wrap up** writes the Agent Chat Summary, the Wrap-Up and tags, and nothing
      secret is in them.
- [ ] **$** Tray › **Regenerate** › **Weekly** writes the week's note.
- [ ] **$** `dt ask "what did I do today?"` answers with links that open.
- [ ] `dt cost` lists those calls.
- [ ] Disconnect from the network, then **Regenerate** › **Wrap-Up**: you are notified and
      it is under **Needs attention**. Reconnect and **Retry** (**$**).

## 7. Settings and backups

- [ ] Every page of **Settings…** opens. A changed value is still there after closing.
- [ ] A new hotkey works at once and the old one stops.
- [ ] **Backup & Sync** › **Back up now** adds a commit (`git log` in the vault).
- [ ] With `git-remote` and a private test repository, the commit is pushed.
- [ ] Quit the app before the wrap-up time and look the next morning: the fallback job
      wrote what was due (**$**) and `dt status` shows a new backup.

## 8. Updates and removal

Start from an older build than the latest.

- [ ] The tray offers the update; **Update now** restarts the app on the new version and
      shows **What's new**.
- [ ] `dt update rollback` goes back, and the app still works.
- [ ] `dt schedule uninstall` and `dt app uninstall` remove the job, the sign-in item and
      the launcher. The vault is untouched.

## Linux

- [ ] Hyprland: the tray icon is in the bar; the line `dt doctor` prints for the hotkey
      works once added to your config; so does its sign-in line, if it prints one.
- [ ] Hyprland: quick capture and check-ins appear over a full-screen window.
- [ ] GNOME without the AppIndicator extension: the app is a small window with the same
      actions, and `dt doctor` warns about the tray. With the extension the tray appears.
- [ ] A desktop on X11, if you use one: tray, hotkey and cards.
- [ ] `dt snip --clip` reads the clipboard.

## macOS

- [ ] The app opens without being called damaged or from an unknown developer. On a
      managed Mac, note what it says.
- [ ] It asks to send notifications and to start at login, and both work once allowed.
- [ ] The tray icon is in the menu bar and there is no Dock icon.
- [ ] ⌘C, ⌘V, ⌘A, ⌘Z and ⌘S work in quick capture and the editor.
- [ ] Cards appear over a full-screen app and on the current Space.

## Windows

- [ ] `install.ps1` works in a plain PowerShell window. Note what SmartScreen says.
- [ ] No console window flashes while the app runs or at sign-in.
- [ ] The tray icon is there (perhaps in the overflow area), and the menu shows the
      hotkey beside **Quick capture**.
- [ ] Task Scheduler has the fallback job and its last run succeeded.
- [ ] A user name or vault path with spaces and accents works.
- [ ] **Update now** succeeds while the app is running.

## Two computers

One vault carried by Obsidian Sync, or another file sync.

- [ ] Set up the first, let the vault sync, then `dt init` on the second: it says the
      vault was adopted and changes no shared setting.
- [ ] Notes captured on both on the same day end up in the one daily note.
      `dt conflicts` lists any copy the sync made.
- [ ] **$** With both on, each summary is written once, by the first computer.
- [ ] **$** With the first one off, the second writes it 45 minutes later.
- [ ] `dt cost --week this` counts both.
- [ ] A third computer with a `work` vault keeps its own settings, holidays and notes.
