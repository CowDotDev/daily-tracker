//! Quick capture (CAP). The frames are the app's own panel filled with made-up data;
//! only the open language list and the editor (Phase 12) are drawn here.

use daily_tracker_app::capture::{Capture, Kind, Saved, builtin_kinds, panel};
use daily_tracker_theme::{space, window};
use rune::{El, TextEdit, col, row};
use rune_kit::{Menu, MenuItem, SegmentedControl};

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
    typed: &'static str,
    saved: &'static str,
}

fn words(tab: Tab) -> Words {
    let (typed, saved) = match tab {
        Tab::Log => ("Fixed the flaky retry test in payments-api #flaky-tests", "Saved to Log · 14:05"),
        Tab::Todo => ("Write rollback notes for web-shop", "Saved to Todos · 14:05"),
        Tab::Thought => ("The retry wrapper could also cover web-shop", "Saved to Thoughts · 14:05"),
        Tab::Meeting => ("Sprint planning", "Created Sprint planning · 14:05"),
        Tab::Snippet => ("Retry wrapper", "Saved snippet, linked in Log"),
        Tab::Note => ("Caching design thoughts", "Saved note, linked in Log"),
    };
    Words { typed, saved }
}

const CODE: &str = "def retry(fn, attempts=3):\n    for i in range(attempts):\n        try:\n            return fn()";

fn kinds() -> Vec<Kind> {
    let mut kinds = builtin_kinds();
    for kind in &mut kinds {
        if kind.name == "meeting" {
            kind.headings = ["Agenda", "Notes", "Decisions", "Action Items"].map(String::from).to_vec();
        }
        if kind.name == "note" {
            kind.folder = "Notes/{yyyy}".into();
            kind.linked_in = Some("Log".into());
        }
    }
    kinds
}

/// What the app's state would be for one frame.
fn fixture(mac: bool, tab: Tab, phase: Phase, extra: Extra) -> Capture {
    let w = words(tab);
    let draft = extra == Extra::Draft;
    let value = match phase {
        _ if draft => "Paired with @alex on the checkout",
        Phase::Empty => "",
        _ => w.typed,
    };
    let mut s = Capture {
        kinds: kinds(),
        tab: tab as usize,
        vault: "Sample".into(),
        stamp: format!("Mon 9 Mar · {}", if draft { "15:30" } else { "14:05" }),
        year: "2026".into(),
        text: TextEdit::new(value),
        mac,
        still: true,
        ..Capture::default()
    };
    if tab == Tab::Snippet {
        s.language = "python".into();
        s.clipboard = Some(format!("{CODE}{}", "\n    pass".repeat(8)));
    }
    s.draft_from = draft.then(|| "14:52".into());
    if extra == Extra::ReadOnly {
        s.read_only = true;
        s.queued = Some(2);
        s.text = TextEdit::new("");
    }
    if extra == Extra::KeptOpen {
        s.toast = Some(w.saved.into());
    }
    match phase {
        Phase::Prefix if tab == Tab::Todo => s.typed_prefix = Some("t:".into()),
        Phase::Prefix => s.typed_prefix = s.kind().prefix.clone(),
        Phase::Saving => s.phase = daily_tracker_app::capture::Phase::Saving { slow: true },
        Phase::Error => {
            s.phase = daily_tracker_app::capture::Phase::Error("The vault is locked by another dt process.".into());
        }
        Phase::Saved => {
            s.phase = daily_tracker_app::capture::Phase::Saved(Saved {
                line: w.saved.into(),
                quote: (tab == Tab::Log).then(|| format!("\"{}\"", w.typed)),
                ..Saved::default()
            });
        }
        Phase::Empty | Phase::Typing => {}
    }
    s
}

pub fn view(ui: &mut Ui, tab: Tab, phase: Phase, extra: Extra) -> El {
    if extra == Extra::Picker {
        return picker(ui);
    }
    let state = fixture(ui.mac, tab, phase, extra);
    let content = panel(ui, &state);
    ui.shot(content)
}

/// CAP-12: the language list open. The real list opens from the select, which a still
/// render cannot do.
fn picker(ui: &mut Ui) -> El {
    let line = |ui: &Ui, label: &str, control: El| {
        row().gap(space::MD).center_y().child(col().w(64.0).child(ui.caption(label))).child(control)
    };
    let body = col()
        .w_full()
        .gap(space::SM)
        .child(SegmentedControl::new(&TABS, Some(Tab::Snippet as usize)).label("Note type").fit().build(&ui.k))
        .child(ui.input("Snippet title", "Retry wrapper", "Snippet title", Ui::inner(WIDTH), false))
        .child(line(ui, "Language", col().w(280.0).child(ui.input("Language", "py", "", 280.0, true).key("language"))))
        .child(line(ui, "Source", ui.input("Source", "", "optional", 280.0, false)));
    let footer = ui.split(
        ui.caption(format!("↑↓ choose · {} accept · Esc close list", ui.keys("Enter"))),
        ui.button("Save", Press::Primary),
    );
    Menu::new("languages")
        .label("Languages")
        .item(MenuItem::new("python").checked(true))
        .item(MenuItem::new("pyi"))
        .item(MenuItem::new("plain text"))
        .open(true)
        .at(122.0, 190.0)
        .build(&ui.k, &mut ui.layer);
    let header = ui.split(ui.caption("Sample"), ui.caption("Mon 9 Mar · 14:05"));
    let panel = ui.panel(WIDTH, Some(header), body, Some(footer));
    // The list is a popup over the panel; leave room for it under the fields.
    ui.shot(col().gap(space::MD).child(panel).child(rune::el().h(60.0)))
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
