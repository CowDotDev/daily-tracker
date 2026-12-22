# Quick capture (CAP)

560 wide, compact density. A panel on Wayland layer-shell, a small native window
elsewhere. It opens with the text field focused, on the Log tab. Tabs come from the
note-type registry, so more may appear.

## CAP-01 · Log, empty

```text
╭──────────────────────────────────────────────────────────────────────╮
│ Sample                                             Mon 9 Mar · 14:05 │
│ [Log]  Todo  Thought  Meeting  Snippet  Note                         │
├──────────────────────────────────────────────────────────────────────┤
│ ┌──────────────────────────────────────────────────────────────────┐ │
│ │ What did you just do?                                            │ │
│ └──────────────────────────────────────────────────────────────────┘ │
├──────────────────────────────────────────────────────────────────────┤
│ Enter save · Shift+Enter new line · Esc close               [ Save ] │
╰──────────────────────────────────────────────────────────────────────╯
```

**Save** is disabled while the field is empty.

## CAP-02 · Log, typing

```text
╭──────────────────────────────────────────────────────────────────────╮
│ Sample                                             Mon 9 Mar · 14:05 │
│ [Log]  Todo  Thought  Meeting  Snippet  Note                         │
├──────────────────────────────────────────────────────────────────────┤
│ ┌──────────────────────────────────────────────────────────────────┐ │
│ │ Fixed the flaky retry test in payments-api #flaky-tests▏         │ │
│ └──────────────────────────────────────────────────────────────────┘ │
├──────────────────────────────────────────────────────────────────────┤
│ Enter save · Shift+Enter new line · Esc close               [ Save ] │
╰──────────────────────────────────────────────────────────────────────╯
```

`#tags` are drawn as pills, with completion from the vault's vocabulary. The field grows
to 8 lines and then scrolls. Past 5 lines a hint reads "Long entry: will be saved as a
note and linked in Log".

## CAP-03 · Prefix detected

Typing `t: ` selects the Todo tab and removes the prefix from the field.

```text
╭──────────────────────────────────────────────────────────────────────╮
│ Sample                                             Mon 9 Mar · 14:05 │
│ Log  [Todo]  Thought  Meeting  Snippet  Note                         │
├──────────────────────────────────────────────────────────────────────┤
│ ┌──────────────────────────────────────────────────────────────────┐ │
│ │ Write rollback notes for web-shop▏                               │ │
│ └──────────────────────────────────────────────────────────────────┘ │
│ Due  [ none ▾ ]                        from "t:" · Backspace to undo │
├──────────────────────────────────────────────────────────────────────┤
│ Enter save · Esc close                                      [ Save ] │
╰──────────────────────────────────────────────────────────────────────╯
```

`th:` selects Thought, `m:` Meeting, `n:` Note, `s:` Snippet (reading the clipboard).
Backspace at the start of the field goes back to Log and restores the typed prefix.

## CAP-04 · Saving

```text
╭──────────────────────────────────────────────────────────────────────╮
│ Sample                                             Mon 9 Mar · 14:05 │
│ [Log]  Todo  Thought  Meeting  Snippet  Note                         │
├──────────────────────────────────────────────────────────────────────┤
│ ┌──────────────────────────────────────────────────────────────────┐ │
│ │ Fixed the flaky retry test in payments-api #flaky-tests          │ │
│ └──────────────────────────────────────────────────────────────────┘ │
├──────────────────────────────────────────────────────────────────────┤
│ o Saving…                                                   [ Save ] │
╰──────────────────────────────────────────────────────────────────────╯
```

Shown only after 150 ms. The field is read-only and keeps its text.

## CAP-05 · Saved

```text
╭──────────────────────────────────────────────────────────────────────╮
│ Sample                                             Mon 9 Mar · 14:05 │
│ [Log]  Todo  Thought  Meeting  Snippet  Note                         │
├──────────────────────────────────────────────────────────────────────┤
│ ✓ Saved to Log · 14:05                                               │
│ "Fixed the flaky retry test in payments-api #flaky-tests"            │
├──────────────────────────────────────────────────────────────────────┤
│ Mod+Enter would have kept this open                    [ Open note ] │
╰──────────────────────────────────────────────────────────────────────╯
```

The panel closes after 600 ms. With Mod+Enter it stays, the field empties, and the
confirmation shows as a toast. If something was redacted the line reads
"✓ Saved to Log · 14:05 · 1 secret redacted" and the panel stays until Esc.

## CAP-06 · Error

```text
╭──────────────────────────────────────────────────────────────────────╮
│ Sample                                             Mon 9 Mar · 14:05 │
│ [Log]  Todo  Thought  Meeting  Snippet  Note                         │
├──────────────────────────────────────────────────────────────────────┤
│ ┌──────────────────────────────────────────────────────────────────┐ │
│ │ Fixed the flaky retry test in payments-api #flaky-tests          │ │
│ └──────────────────────────────────────────────────────────────────┘ │
│ (!) Couldn't save. Your text is still here.                          │
│ The vault is locked by another dt process.                           │
├──────────────────────────────────────────────────────────────────────┤
│ Esc keeps it as a draft                 [ Copy text ]  [ Try again ] │
╰──────────────────────────────────────────────────────────────────────╯
```

## CAP-07 · Draft restored

```text
╭──────────────────────────────────────────────────────────────────────╮
│ Sample                                             Mon 9 Mar · 15:30 │
│ [Log]  Todo  Thought  Meeting  Snippet  Note                         │
├──────────────────────────────────────────────────────────────────────┤
│ ┌──────────────────────────────────────────────────────────────────┐ │
│ │ Paired with @alex on the checkout▏                               │ │
│ └──────────────────────────────────────────────────────────────────┘ │
│ Draft restored from 14:52                                  [ Clear ] │
├──────────────────────────────────────────────────────────────────────┤
│ Enter save · Esc close                                      [ Save ] │
╰──────────────────────────────────────────────────────────────────────╯
```

## CAP-08 · Vault read-only

```text
╭──────────────────────────────────────────────────────────────────────╮
│ Sample                                             Mon 9 Mar · 14:05 │
│ [Log]  Todo  Thought  Meeting  Snippet  Note                         │
├──────────────────────────────────────────────────────────────────────┤
│ (!) Read-only. Your vault was upgraded on another device.            │
│ Entries are queued here and written after you update.                │
│ ┌──────────────────────────────────────────────────────────────────┐ │
│ │ What did you just do?                                            │ │
│ └──────────────────────────────────────────────────────────────────┘ │
├──────────────────────────────────────────────────────────────────────┤
│ 2 entries queued                           [ Update now ]  [ Queue ] │
╰──────────────────────────────────────────────────────────────────────╯
```

## CAP-09 · Todo and Thought, empty

```text
╭──────────────────────────────────────────────────────────────────────╮
│ Sample                                             Mon 9 Mar · 14:05 │
│ Log  [Todo]  Thought  Meeting  Snippet  Note                         │
├──────────────────────────────────────────────────────────────────────┤
│ ┌──────────────────────────────────────────────────────────────────┐ │
│ │ What needs doing?                                                │ │
│ └──────────────────────────────────────────────────────────────────┘ │
│ Due  [ none ▾ ]                                                      │
├──────────────────────────────────────────────────────────────────────┤
│ Enter save · Esc close                                      [ Save ] │
╰──────────────────────────────────────────────────────────────────────╯
```

```text
╭──────────────────────────────────────────────────────────────────────╮
│ Sample                                             Mon 9 Mar · 14:05 │
│ Log  Todo  [Thought]  Meeting  Snippet  Note                         │
├──────────────────────────────────────────────────────────────────────┤
│ ┌──────────────────────────────────────────────────────────────────┐ │
│ │ What's on your mind?                                             │ │
│ └──────────────────────────────────────────────────────────────────┘ │
├──────────────────────────────────────────────────────────────────────┤
│ Enter save · Shift+Enter new line · Esc close               [ Save ] │
╰──────────────────────────────────────────────────────────────────────╯
```

## CAP-10 · Meeting and Note

```text
╭──────────────────────────────────────────────────────────────────────╮
│ Sample                                             Mon 9 Mar · 14:05 │
│ Log  Todo  Thought  [Meeting]  Snippet  Note                         │
├──────────────────────────────────────────────────────────────────────┤
│ ┌──────────────────────────────────────────────────────────────────┐ │
│ │ Sprint planning▏                                                 │ │
│ └──────────────────────────────────────────────────────────────────┘ │
│ Template: meeting · Agenda, Notes, Decisions, Action Items           │
├──────────────────────────────────────────────────────────────────────┤
│ Enter create and edit · Mod+Shift+E expand                [ Create ] │
╰──────────────────────────────────────────────────────────────────────╯
```

```text
╭──────────────────────────────────────────────────────────────────────╮
│ Sample                                             Mon 9 Mar · 14:05 │
│ Log  Todo  Thought  Meeting  Snippet  [Note]                         │
├──────────────────────────────────────────────────────────────────────┤
│ ┌──────────────────────────────────────────────────────────────────┐ │
│ │ Caching design thoughts▏                                         │ │
│ └──────────────────────────────────────────────────────────────────┘ │
│ Saved to Notes/2026 and linked in today's Log                        │
├──────────────────────────────────────────────────────────────────────┤
│ Enter write it · Esc close                                [ Write… ] │
╰──────────────────────────────────────────────────────────────────────╯
```

Empty titles read "Meeting title" and "Note title". If meetings are set to open in
Obsidian or not at all, the Meeting button reads **Create** and the hint says where it
will open.

## CAP-11 · Snippet, clipboard pre-filled

```text
╭──────────────────────────────────────────────────────────────────────╮
│ Sample                                             Mon 9 Mar · 14:05 │
│ Log  Todo  Thought  Meeting  [Snippet]  Note                         │
├──────────────────────────────────────────────────────────────────────┤
│ ┌──────────────────────────────────────────────────────────────────┐ │
│ │ Retry wrapper▏                                                   │ │
│ └──────────────────────────────────────────────────────────────────┘ │
│ Language [ python ▾ ]       Source [ optional                 ]      │
├──────────────────────────────────────────────────────────────────────┤
│ From clipboard · 12 lines                 [ Replace from clipboard ] │
│   def retry(fn, attempts=3):                                         │
│       for i in range(attempts):                                      │
│           try:                                                       │
│               return fn()                                            │
│   … 8 more lines                                                     │
├──────────────────────────────────────────────────────────────────────┤
│ Enter save · Mod+Shift+E edit code                          [ Save ] │
╰──────────────────────────────────────────────────────────────────────╯
```

With an empty clipboard the preview reads "Clipboard is empty. Copy some code, or expand
to type it." and **Save** is disabled.

## CAP-12 · Snippet, language picker open

```text
╭──────────────────────────────────────────────────────────────────────╮
│ Sample                                             Mon 9 Mar · 14:05 │
│ Log  Todo  Thought  Meeting  [Snippet]  Note                         │
├──────────────────────────────────────────────────────────────────────┤
│ ┌──────────────────────────────────────────────────────────────────┐ │
│ │ Retry wrapper                                                    │ │
│ └──────────────────────────────────────────────────────────────────┘ │
│ Language [ py▏           ]  Source [ optional                 ]      │
│          | python      ✓ |                                           │
│          | pyi           |                                           │
│          | plain text    |                                           │
├──────────────────────────────────────────────────────────────────────┤
│ ↑↓ choose · Enter accept · Esc close list                   [ Save ] │
╰──────────────────────────────────────────────────────────────────────╯
```

## CAP-13 · Expanded into the editor

```text
┌─ New meeting — Sample ───────────────────────────────────────────────────────┐
│ Sprint planning                                                not saved yet │
│ B  I  <>  Link  ☐  Code block                                                │
├──────────────────────────────────────────────────────────────────────────────┤
│ ## Agenda                                                                    │
│ ▏                                                                            │
│ ## Notes                                                                     │
│                                                                              │
│ ## Decisions                                                                 │
│                                                                              │
│ ## Action Items                                                              │
├──────────────────────────────────────────────────────────────────────────────┤
│ Meetings/2026/2026-03-09 Sprint planning.md            [ Discard ]  [ Save ] │
└──────────────────────────────────────────────────────────────────────────────┘
```

The panel becomes a native 760 × 600 window; the tab strip is replaced by the title.
Snippet opens in code mode (EDT-02). Text already typed moves across.

## Every tab × state

The gallery renders each cell. Layout follows CAP-01 to CAP-06; only the words differ.

| Tab | Empty | Typing | Prefix | Saving | Saved | Error |
|---|---|---|---|---|---|---|
| Log | What did you just do? | the text | none (default) | Saving… | Saved to Log · 14:05 | Couldn't save. |
| Todo | What needs doing? | text, Due | `t:` | Saving… | Saved to Todos · 14:05 | Couldn't save. |
| Thought | What's on your mind? | the text | `th:` | Saving… | Saved to Thoughts · 14:05 | Couldn't save. |
| Meeting | Meeting title | the title | `m:` | Creating… | Created Sprint planning · 14:05 | Couldn't create. |
| Snippet | title, clipboard preview | title, language | `s:` | Saving… | Saved snippet, linked in Log | Couldn't save. |
| Note | Note title | the title | `n:` | Creating… | Saved note, linked in Log | Couldn't save. |

Every error adds "Your text is still here." and the reason on a second line.
