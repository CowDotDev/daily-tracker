# Design decisions and feedback

Newest first. "Proposed" means drawn but not yet approved.

## 2026-12-21 · Screens approved: design-v1

The owner approved the screen renders ("Approve screens"). See [APPROVED.md](APPROVED.md).
`design/render-screens.sh --check` compares fresh renders with the approved ones.

## 2026-12-21 · Screen renders (approved)

Every screen and state is rendered: [screens/index.md](screens/index.md), with notes and
the differences from the wireframes in [screens.md](screens.md). Accessibility trees for
the same frames are goldens in `app/tests/golden/a11y/`.

The owner answered the two open points:

| Point | Decision |
|---|---|
| Wayland hotkey | the compositor line uses `Ctrl+Alt+N`, like Windows and Linux (`CTRL ALT, N`). macOS stays ⌥⌘N. This replaces `SUPER SHIFT, N` in the plan's example and in RUN-05. |
| Committed renders | Light and Dark with Windows/Linux chrome only. macOS renders are made on demand and ignored by Git, so they are not baselines. |

## 2026-12-21 · Theme v0 approved

The owner approved theme v0 with the blue accent ("Approve, blue accent"). The choices
listed under round 2 stand. Screen designs (plan §12.8.5 step 3) are next.

## 2026-12-21 · Round 2: theme v0 (approved)

The owner approved round 1 ("Approved, build theme"). That covers the principles, the
wireframes and proposals P1 to P9 as drawn.

Round 1's questions 2 to 4 had no separate answer, so the theme takes these defaults.
Each is easy to change:

| Question | Default taken |
|---|---|
| Quick capture on Linux | panel (P1) |
| Accent | blue. The token sheet shows teal and amber beside it |
| Fonts and icons | Inter and IBM Plex Mono, copied from the pinned Rune revision; `rune-kit` glyphs. Nothing was downloaded |

`DESIGN.md` named JetBrains Mono and Lucide. IBM Plex Mono (OFL) takes the mono slot,
and Lucide waits until a screen needs an icon that `rune-kit` lacks.

### To review

| Sheet | Light | Dark |
|---|---|---|
| Colour, type, spacing, accent choices | [light](theme/tokens-light.png) | [dark](theme/tokens-dark.png) |
| Components | [light](theme/components-light.png) | [dark](theme/components-dark.png) |
| Density at real width (not a screen design) | [light](theme/sample-light.png) | [dark](theme/sample-dark.png) |

Token values are in [tokens.md](tokens.md) and the component map in
[components.md](components.md). `design/render-theme.sh` renders the sheets again without
opening a window.

### Choices worth a look

- **Accent.** Blue is the default. Amber is not advised: in Dark it is almost the same
  colour as the warning state.
- **Switch knob.** Dark grey on a grey track when off (Light). A white knob is more usual
  but did not reach 3:1.
- **Edges.** Fields, checkboxes, radios and switches have a visible grey edge for 3:1.
  Dividers and card edges stay faint.

### Not checked

- Only still renders: no live window, so hover, focus movement, motion and reduced motion
  are untested.
- Linux only. macOS and Windows chrome and text rendering are unseen.
- Contrast is tested on token pairs, not on the rendered pixels. Accessibility golden
  tests come with the screens.

## 2026-12-21 · Round 1: principles and wireframes (approved)

### Proposed: choices that add to or differ from the plan

| # | Proposal | Why | Where |
|---|---|---|---|
| P1 | Quick capture is a panel on Wayland layer-shell, a small native window elsewhere. The plan says "window". | A Wayland app can't place or float its own window, so a tiling compositor would tile it. The overlay took keys and typing in the 0A spike. | CAP |
| P2 | The check-in countdown stops at the first keystroke. | A prompt must not vanish mid-sentence. | CHK-02 |
| P3 | Capture closes 600 ms after saving; Mod+Enter stays open; Esc keeps the draft. | Fast for one entry, still usable for several. | CAP-05, CAP-07 |
| P4 | Skip, Esc and timeout on the wrap-up card still write the wrap-up. **Not now** is in a menu. | The prompt asks for extra input, not for permission. | CHK-07 |
| P5 | Settings apply at once, with a scope badge per section, not per field. | Fewer controls and less noise. | SET |
| P6 | **Save as copy** is the default on a save conflict. | It is the only choice that loses nothing. | EDT-06 |
| P7 | The attention badge is larger and top right. macOS uses a full-colour icon while attention is needed. | Template images can't show red. | TRAY-06 |
| P8 | First run is a three-step window in the app that calls `dt init`, for devices where the installer has not. | §12.8.4 lists these screens but not their flow. | RUN |
| P9 | The key map in `DESIGN.md` §7. | The plan names the commands, not the keys. | DESIGN |

### Questions asked

1. Do the wireframes and `DESIGN.md` match how you want to use it? Comment by frame ID.
2. P1: panel for quick capture on Linux, or a normal window with a compositor float rule?
3. Accent colour to try first in the theme: blue, teal or amber?
4. The theme needs Inter, JetBrains Mono (both OFL) and Lucide icons (ISC) added to the
   repository, which means downloading them. Or use system fonts?

### Not verified

- Whether a click (not only the hotkey) can give the overlay the keyboard.
- Input methods (CJK) and compose keys inside a layer-shell panel.
- What native tray menus can show on each OS (disabled header lines, badges).
- Headless renders may not include native title bars; the gallery may have to draw
  stand-ins for the two chrome styles.

### What these screens need from `dt`

For the core phases; not needed for the design gallery, which uses mock data.

- Progress events while `plan`, `wrap` and `update apply` run (CHK-08, UPD-03).
- A cost estimate for regenerating any section, not only for open issues (EDT-04).
- A redaction count in the capture result (CAP-05).
- Cancelling an update before it installs (UPD-03).
