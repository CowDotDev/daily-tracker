# Check-in overlay (CHK)

380 wide, compact density, bottom right. It appears **without taking focus**: keys go to
it only after the global hotkey (or a click, still to be verified). `(72)` stands for
the `ProgressCircle` countdown with seconds left.

## CHK-01 · Check-in, waiting

```text
╭──────────────────────────────────────────────────╮
│ Check-in · Sample                          (118) │
├──────────────────────────────────────────────────┤
│ What have you been working on?                   │
│ ┌──────────────────────────────────────────────┐ │
│ │ Type here…                                   │ │
│ └──────────────────────────────────────────────┘ │
├──────────────────────────────────────────────────┤
│ Ctrl+Alt+N to type            [ Skip ]  [ Save ] │
╰──────────────────────────────────────────────────╯
```

## CHK-02 · Check-in, typing

```text
╭──────────────────────────────────────────────────╮
│ Check-in · Sample                         paused │
├──────────────────────────────────────────────────┤
│ What have you been working on?                   │
│ ┌──────────────────────────────────────────────┐ │
│ │ Reviewing PR #412▏                           │ │
│ └──────────────────────────────────────────────┘ │
├──────────────────────────────────────────────────┤
│ Enter save · Esc skip         [ Skip ]  [ Save ] │
╰──────────────────────────────────────────────────╯
```

The countdown stops at the first keystroke. A different border shows the card has the
keys. Prefixes work here too.

## CHK-03 · Countdown near the end

```text
╭──────────────────────────────────────────────────╮
│ Check-in · Sample                            (9) │
├──────────────────────────────────────────────────┤
│ What have you been working on?                   │
│ ┌──────────────────────────────────────────────┐ │
│ │ Type here…                                   │ │
│ └──────────────────────────────────────────────┘ │
├──────────────────────────────────────────────────┤
│ Closes in 9 s                 [ Skip ]  [ Save ] │
╰──────────────────────────────────────────────────╯
```

Under 10 seconds the circle turns to the warning colour and the footer says so. When it
reaches 0 the card leaves; nothing is logged and no reminder follows. (The wrap-up
card differs: see CHK-07.)

## CHK-04 · Saved

```text
╭──────────────────────────────────────────────────╮
│ ✓ Saved to Log · 15:02                           │
╰──────────────────────────────────────────────────╯
```

A small toast in the same corner for 2 s. Save failures keep the card open, with the
message of CAP-06 above the footer.

## CHK-05 · Plan, briefing being written

```text
╭──────────────────────────────────────────────────╮
│ Plan · Mon 9 Mar                           (112) │
├──────────────────────────────────────────────────┤
│ What's the plan today?                           │
│ ┌──────────────────────────────────────────────┐ │
│ │ Finish DEMO-142; review PR #412▏             │ │
│ └──────────────────────────────────────────────┘ │
│ Separate items with ; to make them todos.        │
├──────────────────────────────────────────────────┤
│ o Writing your briefing…      [ Skip ]  [ Save ] │
╰──────────────────────────────────────────────────╯
```

## CHK-06 · Plan, briefing ready

```text
╭──────────────────────────────────────────────────╮
│ Plan · Mon 9 Mar                            (87) │
├──────────────────────────────────────────────────┤
│ ✓ Briefing and standup are ready        [ Open ] │
├──────────────────────────────────────────────────┤
│ Yesterday  Retry wrapper merged                  │
│ Today      DEMO-142, release notes               │
│ Blockers   none                                  │
├──────────────────────────────────────────────────┤
│ What's the plan today?                           │
│ ┌──────────────────────────────────────────────┐ │
│ │ Type here…                                   │ │
│ └──────────────────────────────────────────────┘ │
├──────────────────────────────────────────────────┤
│ Ctrl+Alt+N to type            [ Skip ]  [ Save ] │
╰──────────────────────────────────────────────────╯
```

Three short standup lines, clipped with "…". **Open** shows today's note.

## CHK-07 · Wrap-up, asking

```text
╭──────────────────────────────────────────────────╮
│ Wrap-up · Mon 9 Mar                     ⋯  (120) │
├──────────────────────────────────────────────────┤
│ Anything else from today?                        │
│ ┌──────────────────────────────────────────────┐ │
│ │ Type here…                                   │ │
│ └──────────────────────────────────────────────┘ │
├──────────────────────────────────────────────────┤
│ [ Skip ]                    [ Save and wrap up ] │
╰──────────────────────────────────────────────────╯
```

**Skip**, **Esc** and the countdown running out all still write the wrap-up, without an
extra entry. To not wrap up at all, choose **Not now** in the overflow menu (`⋯`).

## CHK-08 · Wrap-up, being written

```text
╭──────────────────────────────────────────────────╮
│ Wrap-up · Mon 9 Mar                              │
├──────────────────────────────────────────────────┤
│ ✓ Agent sessions summarised (4)                  │
│ o Writing the wrap-up…                           │
│   Cost                                           │
├──────────────────────────────────────────────────┤
│ You can close this; it carries on.     [ Close ] │
╰──────────────────────────────────────────────────╯
```

## CHK-09 · Wrap-up saved

```text
╭──────────────────────────────────────────────────╮
│ Wrap-up · Mon 9 Mar                              │
├──────────────────────────────────────────────────┤
│ ✓ Wrap-up saved                                  │
│ 4 sessions · 7 entries · $0.0026                 │
├──────────────────────────────────────────────────┤
│                         [ Close ]  [ Open note ] │
╰──────────────────────────────────────────────────╯
```

Leaves by itself after 10 s. A source that could not be read adds
"Codex logs couldn't be read".

## CHK-10 · Generating failed

```text
╭──────────────────────────────────────────────────╮
│ Wrap-up · Mon 9 Mar                              │
├──────────────────────────────────────────────────┤
│ (!) Wrap-up needs attention                      │
│ Summary was missing "Accomplishments".           │
│ Your entries are saved.                          │
├──────────────────────────────────────────────────┤
│                              [ Close ]  [ Show ] │
╰──────────────────────────────────────────────────╯
```

**Show** opens ISS-01. A temporary failure instead reads "Couldn't reach Copilot. Trying
again by itself." with only **Close**.

## CHK-11 · Notifications (drawn by the OS)

| When | Title | Body |
|---|---|---|
| Briefing ready, card closed | Briefing ready | Sample · Mon 9 Mar |
| Wrap-up saved, card closed | Wrap-up saved | 4 sessions · 7 entries |
| Flow failed | Wrap-up needs attention | Open to retry. |
| Overlay unavailable | What have you been working on? | Open to answer. |

Titles never include note text.
