# Issue panel (ISS)

480 × 520 native window, standard density. One issue per window. **Retry** is the
default button; anything that costs more shows its estimate on the button's line.

## ISS-01 · Quality

```text
┌─ Needs attention — Sample ─────────────────────────────────┐
│ Wrap-up · Mon 9 Mar                            [ Quality ] │
├────────────────────────────────────────────────────────────┤
│ The summary was missing "Accomplishments", even after one  │
│ repair retry. Your entries are saved.                      │
│                                                            │
│ Attempts   2 (Haiku 5.5)                                   │
│ So far     $0.0026                                         │
│ ▸ Show details                                             │
├────────────────────────────────────────────────────────────┤
│ Sonnet 5.5 costs about $0.03 a retry, Haiku 5.5 $0.001.    │
│ [ Retry with Sonnet 5.5 ]                        [ Retry ] │
│ [ Always use Sonnet for wrap-up… ]                         │
├────────────────────────────────────────────────────────────┤
│ [ Dismiss ]                                  [ Open note ] │
└────────────────────────────────────────────────────────────┘
```

With escalation set to **never**, the two Sonnet buttons and the estimate are absent.

## ISS-02 · Quality, details open

```text
┌─ Needs attention — Sample ─────────────────────────────────┐
│ Wrap-up · Mon 9 Mar                            [ Quality ] │
├────────────────────────────────────────────────────────────┤
│ ▾ Hide details                                             │
│ Failed checks                                              │
│   × "Accomplishments" heading present                      │
│   ✓ "In progress" heading present                          │
│   ✓ Under the word limit                                   │
│ Start of the answer                                        │
│ ┌────────────────────────────────────────────────────────┐ │
│ │ ## In progress                                         │ │
│ │ - DEMO-142 retry handling …                            │ │
│ └────────────────────────────────────────────────────────┘ │
│ These stay on this device.                                 │
├────────────────────────────────────────────────────────────┤
│ [ Retry with Sonnet 5.5 ]                        [ Retry ] │
└────────────────────────────────────────────────────────────┘
```

Details exist only on the device that ran the flow. Elsewhere: "Details are on
Desktop A."

## ISS-03 · Account

```text
┌─ Needs attention — Sample ─────────────────────────────────┐
│ Morning plan · Mon 9 Mar                       [ Account ] │
├────────────────────────────────────────────────────────────┤
│ Copilot is signed out, so the briefing wasn't written.     │
│ Capture still works.                                       │
│                                                            │
│ 1. Open a terminal and run  copilot          [ Copy ]      │
│ 2. Type  /login  and follow the steps.                     │
│ 3. Come back and retry.                                    │
├────────────────────────────────────────────────────────────┤
│ [ Dismiss ]               [ Open sign-in help ]  [ Retry ] │
└────────────────────────────────────────────────────────────┘
```

"No AI credits" and "Haiku 5.5 not on this plan" use the same layout with their own
first line and steps. No escalation buttons.

## ISS-04 · Temporary, still failing after 2 hours

```text
┌─ Needs attention — Sample ─────────────────────────────────┐
│ Agent Chat Summary · Mon 9 Mar               [ Temporary ] │
├────────────────────────────────────────────────────────────┤
│ Couldn't reach Copilot for 2 hours, so retrying stopped.   │
│                                                            │
│ Attempts   7, last at 19:12                                │
│ So far     $0.00                                           │
│ ▸ Show details                                             │
├────────────────────────────────────────────────────────────┤
│ [ Dismiss ]                       [ Open note ]  [ Retry ] │
└────────────────────────────────────────────────────────────┘
```

## ISS-05 · Retrying

```text
┌─ Needs attention — Sample ─────────────────────────────────┐
│ Wrap-up · Mon 9 Mar                            [ Quality ] │
├────────────────────────────────────────────────────────────┤
│ Retrying with Sonnet 5.5…                                  │
│ [==============>                 ]                         │
│ Agent sessions are reused, so they aren't paid for again.  │
├────────────────────────────────────────────────────────────┤
│ You can close this; it carries on.               [ Close ] │
└────────────────────────────────────────────────────────────┘
```

On success the panel closes and a toast reads "Wrap-up saved · $0.031". On failure it
returns to ISS-01 with the new attempt counted.

## ISS-06 · Resolved elsewhere

```text
┌─ Needs attention — Sample ─────────────────────────────────┐
│ Wrap-up · Mon 9 Mar                                        │
├────────────────────────────────────────────────────────────┤
│ ✓ Already resolved on Laptop B.                            │
│ Nothing was run and nothing was spent.                     │
├────────────────────────────────────────────────────────────┤
│                                   [ Open note ]  [ Close ] │
└────────────────────────────────────────────────────────────┘
```

## ISS-07 · Confirm "always use"

```text
┌─ Needs attention — Sample ─────────────────────────────────┐
│ Use Sonnet 5.5 for every wrap-up?                          │
│                                                            │
│ About $0.03 a day instead of $0.001, on every device.      │
│ You can undo this in Settings › AI.                        │
├────────────────────────────────────────────────────────────┤
│                             [ Cancel ]  [ Use Sonnet 5.5 ] │
└────────────────────────────────────────────────────────────┘
```

## ISS-08 · Dismiss

Dismiss acts at once: the warning leaves the note and the section is left empty for you.
A toast reads "Dismissed. The section is yours to write."
