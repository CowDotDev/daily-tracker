//! The issue panel (ISS): a summary that could not be written, what it cost, and what
//! can be done about it; or a week that ended with no rollup. One per window. `dt` does all of the work; this shows
//! what `dt issues show` says and asks for what is pressed.

use daily_tracker_theme::space;
use rune::{El, Key, KeyEvent, Tx, col, row};
use rune_kit::{Badge, BadgeVariant, Collapsible, Progress, Toast};

use crate::clock::Moment;
use crate::controller::{Msg, Outbox};
use crate::dt::Value;
use crate::ui::{Press, Ui};

/// The key of the button the keyboard starts on.
pub const PRIMARY: &str = "issue-primary";
/// GitHub's own page on signing Copilot CLI in.
pub const SIGN_IN_HELP: &str =
    "https://docs.github.com/en/copilot/how-tos/copilot-cli/set-up-copilot-cli/authenticate-copilot-cli";
/// How much of the model's answer the details show.
const ANSWER_LINES: usize = 6;

/// A model and what a run on it would cost.
#[derive(Clone, Debug, Default, PartialEq)]
pub struct Price {
    pub model: String,
    /// `Sonnet 5.5`
    pub label: String,
    pub usd: Option<f64>,
}

/// An open issue, as `dt issues show` describes it.
#[derive(Clone, Debug, Default, PartialEq)]
pub struct Open {
    pub id: String,
    /// `Wrap-up`, `Briefing`, `Agent Chat Summary`
    pub label: String,
    /// The model step that failed.
    pub step: String,
    /// `Mon 9 Mar`
    pub day: String,
    /// `quality`, `account` or `transient`.
    pub class: String,
    pub message: String,
    pub attempts: u64,
    /// **Always use …** is already chosen for the failed step.
    pub always: bool,
    /// The model those attempts ran on: `Haiku 5.5`.
    pub ran_on: String,
    pub cost: f64,
    /// The note the warning is in.
    pub path: String,
    /// The device that ran it.
    pub device: String,
    /// Which account problem: `signed_out`, `no_credits` or `model_unavailable`.
    pub code: String,
    /// `19:12`
    pub last_at: Option<String>,
    /// Absent on a device that did not run it.
    pub checks: Option<Vec<(String, bool)>>,
    pub answer: String,
    pub retry: Price,
    /// Only where a pricier model may be offered.
    pub escalate: Option<Price>,
}

fn price(value: &Value) -> Option<Price> {
    let model = value["model"].as_str()?.to_owned();
    let label = value["label"].as_str().unwrap_or(&model).to_owned();
    Some(Price { model, label, usd: value["usd"].as_f64() })
}

impl Open {
    /// The reply of `dt issues show`; `day` is its date as it is said.
    pub fn from(reply: &Value, day: String) -> Open {
        let (issue, details) = (&reply["issue"], &reply["details"]);
        let text = |value: &Value| value.as_str().unwrap_or_default().to_owned();
        let checks = details["checks"]
            .as_array()
            .map(|checks| checks.iter().map(|c| (text(&c[0]), c[1].as_bool().unwrap_or(false))).collect());
        // Without details the code is guessed from the words `dt` wrote in the note.
        let message = text(&issue["message"]);
        let code = details["code"].as_str().map(str::to_owned).unwrap_or_else(|| {
            let guess =
                [("signed out", "signed_out"), ("credits", "no_credits"), ("isn't available", "model_unavailable")];
            guess.iter().find(|(word, _)| message.contains(word)).map_or_else(String::new, |(_, c)| (*c).to_owned())
        });
        Open {
            id: text(&issue["id"]),
            label: text(&issue["label"]),
            step: text(&issue["step"]),
            day,
            class: text(&issue["class"]),
            message,
            attempts: issue["attempts"].as_u64().unwrap_or(0),
            ran_on: text(&reply["model_label"]),
            always: reply["always"].as_bool().unwrap_or(false),
            cost: issue["cost"].as_f64().unwrap_or(0.0),
            path: text(&issue["path"]),
            device: text(&reply["device_name"]),
            code,
            last_at: details["at"].as_str().and_then(Moment::parse).map(Moment::time_label),
            checks,
            answer: text(&details["answer"]),
            retry: price(&reply["estimates"]["retry"]).unwrap_or_default(),
            escalate: price(&reply["estimates"]["escalate"]),
        }
    }

    /// `Wrap-up · Mon 9 Mar`
    pub fn title(&self) -> String {
        let label = if self.label == "Briefing" { "Morning plan" } else { &self.label };
        format!("{label} · {}", self.day)
    }

    /// What one run of the failed step writes, in a sentence.
    fn thing(&self) -> &'static str {
        match self.step.as_str() {
            "plan" => "briefing",
            "chat_summary" => "chat summary",
            "weekly" => "weekly rollup",
            _ => "wrap-up",
        }
    }

    /// Why **Retry** is the only one, once **Always use …** is chosen.
    fn set_to(&self) -> String {
        format!("Every {} now runs on {}. Change it in Settings › AI.", self.thing(), self.retry.label)
    }
}

/// A week that is over and has no rollup, as `dt status` lists it.
#[derive(Clone, Debug, Default, PartialEq, Eq)]
pub struct Missed {
    /// `2026-W10`
    pub week: String,
    /// `Mon 2 Mar`, its Monday.
    pub from: String,
    /// One was written before the week ended, and never brought up to date.
    pub early: bool,
}

impl Missed {
    /// `Weekly rollup · week of Mon 2 Mar`
    pub fn title(&self) -> String {
        format!("Weekly rollup · week of {}", self.from)
    }
}

#[derive(Clone, Debug, Default, PartialEq)]
pub enum View {
    #[default]
    Loading,
    /// ISS-01 to ISS-04.
    Open(Box<Open>),
    /// ISS-05.
    Retrying {
        title: String,
        class: String,
        /// The model, when it is not the usual one.
        model: Option<String>,
        /// The wrap-up keeps the agent summary it already has.
        reused: bool,
    },
    /// ISS-06.
    Resolved {
        title: String,
        message: String,
        path: String,
    },
    /// ISS-07.
    Confirm(Box<Open>),
    /// ISS-08.
    Dismissed {
        title: String,
    },
    /// `dt` could not say what is wrong.
    Failed(String),
    /// A week without a rollup: write it, or leave it.
    Missed(Missed),
    Writing {
        title: String,
    },
    /// It was left.
    Skipped {
        title: String,
    },
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Event {
    ToggleDetails,
    Retry,
    /// Retry once on the pricier model.
    Escalate,
    /// Write the rollup of a missed week.
    Write,
    /// **Always use …**, which asks first.
    Always,
    /// It was confirmed.
    Use,
    Cancel,
    Dismiss,
    OpenNote,
    /// Close the window.
    Close,
    /// The window was closed by its frame.
    Closed,
}

#[derive(Default)]
pub struct IssuePanel {
    pub view: View,
    pub details_open: bool,
    /// What the last press could not do.
    pub error: Option<String>,
    pub dark: Option<bool>,
    pub mac: bool,
    /// Renders only: draw the button the keyboard starts on as focused.
    pub still: bool,
    /// Renders only: a progress bar that does not move.
    pub progress: Option<f32>,
    pub out: Outbox,
}

impl IssuePanel {
    pub fn connected(tx: std::sync::mpsc::Sender<Msg>) -> Self {
        IssuePanel { out: Outbox::new(tx), mac: cfg!(target_os = "macos"), ..IssuePanel::default() }
    }

    fn ask(&self, event: Event) {
        self.out.send(Msg::Issue(event));
    }

    pub fn key(&mut self, event: &KeyEvent) -> bool {
        if event.key != Key::Escape {
            return false;
        }
        self.ask(if matches!(self.view, View::Confirm(_)) { Event::Cancel } else { Event::Close });
        true
    }
}

/// `$0.03`, `$0.001`: an estimate, to as many places as say something.
fn about(usd: f64) -> String {
    match usd {
        usd if usd >= 0.01 => format!("${usd:.2}"),
        usd if usd >= 0.001 => format!("${usd:.3}"),
        usd => format!("${usd:.4}"),
    }
}

fn spent(usd: f64) -> String {
    if usd > 0.0 { format!("${usd:.4}") } else { "$0.00".into() }
}

/// With a full stop, so another sentence can follow.
fn stopped(text: &str) -> String {
    let text = text.trim_end_matches('.');
    format!("{text}.")
}

fn button(ui: &Ui, label: &str, press: Press, event: Event) -> El {
    ui.button(label, press).on_press(move |s: &mut IssuePanel| s.ask(event))
}

/// The button the keyboard starts on.
fn primary(ui: &Ui, s: &IssuePanel, label: &str, press: Press, event: Event) -> El {
    let shown = if s.still { ui.focused(label, press) } else { ui.button(label, press) };
    col().key(PRIMARY).child(shown.on_press(move |s: &mut IssuePanel| s.ask(event)))
}

fn footer_split(ui: &Ui, left: Vec<El>, right: Vec<El>) -> El {
    ui.split(ui.buttons(left), ui.buttons(right))
}

fn header(ui: &Ui, title: &str, class: Option<&str>) -> El {
    let badge = class.map(|class| {
        let (label, variant) = match class {
            "account" => ("Account", BadgeVariant::Danger),
            "transient" => ("Temporary", BadgeVariant::Warning),
            _ => ("Quality", BadgeVariant::Warning),
        };
        Badge::new(label).variant(variant).build(&ui.k)
    });
    ui.split(ui.title(title), badge.unwrap_or_else(rune::el))
}

fn facts(ui: &Ui, rows: &[(&str, String)]) -> El {
    col().gap(space::XS).children(rows.iter().map(|(label, value)| {
        row().gap(space::MD).child(col().w(80.0).child(ui.muted(*label))).child(ui.text(value.clone()))
    }))
}

fn details_toggle(ui: &Ui, open: bool) -> El {
    Collapsible::new(if open { "Hide details" } else { "Show details" }, open)
        .arrow_start()
        .arrow_always()
        .on_toggle(|s: &mut IssuePanel| s.ask(Event::ToggleDetails))
        .build(&ui.k)
}

/// The retry buttons, with what each costs where a pricier model may be offered.
fn retries(ui: &Ui, s: &IssuePanel, found: &Open) -> El {
    let Some(more) = &found.escalate else {
        let only = ui.split(rune::el(), primary(ui, s, "Retry", Press::Primary, Event::Retry));
        return if found.always {
            col().w_full().gap(space::SM).child(ui.muted(found.set_to())).child(only)
        } else {
            only
        };
    };
    let cost = match (more.usd, found.retry.usd) {
        (Some(more_usd), Some(usual)) => {
            format!("{} costs about {} a retry, {} {}.", more.label, about(more_usd), found.retry.label, about(usual))
        }
        _ => format!("{} costs more than {}.", more.label, found.retry.label),
    };
    col().w_full().gap(space::SM).child(ui.caption(cost)).child(ui.split(
        button(ui, &format!("Retry with {}", more.label), Press::Neutral, Event::Escalate),
        primary(ui, s, "Retry", Press::Primary, Event::Retry),
    ))
}

/// ISS-02: what failed, on the device that ran it.
fn details(ui: &Ui, found: &Open) -> Vec<El> {
    let Some(checks) = &found.checks else {
        return vec![ui.muted(format!("Details are on {}.", found.device))];
    };
    let mut out = Vec::new();
    if !checks.is_empty() {
        out.push(ui.strong("Failed checks"));
        out.extend(
            checks.iter().map(|(name, passed)| if *passed { ui.ok(name.clone()) } else { ui.fail(name.clone()) }),
        );
    }
    if !found.answer.is_empty() {
        let shown: Vec<&str> = found.answer.lines().take(ANSWER_LINES).collect();
        let answer = col()
            .w_full()
            .padding(space::SM)
            .radius(ui.k.radius.md)
            .fill(ui.k.c.layer_01)
            .child(ui.mono(shown.join("\n")));
        out.extend([ui.strong("Start of the answer"), answer]);
    }
    out.push(ui.caption("These stay on this device."));
    out
}

fn account_steps(ui: &Ui, found: &Open) -> Vec<El> {
    let step = |ui: &Ui, number: usize, text: &str, extra: El| {
        ui.split(row().gap(space::SM).child(ui.muted(format!("{number}."))).child(ui.text(text)), extra)
    };
    let again = "Come back and retry.";
    match found.code.as_str() {
        "signed_out" => {
            let copy = ui.button("Copy", Press::Neutral).on_press(|_: &mut IssuePanel, tx: &mut Tx| tx.copy("copilot"));
            vec![
                step(ui, 1, "Open a terminal and run copilot", copy),
                step(ui, 2, "Type /login and follow the steps.", rune::el()),
                step(ui, 3, again, rune::el()),
            ]
        }
        "no_credits" => vec![
            step(ui, 1, "Check your Copilot plan and billing on GitHub.", rune::el()),
            step(ui, 2, again, rune::el()),
        ],
        "model_unavailable" => vec![
            step(ui, 1, "Pick a model your plan has in Settings › AI.", rune::el()),
            step(ui, 2, again, rune::el()),
        ],
        _ => vec![step(ui, 1, again, rune::el())],
    }
}

/// ISS-01, ISS-03 and ISS-04.
fn open(ui: &Ui, s: &IssuePanel, found: &Open) -> (El, El, El) {
    let head = header(ui, &found.title(), Some(&found.class));
    let dismiss = button(ui, "Dismiss", Press::Ghost, Event::Dismiss);
    let note = button(ui, "Open note", Press::Neutral, Event::OpenNote);
    let mut body = col().w_full().gap(space::MD);
    if let Some(error) = &s.error {
        body = body.child(ui.fail(error.clone()));
    }
    let attempts = match (found.class.as_str(), &found.last_at) {
        ("transient", Some(at)) => format!("{}, last at {at}", found.attempts),
        ("transient", None) => found.attempts.to_string(),
        _ if found.ran_on.is_empty() => found.attempts.to_string(),
        _ => format!("{} ({})", found.attempts, found.ran_on),
    };
    let spent = [("Attempts", attempts), ("So far", spent(found.cost))];
    match found.class.as_str() {
        "account" => {
            let said = format!("{}. Capture still works.", found.message.split(". Run `").next().unwrap_or_default());
            body = body.child(ui.text(said)).children(account_steps(ui, found));
            let help = col().child(ui.button("Open sign-in help", Press::Neutral).on_press(
                |_: &mut IssuePanel, tx: &mut Tx| {
                    let _ = tx.open_url(SIGN_IN_HELP);
                },
            ));
            let mut right = Vec::new();
            if found.code == "signed_out" {
                right.push(help);
            }
            right.push(primary(ui, s, "Retry", Press::Primary, Event::Retry));
            (head, body, footer_split(ui, vec![dismiss], right))
        }
        "transient" => {
            body = body
                .child(ui.text(format!("{} for 2 hours, so retrying stopped.", found.message.trim_end_matches('.'))))
                .child(facts(ui, &spent))
                .child(details_toggle(ui, s.details_open));
            if s.details_open {
                body = body.children(details(ui, found));
            }
            let right = vec![note, primary(ui, s, "Retry", Press::Primary, Event::Retry)];
            (head, body, footer_split(ui, vec![dismiss], right))
        }
        _ => {
            if s.details_open {
                let body = col().w_full().gap(space::SM).child(details_toggle(ui, true)).children(details(ui, found));
                return (head, body, retries(ui, s, found));
            }
            body = body
                .child(ui.text(format!("{} Your entries are saved.", stopped(&found.message))))
                .child(facts(ui, &spent))
                .child(details_toggle(ui, false));
            if let Some(more) = &found.escalate {
                let family = more.label.split_whitespace().next().unwrap_or(&more.label);
                let always = format!("Always use {family} for {}…", found.thing());
                let always = row().child(button(ui, &always, Press::Neutral, Event::Always));
                body = body.child(ui.divider()).child(retries(ui, s, found)).child(always);
                (head, body, footer_split(ui, vec![dismiss], vec![note]))
            } else {
                if found.always {
                    body = body.child(ui.muted(found.set_to()));
                }
                let right = vec![note, primary(ui, s, "Retry", Press::Primary, Event::Retry)];
                (head, body, footer_split(ui, vec![dismiss], right))
            }
        }
    }
}

/// The page of the window.
pub fn body(ui: &mut Ui, s: &IssuePanel) -> El {
    let close = |ui: &Ui| button(ui, "Close", Press::Neutral, Event::Close);
    let (head, body, foot): (Option<El>, El, Option<El>) = match &s.view {
        View::Loading => (None, col().w_full().child(ui.busy("Looking…")), Some(ui.split(rune::el(), close(ui)))),
        View::Open(found) => {
            let (head, body, foot) = open(ui, s, found);
            (Some(head), body, Some(foot))
        }
        View::Retrying { title, class, model, reused } => {
            let doing = match model {
                Some(model) => format!("Retrying with {model}…"),
                None => "Retrying…".into(),
            };
            let mut body = col()
                .w_full()
                .gap(space::MD)
                .child(ui.busy(doing))
                .child(Progress::new(s.progress).color(ui.k.c.bg_accent).build(&ui.k));
            if *reused {
                body = body.child(ui.muted("Agent sessions are reused, so they aren't paid for again."));
            }
            let foot = ui.split(ui.caption("You can close this; it carries on."), close(ui));
            (Some(header(ui, title, Some(class))), body, Some(foot))
        }
        View::Resolved { title, message, path } => {
            let body = col()
                .w_full()
                .gap(space::SM)
                .child(ui.ok(message.clone()))
                .child(ui.muted("Nothing was run and nothing was spent."));
            let mut right = Vec::new();
            if !path.is_empty() {
                right.push(button(ui, "Open note", Press::Neutral, Event::OpenNote));
            }
            right.push(col().key(PRIMARY).child(button(ui, "Close", Press::Primary, Event::Close)));
            (Some(header(ui, title, None)), body, Some(footer_split(ui, vec![], right)))
        }
        View::Confirm(found) => {
            let more = found.escalate.clone().unwrap_or_default();
            let cost = match (more.usd, found.retry.usd) {
                (Some(more), Some(usual)) => {
                    format!("About {} a day instead of {}, on every device.", about(more), about(usual))
                }
                _ => format!("It costs more than {}, on every device.", found.retry.label),
            };
            let body = col()
                .w_full()
                .gap(space::MD)
                .child(ui.title(format!("Use {} for every {}?", more.label, found.thing())))
                .child(ui.text(format!("{cost} You can undo this in Settings › AI.")));
            let right = vec![
                primary(ui, s, "Cancel", Press::Neutral, Event::Cancel),
                button(ui, &format!("Use {}", more.label), Press::Primary, Event::Use),
            ];
            (None, body, Some(footer_split(ui, vec![], right)))
        }
        View::Dismissed { title } => {
            let toast = Toast::new("dismissed", "Dismissed. The section is yours to write.").build(&ui.k);
            (Some(header(ui, title, None)), col().w_full().gap(space::MD).child(toast), None)
        }
        View::Failed(message) => {
            (None, col().w_full().child(ui.fail(message.clone())), Some(ui.split(rune::el(), close(ui))))
        }
        View::Missed(missed) => {
            let said = if missed.early {
                "Its rollup was written before the week ended, so it may be missing something."
            } else {
                "The week ended without a rollup."
            };
            let mut body = col().w_full().gap(space::MD);
            if let Some(error) = &s.error {
                body = body.child(ui.fail(error.clone()));
            }
            body = body.child(ui.text(said)).child(ui.muted("Writing it makes one Copilot call."));
            let right = vec![primary(ui, s, "Write rollup", Press::Primary, Event::Write)];
            let dismiss = button(ui, "Dismiss", Press::Ghost, Event::Dismiss);
            (Some(header(ui, &missed.title(), None)), body, Some(footer_split(ui, vec![dismiss], right)))
        }
        View::Writing { title } => {
            let body = col()
                .w_full()
                .gap(space::MD)
                .child(ui.busy("Writing the weekly rollup…"))
                .child(Progress::new(s.progress).color(ui.k.c.bg_accent).build(&ui.k));
            let foot = ui.split(ui.caption("You can close this; it carries on."), close(ui));
            (Some(header(ui, title, None)), body, Some(foot))
        }
        View::Skipped { title } => {
            let toast = Toast::new("skipped", "Dismissed. You won't be asked about this week again.").build(&ui.k);
            (Some(header(ui, title, None)), col().w_full().gap(space::MD).child(toast), None)
        }
    };
    ui.page(head, body, foot)
}
