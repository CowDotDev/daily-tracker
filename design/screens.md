# Screens

Every screen and state, its wireframe and its render. **Approved as design-v1** on
2026-12-21, and as design-v2 on 2026-12-23 ([APPROVED.md](APPROVED.md)). Refer to frames by ID, for example CAP-05.

The renders are in [screens/index.md](screens/index.md): Light and Dark with Windows/Linux
chrome and key names. `design/render-screens.sh` rebuilds them without opening a window;
`design/render-screens.sh cap set-02` rebuilds only some. Add `--mac` first to also render
macOS chrome and key names; those files aren't committed.

## Register

| Surface | Frames | Wireframe | Window |
|---|---|---|---|
| Tray menu | TRAY-01 to TRAY-06 | [tray.md](wireframes/tray.md) | native menu; fallback 460 × 360 |
| Quick capture | CAP-01 to CAP-12, and CAP-*tab*-*state* | [capture.md](wireframes/capture.md) | 560 wide, grows |
| Check-in | CHK-01 to CHK-10 | [checkin.md](wireframes/checkin.md) | 380 wide |
| Settings | SET-01 to SET-13 | [settings.md](wireframes/settings.md) | 800 × 580 |
| Issue panel | ISS-01 to ISS-08 | [issues.md](wireframes/issues.md) | 480 × 520 |
| Updates | UPD-01 to UPD-07 | [updates.md](wireframes/updates.md) | 480 × 420 |
| Editor | EDT-01 to EDT-09 | [editor.md](wireframes/editor.md) | 760 × 640 |
| First run | RUN-01 to RUN-07 | [first-run.md](wireframes/first-run.md) | 600 × 620 |

CAP-09 and CAP-10 are two renders each (a, b). CAP-05b is the Mod+Enter case that CAP-05
describes. CHK-11 has no render: the OS draws notifications.

## How to read the renders

- **Title bars are drawn by the gallery.** The system draws the real ones, and a tiling
  compositor such as Hyprland draws none.
- **The tray menu is a mock.** The OS draws it; only items, order and words are designed.
- **The tray glyph is a placeholder.** The app icon isn't drawn yet.
- Stills only: no hover, motion or focus movement. Spinners are frozen.

## Where the renders differ from the wireframes

| Frames | Difference |
|---|---|
| CAP-06 | the error is one `Callout`, not two loose lines |
| CAP-11, CAP-12 | Language and Source each get their own row: the select doesn't fit beside another field |
| CAP-12 | the open list is a `Menu`; the app will use `Combobox`, whose open state a still can't reach |
| CHK-02 | "paused" replaces the countdown, and the card gets an accent edge |
| SET-01 | the hotkey recorder is one field (click it to record), not a field and a Record button |
| SET-02, SET-13 | the content is taller than 580: the middle scrolls (SET-13 shows it cut off) |
| SET-10 | the three backup modes are behind the select |
| RUN-05 (macOS) | records the shortcut in the app; there is no compositor line |
| EDT-01 to EDT-09 | drawn by the app's own editor; what that changed is E1 to E12 in [decisions.md](decisions.md) |

## States not drawn

These are described in the wireframes' notes and have no render of their own:

- Settings: theme unreadable, hotkey conflict, a bad field value, idle time unavailable,
  custom check-in times, Copilot test running, a read-only vault, git remote refused,
  update check offline.
- Editor: properties opened, "Regenerating…", the redacted-paste notice, an empty note.
- First run: an already set-up folder, other compositors.
- Capture: a long entry, a redacted save.

## Custom pieces

None. See [components.md](components.md).
