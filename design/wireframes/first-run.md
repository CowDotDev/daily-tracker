# First run and doctor (RUN)

600 × 620 native window. Three steps: vault, Copilot, hotkey; then the checks. Every
step can be skipped except the vault. The same checks page opens later from Settings.

## RUN-01 · Choose the vault

```text
┌─ Welcome — daily-tracker ────────────────────────────────────────────┐
│ Step 1 of 3 · Vault                                                  │
├──────────────────────────────────────────────────────────────────────┤
│ daily-tracker writes Markdown into one Obsidian vault.               │
│                                                                      │
│ Folder  [ ~/Notes/Sample                        ] [ Choose… ]        │
│ Name    [ Sample                                ]                    │
│ Preset  (●) Work: weekday check-ins, holidays, flows on              │
│         ( ) Personal: check-ins off, flows on                        │
├──────────────────────────────────────────────────────────────────────┤
│                                                         [ Continue ] │
└──────────────────────────────────────────────────────────────────────┘
```

If the folder already has a vault marker, Name and Preset are replaced by "Already set
up by another device. Its settings will be used."

## RUN-02 · Vault created

```text
┌─ Welcome — daily-tracker ────────────────────────────────────────────┐
│ ✓ Vault created                                                      │
├──────────────────────────────────────────────────────────────────────┤
│ Added daily-tracker/ and the note folders.                           │
│ Pointed Obsidian's Daily notes at Daily/.                            │
│ This device runs the scheduled flows.                                │
├──────────────────────────────────────────────────────────────────────┤
│                                                         [ Continue ] │
└──────────────────────────────────────────────────────────────────────┘
```

## RUN-03 · Vault adopted

```text
┌─ Welcome — daily-tracker ────────────────────────────────────────────┐
│ ✓ Joined the vault "Sample"                                          │
├──────────────────────────────────────────────────────────────────────┤
│ Registered this device as Desktop A.                                 │
│ No shared files were changed.                                        │
│ Scheduled flows run on Laptop B.                                     │
├──────────────────────────────────────────────────────────────────────┤
│                                                         [ Continue ] │
└──────────────────────────────────────────────────────────────────────┘
```

## RUN-04 · Copilot missing

```text
┌─ Welcome — daily-tracker ────────────────────────────────────────────┐
│ Step 2 of 3 · GitHub Copilot                                         │
├──────────────────────────────────────────────────────────────────────┤
│ × Copilot CLI isn't installed.                                       │
│ It writes briefings and wrap-ups. Capture works without it.          │
│                                                                      │
│ Install it, run  copilot , then type  /login.                        │
│ [ Copy install command ]                             [ Check again ] │
├──────────────────────────────────────────────────────────────────────┤
│ [ Skip for now ]                                        [ Continue ] │
└──────────────────────────────────────────────────────────────────────┘
```

**Continue** is disabled until the check passes. Signed out and "Haiku 5.5
unavailable" reuse this page with the words of SET-06 and SET-07.

## RUN-05 · Wayland hotkey

```text
┌─ Welcome — daily-tracker ────────────────────────────────────────────┐
│ Step 3 of 3 · Hotkey                                                 │
├──────────────────────────────────────────────────────────────────────┤
│ On Wayland your compositor assigns global keys.                      │
│ Add this line to your Hyprland config:                               │
│                                                                      │
│ ┌──────────────────────────────────────────────────────────────────┐ │
│ │ bind = CTRL ALT, N, global, <app id>:capture                     │ │
│ └──────────────────────────────────────────────────────────────────┘ │
│                                                             [ Copy ] │
│ o Waiting for the key… press it to check.                            │
├──────────────────────────────────────────────────────────────────────┤
│ [ Skip for now ]                                        [ Continue ] │
└──────────────────────────────────────────────────────────────────────┘
```

On success: "✓ That works." Other compositors get the `dt capture` command and a
generic instruction. macOS, Windows and X11 show the shortcut recorder instead.

## RUN-06 · Checks, all good

```text
┌─ Checks — daily-tracker ─────────────────────────────────────────────┐
│ Everything is ready                                                  │
├──────────────────────────────────────────────────────────────────────┤
│ ✓ Python, uv, rg, git                                                │
│ ✓ Copilot signed in, Haiku 5.5 answered                              │
│ ✓ Vault "Sample", schema 1                                           │
│ ✓ App running, dt reachable                                          │
│ ✓ Tray, hotkey and overlay supported                                 │
│ ✓ Fallback scheduler installed                                       │
│ ✓ Agents: Claude Code, Codex, Copilot                                │
│ ✓ No conflict copies                                                 │
├──────────────────────────────────────────────────────────────────────┤
│ [ Run again ]                                               [ Done ] │
└──────────────────────────────────────────────────────────────────────┘
```

## RUN-07 · Checks with problems

```text
┌─ Checks — daily-tracker ─────────────────────────────────────────────┐
│ 1 problem, 1 warning                                                 │
├──────────────────────────────────────────────────────────────────────┤
│ × fail  Copilot is signed out                             [ Fix… ]   │
│ ! warn  No system tray; the app runs as a window          [ Why ]    │
│ ✓ ok    Python, uv, rg, git                                          │
│ ✓ ok    Vault "Sample", schema 1                                     │
│ ▸ 5 more ok                                                          │
├──────────────────────────────────────────────────────────────────────┤
│ [ Run again ]                                               [ Done ] │
└──────────────────────────────────────────────────────────────────────┘
```

Problems come first. **Fix…** opens a short instruction under the row.
