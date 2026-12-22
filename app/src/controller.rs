//! What happens when: polling `dt`, showing the panel and the card, the countdown and
//! the saves. No drawing here, and no vault: `dt` answers and a [`Shell`] shows, so
//! all of it runs headless in tests.

use std::sync::Arc;
use std::sync::mpsc::Sender;
use std::time::{Duration, Instant};

use crate::capture::{self, Capture, Request};
use crate::checkin::{self, CheckIn, Question};
use crate::clock::{Moment, VaultClock};
use crate::draft::{Draft, Drafts};
use crate::dt::{Dt, DtError, Value};
use crate::fallback::Fallback;
use crate::icon::IconState;
use crate::ipc::API_VERSION;
use crate::menu::{Todo, TrayModel};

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
    OpenCapture(Option<String>),
    Capture(capture::Event),
    CheckIn(checkin::Event),
    /// A tray menu item, or the same action in the fallback window.
    Tray(String),
    NoTray,
    NotificationClicked,
    /// The system's preference changed: `Some(true)` for dark.
    SystemTheme(Option<bool>),
    Reload,
    Relaunch,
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
    Action(Option<String>, Result<Value, DtError>),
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
}

struct Prompt {
    question: Question,
    date: String,
    slot: String,
    seconds: u32,
    typing: bool,
    hover: bool,
    saving: bool,
    saved: bool,
}

struct Settings {
    dark: Option<bool>,
    open_meetings_in: String,
    skip_when_idle: bool,
    notifications: bool,
}

impl Default for Settings {
    fn default() -> Self {
        Settings { dark: None, open_meetings_in: "app".into(), skip_when_idle: true, notifications: true }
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
    settings: Settings,
    system_dark: Option<bool>,
    status: Value,
    todos: Vec<Todo>,
    problem: Option<String>,
    prompt: Option<Prompt>,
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
}

fn told(error: &DtError) -> String {
    let mut message = error.message.clone();
    if let Some(first) = message.get_mut(0..1) {
        first.make_ascii_uppercase();
    }
    message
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
            settings: Settings::default(),
            system_dark: None,
            status: Value::Null,
            todos: Vec::new(),
            problem: None,
            prompt: None,
            capture_open: false,
            saving: false,
            windowed: false,
            timers: Vec::new(),
            next_poll: now,
            next_config: now,
            next_second: now,
            now,
        }
    }

    /// The appearance to draw with: the setting, else what the system prefers.
    fn dark(&self) -> Option<bool> {
        self.settings.dark.or(self.system_dark)
    }

    /// A change applies at once to what is on screen.
    fn apply_theme(&self) {
        let dark = self.dark();
        self.shell.capture(Box::new(move |s| s.dark = dark));
        self.shell.check_in(Box::new(move |s| s.dark = dark));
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
        let idle = self.settings.skip_when_idle.then(|| (self.idle)()).flatten();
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
        }
        while now >= self.next_second {
            self.next_second += Duration::from_secs(1);
            // After a sleep, one step is enough.
            if now.saturating_duration_since(self.next_second) > Duration::from_secs(5) {
                self.next_second = now + Duration::from_secs(1);
            }
            self.second();
        }
        let due: Vec<Timer> = self.timers.iter().filter(|(at, _)| *at <= now).map(|(_, t)| *t).collect();
        self.timers.retain(|(at, _)| *at > now);
        for timer in due {
            self.fire(timer);
        }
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
        }
    }

    fn second(&mut self) {
        let Some(prompt) = &mut self.prompt else { return };
        if prompt.typing || prompt.hover || prompt.saving || prompt.saved {
            return;
        }
        prompt.seconds = prompt.seconds.saturating_sub(1);
        let left = prompt.seconds;
        if left == 0 {
            self.dismiss(String::new());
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
                self.windowed = true;
                self.show_fallback();
            }
            Msg::NotificationClicked => match &self.prompt {
                Some(_) => self.shell.focus_check_in(),
                None => self.open_capture(None),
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
            Msg::Relaunch => self.shell.relaunch(),
            Msg::Quit => self.shell.quit(),
            Msg::Done(done) => self.on_done(done),
        }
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
        let (meetings, dark) = (self.settings.open_meetings_in.clone(), self.dark());
        let problem = self.problem.clone();
        self.shell.capture(Box::new(move |s| {
            s.reset();
            s.fallback = None;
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
            capture::Event::OpenNote(path) => {
                self.close_capture();
                self.action(None, vec!["edit".into(), "--".into(), path]);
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
        let seconds = found["auto_dismiss_seconds"].as_u64().unwrap_or(120).clamp(5, 3600) as u32;
        let (date, slot) = (text("date"), text("slot"));
        // A card being answered is not replaced, and the same slot never starts over.
        if self.prompt.as_ref().is_some_and(|p| p.typing || p.saving || (p.date == date && p.slot == slot)) {
            return;
        }
        self.prompt = Some(Prompt {
            question,
            date: date.clone(),
            slot: slot.clone(),
            seconds,
            typing: false,
            hover: false,
            saving: false,
            saved: false,
        });
        self.cancel(Timer::HideCheckIn);
        // Recorded as soon as it shows, so a restart does not ask twice.
        self.ack("shown");
        let day = Moment::parse(&format!("{date}T00:00:00")).map(Moment::day_label).unwrap_or(date);
        let (vault, dark) = (self.vault.clone(), self.dark());
        let hotkey = self.hotkey.clone();
        self.shell.check_in(Box::new(move |s| {
            let out = s.out.clone();
            *s = CheckIn { question, vault, day, dark, seconds, total: seconds, out, ..CheckIn::default() };
            if let Some(hotkey) = hotkey {
                s.hotkey = hotkey;
            }
        }));
        if !self.shell.show_check_in() {
            self.notify(question.text(), "Open to answer.");
        }
    }

    fn ack(&self, result: &'static str) {
        let Some(prompt) = &self.prompt else { return };
        let (slot, date) = (prompt.slot.clone(), prompt.date.clone());
        self.background(move |dt| {
            Done::Action(None, dt.call(&["ack", "--slot", &slot, "--date", &date, "--result", result], None))
        });
    }

    /// Skip, Esc or the countdown running out. Typed words go to the capture draft.
    fn dismiss(&mut self, text: String) {
        if !text.is_empty() {
            self.add_to_draft(text);
        }
        self.ack("ignored");
        self.prompt = None;
        self.shell.hide_check_in();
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
            checkin::Event::Hover(over) => prompt.hover = over,
            checkin::Event::Skip(_) if prompt.saving => {}
            checkin::Event::Skip(text) => self.dismiss(text),
            checkin::Event::Save(text) => {
                if prompt.saving || prompt.saved {
                    return;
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
                self.ack("saved");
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

    // --- tray --------------------------------------------------------------------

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
            ("capture", "") => self.open_capture(None),
            ("capture", kind) => self.open_capture(Some(kind.into())),
            ("edit", _) => self.action(None, run(&["edit", "today"])),
            ("obsidian", _) => self.action(None, run(&["edit", "today", "--open", "obsidian"])),
            ("todo", todo) => {
                let done = self.todos.iter().find(|t| t.id == todo).map(|t| format!("Done: {}", t.text));
                self.action(done.as_deref(), run(&["todo", "done", todo]));
            }
            ("resume", _) => self.action(None, run(&["pause", "--off"])),
            ("pause", "today") => self.action(None, run(&["pause", "--today"])),
            ("pause", length) => self.action(None, run(&["pause", "--for", length])),
            ("quit", _) => self.shell.quit(),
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
        let icon = if paused.is_some() {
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
        self.shell.fallback(Fallback {
            todos: self.todos.len(),
            entries: self.status["entries_today"].as_u64().unwrap_or(0),
            paused: self.paused_label().is_some(),
        });
    }

    // --- answers from dt ---------------------------------------------------------

    fn notify(&self, title: &str, body: &str) {
        if self.settings.notifications {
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
            Done::Action(say, result) => match result {
                Ok(_) => {
                    if let Some(say) = say {
                        self.notify("daily-tracker", &say);
                    }
                    // Acks come through here too; a pause changes the menu.
                    self.poll(false);
                }
                Err(error) => self.notify("daily-tracker", &told(&error)),
            },
        }
    }

    fn configure(&mut self, config: Config) {
        if let Ok(vault) = config.vault {
            self.vault = vault["name"].as_str().unwrap_or_default().to_owned();
            self.vault_id = vault["vault_id"].as_str().unwrap_or_default().to_owned();
            self.read_only = vault["read_only"].as_bool() == Some(true);
        }
        if let Ok(registry) = config.registry {
            self.kinds = capture::kinds_from(&registry);
        }
        if let Ok(found) = config.settings {
            let values = &found["values"];
            self.settings = Settings {
                dark: match values["appearance"].as_str() {
                    Some("light") => Some(false),
                    Some("dark") => Some(true),
                    _ => None,
                },
                open_meetings_in: values["meeting.open_in"].as_str().unwrap_or("app").to_owned(),
                skip_when_idle: values["checkins.skip_when_idle"].as_bool().unwrap_or(true),
                notifications: values["notifications"].as_bool().unwrap_or(true),
            };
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
                self.status = status;
            }
            Err(error) => self.problem = Some(told(&error)),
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
            self.shell.capture(Box::new(move |s| (s.vault, s.stamp, s.year) = (vault, stamp, year)));
        }
        if let (None, Some(Ok(due))) = (&self.problem, &polled.due) {
            self.prompt_from(due);
        }
        self.refresh_tray();
    }
}

/// Saves an answer to a prompt and returns the line to confirm it with.
fn answer(dt: &dyn Dt, question: Question, kinds: &[capture::Kind], text: &str) -> Result<String, Unsaved> {
    let save = |name: &str, text: &str| dt.call(&[name, "--stdin", "--via", "prompt"], Some(text));
    // The plan is a list of things to do, split at ";".
    if question == Question::Plan {
        let items: Vec<&str> = text.split(';').map(str::trim).filter(|t| !t.is_empty()).collect();
        let mut time = String::new();
        for (done, item) in items.iter().enumerate() {
            let reply = save("todo", item)
                .map_err(|error| Unsaved { error, left: (done > 0).then(|| items[done..].join("; ")) })?;
            time = reply["time"].as_str().unwrap_or_default().to_owned();
        }
        let plural = if items.len() == 1 { "todo" } else { "todos" };
        return Ok(format!("Saved {} {plural} · {time}", items.len()));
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
