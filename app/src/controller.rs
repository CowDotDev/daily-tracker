//! What happens when: polling `dt`, showing the panel and the card, the countdown and
//! the saves. No drawing here, and no vault: `dt` answers and a [`Shell`] shows, so
//! all of it runs headless in tests.

pub mod editing;
mod evening;
mod updates;

use std::collections::VecDeque;
use std::path::PathBuf;
use std::sync::Arc;
use std::sync::mpsc::Sender;
use std::thread::ScopedJoinHandle;
use std::time::{Duration, Instant};

use crate::capture::{self, Capture, Request};
use crate::checkin::{self, Briefing, CheckIn, Question};
use crate::clock::{Moment, VaultClock};
use crate::draft::{Draft, Drafts};
use crate::dt::{Dt, DtError, Value};
use crate::editor::{self, Editor};
use crate::fallback::Fallback;
use crate::icon::IconState;
use crate::ipc::{API_VERSION, Health};
use crate::issue::{self, IssuePanel};
use crate::menu::{Todo, TrayModel};
use crate::settings;
use crate::update;

const POLL: Duration = Duration::from_secs(60);
/// Registry and settings change rarely; `dt capture` or a Settings window asks sooner.
const CONFIG_AGE: Duration = Duration::from_secs(300);
const SLOW: Duration = Duration::from_millis(150);
const CLOSE_AFTER_SAVE: Duration = Duration::from_millis(600);
const TOAST: Duration = Duration::from_secs(2);

/// How a surface reaches the controller. Empty in renders.
#[derive(Clone, Default)]
pub struct Outbox(Option<Sender<Msg>>);

impl Outbox {
    pub fn new(tx: Sender<Msg>) -> Self {
        Outbox(Some(tx))
    }

    pub fn send(&self, msg: Msg) {
        if let Some(tx) = &self.0 {
            let _ = tx.send(msg);
        }
    }
}

#[derive(Debug)]
pub enum Msg {
    /// The global hotkey.
    Hotkey,
    /// `dt` asks for a note to be opened to write in.
    OpenEditor(String),
    OpenCapture(Option<String>),
    Capture(capture::Event),
    CheckIn(checkin::Event),
    /// A tray menu item, or the same action in the fallback window.
    Tray(String),
    NoTray,
    NotificationClicked,
    /// The system's preference changed: `Some(true)` for dark.
    SystemTheme(Option<bool>),
    OpenSettings,
    Settings(settings::Event),
    Reload,
    Relaunch,
    Update(update::Event),
    Issue(issue::Event),
    Editor(editor::Event),
    Quit,
    Done(Done),
}

/// What a worker brought back from `dt`.
#[derive(Debug)]
pub enum Done {
    Config(Box<Config>),
    Polled(Box<Polled>),
    Saved(Box<Request>, Result<Value, DtError>),
    Clipboard(Result<Value, DtError>),
    Answered(Result<String, Unsaved>),
    /// `dt plan` came back, however long it took.
    Planned(Writing, Result<Value, DtError>),
    Action(Option<String>, Result<Value, DtError>),
    /// What the settings window shows, and how many changes had been made when asked.
    Settings(u64, Box<Loaded>),
    Changed(settings::Change, Result<Value, DtError>),
    BackedUp(Result<Value, DtError>),
    /// `dt llm test`.
    Tested(Result<Value, DtError>),
    /// `dt harness test` for this agent.
    AgentTested(String, Result<Value, DtError>),
    /// `dt update status`, and how many updates had been started when asked.
    UpdateStatus(u64, Result<Value, DtError>),
    UpdateChecked(Result<Value, DtError>),
    /// Whether an update asked for by hand or on its own got going.
    UpdateStarted(&'static str, Result<Value, DtError>),
    /// Skipped or put off.
    UpdateChose(Result<Value, DtError>),
    /// `dt wrap` for this day has started a step.
    Step(String, Value),
    /// `dt wrap` for this day came back; `true` when you asked for it here.
    Wrapped(String, bool, Result<Value, DtError>),
    /// A section written again from the menu: what, the day and the reply.
    Regenerated(&'static str, String, Result<Value, DtError>),
    /// The scheduled `dt week` came back.
    RolledUp(Result<Value, DtError>),
    /// **Write rollup** for a missed week came back.
    MissedWritten(String, Result<Value, DtError>),
    MissedDismissed(String, Result<Value, DtError>),
    /// `dt issues show`, and what the last press could not do.
    IssueShown(String, Option<String>, Result<Value, DtError>),
    /// `dt issues retry`, with what the issue is called.
    Retried(String, String, Result<Value, DtError>),
    Dismissed(String, Result<Value, DtError>),
    /// `dt tags accept`, `alias` or `rebuild`.
    TagsChanged(Result<Value, DtError>),
    /// **Always use …** was written to the settings.
    ModelChosen(String, Result<Value, DtError>),
    Editor(Box<editing::Reply>),
}

/// A briefing `dt` is writing for this app.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Writing {
    pub date: String,
    /// Asked for from the menu, so say how it ended even when nothing was written.
    pub asked: bool,
    /// Write it again, even from the same notes.
    pub refresh: bool,
}

const WRITING: &str = "Writing your briefing…";

#[derive(Debug)]
pub struct Loaded {
    /// The reply of `dt settings schema`, asked for once.
    pub schema: Result<Value, DtError>,
    pub get: Result<Value, DtError>,
    pub vault: Result<Value, DtError>,
    pub status: Result<Value, DtError>,
    pub conflicts: Result<Value, DtError>,
    pub llm: Result<Value, DtError>,
    pub tags: Result<Value, DtError>,
    pub agents: Result<Value, DtError>,
}

/// An answer that was not saved, or not all of it.
#[derive(Debug)]
pub struct Unsaved {
    pub error: DtError,
    /// What is left, when part of it was saved.
    pub left: Option<String>,
}

impl From<DtError> for Unsaved {
    fn from(error: DtError) -> Self {
        Unsaved { error, left: None }
    }
}

#[derive(Debug)]
pub struct Config {
    pub vault: Result<Value, DtError>,
    pub registry: Result<Value, DtError>,
    pub settings: Result<Value, DtError>,
}

#[derive(Debug)]
pub struct Polled {
    pub status: Result<Value, DtError>,
    pub todos: Result<Value, DtError>,
    /// Absent when only the status was refreshed.
    pub due: Option<Result<Value, DtError>>,
}

/// The windows, the tray and the notifications.
pub trait Shell {
    fn capture(&self, change: Box<dyn FnOnce(&mut Capture) + Send>);
    fn show_capture(&self);
    fn hide_capture(&self);
    fn check_in(&self, change: Box<dyn FnOnce(&mut CheckIn) + Send>);
    /// False where no overlay can be shown; the controller then notifies.
    fn show_check_in(&self) -> bool;
    fn hide_check_in(&self);
    /// Gives the card the keyboard.
    fn focus_check_in(&self);
    fn settings(&self, change: Box<dyn FnOnce(&mut settings::Settings) + Send>);
    fn show_settings(&self);
    fn hide_settings(&self);
    fn update(&self, change: Box<dyn FnOnce(&mut update::Update) + Send>);
    fn show_update(&self);
    fn hide_update(&self);
    fn issue(&self, change: Box<dyn FnOnce(&mut IssuePanel) + Send>);
    fn show_issue(&self);
    fn hide_issue(&self);
    fn editor(&self, change: Box<dyn FnOnce(&mut Editor) + Send>);
    fn show_editor(&self);
    fn hide_editor(&self);
    /// Reports writes to this file as `editor::Event::FileChanged`; `None` stops.
    fn watch(&self, file: Option<PathBuf>);
    fn tray(&self, model: TrayModel, icon: IconState);
    fn fallback(&self, fallback: Fallback);
    fn notify(&self, title: &str, body: &str);
    fn relaunch(&self);
    fn quit(&self);
}

pub type Job = Box<dyn FnOnce() + Send>;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
enum Timer {
    ShowSaving,
    CloseCapture,
    ClearToast,
    HideCheckIn,
    CloseIssue,
}

struct Prompt {
    question: Question,
    date: String,
    slot: String,
    seconds: u32,
    total: u32,
    typing: bool,
    hover: bool,
    saving: bool,
    /// Answered; the card may still be up.
    saved: bool,
    /// Asked for from the menu.
    asked: bool,
    /// The card's **⋯** menu is open.
    more: bool,
    /// The card is following the wrap-up being written.
    wrapping: bool,
    /// The issue the card's **Show** opens.
    issue: String,
}

/// How long a card waits for an answer: 0 keeps it open, anything else is at least 5 s.
fn card_seconds(asked: u64) -> u32 {
    if asked == 0 { 0 } else { asked.clamp(5, 3600) as u32 }
}

/// The settings the app itself acts on.
struct Prefs {
    dark: Option<bool>,
    open_meetings_in: String,
    skip_when_idle: bool,
    notifications: bool,
    auto_wrapup: bool,
    /// How long a card asked for from the menu waits.
    auto_dismiss: u64,
}

impl Default for Prefs {
    fn default() -> Self {
        Prefs {
            dark: None,
            open_meetings_in: "app".into(),
            skip_when_idle: true,
            notifications: true,
            auto_wrapup: true,
            auto_dismiss: 120,
        }
    }
}

pub struct Controller<S: Shell> {
    dt: Arc<dyn Dt>,
    pub shell: S,
    tx: Sender<Msg>,
    spawn: Box<dyn Fn(Job) + Send>,
    idle: Box<dyn Fn() -> Option<f64> + Send>,
    drafts: Drafts,
    /// Set where the app registered the global shortcut.
    pub hotkey: Option<String>,
    vault_id: String,
    vault: String,
    kinds: Vec<capture::Kind>,
    read_only: bool,
    clock: Option<VaultClock>,
    prefs: Prefs,
    panel: Panel,
    system_dark: Option<bool>,
    status: Value,
    todos: Vec<Todo>,
    problem: Option<String>,
    prompt: Option<Prompt>,
    writing: Option<Writing>,
    /// The day the app last started the briefing on schedule. `dt` says when to try again.
    briefed: Option<String>,
    /// The day the schedule's rollup was last started for.
    rolled: Option<String>,
    rolling: bool,
    /// The note a click on the last notification opens.
    note_click: Option<String>,
    /// The note the plan card's **Open** shows.
    briefing_note: String,
    capture_open: bool,
    /// A save from the panel is with `dt`.
    saving: bool,
    /// No tray: the fallback window stands in for it.
    windowed: bool,
    timers: Vec<(Instant, Timer)>,
    next_poll: Instant,
    next_config: Instant,
    next_second: Instant,
    now: Instant,
    updates: updates::Updates,
    evening: evening::Evening,
    editing: editing::Editing,
    /// What an update reads about this app before restarting it.
    pub health: Arc<Health>,
    /// `dt` speaks another version of the contract.
    mismatch: bool,
    /// Captures waiting for an update, on a read-only device.
    queued: Option<u64>,
}

/// What the settings window has asked for.
#[derive(Default)]
struct Panel {
    open: bool,
    schema: Option<Value>,
    base_hash: String,
    /// Changes go to `dt` one at a time, so each vault write checks against the one before.
    queue: VecDeque<settings::Change>,
    writing: bool,
    /// Counts changes; answers to questions asked before the last one are out of date.
    changes: u64,
    /// Refused because the vault had changed.
    refused: Vec<settings::Change>,
    /// Say so once the new values are here.
    stale: bool,
}

/// `dt settings set` or `unset` for one change.
fn change_args(change: &settings::Change, base_hash: &str) -> Vec<String> {
    let verb = if change.value.is_some() { "set" } else { "unset" };
    let mut args: Vec<String> =
        ["settings", verb, "--scope", change.scope.name(), "--key", &change.key].map(str::to_owned).into();
    match &change.value {
        // `dt` reads a text setting as written, and anything else as YAML.
        Some(Value::String(text)) => args.extend(["--value".into(), text.clone()]),
        Some(value) => args.extend(["--value".into(), value.to_string()]),
        None => {}
    }
    if change.scope == settings::Scope::Vault && !base_hash.is_empty() {
        args.extend(["--base-hash".into(), base_hash.to_owned()]);
    }
    args
}

/// Everything the settings window shows. Each question is its own `dt` run, so they go
/// out together.
fn read_settings(dt: &dyn Dt, schema: Option<Value>) -> Loaded {
    std::thread::scope(|scope| {
        let ask = |args: &'static [&'static str]| scope.spawn(move || dt.call(args, None));
        let joined = |asked: ScopedJoinHandle<'_, Result<Value, DtError>>| {
            asked.join().unwrap_or_else(|_| Err(DtError::new("failed", "dt could not be asked")))
        };
        let schema = match schema {
            Some(schema) => Ok(schema),
            None => joined(ask(&["settings", "schema"])),
        };
        let get = ask(&["settings", "get"]);
        let vault = ask(&["vault", "show"]);
        let status = ask(&["status"]);
        let conflicts = ask(&["conflicts"]);
        let llm = ask(&["llm", "status"]);
        let tags = ask(&["tags", "list"]);
        let agents = ask(&["harness", "detect"]);
        Loaded {
            schema,
            get: joined(get),
            vault: joined(vault),
            status: joined(status),
            conflicts: joined(conflicts),
            llm: joined(llm),
            tags: joined(tags),
            agents: joined(agents),
        }
    })
}

/// `Mon 9 Mar` for `2026-03-09`.
fn day_label(date: &str) -> String {
    Moment::parse(&format!("{date}T00:00:00")).map(Moment::day_label).unwrap_or_else(|| date.to_owned())
}

/// With its first letter raised, as a sentence on screen starts.
fn sentence(text: &str) -> String {
    let mut text = text.to_owned();
    if let Some(first) = text.get_mut(0..1) {
        first.make_ascii_uppercase();
    }
    text
}

fn texts(list: &Value) -> Vec<String> {
    list.as_array().into_iter().flatten().filter_map(|v| v.as_str().map(str::to_owned)).collect()
}

fn told(error: &DtError) -> String {
    sentence(&error.message)
}

/// `due today`, `overdue`, `due 03-12`.
fn todo_note(item: &Value, today: &str) -> String {
    match item["due"].as_str() {
        None => String::new(),
        Some(due) if due == today => "due today".into(),
        Some(due) if due < today => "overdue".into(),
        Some(due) => format!("due {}", due.get(5..).unwrap_or(due)),
    }
}

fn todos_from(reply: &Value, today: &str) -> Vec<Todo> {
    let items = reply["todos"].as_array().into_iter().flatten();
    items
        .filter_map(|item| {
            let id = item["id"].as_str()?.to_owned();
            let text = item["text"].as_str()?;
            // The due date is said in words after it.
            let text = text.split(" 📅 ").next().unwrap_or(text).trim().to_owned();
            Some(Todo { id, text, note: todo_note(item, today) })
        })
        .collect()
}

impl<S: Shell> Controller<S> {
    pub fn new(
        dt: Arc<dyn Dt>,
        shell: S,
        tx: Sender<Msg>,
        spawn: Box<dyn Fn(Job) + Send>,
        idle: Box<dyn Fn() -> Option<f64> + Send>,
        drafts: Drafts,
        now: Instant,
    ) -> Self {
        Controller {
            dt,
            shell,
            tx,
            spawn,
            idle,
            drafts,
            hotkey: None,
            vault_id: String::new(),
            vault: String::new(),
            kinds: capture::builtin_kinds(),
            read_only: false,
            clock: None,
            prefs: Prefs::default(),
            panel: Panel::default(),
            system_dark: None,
            status: Value::Null,
            todos: Vec::new(),
            problem: None,
            prompt: None,
            writing: None,
            briefed: None,
            rolled: None,
            rolling: false,
            note_click: None,
            briefing_note: String::new(),
            capture_open: false,
            saving: false,
            windowed: false,
            timers: Vec::new(),
            next_poll: now,
            next_config: now,
            next_second: now,
            now,
            updates: updates::Updates::new(now),
            evening: evening::Evening::default(),
            editing: editing::Editing::default(),
            health: Arc::default(),
            mismatch: false,
            queued: None,
        }
    }

    /// The appearance to draw with: the setting, else what the system prefers.
    fn dark(&self) -> Option<bool> {
        self.prefs.dark.or(self.system_dark)
    }

    /// A change applies at once to what is on screen.
    fn apply_theme(&self) {
        let dark = self.dark();
        self.shell.capture(Box::new(move |s| s.dark = dark));
        self.shell.check_in(Box::new(move |s| s.dark = dark));
        self.shell.issue(Box::new(move |s| s.dark = dark));
        self.shell.editor(Box::new(move |s| s.dark = dark));
        let unknown = cfg!(target_os = "linux") && self.system_dark.is_none();
        self.shell.settings(Box::new(move |s| (s.dark, s.theme_unknown) = (dark, unknown)));
    }

    /// Runs `work` off this thread and brings its answer back as a message.
    fn background(&self, work: impl FnOnce(&dyn Dt) -> Done + Send + 'static) {
        let (dt, tx) = (self.dt.clone(), self.tx.clone());
        (self.spawn)(Box::new(move || {
            let _ = tx.send(Msg::Done(work(dt.as_ref())));
        }));
    }

    fn load_config(&mut self) {
        self.next_config = self.now + CONFIG_AGE;
        self.background(|dt| {
            Done::Config(Box::new(Config {
                vault: dt.call(&["vault", "show"], None),
                registry: dt.call(&["registry"], None),
                settings: dt.call(&["settings", "get"], None),
            }))
        });
    }

    fn poll(&mut self, with_due: bool) {
        let idle = self.prefs.skip_when_idle.then(|| (self.idle)()).flatten();
        self.background(move |dt| {
            // `due` first: the status then includes what it recorded.
            let due = with_due.then(|| match idle {
                Some(seconds) => dt.call(&["due", "--idle-seconds", &format!("{seconds:.0}")], None),
                None => dt.call(&["due"], None),
            });
            Done::Polled(Box::new(Polled {
                status: dt.call(&["status"], None),
                todos: dt.call(&["todo", "list"], None),
                due,
            }))
        });
    }

    /// Call often; everything timed happens here.
    pub fn tick(&mut self, now: Instant) {
        self.now = now;
        if now >= self.next_config {
            self.load_config();
        }
        if now >= self.next_poll {
            self.next_poll = now + POLL;
            self.poll(true);
            // Another device may have changed something.
            if self.panel.open {
                self.load_settings();
            }
        }
        while now >= self.next_second {
            self.next_second += Duration::from_secs(1);
            // After a sleep, one step is enough.
            if now.saturating_duration_since(self.next_second) > Duration::from_secs(5) {
                self.next_second = now + Duration::from_secs(1);
            }
            self.second();
        }
        self.tick_updates(now);
        self.tick_editor(now);
        let due: Vec<Timer> = self.timers.iter().filter(|(at, _)| *at <= now).map(|(_, t)| *t).collect();
        self.timers.retain(|(at, _)| *at > now);
        for timer in due {
            self.fire(timer);
        }
        self.report_health();
    }

    /// Why an update should not restart the app right now (§16.5).
    fn report_health(&self) {
        let busy = if self.prompt.as_ref().is_some_and(|p| !p.saved) {
            Some("a check-in is open")
        } else if self.saving {
            Some("a capture is being saved")
        } else if self.capture_open {
            Some("quick capture is open")
        } else if self.panel.writing {
            Some("settings are being saved")
        } else if self.writing.is_some() {
            Some("the briefing is being written")
        } else if self.evening.wrapping.is_some() || self.evening.regenerating.is_some() {
            Some("the wrap-up is being written")
        } else if self.rolling || self.evening.writing_week.is_some() {
            Some("the weekly rollup is being written")
        } else if self.retrying_issue() {
            Some("a summary is being retried")
        } else {
            self.editor_busy()
        };
        self.health.set_busy(busy);
    }

    fn after(&mut self, delay: Duration, timer: Timer) {
        self.cancel(timer);
        self.timers.push((self.now + delay, timer));
    }

    fn cancel(&mut self, timer: Timer) {
        self.timers.retain(|(_, t)| *t != timer);
    }

    fn fire(&mut self, timer: Timer) {
        match timer {
            Timer::ShowSaving => self.shell.capture(Box::new(|s| {
                if matches!(s.phase, capture::Phase::Saving { .. }) {
                    s.phase = capture::Phase::Saving { slow: true };
                }
            })),
            Timer::CloseCapture => self.close_capture(),
            Timer::ClearToast => self.shell.capture(Box::new(|s| s.toast = None)),
            Timer::HideCheckIn => {
                self.prompt = None;
                self.shell.hide_check_in();
            }
            Timer::CloseIssue => self.close_issue(),
        }
    }

    fn second(&mut self) {
        let Some(prompt) = &mut self.prompt else { return };
        if prompt.total == 0 || prompt.typing || prompt.hover || prompt.more || prompt.saving || prompt.saved {
            return;
        }
        prompt.seconds = prompt.seconds.saturating_sub(1);
        let left = prompt.seconds;
        if left == 0 {
            self.dismiss(String::new(), false);
        } else {
            self.shell.check_in(Box::new(move |s| s.seconds = left));
        }
    }

    pub fn handle(&mut self, msg: Msg) {
        match msg {
            // On Wayland the hotkey is a compositor bind that runs `dt capture`, so a
            // plain request to open counts as the hotkey too.
            Msg::Hotkey | Msg::OpenCapture(None) => match &self.prompt {
                Some(prompt) if !prompt.saved => self.shell.focus_check_in(),
                _ => self.open_capture(None),
            },
            Msg::OpenCapture(kind) => self.open_capture(kind),
            Msg::Capture(event) => self.on_capture(event),
            Msg::CheckIn(event) => self.on_check_in(event),
            Msg::Tray(id) => self.on_tray(&id),
            Msg::NoTray => {
                self.health.set_tray(false);
                self.windowed = true;
                self.show_fallback();
            }
            Msg::NotificationClicked => match (&self.prompt, self.updates.click, self.evening.click.take()) {
                (Some(prompt), ..) if !prompt.saved => self.shell.focus_check_in(),
                (_, Some(showing), _) => self.open_update_window(showing),
                (_, None, Some(issue)) => self.open_issue(issue),
                (_, None, None) => match self.note_click.take() {
                    Some(path) => self.open_note(path),
                    None => self.open_capture(None),
                },
            },
            Msg::SystemTheme(dark) => {
                self.system_dark = dark;
                self.apply_theme();
                self.refresh_tray();
            }
            Msg::Reload => {
                self.load_config();
                self.poll(false);
            }
            Msg::OpenSettings => self.open_settings(),
            Msg::Settings(event) => self.on_settings(event),
            Msg::Relaunch => {
                self.keep_note_draft();
                self.shell.relaunch();
            }
            Msg::Quit => {
                self.keep_note_draft();
                self.shell.quit();
            }
            Msg::Update(event) => self.on_update(event),
            Msg::Issue(event) => self.on_issue(event),
            Msg::Editor(event) => self.on_editor(event),
            Msg::OpenEditor(path) => self.open_editor(path),
            Msg::Done(done) => self.on_done(done),
        }
        self.report_health();
    }

    // --- quick capture -----------------------------------------------------------

    fn stamp(&self) -> (String, String) {
        match self.clock {
            Some(clock) => {
                let now = clock.now(self.now);
                (now.stamp(), now.year.to_string())
            }
            None => (String::new(), String::new()),
        }
    }

    fn time(&self) -> String {
        self.clock.map(|c| c.now(self.now).time_label()).unwrap_or_default()
    }

    fn open_capture(&mut self, kind: Option<String>) {
        if self.capture_open {
            if let Some(kind) = kind {
                self.shell.capture(Box::new(move |s| {
                    if let Some(tab) = s.tab_named(&kind) {
                        s.set_tab(tab);
                    }
                }));
            }
            self.cancel(Timer::CloseCapture);
            self.shell.show_capture();
            return;
        }
        self.capture_open = true;
        // The panel still holds what is being saved; starting over would offer it twice.
        if self.saving {
            self.shell.show_capture();
            return;
        }
        let draft = self.drafts.load(&self.vault_id);
        let (stamp, year) = self.stamp();
        let (vault, kinds, read_only) = (self.vault.clone(), self.kinds.clone(), self.read_only);
        let (meetings, dark) = (self.prefs.open_meetings_in.clone(), self.dark());
        let problem = self.problem.clone();
        let queued = self.queued.map(|n| n as usize);
        self.shell.capture(Box::new(move |s| {
            s.reset();
            s.fallback = None;
            s.queued = queued;
            (s.vault, s.stamp, s.year) = (vault, stamp, year);
            (s.kinds, s.read_only, s.open_meetings_in, s.dark) = (kinds, read_only, meetings, dark);
            if let Some(draft) = draft {
                s.tab = s.tab_named(&draft.kind).unwrap_or(0);
                s.text = rune::TextEdit::new(draft.text);
                s.draft_from = Some(draft.time);
                if s.tab == 0 {
                    s.edited();
                }
            }
            if let Some(tab) = kind.and_then(|k| s.tab_named(&k)) {
                s.set_tab(tab);
            }
            if let Some(problem) = problem {
                s.phase = capture::Phase::Error(problem);
            }
        }));
        self.shell.show_capture();
        // The date and the registry may have moved on since the last poll.
        self.poll(false);
    }

    fn close_capture(&mut self) {
        self.cancel(Timer::CloseCapture);
        self.cancel(Timer::ClearToast);
        self.cancel(Timer::ShowSaving);
        self.capture_open = false;
        self.shell.hide_capture();
        if self.windowed {
            self.show_fallback();
        }
    }

    fn keep_draft(&self, kind: String, text: String) {
        let result = if text.trim().is_empty() {
            self.drafts.clear(&self.vault_id);
            Ok(())
        } else {
            self.drafts.save(&self.vault_id, &Draft { kind, text, time: self.time() })
        };
        if let Err(error) = result {
            eprintln!("draft: {error}");
        }
    }

    fn on_capture(&mut self, event: capture::Event) {
        match event {
            capture::Event::Save(request) => {
                self.saving = true;
                self.cancel(Timer::CloseCapture);
                self.after(SLOW, Timer::ShowSaving);
                self.background(move |dt| {
                    let args: Vec<&str> = request.args.iter().map(String::as_str).collect();
                    let result = dt.call(&args, request.stdin.as_deref());
                    Done::Saved(request, result)
                });
            }
            capture::Event::Close => self.close_capture(),
            capture::Event::Changed { kind, text } => {
                // Something new has been started: the close after a save no longer applies.
                self.cancel(Timer::CloseCapture);
                self.keep_draft(kind, text);
            }
            capture::Event::ClearDraft => self.drafts.clear(&self.vault_id),
            capture::Event::ReadClipboard => {
                self.background(|dt| Done::Clipboard(dt.call(&["clipboard"], None)));
            }
            capture::Event::Settings => {
                self.close_capture();
                self.open_settings();
            }
            capture::Event::OpenNote(path) => {
                self.close_capture();
                self.action(None, vec!["edit".into(), "--".into(), path]);
            }
            capture::Event::UpdateNow => {
                self.close_capture();
                self.apply_update("manual");
            }
        }
    }

    fn saved(&mut self, request: Request, result: Result<Value, DtError>) {
        self.cancel(Timer::ShowSaving);
        self.saving = false;
        let reply = match result {
            Ok(reply) => reply,
            Err(error) => {
                let read_only = matches!(error.code.as_str(), "read_only" | "schema_too_new");
                let message = told(&error);
                if !self.capture_open {
                    // Closed while saving: the draft is still there, so say so.
                    self.shell.notify("Couldn't save", &format!("Your text is kept as a draft. {message}"));
                }
                self.shell.capture(Box::new(move |s| {
                    s.read_only |= read_only;
                    s.phase = capture::Phase::Error(message);
                }));
                return;
            }
        };
        self.drafts.clear(&self.vault_id);
        if !self.capture_open {
            // Closed while saving: nothing to confirm on, and the next open starts clean.
            self.shell.capture(Box::new(Capture::reset));
            self.poll(false);
            return;
        }
        let done = capture::saved(&request, &reply);
        let redacted = reply["redactions"].as_array().is_some_and(|r| !r.is_empty());
        let stays = redacted || !done.notes.is_empty();
        if request.keep_open {
            let line = done.line;
            self.shell.capture(Box::new(move |s| {
                let tab = s.tab;
                s.reset();
                s.tab = tab;
                s.toast = Some(line);
            }));
            self.after(TOAST, Timer::ClearToast);
        } else {
            self.shell.capture(Box::new(move |s| {
                s.draft_from = None;
                s.phase = capture::Phase::Saved(done);
            }));
            // Something to read keeps the panel up until Esc.
            if !stays {
                self.after(CLOSE_AFTER_SAVE, Timer::CloseCapture);
            }
        }
        self.poll(false);
    }

    // --- check-in ----------------------------------------------------------------

    fn prompt_from(&mut self, due: &Value) {
        let Some(found) = due["due"].as_array().and_then(|d| d.first()) else { return };
        let text = |name: &str| found[name].as_str().unwrap_or_default().to_owned();
        let question = Question::from_kind(&text("kind"));
        let seconds = card_seconds(found["auto_dismiss_seconds"].as_u64().unwrap_or(120));
        let (date, slot) = (text("date"), text("slot"));
        // A plan or wrap-up card asked for from the menu is the scheduled one too.
        if let Some(open) = &mut self.prompt
            && open.question == question
            && question != Question::CheckIn
            && open.date == date
            && open.slot.is_empty()
            && !open.saved
        {
            open.slot = slot;
            self.ack("shown");
            return;
        }
        // A card being answered is not replaced, and the same slot never starts over.
        let busy = |p: &Prompt| (p.typing && !p.saved) || p.saving || (p.date == date && p.slot == slot);
        if self.prompt.as_ref().is_some_and(busy) {
            return;
        }
        self.show_prompt(question, date, slot, seconds);
    }

    fn show_prompt(&mut self, question: Question, date: String, slot: String, seconds: u32) {
        self.prompt = Some(Prompt {
            question,
            date: date.clone(),
            slot,
            seconds,
            total: seconds,
            typing: false,
            hover: false,
            saving: false,
            saved: false,
            asked: false,
            more: false,
            wrapping: false,
            issue: String::new(),
        });
        self.cancel(Timer::HideCheckIn);
        // Recorded as soon as it shows, so a restart does not ask twice.
        self.ack("shown");
        let busy = (question == Question::Plan && self.writing.as_ref().is_some_and(|w| w.date == date))
            .then(|| WRITING.to_owned());
        let day = day_label(&date);
        let (vault, dark) = (self.vault.clone(), self.dark());
        let hotkey = self.hotkey.clone();
        let can_wrap = question == Question::Wrapup && !self.read_only && !self.mismatch;
        self.shell.check_in(Box::new(move |s| {
            let out = s.out.clone();
            let fresh = CheckIn {
                question,
                vault,
                day,
                dark,
                seconds,
                total: seconds,
                busy,
                can_wrap,
                out,
                ..CheckIn::default()
            };
            *s = fresh;
            if let Some(hotkey) = hotkey {
                s.hotkey = hotkey;
            }
        }));
        if !self.shell.show_check_in() {
            self.notify(question.text(), "Open to answer.");
        }
    }

    fn ack(&self, result: &'static str) {
        // A card asked for from the menu has no slot to answer.
        let Some(prompt) = self.prompt.as_ref().filter(|p| !p.slot.is_empty()) else { return };
        let (slot, date) = (prompt.slot.clone(), prompt.date.clone());
        self.background(move |dt| {
            Done::Action(None, dt.call(&["ack", "--slot", &slot, "--date", &date, "--result", result], None))
        });
    }

    /// Skip, Esc or the countdown running out. Typed words go to the capture draft.
    /// None of them stops the wrap-up: **Not now** does.
    fn dismiss(&mut self, text: String, by_hand: bool) {
        if !text.is_empty() {
            self.add_to_draft(text);
        }
        self.ack("ignored");
        let wrap = self.prompt.as_ref().filter(|p| p.question == Question::Wrapup && !p.saved);
        if let Some(prompt) = wrap.filter(|_| !self.read_only && !self.mismatch) {
            let (date, asked) = (prompt.date.clone(), prompt.asked);
            let owed = self.evening.owed.as_ref() == Some(&date);
            if by_hand && (asked || self.prefs.auto_wrapup) {
                return self.card_wraps(true);
            }
            self.prompt = None;
            self.shell.hide_check_in();
            // Nobody there: written only if this device is the one to write it now.
            if asked {
                self.wrap(date, true);
            } else if owed {
                self.wrap_due(date, true);
            }
            return;
        }
        self.prompt = None;
        self.shell.hide_check_in();
    }

    /// Puts an unanswered card away for another, keeping its words.
    fn set_aside(&mut self) {
        if self.prompt.as_ref().is_some_and(|p| !p.saved && !p.saving) {
            let (tx, rx) = std::sync::mpsc::channel();
            self.shell.check_in(Box::new(move |s| {
                let _ = tx.send(s.text.text.trim().to_owned());
            }));
            let typed: String = rx.try_recv().unwrap_or_default();
            if !typed.is_empty() {
                self.add_to_draft(typed);
            }
            self.ack("ignored");
        }
        self.prompt = None;
    }

    /// Adds words to what quick capture is holding, on screen or as a draft.
    fn add_to_draft(&mut self, text: String) {
        let joined = |held: &str| if held.is_empty() { text.clone() } else { format!("{held}\n{text}") };
        if self.capture_open {
            let words = text.clone();
            self.shell.capture(Box::new(move |s| {
                let held = &s.text.text;
                let all = if held.is_empty() { words } else { format!("{held}\n{words}") };
                s.text = rune::TextEdit::new(all);
                s.edited();
            }));
            return;
        }
        match self.drafts.load(&self.vault_id) {
            Some(draft) => self.keep_draft(draft.kind, joined(&draft.text)),
            None => self.keep_draft(self.kinds[0].name.clone(), joined("")),
        }
    }

    fn on_check_in(&mut self, event: checkin::Event) {
        let Some(prompt) = &mut self.prompt else { return };
        match event {
            checkin::Event::Clicked => self.shell.focus_check_in(),
            checkin::Event::Typed => prompt.typing = true,
            checkin::Event::Open => {
                let path = self.briefing_note.clone();
                self.open_note(path);
            }
            checkin::Event::Hover(over) => prompt.hover = over,
            checkin::Event::More(open) => {
                prompt.more = open;
                self.shell.check_in(Box::new(move |s| s.more = open));
            }
            checkin::Event::NotNow => {
                if !prompt.saving && !prompt.saved {
                    let (tx, rx) = std::sync::mpsc::channel();
                    self.shell.check_in(Box::new(move |s| {
                        let _ = tx.send(s.text.text.trim().to_owned());
                    }));
                    self.not_now(rx.try_recv().unwrap_or_default());
                }
            }
            checkin::Event::Close => {
                self.prompt = None;
                self.cancel(Timer::HideCheckIn);
                self.shell.hide_check_in();
            }
            checkin::Event::Show => {
                let issue = std::mem::take(&mut prompt.issue);
                self.prompt = None;
                self.shell.hide_check_in();
                self.open_issue(issue);
            }
            checkin::Event::Skip(_) if prompt.saving || prompt.saved => {}
            checkin::Event::Skip(text) => self.dismiss(text, true),
            checkin::Event::Save(text) => {
                if prompt.saving || prompt.saved {
                    return;
                }
                // **Save and wrap up** with nothing typed only wraps up.
                if text.is_empty() {
                    self.ack("saved");
                    return self.card_wraps(true);
                }
                prompt.saving = true;
                let question = prompt.question;
                let kinds = self.kinds.clone();
                self.background(move |dt| Done::Answered(answer(dt, question, &kinds, &text)));
            }
        }
    }

    fn answered(&mut self, result: Result<String, Unsaved>) {
        let Some(prompt) = &mut self.prompt else { return };
        prompt.saving = false;
        match result {
            Ok(line) => {
                prompt.saved = true;
                let wraps = prompt.question == Question::Wrapup && !self.read_only && !self.mismatch;
                self.ack("saved");
                if wraps {
                    self.card_wraps(true);
                    return self.poll(false);
                }
                self.shell.check_in(Box::new(move |s| s.saved = Some(line)));
                self.after(TOAST, Timer::HideCheckIn);
                self.poll(false);
            }
            Err(Unsaved { error, left }) => {
                prompt.typing = true;
                let message = told(&error);
                self.shell.check_in(Box::new(move |s| {
                    if let Some(left) = left {
                        s.text = rune::TextEdit::new(left);
                    }
                    s.error = Some(message);
                    s.typing = true;
                }));
            }
        }
    }

    // --- the morning flow --------------------------------------------------------

    /// Writes what `dt due` says this device should write now.
    fn run_due(&mut self, due: &Value) {
        let flows: Vec<&Value> = due["flows"].as_array().into_iter().flatten().collect();
        for flow in flows.iter().filter(|flow| flow["kind"] == "wrapup") {
            let date = flow["date"].as_str().unwrap_or_default().to_owned();
            if !date.is_empty() {
                self.wrap_due(date, flow["role"] == "retry");
            }
        }
        // A wrap-up that is due or running writes the rollup itself: two would pay twice.
        let wrapping = self.evening.wrapping.is_some() || flows.iter().any(|flow| flow["kind"] == "wrapup");
        for flow in flows.iter().filter(|flow| flow["kind"] == "weekly" && !wrapping) {
            let date = flow["date"].as_str().unwrap_or_default().to_owned();
            if date.is_empty() || (flow["role"] != "retry" && self.rolled.as_ref() == Some(&date)) {
                continue;
            }
            self.rolled = Some(date.clone());
            self.write_rollup(date);
        }
        for flow in flows.iter().filter(|flow| flow["kind"] == "plan") {
            let date = flow["date"].as_str().unwrap_or_default().to_owned();
            // Once a day; a failure that can pass comes back as a retry when its time is up.
            if date.is_empty() || (flow["role"] != "retry" && self.briefed.as_ref() == Some(&date)) {
                continue;
            }
            self.briefed = Some(date.clone());
            self.write_briefing(Writing { date, asked: false, refresh: false });
        }
    }

    /// The schedule's catch-up, where no wrap-up wrote the week.
    fn write_rollup(&mut self, date: String) {
        if self.rolling {
            return;
        }
        self.rolling = true;
        self.background(move |dt| {
            let result = dt.call_long(&["week", "--headless", "--if-not-done", "--date", date.as_str()]);
            Done::RolledUp(result)
        });
    }

    /// Starts `dt plan` off to one side: it asks the model and may take minutes.
    fn write_briefing(&mut self, writing: Writing) {
        if self.writing.is_some() {
            return;
        }
        self.writing = Some(writing.clone());
        if self.open_plan_card(&writing.date) {
            self.shell.check_in(Box::new(|s| {
                s.busy = Some(WRITING.into());
                s.briefing = None;
            }));
        }
        self.background(move |dt| {
            let mut args = vec!["plan", "--headless", "--date", writing.date.as_str()];
            // Asking from the menu writes it again; the schedule writes it once.
            if writing.refresh {
                args.push("--refresh");
            } else if !writing.asked {
                args.push("--if-not-done");
            }
            let result = dt.call_long(&args);
            Done::Planned(writing, result)
        });
    }

    fn open_plan_card(&self, date: &str) -> bool {
        self.prompt.as_ref().is_some_and(|p| p.question == Question::Plan && p.date == date && !p.saved)
    }

    /// **Plan my day**: the briefing and the question, on this device, now.
    fn plan_my_day(&mut self) {
        let date = self.status["date"].as_str().unwrap_or_default().to_owned();
        if date.is_empty() || self.read_only || self.mismatch {
            return;
        }
        // A card that is being answered stays; the briefing is written all the same.
        if !self.prompt.as_ref().is_some_and(|p| p.typing || p.saving) {
            if !self.open_plan_card(&date) {
                let seconds = card_seconds(self.prefs.auto_dismiss);
                self.show_prompt(Question::Plan, date.clone(), String::new(), seconds);
            }
            self.shell.focus_check_in();
        }
        self.write_briefing(Writing { date, asked: true, refresh: false });
    }

    fn planned(&mut self, writing: Writing, result: Result<Value, DtError>) {
        self.writing = None;
        let reply = match result {
            Ok(reply) => reply,
            Err(error) => serde_json::json!({"status": "failed", "message": told(&error)}),
        };
        let status = reply["status"].as_str().unwrap_or_default();
        let path = reply["path"].as_str().unwrap_or_default().to_owned();
        let message = sentence(reply["message"].as_str().unwrap_or_default());
        let parts = &reply["standup"];
        let line = |name: &str| parts[name].as_str().unwrap_or_default().to_owned();
        let found = match status {
            "ran" | "skipped" => parts.is_object().then(|| Briefing::Ready {
                yesterday: line("yesterday"),
                today: line("today"),
                blockers: line("blockers"),
            }),
            "issue" => Some(Briefing::Attention(message.clone())),
            "retry_later" => Some(Briefing::Note(format!("{message}. Trying again by itself."))),
            _ => Some(Briefing::Note(message.clone())),
        };
        if self.open_plan_card(&writing.date) {
            self.briefing_note.clone_from(&path);
            // Time to read it before the card leaves.
            if let Some(prompt) = &mut self.prompt {
                prompt.seconds = prompt.total;
            }
            self.shell.check_in(Box::new(move |s| {
                s.busy = None;
                s.briefing = found;
                s.seconds = s.total;
            }));
        } else {
            let day = format!("{} · {}", self.vault, day_label(&writing.date));
            let said = match status {
                "ran" => Some(("Briefing ready", day)),
                // The issue has its own notification, which the poll below sends.
                "issue" => {
                    if writing.asked {
                        self.say_again(&reply);
                    }
                    None
                }
                "unavailable" | "failed" if writing.asked => Some(("Couldn't write the briefing", message)),
                _ => None,
            };
            if let Some((title, body)) = said {
                self.notify(title, &body);
                self.note_click = (!path.is_empty()).then_some(path);
            }
        }
        self.poll(false);
    }

    fn open_note(&self, path: String) {
        if !path.is_empty() {
            self.action(None, vec!["edit".into(), "--".into(), path]);
        }
    }

    // --- tray --------------------------------------------------------------------

    fn action_quietly(&self, args: &[&str]) {
        self.action(None, args.iter().map(|a| (*a).to_owned()).collect());
    }

    fn action(&self, say: Option<&str>, args: Vec<String>) {
        let say = say.map(str::to_owned);
        self.background(move |dt| {
            let args: Vec<&str> = args.iter().map(String::as_str).collect();
            Done::Action(say, dt.call(&args, None))
        });
    }

    fn on_tray(&mut self, id: &str) {
        let run = |args: &[&str]| args.iter().map(|a| (*a).to_owned()).collect::<Vec<_>>();
        match id.split_once(':').unwrap_or((id, "")) {
            ("plan", _) => self.plan_my_day(),
            ("wrapup", _) => self.wrap_my_day(),
            ("regen", what) => self.regenerate(what),
            ("issue", id) => self.open_issue(id.into()),
            ("capture", "") => self.open_capture(None),
            ("capture", kind) => self.open_capture(Some(kind.into())),
            ("edit", _) => self.action(None, run(&["edit", "today"])),
            ("obsidian", _) => self.action(None, run(&["edit", "today", "--open", "obsidian"])),
            ("todo", todo) => {
                let done = self.todos.iter().find(|t| t.id == todo).map(|t| format!("Done: {}", t.text));
                self.action(done.as_deref(), run(&["todo", "done", todo]));
            }
            ("settings", _) => self.open_settings(),
            ("resume", _) => self.action(None, run(&["pause", "--off"])),
            ("pause", "today") => self.action(None, run(&["pause", "--today"])),
            ("pause", length) => self.action(None, run(&["pause", "--for", length])),
            ("quit", _) => self.shell.quit(),
            ("update", what) => self.on_update_item(what),
            _ => {}
        }
    }

    fn paused_label(&self) -> Option<String> {
        let until = Moment::parse(self.status["paused_until"].as_str()?)?;
        Some(if until.hour == 0 && until.minute == 0 {
            "Paused for today".into()
        } else {
            format!("Check-ins paused until {}", until.time_label())
        })
    }

    fn refresh_tray(&mut self) {
        let paused = self.paused_label();
        let done =
            self.status["plan_done"].as_bool() == Some(true) || self.status["wrapup_done"].as_bool() == Some(true);
        let attention = self.attention();
        let icon = if !attention.is_empty() {
            IconState::Attention
        } else if paused.is_some() {
            IconState::Paused
        } else if done {
            IconState::Done
        } else {
            IconState::Normal
        };
        let model = TrayModel {
            vault: self.vault.clone(),
            problem: self.problem.clone(),
            hotkey: self.hotkey.clone(),
            paused,
            todos: self.todos.clone(),
            entries: self.status["entries_today"].as_u64().unwrap_or(0),
            can_plan: !self.vault.is_empty() && !self.read_only && !self.mismatch,
            update: self.update_item(),
            attention,
        };
        self.shell.tray(model, icon);
        if self.windowed && !self.capture_open {
            self.show_fallback();
        }
    }

    fn show_fallback(&mut self) {
        if self.capture_open {
            return;
        }
        let attention = self.attention().into_iter().map(|(id, _)| id).collect();
        self.shell.fallback(Fallback {
            attention,
            todos: self.todos.len(),
            entries: self.status["entries_today"].as_u64().unwrap_or(0),
            paused: self.paused_label().is_some(),
        });
    }

    // --- settings ----------------------------------------------------------------

    fn open_settings(&mut self) {
        self.panel.open = true;
        // Nothing half-typed or said last time is carried over.
        self.shell.settings(Box::new(|s| {
            s.edits.clear();
            s.errors.clear();
            s.notes.clear();
            s.adding = None;
            s.custom = false;
            s.show_setup = false;
            s.stale = false;
            s.tested = Value::Null;
            s.tested_agent = None;
            s.path_for = None;
            s.aliasing = None;
        }));
        self.panel.refused.clear();
        self.panel.stale = false;
        self.apply_theme();
        self.show_in_settings();
        self.shell.show_settings();
        self.load_settings();
    }

    fn load_settings(&mut self) {
        let (schema, asked) = (self.panel.schema.clone(), self.panel.changes);
        self.background(move |dt| Done::Settings(asked, Box::new(read_settings(dt, schema))));
    }

    fn settings_loaded(&mut self, asked: u64, loaded: Loaded) {
        // A change on its way would be shown undone; another load follows it.
        if self.panel.writing || asked != self.panel.changes {
            return;
        }
        let (schema, get, vault) = match (loaded.schema, loaded.get, loaded.vault) {
            (Ok(schema), Ok(get), Ok(vault)) => (schema, get, vault),
            (Err(error), ..) | (_, Err(error), _) | (.., Err(error)) => {
                let message = told(&error);
                self.shell.settings(Box::new(move |s| s.problem = Some(message)));
                return;
            }
        };
        let conflicts = loaded.conflicts.map(|reply| texts(&reply["conflicts"])).unwrap_or_default();
        let data = settings::Data {
            schema: schema["schema"]["properties"].clone(),
            choices: schema["choices"].clone(),
            vault: get["vault_values"].clone(),
            device: get["device_values"].clone(),
            base_hash: get["base_hash"].as_str().unwrap_or_default().to_owned(),
            problems: texts(&get["problems"]),
            info: vault,
            tags: loaded.tags.unwrap_or_default(),
            status: loaded.status.unwrap_or_default(),
            conflicts,
            llm: loaded.llm.unwrap_or_else(|error| serde_json::json!({"error": {"message": told(&error)}})),
            agents: loaded.agents.unwrap_or_else(|error| serde_json::json!({"error": {"message": told(&error)}})),
        };
        self.panel.schema = Some(schema);
        self.panel.base_hash.clone_from(&data.base_hash);
        let stale = std::mem::take(&mut self.panel.stale);
        let idle = (self.idle)().is_some();
        self.shell.settings(Box::new(move |s| {
            s.load(data);
            s.stale |= stale;
            s.idle_available = idle;
        }));
    }

    fn on_settings(&mut self, event: settings::Event) {
        match event {
            settings::Event::Change(change) => {
                // Something newer has been asked for than what was refused.
                self.panel.refused.clear();
                self.panel.stale = false;
                if change.key == "appearance" {
                    self.prefs.dark = match change.value.as_ref().and_then(Value::as_str) {
                        Some("light") => Some(false),
                        Some("dark") => Some(true),
                        _ => None,
                    };
                    self.apply_theme();
                    self.refresh_tray();
                }
                self.panel.changes += 1;
                self.panel.queue.push_back(change);
                self.write_next();
            }
            settings::Event::Reapply => {
                self.panel.changes += 1;
                self.panel.queue.extend(self.panel.refused.drain(..));
                self.write_next();
            }
            settings::Event::Pause("off") => self.on_tray("resume"),
            settings::Event::Pause(length) => self.on_tray(&format!("pause:{length}")),
            settings::Event::BackupNow => {
                self.shell.settings(Box::new(|s| {
                    s.errors.remove("backup.run");
                }));
                self.background(|dt| Done::BackedUp(dt.call(&["backup"], None)));
            }
            settings::Event::OpenNote(path) => self.action(None, vec!["edit".into(), "--".into(), path]),
            settings::Event::AcceptTag(tag) => self.change_tags(vec!["accept".into(), tag]),
            settings::Event::AliasTag(name, target) => self.change_tags(vec!["alias".into(), name, target]),
            settings::Event::RebuildTags => self.change_tags(vec!["rebuild".into()]),
            settings::Event::Close => {
                self.panel.open = false;
                self.shell.hide_settings();
            }
            settings::Event::Closed => self.panel.open = false,
            settings::Event::CheckUpdates => self.check_updates(true),
            settings::Event::ApplyUpdate => self.apply_from_settings(),
            settings::Event::ShowUpdate => self.on_update_item("progress"),
            settings::Event::RollBack => self.roll_back(),
            settings::Event::ViewLog => self.on_update_item("log"),
            settings::Event::Reload => self.reload_checkout(),
            settings::Event::TestCopilot => {
                self.shell.settings(Box::new(|s| {
                    s.testing = true;
                    s.tested = Value::Null;
                }));
                self.background(|dt| Done::Tested(dt.call(&["llm", "test"], None)));
            }
            settings::Event::TestAgent(id) => self.background(move |dt| {
                let reply = dt.call(&["harness", "test", &id, "--day", "today"], None);
                Done::AgentTested(id, reply)
            }),
        }
    }

    /// `dt tags …`, which writes the vault, so it takes its turn with the settings.
    fn change_tags(&mut self, what: Vec<String>) {
        if self.panel.writing {
            return;
        }
        self.panel.writing = true;
        self.panel.changes += 1;
        let rebuild = what[0] == "rebuild";
        let mut args: Vec<String> = std::iter::once("tags".to_owned()).chain(what).collect();
        if !rebuild && !self.panel.base_hash.is_empty() {
            args.extend(["--base-hash".into(), self.panel.base_hash.clone()]);
        }
        self.shell.settings(Box::new(|s| {
            s.errors.remove("tags.rebuild");
            s.notes.remove("tags.rebuild");
        }));
        self.background(move |dt| {
            let args: Vec<&str> = args.iter().map(String::as_str).collect();
            // Every note of the vault may be read.
            Done::TagsChanged(if rebuild { dt.call_long(&args) } else { dt.call(&args, None) })
        });
    }

    fn tags_changed(&mut self, result: Result<Value, DtError>) {
        self.panel.writing = false;
        match result {
            Ok(reply) => {
                if let Some(count) = reply["changed"].as_array().map(Vec::len) {
                    let days = if count == 1 { "1 day" } else { &format!("{count} days") };
                    let note = format!("Rebuilt. {days} changed.");
                    self.shell.settings(Box::new(move |s| {
                        s.notes.insert("tags.rebuild".into(), note);
                    }));
                }
            }
            Err(error) if error.code == "changed" => self.panel.stale = true,
            Err(error) => {
                let message = settings::reason(&error.message);
                self.shell.settings(Box::new(move |s| {
                    s.errors.insert("tags.rebuild".into(), message);
                }));
            }
        }
        self.write_next();
        self.load_settings();
        self.load_config();
    }

    fn write_next(&mut self) {
        if self.panel.writing {
            return;
        }
        let Some(change) = self.panel.queue.pop_front() else { return };
        self.panel.writing = true;
        let args = change_args(&change, &self.panel.base_hash);
        self.background(move |dt| {
            let args: Vec<&str> = args.iter().map(String::as_str).collect();
            Done::Changed(change, dt.call(&args, None))
        });
    }

    fn changed(&mut self, change: settings::Change, result: Result<Value, DtError>) {
        self.panel.writing = false;
        let key = change.key.clone();
        let key_of_updates = key.starts_with("updates.");
        match result {
            Ok(reply) => {
                if let Some(hash) = reply["base_hash"].as_str() {
                    hash.clone_into(&mut self.panel.base_hash);
                }
                let warnings = texts(&reply["warnings"]);
                if !warnings.is_empty() {
                    let note = settings::reason(&warnings.join("; "));
                    self.shell.settings(Box::new(move |s| {
                        s.notes.insert(key, note);
                    }));
                }
            }
            Err(error) if error.code == "changed" => {
                // The rest were made against the same old values.
                self.panel.refused = std::iter::once(change).chain(self.panel.queue.drain(..)).collect();
                self.panel.stale = true;
            }
            Err(error) => {
                let message = settings::reason(&error.message);
                self.shell.settings(Box::new(move |s| {
                    s.errors.insert(key, message);
                }));
            }
        }
        self.write_next();
        if !self.panel.writing {
            if key_of_updates {
                self.check_updates(false);
            }
            // Everything that follows from the settings, at once.
            self.load_settings();
            self.load_config();
            self.poll(false);
        }
    }

    fn tested(&mut self, result: Result<Value, DtError>) {
        let reply = result.unwrap_or_else(|error| serde_json::json!({"error": {"message": told(&error)}}));
        self.shell.settings(Box::new(move |s| {
            s.testing = false;
            s.tested = reply;
        }));
        // What it found, and what it cost.
        self.load_settings();
    }

    fn agent_tested(&mut self, id: String, result: Result<Value, DtError>) {
        let reply = result.unwrap_or_else(|error| serde_json::json!({"error": {"message": told(&error)}}));
        self.shell.settings(Box::new(move |s| {
            // Another may have been asked for since.
            if let Some(test) = s.tested_agent.as_mut().filter(|test| test.id == id) {
                test.reply = Some(reply);
            }
        }));
    }

    fn backed_up(&mut self, result: Result<Value, DtError>) {
        let failed = result.err().map(|e| told(&e));
        self.shell.settings(Box::new(move |s| {
            s.backing_up = false;
            if let Some(failed) = failed {
                s.errors.insert("backup.run".into(), failed);
            }
        }));
        self.load_settings();
    }

    // --- answers from dt ---------------------------------------------------------

    fn notify(&mut self, title: &str, body: &str) {
        // A click opens what was said last.
        self.updates.click = None;
        self.note_click = None;
        self.evening.click = None;
        if self.prefs.notifications {
            self.shell.notify(title, body);
        }
    }

    fn on_done(&mut self, done: Done) {
        match done {
            Done::Config(config) => self.configure(*config),
            Done::Polled(polled) => self.polled(*polled),
            Done::Saved(request, result) => self.saved(*request, result),
            Done::Clipboard(result) => {
                // An unreadable clipboard looks empty; the panel says what to do.
                let text = result.ok().and_then(|r| r["text"].as_str().map(str::to_owned)).unwrap_or_default();
                self.shell.capture(Box::new(move |s| s.clipboard = Some(text)));
            }
            Done::Answered(result) => self.answered(result),
            Done::Editor(reply) => self.editor_replied(*reply),
            Done::Planned(writing, result) => self.planned(writing, result),
            Done::Settings(asked, loaded) => self.settings_loaded(asked, *loaded),
            Done::Changed(change, result) => self.changed(change, result),
            Done::BackedUp(result) => self.backed_up(result),
            Done::Tested(result) => self.tested(result),
            Done::AgentTested(id, result) => self.agent_tested(id, result),
            Done::UpdateStatus(asked, result) => self.update_status(asked, result),
            Done::UpdateChecked(result) => self.update_checked(result),
            Done::UpdateStarted(trigger, result) => self.update_started(trigger, result),
            Done::UpdateChose(result) => self.update_chose(result),
            Done::Step(date, step) => self.wrap_step(&date, &step),
            Done::Wrapped(date, asked, result) => self.wrapped(&date, asked, result),
            Done::Regenerated(label, date, result) => self.regenerated(label, &date, result),
            Done::RolledUp(result) => self.rolled_up(result),
            Done::MissedWritten(week, result) => self.missed_written(&week, result),
            Done::MissedDismissed(week, result) => self.missed_dismissed(&week, result),
            Done::IssueShown(id, said, result) => self.issue_shown(&id, said, result),
            Done::Retried(id, label, result) => self.retried(&id, &label, result),
            Done::Dismissed(id, result) => self.issue_dismissed(&id, result),
            Done::ModelChosen(id, result) => self.model_chosen(&id, result),
            Done::TagsChanged(result) => self.tags_changed(result),
            Done::Action(say, result) => match result {
                Ok(_) => {
                    if let Some(say) = say {
                        self.notify("daily-tracker", &say);
                    }
                    // Acks come through here too; a pause changes the menu.
                    self.poll(false);
                    if self.panel.open {
                        self.load_settings();
                    }
                }
                Err(error) => self.notify("daily-tracker", &told(&error)),
            },
        }
    }

    fn configure(&mut self, config: Config) {
        if let Ok(vault) = config.vault {
            self.vault = vault["name"].as_str().unwrap_or_default().to_owned();
            self.vault_id = vault["vault_id"].as_str().unwrap_or_default().to_owned();
            self.health.set_vault(&self.vault_id);
            self.read_only = vault["read_only"].as_bool() == Some(true);
        }
        if let Ok(registry) = config.registry {
            self.kinds = capture::kinds_from(&registry);
        }
        if let Ok(found) = config.settings {
            let values = &found["values"];
            self.prefs = Prefs {
                dark: match values["appearance"].as_str() {
                    Some("light") => Some(false),
                    Some("dark") => Some(true),
                    _ => None,
                },
                open_meetings_in: values["meeting.open_in"].as_str().unwrap_or("app").to_owned(),
                skip_when_idle: values["checkins.skip_when_idle"].as_bool().unwrap_or(true),
                notifications: values["notifications"].as_bool().unwrap_or(true),
                auto_wrapup: values["flows.auto_wrapup"].as_bool().unwrap_or(true),
                auto_dismiss: values["checkins.auto_dismiss_seconds"].as_u64().unwrap_or(120),
            };
            // Where the app holds the shortcut itself, the tray and the card name it.
            if let Some(keys) = values["hotkey"].as_str()
                && self.hotkey.is_some()
            {
                self.hotkey = Some(settings::key_label(keys));
            }
            self.apply_theme();
        }
    }

    fn polled(&mut self, polled: Polled) {
        let before = self.problem.clone();
        match polled.status {
            Ok(status) => {
                if let Some(moment) = status["now"].as_str().and_then(Moment::parse) {
                    self.clock = Some(VaultClock::new(moment, self.now));
                }
                let matches = status["api_version"].as_u64() == Some(API_VERSION);
                self.problem = (!matches).then(|| "The app and dt are different versions. Update both.".to_owned());
                self.mismatch = !matches;
                self.health.set_dt_ok(matches);
                if let Some(read_only) = status["read_only"].as_bool() {
                    self.read_only = read_only;
                    self.queued = read_only.then(|| status["queued"].as_u64().unwrap_or(0));
                }
                self.take_issues(&status);
                self.status = status;
            }
            Err(error) => {
                // `dt` answering with a refusal still means the two can talk.
                self.health.set_dt_ok(!matches!(error.code.as_str(), "no_dt" | "bad_reply" | "timeout"));
                self.problem = Some(told(&error));
            }
        }
        if let Ok(todos) = polled.todos {
            self.todos = todos_from(&todos, self.status["date"].as_str().unwrap_or_default());
        }
        if self.problem.is_some() && self.problem != before {
            let problem = self.problem.clone().unwrap_or_default();
            self.notify("daily-tracker", &problem);
        }
        if self.capture_open {
            let (stamp, year) = self.stamp();
            let vault = self.vault.clone();
            let (read_only, queued) = (self.read_only, self.queued.map(|n| n as usize));
            self.shell.capture(Box::new(move |s| {
                (s.vault, s.stamp, s.year) = (vault, stamp, year);
                (s.read_only, s.queued) = (read_only, queued);
            }));
        }
        if let (None, Some(Ok(due))) = (&self.problem, &polled.due) {
            self.prompt_from(due);
            self.run_due(due);
        }
        self.notice_required();
        self.refresh_tray();
    }
}

/// Saves an answer to a prompt and returns the line to confirm it with.
fn answer(dt: &dyn Dt, question: Question, kinds: &[capture::Kind], text: &str) -> Result<String, Unsaved> {
    let save = |name: &str, text: &str| dt.call(&[name, "--stdin", "--via", "prompt"], Some(text));
    // `dt` splits the plan into its items: Plan, and a todo each.
    if question == Question::Plan {
        let reply = dt.call(&["plan", "--answer", "--via", "prompt"], Some(text))?;
        let count = reply["todos"].as_u64().unwrap_or_default();
        let plural = if count == 1 { "todo" } else { "todos" };
        return Ok(match reply["queued"].as_u64() {
            Some(0) | None => format!("Saved to Plan · {count} {plural}"),
            Some(_) => "Queued until you update".into(),
        });
    }
    // Prefixes work here too.
    let (tab, rest) = match capture::split_prefix(kinds, text) {
        Some((tab, _, rest)) => (&kinds[tab], rest),
        None => (&kinds[0], text.to_owned()),
    };
    let reply = if tab.code {
        // A snippet needs its code, which a one-line card cannot give.
        save("log", text)?
    } else if tab.is_note {
        dt.call(&["add", tab.name.as_str(), "--via", "prompt", "--", rest.as_str()], None)?
    } else if matches!(tab.name.as_str(), "log" | "todo" | "thought") {
        save(&tab.name, &rest)?
    } else {
        dt.call(&["add", tab.name.as_str(), "--stdin", "--via", "prompt"], Some(&rest))?
    };
    Ok(confirm(&reply, &tab.label))
}

fn confirm(reply: &Value, what: &str) -> String {
    let time = reply["time"].as_str().unwrap_or_default();
    let place = reply["section"].as_str().unwrap_or(what);
    format!("Saved to {place} · {time}")
}
