# Settings (SET)

800 × 580, standard density, sidebar 180. Fields are generated from the settings
schema; AI, Agents, Tags, Backup & Sync and Updates add their own status blocks.
Changes apply at once: there is no Save button. A section heading carries the scope
badge: `synced` (all devices) or `this device`.

## SET-01 · General

```text
┌─ Settings — Sample ┬───────────────────────────────────────────────────────────────┐
│ [General]          │ Vault                                               synced    │
│  Check-ins         │ Name       Sample                                             │
│  Calendar          │ Path       ~/Notes/Sample                                     │
│  Flows             │                                                               │
│  AI                │ App                                            this device    │
│  Agents            │ Appearance        [ Auto | Light | Dark ]                     │
│  Tags              │                   Follows your system. Changes at once.       │
│  Backup & Sync     │ Hotkey            [ Ctrl+Alt+N        ] [ Record ]            │
│  Updates           │ Launch at login   (  ●)                                       │
│                    │ Notifications     (  ●)                                       │
│                    │ Meetings open in  [ This app ▾ ]                              │
└────────────────────┴───────────────────────────────────────────────────────────────┘
```

- Vault name and path are read-only in this version.
- If the system theme can't be read: "Auto: couldn't detect your system theme, using
  Light".
- On Wayland the Hotkey row adds "Your compositor assigns the key" and **Show setup**
  (RUN-05).
- Hotkey conflict: "Ctrl+Alt+N is used by another app." and the old key stays.

## SET-02 · Check-ins

```text
┌─ Settings — Sample ┬───────────────────────────────────────────────────────────────┐
│  General           │ Schedule                                            synced    │
│ [Check-ins]        │ Check-ins         (  ●)  On                                   │
│  Calendar          │ Days              [x]Mo [x]Tu [x]We [x]Th [x]Fr [ ]Sa [ ]Su   │
│  Flows             │ From  [ 09:00 ]   to  [ 17:00 ]                               │
│  AI                │ Every             [ 60 min ▾ ]   (30 60 90 120 180, custom)   │
│  Agents            │ Plan prompt       (  ●) at [ 09:00 ]                          │
│  Tags              │ Wrap-up prompt    (  ●) at [ 17:00 ]                          │
│  Backup & Sync     │ Skip if logged    [ 30 ] min ago or less                      │
│  Updates           │ Stop after wrap-up  (  ●)                                     │
│                    │ Close prompt after  [ 120 ] s                                 │
│                    │ ---                                                           │
│                    │ On this device                                 this device    │
│                    │ Check-ins here    (  ●)                                       │
│                    │ Skip when idle    (  ●)   more than 10 min                    │
│                    │ Pause             [ 1 hour ]  [ Today ]                       │
└────────────────────┴───────────────────────────────────────────────────────────────┘
```

- "custom" replaces **Every** with a list of times, each removable, plus **Add time**.
- Where idle time can't be read, **Skip when idle** is disabled: "Not available on this
  desktop."
- A bad value keeps the old one and says why under the field: "End must be after start."

## SET-03 · Calendar

```text
┌─ Settings — Sample ┬───────────────────────────────────────────────────────────────┐
│  General           │ Calendar                                            synced    │
│  Check-ins         │ Time zone         [ Europe/London        ▾ ]                  │
│ [Calendar]         │ Holidays          [ GB                   ▾ ]  or none         │
│  Flows             │ Observe Saturday holidays on Friday   (●  )                   │
│  AI                │                                                               │
│  Agents            │ Extra holidays                                                │
│  Tags              │   2026-03-20   Company day                              [×]   │
│  Backup & Sync     │   [ Add date ]                                                │
│  Updates           │                                                               │
│                    │ Work anyway                                                   │
│                    │   None.                                                       │
│                    │   [ Add date ]                                                │
│                    │                                                               │
│                    │ Next holiday: Fri 3 Apr (Good Friday)                         │
└────────────────────┴───────────────────────────────────────────────────────────────┘
```

## SET-04 · Flows

```text
┌─ Settings — Sample ┬───────────────────────────────────────────────────────────────┐
│  General           │ Automatic flows                                     synced    │
│  Check-ins         │ Morning plan          (  ●)                                   │
│  Calendar          │ Wrap-up               (  ●)                                   │
│ [Flows]            │ Weekly rollup         (  ●)                                   │
│  AI                │                                                               │
│  Agents            │ Run first on          [ Desktop A (this device) ▾ ]           │
│  Tags              │ Others take over after  [ 45 ] minutes                        │
│  Backup & Sync     │                                                               │
│  Updates           │ Devices                                                       │
│                    │   Desktop A      linux     seen today                         │
│                    │   Laptop B       macos     seen Fri 6 Mar                     │
│                    │   Desktop C      windows   seen Sun 1 Mar                     │
└────────────────────┴───────────────────────────────────────────────────────────────┘
```

## SET-05 · AI, ready

```text
┌─ Settings — Sample ┬───────────────────────────────────────────────────────────────┐
│  General           │ GitHub Copilot                                 this device    │
│  Check-ins         │ ✓ Installed            1.0.129                                │
│  Calendar          │ ✓ Signed in                                                   │
│  Flows             │ ✓ Haiku 5.5 available                             [ Test ]    │
│ [AI]               │ ---                                                           │
│  Agents            │ When output fails its checks                        synced    │
│  Tags              │ (●) Ask me     ( ) Never escalate     ( ) Retry once          │
│  Backup & Sync     │ Escalation model      [ Sonnet 5.5 ▾ ]                        │
│  Updates           │ Daily cap (retry once)  [ $0.25 ]                             │
│                    │                                                               │
│                    │ Models you approved per flow                                  │
│                    │   Wrap-up → Sonnet 5.5                                 [×]    │
│                    │                                                               │
│                    │ Spent today: $0.0041 · this week: $0.019                      │
└────────────────────┴───────────────────────────────────────────────────────────────┘
```

- **Test** shows a spinner, then "Answered in 2.1 s · $0.0003".
- With none approved: "Every flow uses Haiku 5.5."
- The daily cap is disabled unless "Retry once" is chosen.

## SET-06 · AI, signed out

```text
┌─ Settings — Sample ┬───────────────────────────────────────────────────────────────┐
│  General           │ GitHub Copilot                                 this device    │
│  Check-ins         │ ✓ Installed            1.0.129                                │
│  Calendar          │ × Signed out                                                  │
│  Flows             │ - Haiku 5.5            not checked                            │
│ [AI]               │                                                               │
│  Agents            │ Run  copilot  then  /login               [ Copy ]             │
│  Tags              │                                          [ Test again ]       │
│  Backup & Sync     │                                                               │
│  Updates           │ Briefings and wrap-ups wait until you sign in.                │
│                    │ Capture, check-ins and the editor still work.                 │
└────────────────────┴───────────────────────────────────────────────────────────────┘
```

Not installed: "× Not installed" with the install command for this OS.

## SET-07 · AI, Haiku unavailable

```text
┌─ Settings — Sample ┬───────────────────────────────────────────────────────────────┐
│  General           │ GitHub Copilot                                 this device    │
│  Check-ins         │ ✓ Installed            1.0.129                                │
│  Calendar          │ ✓ Signed in                                                   │
│  Flows             │ × Haiku 5.5 isn't available on this account                   │
│ [AI]               │                                                               │
│  Agents            │ Check your Copilot plan and AI credits, then test again.      │
│  Tags              │                                          [ Test again ]       │
│  Backup & Sync     │                                                               │
│  Updates           │ Briefings and wrap-ups wait. Nothing else is affected.        │
└────────────────────┴───────────────────────────────────────────────────────────────┘
```

## SET-08 · Agents

```text
┌─ Settings — Sample ┬───────────────────────────────────────────────────────────────┐
│  General           │ Agents found on this device                    this device    │
│  Check-ins         │ Agent         On      Last session   Path                     │
│  Calendar          │ Claude Code   (  ●)   today 13:40    default         [ Test ] │
│  Flows             │ Codex         (  ●)   Fri 6 Mar      default         [ Test ] │
│  AI                │ Copilot       (  ●)   today 11:05    default         [ Test ] │
│ [Agents]           │ OpenCode      (●  )   today 09:12    ~/oc-data       [ Test ] │
│  Tags              │ Gemini CLI    -       not found      [ Set path ]             │
│  Backup & Sync     │ Antigravity   -       not found      [ Set path ]             │
│  Updates           │ ---                                                           │
│                    │ Only count sessions under                           synced    │
│                    │   Include   all folders                              [ Add ]  │
│                    │   Exclude   ~/code/private                             [×]    │
│                    │ ---                                                           │
│                    │ Test · Claude Code: 3 sessions today, 42k tokens              │
│                    │   13:40  payments-api   Fix flaky retry test                  │
│                    │   10:15  web-shop       Release notes draft                   │
└────────────────────┴───────────────────────────────────────────────────────────────┘
```

A format check that fails shows "(!) Can't read these logs" in the row.

## SET-09 · Tags

```text
┌─ Settings — Sample ┬───────────────────────────────────────────────────────────────┐
│  General           │ Vocabulary                                          synced    │
│  Check-ins         │ [auth ×] [flaky-tests ×] [ci ×] [release ×]                   │
│  Calendar          │ [performance ×] [oncall ×]                                    │
│  Flows             │ [ Add tag                          ]                          │
│  AI                │ ---                                                           │
│  Agents            │ Suggested                                                     │
│ [Tags]             │ caching     4 entries this week     [ Accept ] [ Alias… ]     │
│  Backup & Sync     │ rollback    2 entries this week     [ Accept ] [ Alias… ]     │
│  Updates           │                                                               │
│                    │ Suggestions are never added until you accept them.            │
│                    │ [ Rebuild tag indexes ]                                       │
└────────────────────┴───────────────────────────────────────────────────────────────┘
```

Empty: "No suggestions. They appear after a wrap-up."

## SET-10 · Backup & Sync, with conflict copies

```text
┌─ Settings — Sample ┬───────────────────────────────────────────────────────────────┐
│  General           │ Backup                                         this device    │
│  Check-ins         │ Mode        [ Local git ▾ ]                                   │
│  Calendar          │ Last backup today 09:02 · 2 files         [ Back up now ]     │
│  Flows             │ ---                                                           │
│  AI                │ (!) 2 conflict copies                                         │
│  Agents            │ Daily/2026/2026-03-06 (Conflicted copy).md       [ Open ]     │
│  Tags              │ Notes/2026/2026-03-02 Ideas (Conflicted…).md     [ Open ]     │
│ [Backup & Sync]    │                                                               │
│  Updates           │ Merge them in Obsidian, then delete the copy.                 │
│                    │ daily-tracker never merges or deletes them.                   │
└────────────────────┴───────────────────────────────────────────────────────────────┘
```

Modes: Local git, Git with remote, None. "Git with remote" on a synced vault that
another device already pushes is disabled: "Desktop C already pushes this vault."
With no copies: "✓ No conflict copies."

## SET-11 · Updates

```text
┌─ Settings — Sample ┬───────────────────────────────────────────────────────────────┐
│  General           │ Version                                        this device    │
│  Check-ins         │ 0.4.2 · from releases                                         │
│  Calendar          │ Checked today 12:00 · up to date             [ Check now ]    │
│  Flows             │                                                               │
│  AI                │ Channel      [ Stable | Edge ]                                │
│  Agents            │ Updates      (●) Tell me     ( ) Install automatically        │
│  Tags              │                                                               │
│  Backup & Sync     │ Previous version 0.4.1              [ Roll back to 0.4.1 ]    │
│ [Updates]          │                                                               │
└────────────────────┴───────────────────────────────────────────────────────────────┘
```

Offline: "Couldn't check. Last check yesterday 18:00." Rolling back past a vault
migration is disabled with that reason.

## SET-12 · Updates, checkout mode

```text
┌─ Settings — Sample ┬───────────────────────────────────────────────────────────────┐
│  General           │ Version                                        this device    │
│  Check-ins         │ 0.4.2 · from checkout  ~/code/daily-tracker                   │
│  Calendar          │ 3 new commits on main                        [ Check now ]    │
│  Flows             │                                                               │
│  AI                │ [ Update ]   [ View log ]   [ Reload from checkout ]          │
│  Agents            │                                                               │
│  Tags              │ (!) Uncommitted changes. Update is off until the tree         │
│  Backup & Sync     │     is clean.                                                 │
│ [Updates]          │                                                               │
└────────────────────┴───────────────────────────────────────────────────────────────┘
```

## SET-13 · vault.md changed elsewhere

```text
┌─ Settings — Sample ┬───────────────────────────────────────────────────────────────┐
│  General           │ (!) Settings changed on another device and were reloaded.     │
│ [Check-ins]        │     Your last change was not applied.    [ Apply again ]      │
│  …                 │ ---                                                           │
│                    │ Schedule                                            synced    │
└────────────────────┴───────────────────────────────────────────────────────────────┘
```

With a read-only (newer) vault every `synced` field is disabled under one banner.
