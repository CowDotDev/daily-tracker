# Approved designs

| | |
|---|---|
| Version | **design-v2** |
| Approved | design-v1 on 2026-12-21, by the owner ("Approve screens"). design-v2 on 2026-12-23: the editor frames are the app's own editor, CAP-13 is dropped, and the Note tab's footer names its shortcut |
| Baselines | [screens/](screens/index.md): 99 frames × Light and Dark = 198 PNGs, Windows and Linux chrome |
| Rendered on | Linux, at the pinned Rune revision (root `Cargo.toml`) |

The approval covers the principles ([DESIGN.md](DESIGN.md)), the wireframes, theme v0 with
the blue accent, and the renders below, including the differences from the wireframes
listed in [screens.md](screens.md). Where a render and a wireframe differ, the render wins.

## Changing an approved screen

1. `design/render-screens.sh --check` renders every frame elsewhere and fails, naming the
   files that no longer match.
2. Show the owner the new renders. Nothing is re-blessed without their yes.
3. Then run `design/render-screens.sh`, raise the version here, and log the change in
   [decisions.md](decisions.md).

A new screen or state needs a wireframe and an approved render before it is built.

## Not covered

- States with no render of their own, listed in [screens.md](screens.md).
- macOS chrome and key names: rendered on demand, not baselines.
- Behaviour a still can't show: motion, hover, focus movement.
- No live window, macOS or Windows run has checked these.

## Screens

### Tray menu

| Frame | State |
|---|---|
| TRAY-01 | Normal |
| TRAY-02 | Needs attention |
| TRAY-03 | Update available |
| TRAY-04 | Paused |
| TRAY-05 | Windowed fallback |
| TRAY-06 | Icon states |

### Quick capture

| Frame | State |
|---|---|
| CAP-01 | Log, empty |
| CAP-02 | Log, typing |
| CAP-03 | Prefix detected |
| CAP-04 | Saving |
| CAP-05 | Saved |
| CAP-05B | Saved and kept open |
| CAP-06 | Error |
| CAP-07 | Draft restored |
| CAP-08 | Vault read-only |
| CAP-09A | Todo, empty |
| CAP-09B | Thought, empty |
| CAP-10A | Meeting |
| CAP-10B | Note |
| CAP-11 | Snippet, clipboard pre-filled |
| CAP-12 | Language picker open |
| CAP-TODO-TYPING | Todo, typing |
| CAP-TODO-SAVING | Todo, saving |
| CAP-TODO-SAVED | Todo, saved |
| CAP-TODO-ERROR | Todo, error |
| CAP-THOUGHT-TYPING | Thought, typing |
| CAP-THOUGHT-PREFIX | Thought, prefix |
| CAP-THOUGHT-SAVING | Thought, saving |
| CAP-THOUGHT-SAVED | Thought, saved |
| CAP-THOUGHT-ERROR | Thought, error |
| CAP-MEETING-EMPTY | Meeting, empty |
| CAP-MEETING-PREFIX | Meeting, prefix |
| CAP-MEETING-SAVING | Meeting, creating |
| CAP-MEETING-SAVED | Meeting, created |
| CAP-MEETING-ERROR | Meeting, error |
| CAP-SNIPPET-EMPTY | Snippet, empty title |
| CAP-SNIPPET-PREFIX | Snippet, prefix |
| CAP-SNIPPET-SAVING | Snippet, saving |
| CAP-SNIPPET-SAVED | Snippet, saved |
| CAP-SNIPPET-ERROR | Snippet, error |
| CAP-NOTE-EMPTY | Note, empty |
| CAP-NOTE-PREFIX | Note, prefix |
| CAP-NOTE-SAVING | Note, creating |
| CAP-NOTE-SAVED | Note, saved |
| CAP-NOTE-ERROR | Note, error |

### Check-in

| Frame | State |
|---|---|
| CHK-01 | Waiting |
| CHK-02 | Typing |
| CHK-03 | Countdown near the end |
| CHK-04 | Saved |
| CHK-05 | Plan, briefing being written |
| CHK-06 | Plan, briefing ready |
| CHK-07 | Wrap-up, asking |
| CHK-08 | Wrap-up, being written |
| CHK-09 | Wrap-up saved |
| CHK-10 | Generating failed |

### Settings

| Frame | State |
|---|---|
| SET-01 | General |
| SET-02 | Check-ins |
| SET-03 | Calendar |
| SET-04 | Flows |
| SET-05 | AI, ready |
| SET-06 | AI, signed out |
| SET-07 | AI, Haiku unavailable |
| SET-08 | Agents |
| SET-09 | Tags |
| SET-10 | Backup & Sync, conflict copies |
| SET-11 | Updates |
| SET-12 | Updates, checkout mode |
| SET-13 | Changed elsewhere |

### Issue panel

| Frame | State |
|---|---|
| ISS-01 | Quality |
| ISS-02 | Quality, details open |
| ISS-03 | Account |
| ISS-04 | Temporary, gave up |
| ISS-05 | Retrying |
| ISS-06 | Resolved elsewhere |
| ISS-07 | Confirm "always use" |
| ISS-08 | Dismissed |

### Updates

| Frame | State |
|---|---|
| UPD-01 | Available |
| UPD-02 | Upgrades the vault |
| UPD-03 | Downloading |
| UPD-04 | Updated |
| UPD-05 | Rolled back |
| UPD-06 | Update required |
| UPD-07 | Checkout can't update |

### Editor

| Frame | State |
|---|---|
| EDT-01 | Note |
| EDT-02 | Snippet, code mode |
| EDT-03 | Meeting template |
| EDT-04 | Generated section |
| EDT-05 | Issue placeholder |
| EDT-06 | Conflict on save |
| EDT-07 | Changed on disk |
| EDT-08 | Read-only |
| EDT-09 | Tag completion and paste hint |

### First run

| Frame | State |
|---|---|
| RUN-01 | Choose the vault |
| RUN-02 | Vault created |
| RUN-03 | Vault adopted |
| RUN-04 | Copilot missing |
| RUN-05 | Wayland hotkey |
| RUN-06 | Checks, all good |
| RUN-07 | Checks with problems |
