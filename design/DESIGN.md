# daily-tracker design

**Status: approved 2026-12-21 as design-v1, design-v2 on 2026-12-23** (principles, wireframes, theme v0 and screen
renders): see [APPROVED.md](APPROVED.md).

Read this, then the screen's wireframe in [wireframes/](wireframes/README.md), before
writing any UI code. Open questions and proposals are in [decisions.md](decisions.md).

## 1. What the app is for

The app is a front end for `dt`, which writes Markdown into an Obsidian vault. It gets
a thought into a note and gets out of the way. Obsidian is where notes are read,
browsed and searched; the app does none of that.

## 2. Principles

| Principle | Do | Don't |
|---|---|---|
| **Calm** | Show a prompt without taking focus. One notification per problem. | Blink, bounce, repeat a reminder, or pop a dialog over other work. |
| **Keyboard first** | Give every action a key and show the key next to the action. | Require the pointer, or hide the only way to do something behind hover. |
| **Small and single-purpose** | One window, one job, one primary button. | Add navigation, dashboards or a note browser. |
| **Never lose words** | Keep drafts through Esc, errors, crashes and updates. Say the text is safe. | Clear a field before the save is confirmed. |
| **At home next to Obsidian** | Use the note's own words (Log, Todos, Thoughts) and vault-relative paths. | Invent a second name for something that is a heading in the note. |
| **Cost before spending** | Show an estimate before anything pricier runs. | Switch models silently. |

## 3. Surfaces

Sizes are in points. "Panel" means no title bar and above other windows.

| Surface | Window | Size | Density | Closes with |
|---|---|---|---|---|
| Tray menu | native OS menu | OS | OS | click away |
| Quick capture | panel on Wayland layer-shell; small native window elsewhere | 560 × 220 to 420 | compact | Esc, or after saving |
| Check-in | non-activating overlay, bottom right, 24 from the edges | 380 × 150 to 280 | compact | Skip, Save, Esc, countdown |
| Editor | native window, resizable (minimum 520 × 400) | 760 × 640 | standard | window close |
| Settings | native window, sidebar 180 | 800 × 580 | standard | window close |
| Issue panel | native window | 480 × 520 | standard | Esc, window close |
| Update | native window | 480 × 420 | standard | Esc, window close |
| First run | native window | 600 × 620 | standard | Done |

A window grows to fit its content up to the maximum, then its middle scrolls. Buttons
stay visible.

## 4. Layout and spacing

Spacing comes only from the scale in the theme crate.

| Token | Points | Used for |
|---|---|---|
| `xxs` | 2 | icon to badge |
| `xs` | 4 | label to control, keycap gaps |
| `sm` | 8 | controls in a row, list rows |
| `md` | 12 | padding of compact surfaces, between related groups |
| `lg` | 16 | padding of standard windows |
| `xl` | 24 | between sections |
| `xxl` | 32 | around empty and first-run states |

Every window reads top to bottom as **context** (vault, flow, date), **content**, then
**actions**. Actions sit bottom right, primary last. Key hints sit bottom left.

## 5. Type, icons, motion

- **UI font:** Inter. **Mono:** IBM Plex Mono (code, paths). Both OFL, shipped with the
  theme crate.
- **Sizes** come from `rune-kit`'s `Type`: body 13/20, captions 11. The editor uses a
  15/24 body for long reading, with H1 24 and H2 19.
- **Icons:** the `rune-kit` glyphs; Lucide (ISC) if a screen needs more. An icon never
  carries meaning alone; it has a word or an accessible label beside it.
- **Motion:** `k.motion` springs, only for panels appearing and disclosure. No motion
  with Reduce Motion on. A spinner appears only after 150 ms of waiting.

## 6. Colour

Values are chosen with the theme crate, after these wireframes are reviewed. The rules
are fixed now:

- Semantic roles only: background, surface, raised, border, text, muted, faint, accent,
  success, warning, danger.
- One accent, used for the primary button, focus, links and the current selection.
- Status is never colour alone: it has an icon or a word ("ok", "warn", "fail").
- Dark is designed on its own, not produced by inverting Light.
- WCAG AA in both themes: 4.5:1 for text, 3:1 for controls and focus rings.

## 7. Keyboard

**Mod** is ⌘ on macOS and Ctrl on Windows and Linux.

| Where | Keys | Action |
|---|---|---|
| Anywhere | global hotkey | open quick capture; if a check-in is showing, type into it |
| Anywhere | Esc | close the topmost popup, then the window or panel |
| Anywhere | Tab / Shift+Tab | move focus |
| Capture | Enter / Shift+Enter | save / new line |
| Capture | Mod+Enter | save and stay open |
| Capture | Mod+1 … Mod+6 | switch tab |
| Capture | Mod+Shift+E | expand into the editor |
| Check-in | Enter / Esc | save / skip |
| Editor | Mod+S | save |
| Editor | Mod+B, Mod+I, Mod+E | bold, italic, inline code |
| Editor | Mod+Shift+X, Mod+K | strikethrough, link |
| Editor | Mod+1 … Mod+3 | heading level (again to remove) |
| Editor | Mod+L | toggle checkbox |
| Editor | Mod+Shift+C | code fence |
| Editor | Mod+Shift+V | paste as plain text |
| Editor | Mod+Z, Mod+Shift+Z | undo, redo |
| Editor | Tab / Shift+Tab | indent, outdent |
| Editor | Esc, then Tab | leave the text for the toolbar |
| App | Mod+, | Settings |

## 8. Behaviour

- **Saving:** show "Saving…" only if it takes over 150 ms. Confirm with the section and
  time. Close the capture panel 600 ms after confirming.
- **Drafts:** Esc dismisses and keeps unsent text on this device. It comes back with a
  "Draft restored" line and a **Clear** button. Drafts never go into the vault.
- **Check-in countdown:** stops at the first keystroke and does not restart. It also
  pauses while the pointer is over the card.
- **Errors** stay until dealt with. Order the sentence: what happened, what is safe,
  what to do.
- **Destructive choices** name what is lost ("Reload, discard mine"). The safe choice is
  the primary button.
- **Long work** (briefing, wrap-up, retry, download) can be closed; it carries on and
  reports by notification.
- **Disabled** controls say why in a line under them.

## 9. Voice

Short, plain, sentence case. No exclamation marks, apologies or emoji. Say "you" and
name things as the note does. Times are `HH:MM` in the vault's time zone. Money is shown
to two significant figures, with "≈" for estimates.

| Situation | Copy |
|---|---|
| Saved | Saved to Log · 14:05 |
| Save failed | Couldn't save. Your text is still here. |
| Redacted | Saved. 1 secret was redacted. |
| Vault newer than app | Read-only. Your vault was upgraded on another device. |
| Flow failed | Wrap-up needs attention |
| Already fixed | Already resolved on Laptop B |
| Signed out | Copilot is signed out. Capture still works. |

"Wrap up" is the action; "Wrap-up" is the thing.

## 10. Accessibility

- Every field has a label. Every icon button has `.label` and `.help`.
- Focus order follows reading order. The focus ring is always visible for keyboard use.
- Targets are at least 24 × 24, including in compact density.
- Toasts and errors are live regions. Countdowns are not announced every second.
- A tray badge differs by **position and shape**, not only colour.

## 11. Platform differences

| | macOS | Windows, Linux |
|---|---|---|
| Modifier in hints | ⌘ ⌥ ⇧ symbols | Ctrl, Alt, Shift words |
| Title bar | traffic lights over the content (`Chrome { traffic_lights }`) | native title bar |
| Tray icon | template image; a full-colour one while attention is needed | light and dark variants |
| Settings, Quit | also in the app menu | tray only |

## 12. Sample content

The repository is public, so every wireframe, render and fixture uses this made-up
world and nothing from a real vault.

- Vault `Sample`, time zone `Europe/London`, date Monday 2026-03-09 (week 2026-W11).
- Devices `Desktop A`, `Laptop B`, `Desktop C`.
- Projects `payments-api` and `web-shop`; tickets `DEMO-142`; `PR #412`; person `@alex`.

## 13. Using this folder

| File | Holds | State |
|---|---|---|
| `DESIGN.md` | principles and rules | approved |
| `wireframes/` | one file per surface, a stable ID per state | approved |
| `decisions.md` | dated feedback and decisions | open |
| `components.md` | component map and usage rules | approved with the theme; kept current |
| `tokens.md`, `theme/` | token table (generated) and theme sheets | approved |
| `screens.md` | screen register | approved, design-v1 |
| `screens/` | renders of every screen: the snapshot baselines | approved, design-v1 |
| `APPROVED.md` | the sign-off and how to change an approved screen | design-v1 |

Build only what has a wireframe and an approved render. If something can't be built as
drawn, record a proposal in `decisions.md` and ask; don't improvise.
