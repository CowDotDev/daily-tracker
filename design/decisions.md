# Design decisions and feedback

Newest first. "Proposed" means drawn but not yet approved.

## 2026-12-23 · Phase 13: the gallery draws the real editor (design-v2)

As approved on 2026-12-23, the gallery's EDT frames are now the app's own editor window
with made-up notes. The new renders of EDT-01 to EDT-07 and EDT-09 are byte for byte the
pictures Phase 12 kept in `app/tests/snapshots/editor/`; EDT-08 did not change. The
accessibility goldens of EDT-01 to EDT-09 were re-blessed. Only the `elements` picture is
still kept beside the tests, as it is not a frame of the design.

**CAP-13 is dropped** (approved by the owner on 2026-12-23: "We can drop CAP-13"). It drew
a draft window with **not saved yet**, **Discard** and a title field, which the app never
shows: expanding a meeting, note or snippet makes the note and opens it in the editor, as
EDT-02 and EDT-03 draw it. The set is now 99 frames.

**Approved by the owner on 2026-12-23** ("Approve it"): the **Note** tab's footer reads
**Enter write it · Mod+Shift+E expand**, in place of **Enter write it · Esc close**, so it
names the shortcut as Meeting and Snippet do. CAP-10B, CAP-NOTE-EMPTY and CAP-NOTE-PREFIX
are re-rendered, with their accessibility goldens. Esc still closes.

## 2026-12-22 · Phase 12: the editor (approved)

The app now draws EDT-01 to EDT-09. No approved render, gallery frame or accessibility
golden changed: the gallery still shows its mock-up, and the real editor's renders are kept
in `app/tests/snapshots/editor/`. They are close to the approved frames but not identical.
The owner approved E1 to E12, and switching the gallery to the real editor, on 2026-12-23.
The gallery was switched in Phase 13 (above). Where the editor differs:

| # | As built | Why |
|---|---|---|
| E1 | Frontmatter is not part of the text: it is the **Properties** line above it. A block with no closing `---` stays in the text. | §11: a Properties header. |
| E2 | Code blocks are a line fill behind ordinary lines, not Rune's `Block::Code` ([0A]). | The text stays one plain Markdown buffer. |
| E3 | A quote's or callout's bar stands in the margin. | Wrapped lines ran into it otherwise. |
| E4 | EDT-05: a failed step is drawn as its Markdown callout (title, reason, buttons), with no icon or border, and longer text than the mock. Its heading has no **Regenerate** while it has **Retry**. | One block, one way to run it again. |
| E5 | While a section is being written or retried, the whole note is read-only, not only the section. | One text field has one read-only state. |
| E6 | **Regenerating will replace your changes** is asked only for changes made in this window since the note was opened or saved. | `dt` does not track edits to a section. |
| E7 | Computed sections (todos, costs, tags) have the badge and no **Regenerate**. | No model writes them. |
| E8 | Choosing a snippet's language also changes its code fence. | So the colours follow. |
| E9 | Tab indents with a tab outside code. | Obsidian's default. |
| E10 | **Ln N** counts lines of the file, frontmatter included, and is always shown. | It matches other editors. |
| E11 | Switching notes with unsaved text keeps it as a draft, without asking. | Nothing is lost or written. |
| E12 | Where there is no display, `dt` opens your own editor, and it starts the app only for the vault the app is on. | A second vault's note would not be found. |

The watcher is `rune-fs-watch`, not the `notify` crate the plan names (see
`docs/findings.md`).

## 2026-12-22 · Phase 10: the weekly rollup (approved)

No screen is drawn for the rollup, and no approved render changed. The owner approved K1 to
K4 on 2026-12-22 and asked for missed weeks to be pointed out, with a button to write them
(K5 to K7), approved on 2026-12-23. What the app does:

| # | As built | Why |
|---|---|---|
| K1 | **Regenerate ▸ Weekly** writes the newest rollup again: this week's if it has one, else last week's, else this week's. | On a Monday, the one you have been reading is last week's. |
| K2 | A rollup says "Weekly rollup written · vault · 2026-W52" in a notification; clicking opens it. After a card's wrap-up this is a second thing said. With no card up it replaces "Wrap-up saved". | Not drawn. |
| K3 | The card shows the wrap-up being written until the rollup is written too. It has no step of its own. | CHK-08 draws the wrap-up's steps only. |
| K4 | The greyed **Weekly** of W5 is now live, in the tray and the no-tray window. | Phase 10. |
| K5 | A week that ended with no rollup is listed under **Needs attention** (red dot, one notification): "Weekly rollup missed · week of Mon 2 Mar". Clicking it opens the issue panel's window with **Write rollup** and **Dismiss**, and nothing is spent before the press. | Asked for by the owner; not drawn. |
| K6 | Only weeks with notes of yours, from after the vault was set up, and at most four back. One whose rollup was only written before the week ended is listed too. | An empty week has nothing to write, and old notes would all be listed at once. |
| K7 | **Dismiss** holds on every device and writes no note. | |

## 2026-12-22 · Phase 9: the wrap-up, the Issue panel and Settings › Tags (approved)

The app now draws CHK-07 to CHK-10 and ISS-01 to ISS-08 itself, and all renders match the
approved ones. The accessibility goldens of those frames, TRAY-05 and SET-09 were
re-blessed: their buttons now do something. Where the screens and wireframes don't say, or
the app differs (the owner approved W1 to W10 on 2026-12-23):

| # | As built | Why |
|---|---|---|
| W1 | **Save and wrap up** and **Skip** (or Esc) both write the wrap-up when `flows.auto_wrapup` is on, or when you asked from the menu. When the countdown runs out it is written only by the device `dt due` gives the flow to. | A device you walked away from should not write over the one you are on. |
| W2 | **Not now** holds for this device only. Another device can still write the day. On a card opened from the menu it only closes the card. | There is nowhere synced to record it. |
| W3 | A wrap-up that finishes with no card up says "Wrap-up saved · N sessions · M entries" in a notification. | Not drawn. |
| W4 | Each issue is notified once, however it failed; clicking opens the Issue panel. This replaces M2's "Briefing needs attention: Open today's note". | Two notices for one failure. |
| W5 | **Regenerate** has Briefing and Standup (both write the morning plan again), Agent Chat Summary, Wrap-Up and a greyed Weekly. | One call writes briefing and standup. Weekly is Phase 10. |
| W6 | **Always use …** saves the model and does not retry by itself. After it the panel has **Retry** alone, on that model, and a line saying so: no **Retry with Sonnet 5.5** (the owner, 2026-12-22). | Choosing a model should not spend anything. |
| W7 | With details open the panel's footer holds only the retry buttons, as ISS-02 is drawn. | |
| W8 | The no-tray window's **Regenerate** is a small menu, and its **Needs attention** row opens the first issue. | Not drawn. |
| W9 | Settings › Tags: **Alias…** turns the row into "means [your tags] Cancel". **Rebuild tag indexes** says how many days changed. With nothing suggested it says so. | Not drawn. |
| W10 | The editor's regenerate and retry controls are not built. | There is no editor until Phase 12. |

The owner asked on 2026-12-22 for two changes, both made:

- **Always use …** on ISS-01 is an outlined button like **Retry with Sonnet 5.5**, not
  text alone. `screens/iss-01` is re-rendered.
- A tag is what Obsidian reads as one, so it has no dots. A typed `#release/1.4.2` is the
  tag `release/1`, as in Obsidian; a tag that a rule or the model makes is
  `release/1-4-2`.

A1 below is built. A6 no longer applies to **Wrap up** or **Regenerate**.

## 2026-12-22 · Phase 7: the morning card and what it does (approved)

The owner approved M1 to M9 on 2026-12-22. CHK-06 is now drawn by the app's own card, with the plan field live rather than read-only,
so its accessibility golden was re-blessed, as was TRAY-05's (**Plan my day** now does
something). The renders are unchanged. These are not drawn, or not said by the wireframes:

| # | As built | Why |
|---|---|---|
| M1 | A failed briefing shows **Briefing needs attention** with **Open** (the note) and a line saying why; one that cannot be written now is that line alone. | CHK-10 is drawn for the wrap-up only, and the Issue panel is Phase 9. |
| M2 | With no card open, a notification says "Briefing ready" or "Briefing needs attention"; clicking it opens the note. "Couldn't write the briefing" only when you asked. | Not drawn. |
| M3 | The card's countdown starts again when the briefing arrives. | So there is time to read it. |
| M4 | After an answer: "Saved to Plan · N todos", or "Queued until you update". | Not said. |
| M5 | **Plan my day** (tray and fallback window) opens the card with the keyboard and writes the briefing again. | The wireframe does not say. |
| M6 | A long standup line is cut with "…". | The card is one line each. |
| M7 | No plan card on a day whose `## Plan` already has something, or once the fallback job has written the briefing. | It was answered, or is written. |
| M8 | Answering the card does not set `plan_done`; only the briefing does. | So an answer does not stop the briefing. |
| M9 | A `#followup` or `#remind` line is listed for 14 days, until it is ticked or struck through. With nothing at all to summarise, no call is made. | The plan does not say how one is resolved. |

This builds A2 below, and S4 is now true of wrap-ups only.

Added the same day at the owner's request: with **Close prompt after** at 0 the card now stays
until it is answered or skipped (it used to close after 5 s). It has no countdown ring, and
no "paused" or "Closes in" words. That look is not drawn.

## 2026-12-22 · Phase 6: what the AI tab does beyond the screens (approved)

SET-05 to 07 are now drawn by the window's own code, and the renders are unchanged. Their
accessibility goldens were re-blessed (the controls now do something). These states are not
drawn (the owner approved C1 to C4 on 2026-12-23):

| # | As built |
|---|---|
| C1 | Before the first test, "Signed in" and the model read "not checked", with **Test**. Opening the window never makes a paid call. |
| C2 | With no Copilot: "Not installed", the install command for this system with **Copy**, and **Test again**. |
| C3 | While testing, **Test** is a spinner. After it, "Answered in 2.1 s · $0.0003", or the failure in a line of its own. |
| C4 | The daily cap is typed with or without "$". |

## 2026-12-22 · Phase 4.5: where updates differ from the plan and screens (approved)

The owner approved U1 to U9 on 2026-12-22. The design renders are unchanged; the accessibility
goldens for `cap-08`, `set-11`, `set-12` and `upd-*` were re-blessed (buttons that now do
something, scrolling release notes).

| # | As built | Why |
|---|---|---|
| U1 | Each version has its own `uv` tool environment and `dt` is a stable link to it, not one `uv tool install --force`. A release also ships `constraints.txt`. | The plan's "side by side" and offline rollback. |
| U2 | The updater itself quits and starts the app (not an IPC `restart`). | A restarted app would run the old version's file. |
| U3 | After a rollback the bad version is skipped. | Install automatically would otherwise loop. |
| U4 | Developer mode puts the old commit back with `git reset --keep`. | It stays on the branch. |
| U5 | A checkout is never updated on its own, whatever the mode says. | It is a working copy, and SET-12 shows no mode. |
| U6 | No tag trigger for releases: `main` pushes and the Run workflow button only. | The attestation check pins `refs/heads/main`. |
| U7 | The tray shows **Reload from checkout** alone when there are no new commits, **Updating…** during an update, and greys **Update** when the checkout blocks it. After a checkout update it reads "Updated to main at 1a2b3c4". | Not drawn. |
| U8 | The update window opens by itself only after an update you asked for; an automatic one sends a notification, and clicking it opens the window. "Update required" is a notification and tray line. | Do not take focus unasked. |
| U9 | Settings shows "from releases" or "from checkout" after the version, why rollback is not possible, and why a checkout cannot update. A mismatch reads "The app and dt don't match." | Not drawn. |

## 2026-12-21 · Phase 5: where the settings window differs from the screens (approved)

The owner approved S1 to S14 on 2026-12-21, then tried the window on their desktop
the same day: "feels good". The screens are unchanged, and SET-01 to 04, 09 to 11 and 13 are now drawn by the window's
own code. The gallery switches on the parts that are not built (holiday names, tag
suggestions, the update check and rollback), so the render check does not catch S1 to S6.
AI, Agents and checkout mode (SET-05 to 08, 12) are still drawn by the gallery alone.

| # | In the app | Why |
|---|---|---|
| S1 | Updates shows the version, "Updates are not built yet." and a disabled **Check now**. Channel and Tell me / Install automatically are saved, but nothing reads them yet (the owner chose on 2026-12-21 to keep them editable). No rollback. | The updater (§16) is not built. |
| S2 | No checkout mode (SET-12). | Same. |
| S3 | AI and Agents say "Not configured". | Phases 6 and 8. |
| S4 | Flows says the briefings and wrap-ups are not built yet; the switches are saved. | Phases 7 and 9. |
| S5 | Tags has no suggestions, and **Rebuild tag indexes** is disabled. | Neither is built. |
| S6 | Extra holidays are dates only, with no name (SET-03 shows "Company day"). | The setting is a list of dates. |
| S7 | **Show setup** shows the compositor line under the field, with **Copy**. | RUN-05 is part of first run, which is not built. |
| S8 | **Check-ins here** off stores off for this device; on removes that, so the device follows the vault again. It cannot turn check-ins on here when the vault has them off. | The wireframe does not say. |
| S9 | While paused, the Pause row shows until when, and **Resume**. | Not drawn. |
| S10 | An end at or before the start is refused, so moving both later means setting the end first. | Such a window had no slots at all. |
| S11 | Picking **custom** stores nothing until a time is added. | An empty list means "every N minutes". |
| S12 | No control for `me.handles`, `capture.*`, `tags.repos`, `tags.patterns`, `tags.keywords`, `llm.*`, `copilot.path`, `harness.*`, `updates.source`, `updates.repo` or `updates.require_attestation`. Use `dt settings`. | No frame draws them; several belong to later phases. |
| S13 | Enter presses buttons and opens lists, as Space does. In quick capture Enter saves. | A window with nothing to save. |
| S14 | The window asks a tiling desktop to float it, and its rows narrow if it is tiled. | Not said. |

## 2026-12-22 · Where Settings › Updates differs from SET-11 (approved)

Found by the owner on the first real update: nothing on the tab installed the version it
said was available, and an automatic install showed only a greyed **Check now**. SET-11
draws neither state. The owner approved U1 to U3 on 2026-12-22.

| # | In the app | Why |
|---|---|---|
| U1 | With a version on offer, **Update now** stands beside **Check now**, also for one skipped or put off. An update that upgrades the vault opens the UPD-02 window first. | The frame shows only an up-to-date device. |
| U2 | In auto mode with an offer waiting, a line says it installs by itself outside check-in hours, or once you're away. | Otherwise "Install automatically" looks as if it did nothing. |
| U3 | While an update runs, the check line becomes what it is doing ("Installing 0.5.0: downloading, 8 of 19 MB") with **Show progress**, which opens the UPD-03 window. | Not drawn. |

## 2026-12-22 · Phase 8: where Settings › Agents differs from SET-08 (approved)

The owner approved G1 to G5 on 2026-12-22, asking for G2 to work for every agent first;
it now does, as below.

The app now draws the tab itself. SET-08 in `screens/` is still the gallery's mock, so the
render check does not compare the two: the gallery draws with its own state type, which the
table cannot be built from. Rendered by hand with SET-08's sample, the tab matched it apart
from G1.

| # | In the app | Why |
|---|---|---|
| G1 | **Exclude** has an **Add** button under its list, and says "none" when it is empty. **Include** lists its folders the same way once it has some. | SET-08 draws no way to add an excluded folder. |
| G2 | Every row has **Set path**, beside **Test** where the agent was found. It opens a field under the table ("Path for Gemini CLI") that says Enter saves, Esc cancels, and empty means the usual place. | The field is not drawn, and the wireframe offers a path only for an agent that was not found, so a wrong one could only be fixed with `dt`. |
| G3 | A format check that fails shows its warning in the **Path** column. | The wireframe says "in the row". |
| G4 | **Test** shows "Testing …" while `dt` reads, how many sessions were left out as private or filtered, and, in place of the list, why the logs cannot be read. | Not drawn. |
| G5 | S3 and S12 no longer apply to Agents and `harness.*`. | They have controls now. |

## 2026-12-21 · Capture panel: keys and motion (tried on the desktop, approved)

Behaviour the screens cannot show, settled while the owner used the panel.

- Arrow keys move along the type tabs and stay there. A click on a tab goes to the text field.
- Enter saves from the text fields, the tabs and the Due and Language lists. Space opens a
  list.
- A click on empty space leaves the cursor in the field.
- On a tab change the new fields are there at once and the panel eases to its new height,
  at 0.65 of the library's usual speed. Opening a list moves nothing.
- On Wayland the panel's surface keeps one size, so the compositor has no resize to animate.

## 2026-12-21 · Phase 4: where the app differs from the screens (accepted for now)

The screens are unchanged. These are places where the running app cannot yet do what a
frame or wireframe shows, or does something they do not cover. The owner decided on
2026-12-21 that all of them can wait; they stay open until built. The render check does not
catch A1 to A3: the gallery switches on states that the running app never does.

| # | In the app | Why |
|---|---|---|
| A1 | The wrap-up card has **Save**, not **Save and wrap up**, and no ⋯ menu. | Built in Phase 9. |
| A2 | The plan card shows no briefing progress. | The briefing is Phase 7. |
| A3 | CAP-08 (vault read-only) has no **Queue**, **Update now** or queued count, and says to save after updating. | Queueing (§16.8) is not built. |
| A4 | The snippet language is a list to pick from, "plain text" by default. | The design says a box you can also type in. |
| A5 | **Save** looks enabled on an empty panel, and on a snippet with an empty clipboard. The wireframe says disabled. | It matches the render; pressing it does nothing. |
| A6 | Menu and page items for later phases are disabled. | They have nothing to open yet. |
| A7 | A snippet typed into a check-in card is saved as a log line. | A card has one line and no clipboard. |
| A8 | An open check-in card follows a theme change only because the app passes it on. Nothing looks different. | Rune does not redraw a visible overlay. |
| A9 | `#tags` are plain text in quick capture, with no completion (CAP-02). | Not built. |
| A10 | There is no "Long entry" hint past 5 lines (CAP-02). | Not built. |
| A11 | The meeting hint does not say where the note will open when that is Obsidian or nowhere (CAP-10). | Not built. |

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

## 2026-12-23 · Native windows on macOS and Windows (seen on a Mac)

| What | Decision |
|---|---|
| macOS title bar | The system's own title bar, above the content. This replaces "traffic lights over the content" in `DESIGN.md` §11: nothing made room for them, so they covered what was under them. |
| Quick capture window | Where it is a native window, the panel fills it, square and without a shadow, and the window is as tall as the panel. An open list makes it 420 tall. The Wayland overlay is unchanged. |
