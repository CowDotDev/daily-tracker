//! The update window (UPD): what is on offer, how an update is going, and how it ended.
//! `dt` does all of the updating; this only shows what it says.

use daily_tracker_theme::space;
use rune::{Cx, El, Key, KeyEvent, ScrollSpec, Tx, col};
use rune_kit::{Callout, Markdown, Progress};

use crate::controller::{Msg, Outbox};
use crate::dt::Value;
use crate::ui::{Press, Ui, keeps_keys};

/// The key of the button the keyboard starts on.
pub const PRIMARY: &str = "update-primary";

/// How far a running update is.
#[derive(Clone, Debug, Default, PartialEq)]
pub struct Running {
    /// The version going in, or the commits being pulled.
    pub version: String,
    /// `waiting`, `downloading`, `checking`, `installing` or `restarting`.
    pub step: String,
    pub done: u64,
    pub total: u64,
    pub waiting: Option<String>,
    pub cancellable: bool,
    /// From a checkout: commits are pulled, not files downloaded.
    pub checkout: bool,
}

impl Running {
    /// `progress` of `dt update status`; before there is any, the first step.
    pub fn from(progress: &Value, version: &str, checkout: bool) -> Running {
        Running {
            version: progress["version"].as_str().unwrap_or(version).to_owned(),
            step: progress["step"].as_str().unwrap_or("waiting").to_owned(),
            done: progress["done"].as_u64().unwrap_or(0),
            total: progress["total"].as_u64().unwrap_or(0),
            waiting: progress["waiting"].as_str().map(str::to_owned),
            cancellable: progress["cancellable"].as_bool().unwrap_or(true),
            checkout,
        }
    }
}

#[derive(Clone, Debug, PartialEq)]
pub enum View {
    /// UPD-01, and UPD-02 when it upgrades the vault.
    Available { version: String, current: String, notes: String, upgrades: bool },
    /// UPD-03.
    Running(Running),
    /// UPD-04.
    Updated { version: String, notes: String },
    /// UPD-05.
    Failed { title: String, message: String },
    /// UPD-06: the vault is newer than this version.
    ReadOnly { by: Option<String>, queued: u64 },
    /// UPD-06: the app and `dt` speak different versions.
    Mismatch,
    /// UPD-07: a checkout that cannot be pulled.
    Blocked { label: String, reason: String },
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Event {
    /// Update now, and Try again.
    Apply,
    Skip,
    Tomorrow,
    Cancel,
    ViewLog,
    /// Close the window; also Later.
    Close,
    /// The window was closed by its frame.
    Closed,
}

impl View {
    pub fn title(&self) -> &'static str {
        match self {
            View::ReadOnly { .. } | View::Mismatch => "Update required — daily-tracker",
            _ => "Update — daily-tracker",
        }
    }
}

#[derive(Default)]
pub struct Update {
    pub view: Option<View>,
    pub dark: Option<bool>,
    pub mac: bool,
    pub out: Outbox,
}

impl Update {
    pub fn connected(tx: std::sync::mpsc::Sender<Msg>) -> Self {
        Update { out: Outbox::new(tx), mac: cfg!(target_os = "macos"), ..Update::default() }
    }

    fn ask(&self, event: Event) {
        self.out.send(Msg::Update(event));
    }

    pub fn key(&mut self, event: &KeyEvent) -> bool {
        if event.key != Key::Escape {
            return false;
        }
        self.ask(Event::Close);
        true
    }
}

fn button(ui: &Ui, label: &str, press: Press, event: Event) -> El {
    ui.button(label, press).on_press(move |s: &mut Update| s.ask(event))
}

/// The button the keyboard starts on.
fn primary(ui: &Ui, label: &str, press: Press, event: Event) -> El {
    col().key(PRIMARY).child(button(ui, label, press, event))
}

fn footer(ui: &Ui, left: Vec<El>, right: Vec<El>) -> El {
    ui.split(ui.buttons(left), ui.buttons(right))
}

fn notes(ui: &Ui, items: &str) -> El {
    let text = Markdown::new(items.to_owned()).build(&ui.k);
    // Long notes scroll; the heading and the buttons stay.
    let text = col().w_full().shrink().min_h(0.0).scroll(ScrollSpec { stick_bottom: false }).child(text);
    col().w_full().shrink().min_h(0.0).gap(space::SM).child(ui.strong("What's new")).child(text)
}

/// `8` and `19` for 8 000 000 of 19 000 000 bytes.
pub(crate) fn megabytes(bytes: u64) -> u64 {
    (bytes + 500_000) / 1_000_000
}

fn steps(ui: &Ui, running: &Running) -> El {
    const STEPS: [(&str, &str, &str); 4] = [
        ("downloading", "Downloading", "Downloaded"),
        ("checking", "Checking", "Checked"),
        ("installing", "Installing", "Installed"),
        ("restarting", "Restarting", "Restarted"),
    ];
    let pulled = ("downloading", "Pulling", "Pulled");
    // 0 while waiting, else one more than the step's place.
    let at = STEPS.iter().position(|(id, ..)| *id == running.step).map_or(0, |i| i + 1);
    let mut out = col().w_full().gap(space::MD);
    out = out.child(if at == 0 {
        ui.busy(match &running.waiting {
            Some(why) => format!("Waiting: {why}"),
            None => "Waiting for a safe moment".into(),
        })
    } else {
        ui.ok("Waited for a safe moment")
    });
    for (i, step) in STEPS.iter().enumerate() {
        let (id, doing, done) = if i == 0 && running.checkout { pulled } else { *step };
        let place = i + 1;
        if place < at {
            out = out.child(ui.ok(done));
        } else if place == at && id == "downloading" && running.total > 0 {
            let of = format!("{doing} · {} of {} MB", megabytes(running.done), megabytes(running.total));
            let part = (running.done as f32 / running.total as f32).min(1.0);
            out = out.child(ui.busy(of)).child(Progress::new(Some(part)).color(ui.k.c.bg_accent).build(&ui.k));
        } else if place == at {
            out = out.child(ui.busy(doing));
        } else {
            out = out.child(ui.pending(doing));
        }
    }
    out
}

/// The window's content. The design gallery draws it under a drawn title bar.
pub fn page(ui: &mut Ui, view: &View) -> El {
    let actions = |ui: &Ui| {
        footer(
            ui,
            vec![
                button(ui, "Skip this version", Press::Ghost, Event::Skip),
                button(ui, "Tomorrow", Press::Neutral, Event::Tomorrow),
            ],
            vec![primary(ui, "Update now", Press::Primary, Event::Apply)],
        )
    };
    let failed = |ui: &Ui| {
        footer(
            ui,
            vec![button(ui, "View log", Press::Ghost, Event::ViewLog)],
            vec![
                button(ui, "Close", Press::Neutral, Event::Close),
                primary(ui, "Try again", Press::Primary, Event::Apply),
            ],
        )
    };
    let lines = |items: Vec<El>| col().w_full().gap(space::SM).children(items);
    let required = |ui: &Ui| {
        footer(
            ui,
            vec![button(ui, "Later", Press::Ghost, Event::Close)],
            vec![primary(ui, "Update now", Press::Primary, Event::Apply)],
        )
    };
    let (head, body, foot): (El, El, El) = match view {
        View::Available { version, current, notes: items, upgrades } => {
            let head = ui
                .split(ui.title(format!("Version {version} is available")), ui.caption(format!("you have {current}")));
            let mut body = col().w_full().gap(space::MD);
            if *upgrades {
                body = body.child(
                    Callout::warning()
                        .title("This update upgrades your vault format.")
                        .description(
                            "Other devices using this vault will need to update too. You can't roll back past it.",
                        )
                        .build(&ui.k),
                );
            }
            (head, body.child(notes(ui, items)), actions(ui))
        }
        View::Running(running) => {
            let what = if running.checkout { "from the checkout".into() } else { format!("to {}", running.version) };
            let cancel = if running.cancellable {
                primary(ui, "Cancel", Press::Neutral, Event::Cancel)
            } else {
                ui.disabled("Cancel", Press::Neutral)
            };
            (ui.title(format!("Updating {what}")), steps(ui, running), footer(ui, vec![], vec![cancel]))
        }
        View::Updated { version, notes: items } => (
            ui.ok(format!("Updated to {version}")),
            if items.trim().is_empty() { col() } else { notes(ui, items) },
            footer(ui, vec![], vec![primary(ui, "Close", Press::Primary, Event::Close)]),
        ),
        View::Failed { title, message } => (
            ui.warn(title.clone()),
            lines(vec![ui.text(message.clone()), ui.text("Your notes and settings weren't changed.")]),
            failed(ui),
        ),
        View::ReadOnly { by, queued } => {
            let by = by.as_deref().unwrap_or("another device");
            let mut body = vec![ui.text("This device is read-only until it updates.")];
            match queued {
                0 => {}
                1 => body.push(ui.muted("1 captured entry is queued and will be written after.")),
                n => body.push(ui.muted(format!("{n} captured entries are queued and will be written after."))),
            }
            (ui.title(format!("Your vault was upgraded by {by}.")), lines(body), required(ui))
        }
        View::Mismatch => {
            (ui.title("The app and dt don't match."), lines(vec![ui.text("Update to continue.")]), required(ui))
        }
        View::Blocked { label, reason } => {
            let advice = if reason.contains("uncommitted") {
                "Commit or set them aside, then try again."
            } else {
                "Sort that out with git, then try again."
            };
            (
                ui.title(label.clone()),
                Callout::warning().title(reason.clone()).description(advice).build(&ui.k),
                failed(ui),
            )
        }
    };
    ui.page(Some(head), body, Some(foot))
}

/// The real window: the system draws its title bar.
pub fn body(ui: &mut Ui, s: &Update, cx: &mut Cx<Update>) -> El {
    cx.press_on_return();
    let content = match &s.view {
        Some(view) => page(ui, view),
        None => col(),
    };
    let content = content.fill(ui.k.c.bg_base).on_key_preview(|s: &mut Update, event, _: &mut Tx| s.key(event));
    keeps_keys::<Update>(content)
}
