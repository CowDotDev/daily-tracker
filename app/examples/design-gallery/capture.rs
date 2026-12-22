//! Quick capture (CAP).

use daily_tracker_theme::{space, window};
use rune::{El, col, row};
use rune_kit::{Callout, Menu, MenuItem, SegmentedControl, Select, SelectAppearance, Toast};

use crate::ui::{Press, Ui};

const TABS: [&str; 6] = ["Log", "Todo", "Thought", "Meeting", "Snippet", "Note"];
const WIDTH: f32 = window::CAPTURE.0;

#[derive(Clone, Copy, PartialEq)]
pub enum Tab {
    Log,
    Todo,
    Thought,
    Meeting,
    Snippet,
    Note,
}

#[derive(Clone, Copy, PartialEq)]
pub enum Phase {
    Empty,
    Typing,
    Prefix,
    Saving,
    Saved,
    Error,
}

#[derive(Clone, Copy, PartialEq)]
pub enum Extra {
    None,
    Draft,
    ReadOnly,
    Picker,
    /// Saved with Mod+Enter: the panel stays, empty, with a toast.
    KeptOpen,
}

/// The words that differ between tabs (the "every tab × state" table).
struct Words {
    placeholder: &'static str,
    typed: &'static str,
    saved: &'static str,
    failed: &'static str,
    saving: &'static str,
}

fn words(tab: Tab) -> Words {
    let (placeholder, typed, saved, failed, saving) = match tab {
        Tab::Log => (
            "What did you just do?",
            "Fixed the flaky retry test in payments-api #flaky-tests",
            "Saved to Log · 14:05",
            "Couldn't save.",
            "Saving…",
        ),
        Tab::Todo => (
            "What needs doing?",
            "Write rollback notes for web-shop",
            "Saved to Todos · 14:05",
            "Couldn't save.",
            "Saving…",
        ),
        Tab::Thought => (
            "What's on your mind?",
            "The retry wrapper could also cover web-shop",
            "Saved to Thoughts · 14:05",
            "Couldn't save.",
            "Saving…",
        ),
        Tab::Meeting => {
            ("Meeting title", "Sprint planning", "Created Sprint planning · 14:05", "Couldn't create.", "Creating…")
        }
        Tab::Snippet => ("Snippet title", "Retry wrapper", "Saved snippet, linked in Log", "Couldn't save.", "Saving…"),
        Tab::Note => {
            ("Note title", "Caching design thoughts", "Saved note, linked in Log", "Couldn't save.", "Creating…")
        }
    };
    Words { placeholder, typed, saved, failed, saving }
}

const CODE: &str = "def retry(fn, attempts=3):\n    for i in range(attempts):\n        try:\n            return fn()";

fn header(ui: &Ui, time: &str) -> El {
    ui.split(ui.caption("Sample"), ui.caption(format!("Mon 9 Mar · {time}")))
}

fn tabs(ui: &Ui, tab: Tab) -> El {
    SegmentedControl::new(&TABS, Some(tab as usize)).label("Note type").fit().build(&ui.k)
}

/// The fields under the text field that belong to one tab.
fn details(ui: &mut Ui, tab: Tab, phase: Phase, extra: Extra) -> Vec<El> {
    let mut out = Vec::new();
    match tab {
        Tab::Todo => {
            let due = Select::new("due", &["none", "today", "tomorrow"])
                .current(Some("none"))
                .appearance(SelectAppearance::Field)
                .build(&ui.k, &mut ui.layer)
                .label("Due");
            let hint = if phase == Phase::Prefix { "from \"t:\" · Backspace to undo" } else { "" };
            out.push(ui.split(
                row().gap(space::SM).center_y().child(ui.caption("Due")).child(col().w(160.0).child(due)),
                ui.caption(hint),
            ));
        }
        Tab::Meeting if phase == Phase::Typing => {
            out.push(ui.muted("Template: meeting · Agenda, Notes, Decisions, Action Items"));
        }
        Tab::Note if phase == Phase::Typing => out.push(ui.muted("Saved to Notes/2026 and linked in today's Log")),
        Tab::Snippet => {
            let language = if extra == Extra::Picker {
                ui.input("Language", "py", "", 280.0, true).key("language")
            } else {
                Select::new("language", &["python", "rust", "plain text"])
                    .current(Some("python"))
                    .appearance(SelectAppearance::Field)
                    .build(&ui.k, &mut ui.layer)
                    .label("Language")
            };
            let line = |ui: &Ui, label: &str, control: El| {
                row().gap(space::MD).center_y().child(col().w(64.0).child(ui.caption(label))).child(control)
            };
            out.push(line(ui, "Language", col().w(280.0).child(language)));
            out.push(line(ui, "Source", ui.input("Source", "", "optional", 280.0, false)));
            if extra != Extra::Picker {
                out.push(ui.split(
                    ui.caption("From clipboard · 12 lines"),
                    ui.button("Replace from clipboard", Press::Neutral),
                ));
                let preview = col()
                    .w_full()
                    .padding(space::SM)
                    .radius(ui.k.radius.md)
                    .fill(ui.k.c.layer_01)
                    .child(ui.mono(CODE))
                    .child(ui.caption("… 8 more lines"));
                out.push(preview);
            }
        }
        _ => {}
    }
    out
}

fn field(ui: &Ui, tab: Tab, value: &str, focused: bool) -> El {
    let w = words(tab);
    // Titles are one line; entries grow.
    if matches!(tab, Tab::Meeting | Tab::Snippet | Tab::Note) {
        ui.input(w.placeholder, value, w.placeholder, Ui::inner(WIDTH), focused)
    } else {
        ui.area("Entry", value, w.placeholder, Ui::inner(WIDTH), focused)
    }
}

pub fn view(ui: &mut Ui, tab: Tab, phase: Phase, extra: Extra) -> El {
    let w = words(tab);
    let time = if extra == Extra::Draft { "15:30" } else { "14:05" };
    let value = match phase {
        _ if extra == Extra::Draft => "Paired with @alex on the checkout",
        _ if extra == Extra::Picker => "Retry wrapper",
        Phase::Empty => "",
        _ => w.typed,
    };
    let mut body = col().w_full().gap(space::SM);
    if extra != Extra::ReadOnly {
        body = body.child(tabs(ui, tab));
    }

    let esc_hint = match (tab, phase) {
        (Tab::Meeting, _) => format!("{} create and edit · {} expand", ui.keys("Enter"), ui.keys("Mod+Shift+E")),
        (Tab::Note, _) => format!("{} write it · Esc close", ui.keys("Enter")),
        (Tab::Snippet, _) => format!("{} save · {} edit code", ui.keys("Enter"), ui.keys("Mod+Shift+E")),
        (Tab::Todo, _) => format!("{} save · Esc close", ui.keys("Enter")),
        _ => format!("{} save · {} new line · Esc close", ui.keys("Enter"), ui.keys("Shift+Enter")),
    };
    let action = match tab {
        Tab::Meeting => "Create",
        Tab::Note => "Write…",
        _ => "Save",
    };

    let footer = match phase {
        Phase::Saved => {
            body = body.child(ui.ok(w.saved));
            if tab == Tab::Log {
                body = body.child(ui.muted(format!("\"{}\"", w.typed)));
            }
            ui.split(
                ui.caption(format!("{} would have kept this open", ui.keys("Mod+Enter"))),
                ui.button("Open note", Press::Neutral),
            )
        }
        Phase::Saving => {
            body = body.child(field(ui, tab, value, false));
            ui.split(ui.busy(w.saving), ui.disabled(action, Press::Primary))
        }
        Phase::Error => {
            body = body.child(field(ui, tab, value, false)).child(
                Callout::danger()
                    .title(format!("{} Your text is still here.", w.failed))
                    .description("The vault is locked by another dt process.")
                    .build(&ui.k),
            );
            ui.split(
                ui.caption("Esc keeps it as a draft"),
                ui.buttons([ui.button("Copy text", Press::Neutral), ui.button("Try again", Press::Primary)]),
            )
        }
        _ if extra == Extra::ReadOnly => {
            body = body
                .child(tabs(ui, tab))
                .child(
                    Callout::warning()
                        .title("Read-only. Your vault was upgraded on another device.")
                        .description("Entries are queued here and written after you update.")
                        .build(&ui.k),
                )
                .child(field(ui, tab, "", true));
            ui.split(
                ui.caption("2 entries queued"),
                ui.buttons([ui.button("Update now", Press::Neutral), ui.button("Queue", Press::Primary)]),
            )
        }
        _ => {
            body = body.child(field(ui, tab, value, extra != Extra::Picker));
            for part in details(ui, tab, phase, extra) {
                body = body.child(part);
            }
            if extra == Extra::Draft {
                body = body.child(ui.split(ui.muted("Draft restored from 14:52"), ui.button("Clear", Press::Ghost)));
            }
            let hint = if extra == Extra::Picker {
                format!("↑↓ choose · {} accept · Esc close list", ui.keys("Enter"))
            } else {
                esc_hint
            };
            ui.split(ui.caption(hint), ui.button(action, Press::Primary))
        }
    };

    if extra == Extra::Picker {
        Menu::new("languages")
            .label("Languages")
            .item(MenuItem::new("python").checked(true))
            .item(MenuItem::new("pyi"))
            .item(MenuItem::new("plain text"))
            .open(true)
            .at(122.0, 190.0)
            .build(&ui.k, &mut ui.layer);
    }

    let panel = ui.panel(WIDTH, Some(header(ui, time)), body, Some(footer));
    let mut shot = col().gap(space::MD).child(panel);
    if extra == Extra::KeptOpen {
        shot = shot.child(Toast::new("saved", w.saved).build(&ui.k));
    }
    // The picker is a popup over the panel; leave room for it under the fields.
    if extra == Extra::Picker {
        shot = shot.child(rune::el().h(60.0));
    }
    ui.shot(shot)
}

/// CAP-13: the panel expanded into a native window.
pub fn expanded(ui: &mut Ui) -> El {
    let toolbar = row()
        .gap(space::XS)
        .px(space::MD)
        .py(space::XS)
        .children(["B", "I", "<>", "Link", "Code block"].map(|b| ui.button(b, Press::Ghost)));
    let title =
        ui.split(ui.input("Title", "Sprint planning", "Meeting title", 420.0, false), ui.caption("not saved yet"));
    let doc = "## Agenda

## Notes

## Decisions

## Action Items
";
    let area = col().px(space::XL).py(space::LG).child(crate::editor::document(ui, doc, Some(10)));
    let body = col().w_full().grow(1.0).child(title).child(toolbar).child(ui.divider()).child(area);
    let footer = ui.split(
        ui.mono("Meetings/2026/2026-03-09 Sprint planning.md"),
        ui.buttons([ui.button("Discard", Press::Neutral), ui.button("Save", Press::Primary)]),
    );
    let page = ui.page(None, body, Some(footer));
    ui.window("New meeting — Sample", (760.0, 600.0), page)
}
