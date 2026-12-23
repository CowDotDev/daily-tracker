# Wireframes

Low fidelity: what is on each screen, in what order, with what words. Not colour, type
or exact size. **Approved 2026-12-21.** Comment by ID, for example
"CAP-05: stay open longer".

| Drawing | Means |
|---|---|
| square corners with a title | native window with a title bar |
| rounded corners | panel or overlay, no title bar |
| plain box of rows | native menu or popup |
| `[ Save ]` | button, primary one rightmost |
| `[x]`, `(●)` | checkbox, radio |
| `(  ●)` / `(●  )` | switch on / off |
| `▏` | text cursor |
| `o …` | spinner |

Each frame is drawn once, with Windows and Linux key names. On macOS, hints use ⌘ ⌥ ⇧
and traffic lights sit at the top left of native windows:

```text
┌─ (macOS) ● ● ●   Settings — Sample ────────────┐
│ Content starts below the traffic lights.       │
│ Mod+Enter is shown as ⌘⏎.                      │
└────────────────────────────────────────────────┘
```

Light and Dark share these layouts.

## Coverage of the plan's screen list (§12.8.4)

| Required | Frames |
|---|---|
| Tray: normal, needs attention, update available, paused, windowed | TRAY-01 to TRAY-05, icons TRAY-06 |
| Capture: each tab × empty, typing, prefix, saving, saved, error | CAP-01 to CAP-06, CAP-09 to CAP-11 and the table in [capture.md](capture.md) |
| Capture: snippet with clipboard and picker; meeting/note expanded | CAP-11, CAP-12; expanded is the editor, EDT-02 and EDT-03 |
| Check-in: check-in, plan, wrap-up, countdown, saved toast | CHK-01 to CHK-09 |
| Settings: every tab, Copilot states, agents, tags, conflicts, updates | SET-01 to SET-12 |
| Issues: quality, account, transient, retrying, resolved elsewhere | ISS-01, ISS-03, ISS-04, ISS-05, ISS-06 |
| Updates: available, downloading, updated, rolled back, required | UPD-01, UPD-03, UPD-04, UPD-05, UPD-06 |
| Editor: note, snippet, meeting, generated, issue, conflict, external, read-only | EDT-01 to EDT-08 |
| First run: Copilot missing, created, adopted, Wayland, all green | RUN-04, RUN-02, RUN-03, RUN-05, RUN-06 |

Added beyond the list, from behaviour the plan describes elsewhere: CAP-07, CAP-08,
CHK-10, CHK-11, SET-13, ISS-02, ISS-07, ISS-08, UPD-02, UPD-07, EDT-09, RUN-01,
RUN-07.

Files: [tray](tray.md) · [capture](capture.md) · [check-in](checkin.md) ·
[settings](settings.md) · [issues](issues.md) · [updates](updates.md) ·
[editor](editor.md) · [first run](first-run.md)
