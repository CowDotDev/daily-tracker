//! The check-in card (CHK): the question, the answer and the countdown.
//!
//! The card never takes focus by itself. The controller counts down and saves.

use std::sync::mpsc::Sender;

use daily_tracker_theme::{space, window};
use rune::{El, Key, KeyEvent, TextEdit, col, row};
use rune_kit::{Callout, ProgressCircle, State as Look, TextInput, Toast};

use crate::controller::{Msg, Outbox};
use crate::ui::{Press, Ui, keeps_keys};

const WIDTH: f32 = window::CHECK_IN_WIDTH;
/// The key of the answer field, for focus.
pub const ENTRY: &str = "checkin-entry";

#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
pub enum Question {
    #[default]
    CheckIn,
    Plan,
    Wrapup,
}

impl Question {
    pub fn from_kind(kind: &str) -> Self {
        match kind {
            "plan" => Question::Plan,
            "wrapup" => Question::Wrapup,
            _ => Question::CheckIn,
        }
    }

    pub fn text(self) -> &'static str {
        match self {
            Question::CheckIn => "What have you been working on?",
            Question::Plan => "What's the plan today?",
            Question::Wrapup => "Anything else from today?",
        }
    }
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub enum Event {
    /// The first keystroke: the countdown stops for good.
    Typed,
    Hover(bool),
    /// A click on the field asks for the keys.
    Clicked,
    Save(String),
    /// Skip or Esc, with whatever was typed.
    Skip(String),
    /// Show the note the briefing is in.
    Open,
}

/// How the morning flow ended, as the plan card says it.
#[derive(Clone, Debug, PartialEq, Eq)]
pub enum Briefing {
    /// The standup, one line for each part.
    Ready { yesterday: String, today: String, blockers: String },
    /// There is an issue in the note.
    Attention(String),
    /// Nothing was written, and why.
    Note(String),
}

pub struct CheckIn {
    pub question: Question,
    pub vault: String,
    /// `Mon 9 Mar`
    pub day: String,
    pub text: TextEdit,
    /// Seconds left, of `total`. A `total` of 0 keeps the card open.
    pub seconds: u32,
    pub total: u32,
    /// Typing has stopped the countdown.
    pub typing: bool,
    /// The toast that replaces the card once saved.
    pub saved: Option<String>,
    pub error: Option<String>,
    /// Shown while a flow writes something. The question can be answered meanwhile.
    pub busy: Option<String>,
    pub briefing: Option<Briefing>,
    /// Whether answering the wrap-up also writes it (Phase 9).
    pub can_wrap: bool,
    pub hotkey: String,
    pub mac: bool,
    pub dark: Option<bool>,
    /// Renders only: draw the field focused without a live caret.
    pub still: bool,
    pub out: Outbox,
}

impl Default for CheckIn {
    fn default() -> Self {
        CheckIn {
            question: Question::CheckIn,
            vault: String::new(),
            day: String::new(),
            text: TextEdit::new(""),
            seconds: 120,
            total: 120,
            typing: false,
            saved: None,
            error: None,
            busy: None,
            briefing: None,
            can_wrap: false,
            hotkey: default_hotkey(cfg!(target_os = "macos")).into(),
            mac: cfg!(target_os = "macos"),
            dark: None,
            still: false,
            out: Outbox::default(),
        }
    }
}

pub fn default_hotkey(mac: bool) -> &'static str {
    if mac { "⌥⌘N" } else { "Ctrl+Alt+N" }
}

impl CheckIn {
    pub fn connected(tx: Sender<Msg>) -> Self {
        CheckIn { out: Outbox::new(tx), ..CheckIn::default() }
    }

    fn ask(&self, event: Event) {
        self.out.send(Msg::CheckIn(event));
    }

    pub fn edited(&mut self) {
        self.error = None;
        if !self.typing {
            self.typing = true;
            self.ask(Event::Typed);
        }
    }

    pub fn save(&mut self) {
        if !self.text.text.trim().is_empty() {
            self.ask(Event::Save(self.text.text.trim().to_owned()));
        }
    }

    pub fn skip(&mut self) {
        self.ask(Event::Skip(self.text.text.trim().to_owned()));
    }

    pub fn key(&mut self, event: &KeyEvent) -> bool {
        match event.key {
            Key::Escape => {
                self.skip();
                true
            }
            _ => false,
        }
    }
}

/// The auto-dismiss countdown: a ring with the seconds beside it.
fn countdown(ui: &Ui, s: &CheckIn) -> El {
    if s.total == 0 {
        return row();
    }
    let k = &ui.k;
    let color = if s.seconds < 10 { k.c.warning.icon } else { k.c.bg_accent };
    row()
        .gap(space::XS)
        .center_y()
        .child(
            ProgressCircle::new(s.seconds as f32 / s.total.max(1) as f32)
                .size(16.0)
                .color(color)
                .label(format!("{} seconds left", s.seconds))
                .build(k),
        )
        .child(ui.caption(s.seconds.to_string()))
}

fn entry(ui: &Ui, s: &CheckIn) -> El {
    let mut field = TextInput::new(&s.text)
        .label("Entry")
        .placeholder("Type here…")
        .width(Some(Ui::inner(WIDTH)))
        .on_edit(|s: &mut CheckIn| &mut s.text)
        .on_change(|s: &mut CheckIn, _| s.edited())
        .on_submit(|s: &mut CheckIn, _| s.save());
    if s.still && (s.typing || !s.text.text.is_empty()) {
        field = field.state(Look::Focus);
    }
    // The text field takes the press itself, so watch for it rather than handle it.
    rune::col().key(ENTRY).child(field.build(&ui.k)).on_any_press(|s: &mut CheckIn, _, at, _| {
        if (0.0..=at.w).contains(&at.x) && (0.0..=at.h).contains(&at.y) {
            s.ask(Event::Clicked);
        }
    })
}

fn buttons(ui: &Ui, save: &str) -> El {
    ui.buttons([
        ui.button("Skip", Press::Ghost).on_press(|s: &mut CheckIn| s.skip()),
        ui.button(save, Press::Primary).on_press(|s: &mut CheckIn| s.save()),
    ])
}

fn footer(ui: &Ui, s: &CheckIn) -> El {
    if s.question == Question::Wrapup && s.can_wrap {
        return ui.split(
            ui.button("Skip", Press::Ghost).on_press(|s: &mut CheckIn| s.skip()),
            ui.button("Save and wrap up", Press::Primary).on_press(|s: &mut CheckIn| s.save()),
        );
    }
    let hint = if let Some(busy) = &s.busy {
        return ui.split(ui.busy(busy.clone()), buttons(ui, "Save"));
    } else if s.typing {
        format!("{} save · Esc skip", ui.keys("Enter"))
    } else if s.total > 0 && s.seconds < 10 {
        format!("Closes in {} s", s.seconds)
    } else {
        format!("{} to type", s.hotkey)
    };
    ui.split(ui.caption(hint), buttons(ui, "Save"))
}

/// What the morning flow left, above the question (CHK-06).
fn briefing(ui: &Ui, found: &Briefing) -> Vec<El> {
    let open = || ui.button("Open", Press::Neutral).on_press(|s: &mut CheckIn| s.ask(Event::Open));
    let lines = match found {
        Briefing::Ready { yesterday, today, blockers } => {
            let line = |label: &str, value: &str| {
                let value = ui.text(value.to_owned()).truncate();
                row()
                    .w_full()
                    .gap(space::MD)
                    .child(col().w(72.0).child(ui.caption(label)))
                    .child(col().w(Ui::inner(WIDTH) - 72.0 - space::MD).child(value))
            };
            vec![
                ui.split(ui.ok("Briefing and standup are ready"), open()),
                ui.divider(),
                line("Yesterday", yesterday),
                line("Today", today),
                line("Blockers", blockers),
            ]
        }
        Briefing::Attention(message) => {
            vec![ui.split(ui.warn("Briefing needs attention"), open()), ui.muted(message.clone())]
        }
        Briefing::Note(message) => vec![ui.muted(message.clone())],
    };
    lines.into_iter().chain([ui.divider()]).collect()
}

/// The card, or the toast that follows a save. The design gallery draws exactly this.
pub fn card(ui: &mut Ui, s: &CheckIn) -> El {
    if let Some(saved) = &s.saved {
        return Toast::new("saved", saved.clone()).build(&ui.k);
    }
    let title = match s.question {
        Question::CheckIn => format!("Check-in · {}", s.vault),
        Question::Plan => format!("Plan · {}", s.day),
        Question::Wrapup => format!("Wrap-up · {}", s.day),
    };
    let right = if s.typing && s.total > 0 {
        ui.caption("paused")
    } else if s.question == Question::Wrapup && s.can_wrap {
        let more = ui.button("⋯", Press::Ghost).label("More options");
        row().gap(space::SM).center_y().child(more).child(countdown(ui, s))
    } else {
        countdown(ui, s)
    };
    let mut body = col().w_full().gap(space::SM);
    if let Some(found) = &s.briefing {
        body = body.children(briefing(ui, found));
    }
    body = body.child(ui.text(s.question.text())).child(entry(ui, s));
    if s.question == Question::Plan && !s.text.text.is_empty() {
        body = body.child(ui.caption("Separate items with ; to make them todos."));
    }
    if let Some(reason) = &s.error {
        body = body.child(
            Callout::danger().title("Couldn't save. Your text is still here.").description(reason.clone()).build(&ui.k),
        );
    }
    let card = ui.panel(WIDTH, Some(ui.split(ui.caption(title), right)), body, Some(footer(ui, s)));
    // A card with the keys shows an accent edge.
    let card = if s.typing { card.border(1.0, ui.k.c.border_focus) } else { card };
    let card = card
        .on_hover_change(|s: &mut CheckIn, over, _| s.ask(Event::Hover(over)))
        .on_key_preview(|s: &mut CheckIn, event, _| s.key(event));
    keeps_keys::<CheckIn>(card)
}
