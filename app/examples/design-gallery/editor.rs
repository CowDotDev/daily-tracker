//! The editor (EDT): one text field holding the Markdown, with markers hidden and styled.

use std::ops::Range;

use daily_tracker_theme::{editor_text, space, window};
use rune::{El, LineFill, Span, TextEdit, TextHighlight, col, el, row, text, text_input};
use rune_kit::syntax::{Highlighter, SyntaxTheme};
use rune_kit::{Badge, BadgeVariant, Callout, Menu, MenuItem, Popover, Select, SelectAppearance};

use crate::ui::{Press, Ui};

const TEXT_WIDTH: f32 = window::EDITOR.0 - 2.0 * space::XL;

const DAILY: &str = "# Monday, Mar 9 2026

## Plan
Finish DEMO-142, then release notes.

## Todos
- [x] Review PR #412
- [ ] Write rollback notes for web-shop

## Log
- 09:40 Reproduced the retry bug #flaky-tests
- 11:05 Paired with **@alex** on the fix
- 14:05 Merged the retry wrapper, see [[Snippets/2026/retry|Retry wrapper]]
";

const SNIPPET: &str = "# Retry wrapper

```python
def retry(fn, attempts=3):
    for i in range(attempts):
        try:
            return fn()
        except TimeoutError:
            if i == attempts - 1:
                raise
```

## Notes
";

const MEETING: &str = "# Sprint planning
## Agenda

## Notes

## Decisions

## Action Items
- [ ]
";

/// The end of the line that contains `needle`: where this frame's cursor sits.
fn end_of(doc: &str, needle: &str) -> usize {
    let at = doc.find(needle).unwrap_or(0);
    doc[at..].find('\n').map_or(doc.len(), |i| at + i)
}

#[derive(Default)]
struct Styles {
    hidden: Vec<Range<usize>>,
    spans: Vec<Span>,
    replaced: Vec<(Range<usize>, &'static str)>,
    fills: Vec<(Range<usize>, bool)>,
}

/// Live preview: markers are hidden except on the line with the cursor.
fn style(ui: &Ui, doc: &str, caret: Option<usize>) -> Styles {
    let k = &ui.k;
    let mut s = Styles::default();
    let mut start = 0;
    let mut fence: Option<usize> = None;
    for line in doc.split_inclusive('\n') {
        let body = line.trim_end_matches('\n');
        let end = start + body.len();
        let here = caret.is_some_and(|c| (start..=end).contains(&c));
        if let Some(rest) = body.strip_prefix("```") {
            let block_has_caret = |open: usize| caret.is_some_and(|c| c >= open && c <= end);
            match fence.take() {
                None => {
                    fence = Some(start);
                    let _ = rest;
                }
                Some(open) => {
                    let code_start = doc[open..].find('\n').map_or(open, |i| open + i + 1);
                    s.fills.push((code_start..start, true));
                    let highlights = Highlighter::default().highlight(Some("python"), &doc[code_start..start]);
                    s.spans.extend(SyntaxTheme::from_kit(k).spans(&highlights, code_start));
                    s.spans.push(Span::new(code_start, start).mono().size(editor_text::CODE.size));
                    if !block_has_caret(open) {
                        s.hidden.push(open..code_start);
                        s.hidden.push(start..(start + line.len()));
                    }
                }
            }
        } else if fence.is_none() {
            inline(ui, body, start, here, &mut s);
        }
        start += line.len();
    }
    s
}

/// Heading, checkbox and inline markers on one line.
fn inline(ui: &Ui, line: &str, start: usize, here: bool, s: &mut Styles) {
    let k = &ui.k;
    let end = start + line.len();
    let hashes = line.len() - line.trim_start_matches('#').len();
    if hashes > 0 && line[hashes..].starts_with(' ') {
        let size = if hashes == 1 { editor_text::HEADING_1.size } else { editor_text::HEADING_2.size };
        s.spans.push(Span::new(start, end).bold().size(size));
        if !here {
            s.hidden.push(start..start + hashes + 1);
        }
    }
    if line.starts_with("- [x] ") {
        s.replaced.push((start..start + 5, "☑"));
        s.spans.push(Span::new(start + 6, end).color(k.c.text_muted));
    } else if line.starts_with("- [ ]") {
        s.replaced.push((start..start + 5, "☐"));
    } else if line.starts_with("- ") && !here {
        s.replaced.push((start..start + 1, "•"));
    }
    for (open, close) in pairs(line, "**", "**") {
        s.spans.push(Span::new(start + open + 2, start + close).bold());
        if !here {
            s.hidden.push(start + open..start + open + 2);
            s.hidden.push(start + close..start + close + 2);
        }
    }
    for (open, close) in pairs(line, "[[", "]]") {
        let label = line[open..close].find('|').map_or(open + 2, |i| open + i + 1);
        s.spans.push(Span::new(start + label, start + close).color(k.c.text_accent).underline(k.c.text_accent));
        if !here {
            s.hidden.push(start + open..start + label);
            s.hidden.push(start + close..start + close + 2);
        }
    }
    let mut from = 0;
    for word in line.split(' ') {
        let at = start + from;
        let bare = word.trim_matches('*');
        let lead = word.len() - word.trim_start_matches('*').len();
        if bare.starts_with('#') && bare.len() > 1 && !bare.trim_start_matches('#').is_empty() {
            let digits = bare[1..].chars().all(|c| c.is_ascii_digit());
            if !digits {
                s.spans.push(Span::new(at, at + word.len()).color(k.c.text_accent).bg(k.c.layer_02, 2.0));
            }
        } else if bare.starts_with('@') {
            s.spans.push(Span::new(at + lead, at + lead + bare.len()).color(k.c.text_accent));
        }
        from += word.len() + 1;
    }
}

/// Byte offsets of each `open … close` pair in `line`.
fn pairs(line: &str, open: &str, close: &str) -> Vec<(usize, usize)> {
    let mut out = Vec::new();
    let mut from = 0;
    while let Some(a) = line[from..].find(open).map(|i| i + from) {
        let Some(b) = line[a + open.len()..].find(close).map(|i| i + a + open.len()) else { break };
        out.push((a, b));
        from = b + close.len();
    }
    out
}

/// The Markdown drawn as the editor shows it. `caret` is the byte offset of the cursor.
pub fn document(ui: &Ui, source: &str, caret: Option<usize>) -> El {
    let k = &ui.k;
    let edit = TextEdit::new(source);
    let styles = style(ui, source, caret);
    let fills: Vec<LineFill> =
        styles.fills.into_iter().map(|(range, _)| LineFill::new(range.start, range.end).bg(k.c.layer_01)).collect();
    let mut field = text_input(&edit, editor_text::BODY)
        .label("Note")
        .color(k.c.text_base)
        .w(TEXT_WIDTH)
        .spans(styles.spans)
        .conceal(styles.hidden)
        .line_fills(fills);
    for (range, shown) in styles.replaced {
        field = field.replace_range(range, shown);
    }
    if let Some(at) = caret {
        field = field.text_highlights([TextHighlight::caret(at, k.c.bg_accent).caret_width(1.5)]);
    }
    field
}

fn toolbar(ui: &Ui) -> El {
    let button = |label: &str, name: &str| ui.button(label, Press::Ghost).label(name.to_owned());
    let left = row()
        .gap(space::XXS)
        .center_y()
        .child(button("B", "Bold"))
        .child(button("I", "Italic"))
        .child(button("<>", "Inline code"))
        .child(button("Link", "Link"))
        .child(button("☐", "Checkbox"))
        .child(button("Code block", "Code block"));
    ui.split(left, button("⋯", "More"))
}

/// The collapsed properties line.
fn properties(ui: &Ui, summary: &str) -> El {
    row().gap(space::MD).center_y().child(ui.caption("▸ Properties")).child(ui.caption(summary))
}

fn status(ui: &Ui, path: &str, state: &str) -> El {
    row()
        .w_full()
        .px(space::LG)
        .py(space::XS)
        .justify_between()
        .child(text(path.to_owned()).font(ui.k.ty.mono).color(ui.k.c.text_muted))
        .child(ui.caption(state))
}

/// Title bar, toolbar, banner, text and status line, top to bottom.
fn frame(ui: &Ui, title: &str, bar: Option<El>, banner: Option<El>, body: Vec<El>, status: El) -> El {
    let mut page = col().w_full().h_full();
    if let Some(bar) = bar {
        page = page.child(row().w_full().px(space::MD).py(space::XS).child(bar)).child(ui.divider());
    }
    if let Some(banner) = banner {
        page = page.child(row().w_full().px(space::LG).py(space::SM).child(banner)).child(ui.divider());
    }
    page = page
        .child(col().w_full().grow(1.0).clip_rounded(0.0).px(space::XL).py(space::LG).gap(space::MD).children(body))
        .child(ui.divider())
        .child(status);
    ui.window(title, window::EDITOR, page)
}

fn daily_properties(ui: &Ui) -> El {
    properties(ui, "daily · 2026-03-09 · #auth #release")
}

fn generated_heading(ui: &Ui, action: Option<El>) -> El {
    let left = row()
        .gap(space::SM)
        .center_y()
        .child(text("Wrap-Up").font(editor_text::HEADING_2).color(ui.k.c.text_base))
        .child(Badge::new("generated").variant(BadgeVariant::Neutral).build(&ui.k));
    ui.split(left, action.unwrap_or_else(el))
}

pub fn view(ui: &mut Ui, number: u8) -> El {
    let title = "2026-03-09.md — Sample";
    let daily_path = "Daily/2026/2026-03-09.md";
    match number {
        1 => {
            let caret = end_of(DAILY, "- 11:05");
            let body = vec![daily_properties(ui), document(ui, DAILY, Some(caret))];
            frame(ui, title, Some(toolbar(ui)), None, body, status(ui, daily_path, "Ln 11 · Saved 14:06"))
        }
        2 => {
            let language = Select::new("language", &["python"])
                .current(Some("python"))
                .appearance(SelectAppearance::Field)
                .build(&ui.k, &mut ui.layer)
                .label("Language");
            let bar = ui.split(
                row().gap(space::SM).center_y().child(ui.caption("Language")).child(col().w(160.0).child(language)),
                ui.button("⋯", Press::Ghost).label("More"),
            );
            let caret = end_of(SNIPPET, "raise");
            let body =
                vec![properties(ui, "snippet · payments-api · from clipboard"), document(ui, SNIPPET, Some(caret))];
            let path = "Snippets/2026/2026-03-09 Retry wrapper.md";
            frame(ui, "Retry wrapper — Sample", Some(bar), None, body, status(ui, path, "Ln 10 · Not saved"))
        }
        3 => {
            let caret = MEETING.find("## Agenda\n").map(|i| i + "## Agenda\n".len());
            let body = vec![properties(ui, "meeting · 2026-03-09 14:00"), document(ui, MEETING, caret)];
            let path = "Meetings/2026/2026-03-09 Sprint planning.md";
            frame(ui, "Sprint planning — Sample", Some(toolbar(ui)), None, body, status(ui, path, "Saved 14:00"))
        }
        4 => {
            Menu::new("regenerate")
                .label("Regenerate")
                .item(MenuItem::new("With Haiku 5.5").shortcut("≈ $0.001"))
                .item(MenuItem::new("With Sonnet 5.5").shortcut("≈ $0.03"))
                .open(true)
                .at(window::EDITOR.0 - 250.0, 112.0)
                .build(&ui.k, &mut ui.layer);
            let section = "### Accomplishments\n- Retry wrapper merged (payments-api)\n### In progress\n- Release notes for web-shop\n\n## Log\n- 14:05 Merged the retry wrapper\n";
            let body = vec![
                generated_heading(ui, Some(ui.button("↻ Regenerate ▾", Press::Neutral))),
                document(ui, section, None),
            ];
            frame(ui, title, Some(toolbar(ui)), None, body, status(ui, daily_path, "Saved 17:04"))
        }
        5 => {
            let placeholder = Callout::warning()
                .title("Wrap-up needs attention")
                .description(
                    "Summary was missing \"Accomplishments\" after a repair retry (Haiku 5.5). Cost so far: $0.0026.",
                )
                .action(ui.buttons([
                    ui.button("Retry", Press::Primary),
                    ui.button("Retry with Sonnet 5.5 ≈ $0.03", Press::Neutral),
                    ui.button("Details", Press::Ghost),
                ]))
                .build(&ui.k);
            let body = vec![generated_heading(ui, None), placeholder];
            frame(ui, title, Some(toolbar(ui)), None, body, status(ui, daily_path, "Saved 17:04"))
        }
        6 => {
            let choice = |ui: &Ui, button: El, what: &str| {
                row().gap(space::MD).center_y().child(col().w(120.0).child(button)).child(ui.caption(what))
            };
            Popover::new("conflict")
                .title("This note changed on disk while you were editing.")
                .description("Nothing has been written yet.")
                .width(420.0)
                .child(
                    col()
                        .gap(space::SM)
                        .child(choice(ui, ui.focused("Save as copy", Press::Primary), "recommended: keeps both"))
                        .child(choice(ui, ui.button("Reload", Press::Neutral), "discard my changes"))
                        .child(choice(ui, ui.button("Overwrite", Press::Danger), "discard the changes on disk")),
                )
                .open(true)
                .at(window::EDITOR.0 - 230.0, 440.0)
                .build(&ui.k, &mut ui.layer);
            let body = vec![daily_properties(ui), document(ui, DAILY, None)];
            frame(ui, title, Some(toolbar(ui)), None, body, status(ui, daily_path, "Not saved"))
        }
        7 => {
            let banner = ui.split(
                ui.warn("Changed on disk by Obsidian or sync."),
                ui.buttons([ui.button("Keep mine", Press::Neutral), ui.button("Reload", Press::Primary)]),
            );
            let body = vec![daily_properties(ui), document(ui, DAILY, None)];
            frame(ui, title, Some(toolbar(ui)), Some(banner), body, status(ui, daily_path, "Saved 14:06"))
        }
        8 => {
            let banner = ui.split(
                ui.warn("Read-only. Your vault was upgraded on another device."),
                ui.button("Update now", Press::Primary),
            );
            let body = vec![daily_properties(ui), document(ui, DAILY, None)];
            let title = "2026-03-09.md — Sample (read-only)";
            frame(ui, title, None, Some(banner), body, status(ui, daily_path, "Read-only"))
        }
        9 => {
            let doc = "## Log\n- 14:05 Merged the retry wrapper\n- 15:10 Tuned the cache #per\n";
            Menu::new("tags")
                .label("Tags")
                .item(MenuItem::new("performance").selected(true))
                .item(MenuItem::new("+ new tag"))
                .open(true)
                .at(230.0, 190.0)
                .build(&ui.k, &mut ui.layer);
            let hint = ui.split(
                ui.muted("Looks like code."),
                ui.buttons([
                    ui.button("Paste as code block", Press::Neutral),
                    ui.button("×", Press::Ghost).label("Dismiss"),
                ]),
            );
            let body = vec![document(ui, doc, Some(end_of(doc, "- 15:10"))), el().h(90.0), hint];
            frame(ui, title, Some(toolbar(ui)), None, body, status(ui, daily_path, "Not saved"))
        }
        _ => unreachable!("no editor frame {number}"),
    }
}
