---
type: daily-tracker-note-types
---
# Note types

The kinds of note daily-tracker writes. To add one, add an entry here and put its
template in `templates/`. Folders are relative to the vault root.

```yaml daily-tracker
note_types:
  daily:
    folder: "Daily/{yyyy}"
    filename: "{date}"
    template: daily.md
    sections: [Morning Briefing, Standup, Plan, Todos, Log, Thoughts, Meetings, Agent Chat Summary, Wrap-Up, Tags, Cost]
    generated_sections: [Morning Briefing, Standup, Agent Chat Summary, Wrap-Up, Tags, Cost]
  meeting:
    folder: "Meetings/{yyyy}"
    filename: "{date} {title}"
    template: meeting.md
    prefix: "m:"
    link_from: {note: daily, section: Meetings, format: "- {time} {link}"}
  snippet:
    folder: "Snippets/{yyyy}"
    filename: "{date} {title}"
    template: snippet.md
    prefix: "s:"
    body: code
    clipboard: true
    link_from: {note: daily, section: Log, format: "- {time} snippet: {link} ({lang})"}
  note:
    folder: "Notes/{yyyy}"
    filename: "{date} {title}"
    template: note.md
    prefix: "n:"
    link_from: {note: daily, section: Log, format: "- {time} note: {link}"}
  weekly:
    folder: "Weekly/{yyyy}"
    filename: "{iso_week}"
    template: weekly.md
    generated_sections: [Highlights, Accomplishments, Meetings, Open Todos, Agent Work, Tags, Cost, Brag Bullets]
entry_kinds:
  log: {note: daily, section: Log, format: "- {time} {text}", prefix: null, default: true}
  todo: {note: daily, section: Todos, format: "- [ ] {text}", prefix: "t:"}
  thought: {note: daily, section: Thoughts, format: "- {time} {text}", prefix: "th:"}
```
