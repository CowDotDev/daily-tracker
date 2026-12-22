# Editor (EDT)

760 × 640 native window, standard density. The buffer is the Markdown. Markers are
hidden except on the line with the cursor. Regions, top to bottom: title bar, toolbar,
banner (only when needed), text, status line.

## EDT-01 · Note

```text
┌─ 2026-03-09.md — Sample ─────────────────────────────────────────────────────────┐
│ B  I  <>  Link  ☐  Code block                                                  ⋯ │
├──────────────────────────────────────────────────────────────────────────────────┤
│ ▸ Properties   daily · 2026-03-09 · #auth #release                               │
│                                                                                  │
│   Monday, Mar 9 2026                                                             │
│                                                                                  │
│   Plan                                                                           │
│   Finish DEMO-142, then release notes.                                           │
│                                                                                  │
│   Todos                                                                          │
│   [x] Review PR #412                                                             │
│   [ ] Write rollback notes for web-shop                                          │
│                                                                                  │
│   Log                                                                            │
│   - 09:40 Reproduced the retry bug #flaky-tests                                  │
│   - 11:05 Paired with **@alex** on the fix▏                                      │
│   - 14:05 Merged the retry wrapper, see Retry wrapper                            │
├──────────────────────────────────────────────────────────────────────────────────┤
│ Daily/2026/2026-03-09.md                                     Ln 16 · Saved 14:06 │
└──────────────────────────────────────────────────────────────────────────────────┘
```

The `11:05` line has the cursor, so its `**` markers show. Properties open to a list; code-owned keys are read-only with a lock, `tags` is
editable. Tags are pills; links show their label; checkboxes are clickable. An empty
note shows the template headings with the cursor under the first user heading.

## EDT-02 · Snippet (code mode)

```text
┌─ Retry wrapper — Sample ─────────────────────────────────────────────────────────┐
│ Language [ python ▾ ]                                                          ⋯ │
├──────────────────────────────────────────────────────────────────────────────────┤
│ ▸ Properties   snippet · payments-api · from clipboard                           │
│                                                                                  │
│   Retry wrapper                                                                  │
│                                                                                  │
│                                                                                  │
└──────────────────────────────────────────────────────────────────────────────────┘
```python
  def retry(fn, attempts=3):
      for i in range(attempts):
          try:
              return fn()
          except TimeoutError:
              if i == attempts - 1:
                  raise▏
  ```
  Notes
---
Snippets/2026/2026-03-09 Retry wrapper.md >> Ln 14 · Not saved
```

Code lines have a full-width background and syntax colours. Fence lines show only when
the cursor is inside the block. Enter and Backspace stay in
the block; Tab indents.

## EDT-03 · Meeting template

```text
┌─ Sprint planning — Sample ───────────────────────────────────────────────────────┐
│ B  I  <>  Link  ☐  Code block                                                  ⋯ │
├──────────────────────────────────────────────────────────────────────────────────┤
│ ▸ Properties   meeting · 2026-03-09 14:00                                        │
│                                                                                  │
│   Sprint planning                                                                │
│                                                                                  │
│   Agenda                                                                         │
│   ▏                                                                              │
│   Notes                                                                          │
│                                                                                  │
│   Decisions                                                                      │
│                                                                                  │
│   Action Items                                                                   │
│   [ ]                                                                            │
├──────────────────────────────────────────────────────────────────────────────────┤
│ Meetings/2026/2026-03-09 Sprint planning.md                          Saved 14:00 │
└──────────────────────────────────────────────────────────────────────────────────┘
```

The cursor starts under Agenda.

## EDT-04 · Generated section

```text
┌─ 2026-03-09.md — Sample ─────────────────────────────────────────────────────────┐
│ B  I  <>  Link  ☐  Code block                                                  ⋯ │
├──────────────────────────────────────────────────────────────────────────────────┤
│   Wrap-Up   [ generated ]                                     [ ↻ Regenerate ▾ ] │
│   Accomplishments                                                                │
│   - Retry wrapper merged (payments-api)                                          │
│   In progress                                                                    │
│   - Release notes for web-shop                                                   │
│                                                                                  │
│   Log                                                                            │
│   - 14:05 Merged the retry wrapper                                               │
├──────────────────────────────────────────────────────────────────────────────────┤
│ Daily/2026/2026-03-09.md                                             Saved 17:04 │
└──────────────────────────────────────────────────────────────────────────────────┘
```

```text
┌──────────────────────────────────────┐
│ With Haiku 5.5              ≈ $0.001 │
│ With Sonnet 5.5              ≈ $0.03 │
└──────────────────────────────────────┘
```

The text stays editable. Editing it shows "Regenerating will replace your changes"
before the menu acts. While running: "o Regenerating…" and the section is read-only.

## EDT-05 · Issue placeholder

```text
┌─ 2026-03-09.md — Sample ─────────────────────────────────────────────────────────┐
│ B  I  <>  Link  ☐  Code block                                                  ⋯ │
├──────────────────────────────────────────────────────────────────────────────────┤
│   Wrap-Up   [ generated ]                                                        │
│ ┌──────────────────────────────────────────────────────────────────────────────┐ │
│ │ (!) Wrap-up needs attention                                                  │ │
│ │ Summary was missing "Accomplishments" after a repair retry (Haiku 5.5).      │ │
│ │ Cost so far: $0.0026.                                                        │ │
│ │ [ Retry ]  [ Retry with Sonnet 5.5 ≈ $0.03 ]  [ Details ]                    │ │
│ └──────────────────────────────────────────────────────────────────────────────┘ │
├──────────────────────────────────────────────────────────────────────────────────┤
│ Daily/2026/2026-03-09.md                                             Saved 17:04 │
└──────────────────────────────────────────────────────────────────────────────────┘
```

## EDT-06 · Conflict on save

```text
┌─ 2026-03-09.md — Sample ─────────────────────────────────────────────────────────┐
│ B  I  <>  Link  ☐  Code block                                                  ⋯ │
├──────────────────────────────────────────────────────────────────────────────────┤
│   Log                                                                            │
│ ┌──────────────────────────────────────────────────────────────────────────────┐ │
│ │ This note changed on disk while you were editing.                            │ │
│ │ Nothing has been written yet.                                                │ │
│ │                                                                              │ │
│ │ [ Save as copy ]   recommended: keeps both                                   │ │
│ │ [ Reload ]         discard my changes                                        │ │
│ │ [ Overwrite ]      discard the changes on disk                               │ │
│ └──────────────────────────────────────────────────────────────────────────────┘ │
├──────────────────────────────────────────────────────────────────────────────────┤
│ Daily/2026/2026-03-09.md                                               Not saved │
└──────────────────────────────────────────────────────────────────────────────────┘
```

A popover anchored to the save state. **Save as copy** has focus. Esc goes back to
editing, still unsaved.

## EDT-07 · Changed on disk

```text
┌─ 2026-03-09.md — Sample ─────────────────────────────────────────────────────────┐
│ B  I  <>  Link  ☐  Code block                                                  ⋯ │
├──────────────────────────────────────────────────────────────────────────────────┤
│ (!) Changed on disk by Obsidian or sync.               [ Keep mine ]  [ Reload ] │
├──────────────────────────────────────────────────────────────────────────────────┤
│   Log                                                                            │
│   - 14:05 Merged the retry wrapper                                               │
├──────────────────────────────────────────────────────────────────────────────────┤
│ Daily/2026/2026-03-09.md                                             Saved 14:06 │
└──────────────────────────────────────────────────────────────────────────────────┘
```

With unsaved edits the button reads **Reload, discard mine**. **Keep mine** leads to
EDT-06 on the next save.

## EDT-08 · Read-only (newer vault)

```text
┌─ 2026-03-09.md — Sample (read-only) ─────────────────────────────────────────────┐
├──────────────────────────────────────────────────────────────────────────────────┤
│ (!) Read-only. Your vault was upgraded on another device.         [ Update now ] │
├──────────────────────────────────────────────────────────────────────────────────┤
│ ▸ Properties   daily · 2026-03-09                                                │
│                                                                                  │
│   Monday, Mar 9 2026                                                             │
│                                                                                  │
│   Log                                                                            │
│   - 14:05 Merged the retry wrapper                                               │
├──────────────────────────────────────────────────────────────────────────────────┤
│ Daily/2026/2026-03-09.md                                               Read-only │
└──────────────────────────────────────────────────────────────────────────────────┘
```

No toolbar. Text can be selected and copied.

## EDT-09 · Tag completion and paste hint

```text
┌─ 2026-03-09.md — Sample ─────────────────────────────────────────────────────────┐
│ B  I  <>  Link  ☐  Code block                                                  ⋯ │
├──────────────────────────────────────────────────────────────────────────────────┤
│   - 15:10 Tuned the cache #per▏                                                  │
│                           | performance |                                        │
│                           | + new tag   |                                        │
│                                                                                  │
│   Looks like code.                                  [ Paste as code block ]  [×] │
├──────────────────────────────────────────────────────────────────────────────────┤
│ Daily/2026/2026-03-09.md                                               Not saved │
└──────────────────────────────────────────────────────────────────────────────────┘
```

A redacted paste reads "1 secret was redacted from what you pasted. [ Undo ]".
