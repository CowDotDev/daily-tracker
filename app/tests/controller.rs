//! The app's behaviour with no windows and no `dt`: a mock of each. Nothing here
//! touches a vault or the real state folder.

use std::cell::RefCell;
use std::path::PathBuf;
use std::sync::atomic::{AtomicU32, Ordering};
use std::sync::mpsc::{self, Receiver};
use std::sync::{Arc, Mutex};
use std::time::{Duration, Instant};

use daily_tracker_app::capture::{Capture, Phase};
use daily_tracker_app::checkin::{self, Briefing, CheckIn, Question, Wrap};
use daily_tracker_app::controller::{Controller, Job, Msg, Shell};
use daily_tracker_app::draft::Drafts;
use daily_tracker_app::dt::{Dt, DtError, Value};
use daily_tracker_app::editor::{self, Editor};
use daily_tracker_app::fallback::Fallback;
use daily_tracker_app::icon::IconState;
use daily_tracker_app::issue::{self, IssuePanel, View as IssueView};
use daily_tracker_app::menu::{TrayModel, UpdateItem};
use daily_tracker_app::settings::{self, Change, Scope, Settings};
use daily_tracker_app::update::{self, Update, View};
use rune::TextEdit;
use serde_json::json;

type Call = (String, Option<String>);

#[derive(Default)]
struct MockDt {
    calls: Mutex<Vec<Call>>,
    /// What a command with `--progress` says before its reply.
    steps: Mutex<Vec<Value>>,
    /// `(command prefix, reply)`; the latest match wins.
    replies: Mutex<Vec<(String, Result<Value, DtError>)>>,
}

impl MockDt {
    fn reply(&self, command: &str, value: Value) {
        self.replies.lock().unwrap().push((command.into(), Ok(value)));
    }

    fn fail(&self, command: &str, code: &str, message: &str) {
        self.replies.lock().unwrap().push((command.into(), Err(DtError::new(code, message))));
    }

    /// The commands run so far that start with `prefix`, clearing nothing.
    fn ran(&self, prefix: &str) -> Vec<Call> {
        self.calls.lock().unwrap().iter().filter(|(c, _)| c.starts_with(prefix)).cloned().collect()
    }
}

impl Dt for MockDt {
    fn call_steps(&self, args: &[&str], on_step: &mut dyn FnMut(&Value)) -> Result<Value, DtError> {
        self.steps.lock().unwrap().iter().for_each(on_step);
        self.call(args, None)
    }

    fn call(&self, args: &[&str], stdin: Option<&str>) -> Result<Value, DtError> {
        let command = args.join(" ");
        self.calls.lock().unwrap().push((command.clone(), stdin.map(str::to_owned)));
        let replies = self.replies.lock().unwrap();
        let found = replies.iter().rev().find(|(prefix, _)| command.starts_with(prefix.as_str()));
        found.map_or_else(|| Ok(json!({})), |(_, reply)| reply.clone())
    }
}

#[derive(Default)]
struct MockShell {
    capture: RefCell<Capture>,
    card: RefCell<CheckIn>,
    settings: RefCell<Settings>,
    settings_shown: RefCell<bool>,
    update: RefCell<Update>,
    update_shown: RefCell<bool>,
    issue: RefCell<IssuePanel>,
    issue_shown: RefCell<bool>,
    editor: RefCell<Editor>,
    editor_shown: RefCell<bool>,
    watched: RefCell<Option<PathBuf>>,
    capture_shown: RefCell<bool>,
    card_shown: RefCell<bool>,
    no_overlay: bool,
    log: RefCell<Vec<String>>,
    tray: RefCell<Option<(TrayModel, IconState)>>,
    fallback: RefCell<Option<Fallback>>,
}

impl MockShell {
    fn note(&self, what: impl Into<String>) {
        self.log.borrow_mut().push(what.into());
    }
}

impl Shell for MockShell {
    fn capture(&self, change: Box<dyn FnOnce(&mut Capture) + Send>) {
        change(&mut self.capture.borrow_mut());
    }
    fn show_capture(&self) {
        *self.capture_shown.borrow_mut() = true;
    }
    fn hide_capture(&self) {
        *self.capture_shown.borrow_mut() = false;
    }
    fn check_in(&self, change: Box<dyn FnOnce(&mut CheckIn) + Send>) {
        change(&mut self.card.borrow_mut());
    }
    fn show_check_in(&self) -> bool {
        *self.card_shown.borrow_mut() = !self.no_overlay;
        !self.no_overlay
    }
    fn hide_check_in(&self) {
        *self.card_shown.borrow_mut() = false;
    }
    fn focus_check_in(&self) {
        self.note("focus card");
    }
    fn settings(&self, change: Box<dyn FnOnce(&mut Settings) + Send>) {
        change(&mut self.settings.borrow_mut());
    }
    fn show_settings(&self) {
        *self.settings_shown.borrow_mut() = true;
    }
    fn hide_settings(&self) {
        *self.settings_shown.borrow_mut() = false;
    }
    fn update(&self, change: Box<dyn FnOnce(&mut Update) + Send>) {
        change(&mut self.update.borrow_mut());
    }
    fn show_update(&self) {
        *self.update_shown.borrow_mut() = true;
    }
    fn hide_update(&self) {
        *self.update_shown.borrow_mut() = false;
    }
    fn issue(&self, change: Box<dyn FnOnce(&mut IssuePanel) + Send>) {
        change(&mut self.issue.borrow_mut());
    }
    fn show_issue(&self) {
        *self.issue_shown.borrow_mut() = true;
    }
    fn hide_issue(&self) {
        *self.issue_shown.borrow_mut() = false;
    }
    fn editor(&self, change: Box<dyn FnOnce(&mut Editor) + Send>) {
        change(&mut self.editor.borrow_mut());
    }
    fn show_editor(&self) {
        *self.editor_shown.borrow_mut() = true;
    }
    fn hide_editor(&self) {
        *self.editor_shown.borrow_mut() = false;
    }
    fn watch(&self, file: Option<PathBuf>) {
        *self.watched.borrow_mut() = file;
    }
    fn tray(&self, model: TrayModel, icon: IconState) {
        *self.tray.borrow_mut() = Some((model, icon));
    }
    fn fallback(&self, fallback: Fallback) {
        *self.fallback.borrow_mut() = Some(fallback);
    }
    fn notify(&self, title: &str, body: &str) {
        self.note(format!("notify: {title} / {body}"));
    }
    fn relaunch(&self) {
        self.note("relaunch");
    }
    fn quit(&self) {
        self.note("quit");
    }
}

struct App {
    /// Jobs waiting while `held`, to act while `dt` is still working.
    jobs: Arc<Mutex<Vec<Job>>>,
    held: Arc<std::sync::atomic::AtomicBool>,
    dt: Arc<MockDt>,
    c: Controller<MockShell>,
    rx: Receiver<Msg>,
    now: Instant,
    state: PathBuf,
}

impl Drop for App {
    fn drop(&mut self) {
        let _ = std::fs::remove_dir_all(&self.state);
    }
}

fn status() -> Value {
    json!({"api_version": 10, "date": "2026-03-09", "now": "2026-03-09T14:05:00+00:00",
           "entries_today": 7, "paused_until": null, "plan_done": false, "wrapup_done": false})
}

fn mock_dt() -> Arc<MockDt> {
    let dt = Arc::new(MockDt::default());
    dt.reply("vault show", json!({"name": "Sample", "vault_id": "v1", "read_only": false}));
    dt.reply("settings get", json!({"values": {"appearance": "auto"}}));
    dt.reply("status", status());
    dt.reply(
        "todo list",
        json!({"todos": [
        {"id": "a1", "text": "Review PR #412 📅 2026-03-09", "due": "2026-03-09"}]}),
    );
    dt.reply("due", json!({"due": []}));
    dt.reply("log", json!({"kind": "log", "section": "Log", "time": "14:05"}));
    dt.reply("todo --stdin", json!({"kind": "todo", "section": "Todos", "time": "14:05"}));
    dt.reply("plan --answer", json!({"kind": "plan", "section": "Plan", "time": "14:05", "todos": 2, "queued": 0}));
    dt
}

impl App {
    fn new(dt: Arc<MockDt>) -> Self {
        App::with(dt, MockShell::default())
    }

    fn with(dt: Arc<MockDt>, mut shell: MockShell) -> Self {
        static NEXT: AtomicU32 = AtomicU32::new(0);
        let n = NEXT.fetch_add(1, Ordering::Relaxed);
        let state = std::env::temp_dir().join(format!("dt-app-test-{}-{n}", std::process::id()));
        let (tx, rx) = mpsc::channel();
        shell.capture = RefCell::new(Capture::connected(tx.clone()));
        shell.card = RefCell::new(CheckIn::connected(tx.clone()));
        shell.editor = RefCell::new(Editor::connected(tx.clone()));
        let now = Instant::now();
        // Work runs inline, so every answer is in the channel when the call returns.
        let jobs: Arc<Mutex<Vec<Job>>> = Arc::default();
        let held: Arc<std::sync::atomic::AtomicBool> = Arc::default();
        let (queue, hold) = (jobs.clone(), held.clone());
        let spawn: Box<dyn Fn(Job) + Send> = Box::new(move |job| {
            if hold.load(Ordering::Relaxed) {
                queue.lock().unwrap().push(job);
            } else {
                job();
            }
        });
        let c = Controller::new(dt.clone(), shell, tx, spawn, Box::new(|| Some(3.0)), Drafts::new(state.clone()), now);
        let mut app = App { jobs, held, dt, c, rx, now, state };
        app.wait(0.0);
        app
    }

    fn hold(&mut self) {
        self.held.store(true, Ordering::Relaxed);
    }

    fn release(&mut self) {
        self.held.store(false, Ordering::Relaxed);
        let jobs = std::mem::take(&mut *self.jobs.lock().unwrap());
        for job in jobs {
            job();
        }
        self.pump();
    }

    fn pump(&mut self) {
        while let Ok(msg) = self.rx.try_recv() {
            self.c.handle(msg);
        }
    }

    fn send(&mut self, msg: Msg) {
        self.c.handle(msg);
        self.pump();
    }

    /// Lets time pass in the app's own steps.
    fn wait(&mut self, seconds: f64) {
        let end = self.now + Duration::from_secs_f64(seconds);
        loop {
            self.c.tick(self.now);
            self.pump();
            if self.now >= end {
                break;
            }
            self.now = (self.now + Duration::from_millis(100)).min(end);
        }
    }

    fn type_capture(&mut self, text: &str) {
        {
            let mut s = self.c.shell.capture.borrow_mut();
            s.text = TextEdit::new(text);
            s.edited();
        }
        self.pump();
    }

    fn save_capture(&mut self, keep_open: bool) {
        self.c.shell.capture.borrow_mut().save(keep_open);
        self.pump();
    }

    fn type_card(&mut self, text: &str) {
        {
            let mut s = self.c.shell.card.borrow_mut();
            s.text = TextEdit::new(text);
            s.edited();
        }
        self.pump();
    }

    fn save_card(&mut self) {
        self.c.shell.card.borrow_mut().save();
        self.pump();
    }

    fn capture_shown(&self) -> bool {
        *self.c.shell.capture_shown.borrow()
    }

    fn card_shown(&self) -> bool {
        *self.c.shell.card_shown.borrow()
    }

    fn acks(&self) -> Vec<String> {
        self.dt.ran("ack").iter().filter_map(|(c, _)| c.rsplit(' ').next().map(str::to_owned)).collect()
    }
}

fn due(kind: &str) -> Value {
    json!({"due": [{"kind": kind, "date": "2026-03-09", "slot": "15:00", "auto_dismiss_seconds": 120}]})
}

fn prompted(kind: &str) -> App {
    let dt = mock_dt();
    dt.reply("due", due(kind));
    App::new(dt)
}

#[test]
fn the_tray_shows_what_dt_says() {
    let app = App::new(mock_dt());
    let (model, icon) = app.c.shell.tray.borrow().clone().expect("a tray update");
    assert_eq!(model.vault, "Sample");
    assert_eq!(model.entries, 7);
    assert_eq!((model.todos[0].text.as_str(), model.todos[0].note.as_str()), ("Review PR #412", "due today"));
    assert_eq!(icon, IconState::Normal);
    assert_eq!(app.dt.ran("due"), [("due --idle-seconds 3".to_owned(), None)]);
    assert!(!app.card_shown());
}

#[test]
fn dt_is_polled_once_a_minute() {
    let mut app = App::new(mock_dt());
    app.wait(59.0);
    assert_eq!(app.dt.ran("due").len(), 1);
    app.wait(2.0);
    assert_eq!(app.dt.ran("due").len(), 2);
}

#[test]
fn an_answered_check_in_is_saved_and_recorded() {
    let mut app = prompted("checkin");
    assert!(app.card_shown());
    assert_eq!(app.dt.ran("ack"), [("ack --slot 15:00 --date 2026-03-09 --result shown".to_owned(), None)]);

    app.type_card("Reviewing PR #412");
    app.wait(200.0);
    assert!(app.card_shown(), "typing stops the countdown for good");

    app.save_card();
    assert_eq!(app.dt.ran("log"), [("log --stdin --via prompt".to_owned(), Some("Reviewing PR #412".to_owned()))]);
    assert_eq!(app.acks(), ["shown", "saved"]);
    assert_eq!(app.c.shell.card.borrow().saved.as_deref(), Some("Saved to Log · 14:05"));
    app.wait(1.9);
    assert!(app.card_shown());
    app.wait(0.2);
    assert!(!app.card_shown());
}

#[test]
fn a_card_set_to_0_seconds_stays_until_it_is_skipped() {
    let dt = mock_dt();
    let mut found = due("checkin");
    found["due"][0]["auto_dismiss_seconds"] = json!(0);
    dt.reply("due", found);
    let mut app = App::new(dt);
    app.wait(4000.0);
    assert!(app.card_shown());
    assert_eq!(app.acks(), ["shown"]);
    app.send(Msg::CheckIn(daily_tracker_app::checkin::Event::Skip(String::new())));
    assert!(!app.card_shown());
    assert_eq!(app.acks(), ["shown", "ignored"]);
}

#[test]
fn a_card_from_the_menu_stays_too_when_set_to_0() {
    let dt = mock_dt();
    dt.reply("settings get", json!({"values": {"checkins.auto_dismiss_seconds": 0}}));
    dt.reply("plan --headless", written("ran"));
    let mut app = App::new(dt);
    app.send(Msg::Tray("plan".into()));
    app.wait(4000.0);
    assert!(app.card_shown());
}

#[test]
fn an_unanswered_check_in_times_out() {
    let mut app = prompted("checkin");
    app.wait(60.0);
    assert_eq!(app.c.shell.card.borrow().seconds, 60);
    app.send(Msg::CheckIn(daily_tracker_app::checkin::Event::Hover(true)));
    app.wait(100.0);
    assert!(app.card_shown(), "the pointer over the card holds the countdown");
    app.send(Msg::CheckIn(daily_tracker_app::checkin::Event::Hover(false)));
    app.dt.reply("due", json!({"due": []}));
    app.wait(61.0);
    assert!(!app.card_shown());
    assert_eq!(app.acks(), ["shown", "ignored"]);
    assert!(app.dt.ran("log").is_empty());
}

#[test]
fn skipping_keeps_typed_words_for_quick_capture() {
    let mut app = prompted("checkin");
    app.type_card("half a thought");
    app.c.shell.card.borrow_mut().skip();
    app.pump();
    assert!(!app.card_shown());
    assert_eq!(app.acks(), ["shown", "ignored"]);

    app.send(Msg::Hotkey);
    let s = app.c.shell.capture.borrow();
    assert_eq!(s.text.text, "half a thought");
    assert_eq!(s.draft_from.as_deref(), Some("14:05"));
}

#[test]
fn a_failed_answer_stays_in_the_card() {
    let mut app = prompted("checkin");
    app.dt.fail("log", "vault_locked", "the vault is locked by another dt process");
    app.type_card("Reviewing PR #412");
    app.save_card();
    let s = app.c.shell.card.borrow();
    assert_eq!(s.error.as_deref(), Some("The vault is locked by another dt process"));
    assert_eq!(s.text.text, "Reviewing PR #412");
    drop(s);
    assert!(app.card_shown());
    assert_eq!(app.acks(), ["shown"], "it is not answered until it is saved");
}

#[test]
fn the_plan_answer_goes_to_dt_as_it_was_typed() {
    let mut app = prompted("plan");
    assert_eq!(app.c.shell.card.borrow().question, Question::Plan);
    assert_eq!(app.c.shell.card.borrow().day, "Mon 9 Mar");
    app.type_card("Finish DEMO-142; review PR #412; ");
    app.save_card();
    assert_eq!(
        app.dt.ran("plan --answer"),
        [("plan --answer --via prompt".to_owned(), Some("Finish DEMO-142; review PR #412;".to_owned()))]
    );
    assert_eq!(app.c.shell.card.borrow().saved.as_deref(), Some("Saved to Plan · 2 todos"));
    assert!(app.dt.ran("todo --stdin").is_empty());
}

#[test]
fn a_prefix_in_an_answer_is_honoured() {
    let mut app = prompted("checkin");
    app.type_card("t: write rollback notes");
    app.save_card();
    assert_eq!(
        app.dt.ran("todo --stdin"),
        [("todo --stdin --via prompt".to_owned(), Some("write rollback notes".to_owned()))]
    );
}

#[test]
fn no_overlay_means_a_notification() {
    let dt = mock_dt();
    dt.reply("due", due("checkin"));
    let app = App::with(dt, MockShell { no_overlay: true, ..MockShell::default() });
    assert!(!app.card_shown());
    let log = app.c.shell.log.borrow();
    assert!(log.contains(&"notify: What have you been working on? / Open to answer.".to_owned()));
}

#[test]
fn the_hotkey_answers_a_waiting_card_first() {
    let mut app = prompted("checkin");
    app.send(Msg::Hotkey);
    // What `dt capture` sends, which is what a compositor bind runs.
    app.send(Msg::OpenCapture(None));
    // A click on the card's field.
    app.send(Msg::CheckIn(daily_tracker_app::checkin::Event::Clicked));
    assert!(!app.capture_shown());
    assert_eq!(*app.c.shell.log.borrow(), ["focus card", "focus card", "focus card"]);

    app.send(Msg::OpenCapture(Some("todo".into())));
    assert!(app.capture_shown(), "asking for a tab still opens quick capture");
}

#[test]
fn a_capture_is_saved_and_the_panel_closes() {
    let mut app = App::new(mock_dt());
    app.send(Msg::Hotkey);
    assert!(app.capture_shown());
    assert_eq!(app.c.shell.capture.borrow().stamp, "Mon 9 Mar · 14:05");

    app.type_capture("t: buy milk");
    assert_eq!(app.c.shell.capture.borrow().tab, 1);
    app.save_capture(false);
    assert_eq!(app.dt.ran("todo --stdin"), [("todo --stdin --via app".to_owned(), Some("buy milk".to_owned()))]);
    assert!(matches!(app.c.shell.capture.borrow().phase, Phase::Saved(_)));
    app.wait(0.7);
    assert!(!app.capture_shown());

    app.send(Msg::Hotkey);
    assert_eq!(app.c.shell.capture.borrow().text.text, "", "a saved entry leaves no draft");
}

#[test]
fn keeping_open_empties_the_panel_and_confirms() {
    let mut app = App::new(mock_dt());
    app.send(Msg::Hotkey);
    app.type_capture("first");
    app.save_capture(true);
    let s = app.c.shell.capture.borrow();
    assert_eq!((s.text.text.as_str(), s.toast.as_deref()), ("", Some("Saved to Log · 14:05")));
    drop(s);
    app.wait(5.0);
    assert!(app.capture_shown());
    assert_eq!(app.c.shell.capture.borrow().toast, None);
}

#[test]
fn nothing_is_lost_when_a_save_fails_or_the_panel_is_closed() {
    let dt = mock_dt();
    dt.fail("log", "vault_locked", "the vault is locked");
    let mut app = App::new(dt);
    app.send(Msg::Hotkey);
    app.type_capture("kept");
    app.save_capture(false);
    assert!(matches!(&app.c.shell.capture.borrow().phase, Phase::Error(reason) if reason == "The vault is locked"));
    assert_eq!(app.c.shell.capture.borrow().text.text, "kept");

    app.send(Msg::Capture(daily_tracker_app::capture::Event::Close));
    assert!(!app.capture_shown());
    app.send(Msg::Hotkey);
    assert_eq!(app.c.shell.capture.borrow().text.text, "kept");
}

#[test]
fn a_redacted_secret_is_said_and_stays_on_screen() {
    let dt = mock_dt();
    dt.reply("log", json!({"section": "Log", "time": "14:05", "redactions": [{"rule": "token", "count": 1}]}));
    let mut app = App::new(dt);
    app.send(Msg::Hotkey);
    app.type_capture("the token is abc");
    app.save_capture(false);
    app.wait(10.0);
    assert!(app.capture_shown());
    let s = app.c.shell.capture.borrow();
    let Phase::Saved(done) = &s.phase else { panic!("saved") };
    assert_eq!((done.line.as_str(), &done.quote), ("Saved to Log · 14:05 · 1 secret redacted", &None));
}

#[test]
fn a_read_only_vault_saves_nothing() {
    let dt = mock_dt();
    dt.reply("vault show", json!({"name": "Sample", "vault_id": "v1", "read_only": true}));
    let mut app = App::new(dt);
    app.send(Msg::Hotkey);
    app.type_capture("not now");
    app.save_capture(false);
    assert!(app.dt.ran("log").is_empty());
}

#[test]
fn tray_items_run_dt() {
    let mut app = App::new(mock_dt());
    for (id, command) in [
        ("edit", "edit today"),
        ("obsidian", "edit today --open obsidian"),
        ("todo:a1", "todo done a1"),
        ("pause:1h", "pause --for 1h"),
        ("pause:today", "pause --today"),
        ("resume", "pause --off"),
    ] {
        app.send(Msg::Tray(id.into()));
        assert!(app.dt.ran(command).iter().any(|(c, _)| c == command), "{id} should run {command}");
    }
    assert!(app.c.shell.log.borrow().contains(&"notify: daily-tracker / Done: Review PR #412".to_owned()));
    app.send(Msg::Tray("capture:note".into()));
    assert_eq!(app.c.shell.capture.borrow().kind().name, "note");
    app.send(Msg::Tray("quit".into()));
    assert!(app.c.shell.log.borrow().contains(&"quit".to_owned()));
}

#[test]
fn a_pause_dims_the_icon_and_names_the_end() {
    let dt = mock_dt();
    let mut paused = status();
    paused["paused_until"] = json!("2026-03-09T15:10:00+00:00");
    dt.reply("status", paused);
    let app = App::new(dt);
    let (model, icon) = app.c.shell.tray.borrow().clone().expect("a tray update");
    assert_eq!(model.paused.as_deref(), Some("Check-ins paused until 15:10"));
    assert_eq!(icon, IconState::Paused);
}

#[test]
fn without_a_tray_there_is_a_window() {
    let mut app = App::new(mock_dt());
    app.send(Msg::NoTray);
    assert_eq!(*app.c.shell.fallback.borrow(), Some(Fallback { todos: 1, entries: 7, ..Fallback::default() }));
}

#[test]
fn a_mismatched_dt_is_reported_and_no_prompt_shows() {
    let dt = mock_dt();
    let mut other = status();
    other["api_version"] = json!(99);
    dt.reply("status", other);
    dt.reply("due", due("checkin"));
    let app = App::new(dt);
    assert!(!app.card_shown());
    let (model, _) = app.c.shell.tray.borrow().clone().expect("a tray update");
    assert_eq!(model.problem.as_deref(), Some("The app and dt are different versions. Update both."));
}

#[test]
fn the_appearance_setting_wins_over_the_system() {
    let mut app = prompted("checkin");
    assert_eq!(app.c.shell.card.borrow().dark, None, "nothing known: Rune decides, Light at worst");
    app.send(Msg::SystemTheme(Some(true)));
    assert_eq!(app.c.shell.card.borrow().dark, Some(true), "a card on screen follows");
    assert_eq!(app.c.shell.capture.borrow().dark, Some(true));

    app.dt.reply("settings get", json!({"values": {"appearance": "light"}}));
    app.send(Msg::Reload);
    assert_eq!(app.c.shell.card.borrow().dark, Some(false));
    app.send(Msg::SystemTheme(Some(true)));
    assert_eq!(app.c.shell.card.borrow().dark, Some(false));
}

#[test]
fn a_panel_reopened_during_a_save_does_not_offer_the_text_again() {
    let mut app = App::new(mock_dt());
    app.send(Msg::Hotkey);
    app.type_capture("only once");
    app.hold();
    app.save_capture(false);
    app.send(Msg::Capture(daily_tracker_app::capture::Event::Close));
    app.send(Msg::Hotkey);
    assert!(matches!(app.c.shell.capture.borrow().phase, Phase::Saving { .. }));
    app.save_capture(false);
    app.release();
    assert_eq!(app.dt.ran("log").len(), 1);
    assert!(matches!(app.c.shell.capture.borrow().phase, Phase::Saved(_)));
}

#[test]
fn words_from_a_skipped_card_do_not_replace_a_draft() {
    let mut app = prompted("checkin");
    app.send(Msg::OpenCapture(Some("todo".into())));
    app.type_capture("first words");
    app.send(Msg::Capture(daily_tracker_app::capture::Event::Close));
    app.type_card("second words");
    app.c.shell.card.borrow_mut().skip();
    app.pump();
    app.send(Msg::Hotkey);
    let s = app.c.shell.capture.borrow();
    assert_eq!((s.kind().name.as_str(), s.text.text.as_str()), ("todo", "first words\nsecond words"));
}

#[test]
fn a_plan_that_cannot_be_saved_stays_in_the_card() {
    let mut app = prompted("plan");
    app.dt.fail("plan --answer", "vault_locked", "the vault is locked");
    app.type_card("one; two");
    app.save_card();
    let s = app.c.shell.card.borrow();
    assert_eq!(s.text.text, "one; two");
    assert_eq!(s.error.as_deref(), Some("The vault is locked"));
}

// --- the morning flow ----------------------------------------------------------

/// What `dt due` says at the plan time on a device that writes the briefing.
fn plan_due(role: &str) -> Value {
    let mut due = due("plan");
    due["flows"] = json!([{"kind": "plan", "date": "2026-03-09", "role": role}]);
    due
}

fn written(status: &str) -> Value {
    let standup = json!({"yesterday": "Retry wrapper merged", "today": "DEMO-142", "blockers": "none"});
    json!({"status": status, "date": "2026-03-09", "path": "Daily/2026/2026-03-09.md", "standup": standup})
}

/// The app with the plan card up and `dt plan` still at work.
fn writing(reply: Value) -> App {
    let dt = mock_dt();
    dt.reply("plan --headless", reply);
    let mut app = App::new(dt.clone());
    dt.reply("due", plan_due("primary"));
    app.hold();
    app.wait(60.0);
    // The poll itself, and not yet the flow it asks for.
    let jobs = std::mem::take(&mut *app.jobs.lock().unwrap());
    for job in jobs {
        job();
    }
    app.pump();
    app
}

impl App {
    fn standup(&self) -> Option<Briefing> {
        self.c.shell.card.borrow().briefing.clone()
    }

    fn busy(&self) -> Option<String> {
        self.c.shell.card.borrow().busy.clone()
    }

    fn notified(&self) -> Vec<String> {
        self.c.shell.log.borrow().iter().filter(|line| line.starts_with("notify")).cloned().collect()
    }
}

#[test]
fn the_card_shows_the_briefing_being_written_and_then_ready() {
    let mut app = writing(written("ran"));
    assert!(app.card_shown());
    assert_eq!(app.busy().as_deref(), Some("Writing your briefing…"));
    app.release();
    assert_eq!(app.busy(), None);
    assert_eq!(
        app.standup(),
        Some(Briefing::Ready {
            yesterday: "Retry wrapper merged".into(),
            today: "DEMO-142".into(),
            blockers: "none".into()
        })
    );
    assert_eq!(app.dt.ran("plan --headless"), [("plan --headless --date 2026-03-09 --if-not-done".to_owned(), None)]);
    app.send(Msg::CheckIn(daily_tracker_app::checkin::Event::Open));
    assert_eq!(app.dt.ran("edit --"), [("edit -- Daily/2026/2026-03-09.md".to_owned(), None)]);
    assert!(app.notified().is_empty(), "the card says it");
}

#[test]
fn the_plan_can_be_answered_while_the_briefing_is_written() {
    let mut app = writing(written("ran"));
    app.type_card("release notes");
    app.save_card();
    app.release();
    assert_eq!(app.dt.ran("plan --answer").len(), 1);
    assert_eq!(app.dt.ran("plan --headless").len(), 1);
}

#[test]
fn a_briefing_that_is_ready_after_the_card_left_is_said() {
    let mut app = writing(written("ran"));
    app.c.shell.card.borrow_mut().skip();
    app.pump();
    app.wait(0.1);
    assert_eq!(app.hello()["busy"], "the briefing is being written", "an update waits");
    app.release();
    app.wait(0.1);
    assert_eq!(app.hello()["busy"], Value::Null);
    assert_eq!(app.notified(), ["notify: Briefing ready / Sample · Mon 9 Mar"]);
    app.send(Msg::NotificationClicked);
    assert_eq!(app.dt.ran("edit --").len(), 1);
}

#[test]
fn a_briefing_is_started_once_and_again_only_when_dt_says_retry() {
    let mut app = writing(json!({"status": "retry_later", "message": "couldn't reach Copilot"}));
    app.release();
    assert_eq!(app.standup(), Some(Briefing::Note("Couldn't reach Copilot. Trying again by itself.".into())));
    app.wait(61.0);
    assert_eq!(app.dt.ran("plan --headless").len(), 1);
    app.dt.reply("due", plan_due("retry"));
    app.wait(61.0);
    assert_eq!(app.dt.ran("plan --headless").len(), 2);
}

#[test]
fn a_failed_briefing_points_at_the_note() {
    let mut reply = written("issue");
    reply["standup"] = Value::Null;
    reply["message"] = json!("the answer failed its checks");
    let mut app = writing(reply);
    app.release();
    assert_eq!(app.standup(), Some(Briefing::Attention("The answer failed its checks".into())));
    assert!(app.card_shown(), "the question is still to be answered");
}

#[test]
fn a_flow_that_is_due_runs_with_no_card() {
    let dt = mock_dt();
    dt.reply("plan --headless", written("ran"));
    dt.reply("due", json!({"due": [], "flows": [{"kind": "plan", "date": "2026-03-09", "role": "after_grace"}]}));
    let app = App::new(dt);
    assert!(!app.card_shown());
    assert_eq!(app.dt.ran("plan --headless").len(), 1);
    assert_eq!(app.notified(), ["notify: Briefing ready / Sample · Mon 9 Mar"]);
}

#[test]
fn plan_my_day_writes_it_again_and_asks() {
    let dt = mock_dt();
    dt.reply("plan --headless", written("ran"));
    let mut app = App::new(dt);
    app.send(Msg::Tray("plan".into()));
    assert!(app.card_shown());
    assert_eq!(app.c.shell.card.borrow().question, Question::Plan);
    assert_eq!(app.dt.ran("plan --headless"), [("plan --headless --date 2026-03-09".to_owned(), None)]);
    assert!(matches!(app.standup(), Some(Briefing::Ready { .. })));
    assert!(app.acks().is_empty(), "no slot was answered");
    assert!(app.c.shell.log.borrow().contains(&"focus card".to_owned()));
}

#[test]
fn starting_something_new_right_after_a_save_keeps_the_panel_open() {
    let mut app = App::new(mock_dt());
    app.send(Msg::Hotkey);
    app.type_capture("first");
    app.save_capture(false);
    app.c.shell.capture.borrow_mut().set_tab(1);
    app.pump();
    app.wait(1.0);
    assert!(app.capture_shown());
    assert_eq!(app.c.shell.capture.borrow().text.text, "");
}

// --- settings ------------------------------------------------------------------

fn found(base_hash: &str, vault: Value) -> Value {
    json!({"values": {"appearance": "auto"}, "vault_values": vault, "device_values": {},
           "base_hash": base_hash, "problems": []})
}

fn settings_dt() -> Arc<MockDt> {
    let dt = mock_dt();
    dt.reply("settings get", found("h1", json!({})));
    dt.reply(
        "settings schema",
        json!({"schema": {"properties": {
            "checkins.start": {"type": "string", "default": "09:00"},
            "checkins.end": {"type": "string", "default": "17:00"}}},
            "choices": {}}),
    );
    dt.reply("settings set", json!({"base_hash": "h2", "warnings": []}));
    dt.reply("settings unset", json!({"base_hash": "h2", "warnings": []}));
    dt.reply("conflicts", json!({"conflicts": ["Daily/a (Conflicted copy).md"]}));
    dt
}

fn opened(dt: Arc<MockDt>) -> App {
    let mut app = App::new(dt);
    app.send(Msg::OpenSettings);
    app
}

fn set(app: &mut App, scope: Scope, key: &str, value: Option<Value>) {
    let change = Change { scope, key: key.into(), value };
    app.send(Msg::Settings(settings::Event::Change(change)));
}

fn writes(app: &App) -> Vec<String> {
    let calls = app.dt.ran("settings ").into_iter().map(|(command, _)| command);
    calls.filter(|c| c.starts_with("settings set") || c.starts_with("settings unset")).collect()
}

#[test]
fn opening_settings_shows_what_dt_says() {
    let mut app = opened(settings_dt());
    assert!(*app.c.shell.settings_shown.borrow());
    {
        let s = app.c.shell.settings.borrow();
        let data = s.data.as_ref().expect("loaded");
        assert_eq!(data.info["name"], json!("Sample"));
        assert_eq!(data.base_hash, "h1");
        assert_eq!(data.conflicts, ["Daily/a (Conflicted copy).md"]);
        assert_eq!(s.value(Scope::Vault, "checkins.start"), json!("09:00"));
    }
    app.send(Msg::Settings(settings::Event::Close));
    assert!(!*app.c.shell.settings_shown.borrow());
    app.send(Msg::Tray("settings".into()));
    assert!(*app.c.shell.settings_shown.borrow());
    assert_eq!(app.dt.ran("settings schema").len(), 1, "the schema does not change");
}

#[test]
fn testing_copilot_shows_the_answer_and_loads_again() {
    let dt = settings_dt();
    dt.reply("llm status", json!({"installed": true, "signed_in": null}));
    dt.reply("llm test", json!({"passed": true, "seconds": 2.1, "usd": 0.0003}));
    let mut app = opened(dt);
    assert_eq!(app.c.shell.settings.borrow().data.as_ref().expect("loaded").llm["installed"], json!(true));
    let before = app.dt.ran("llm status").len();
    app.send(Msg::Settings(settings::Event::TestCopilot));
    {
        let s = app.c.shell.settings.borrow();
        assert!(!s.testing);
        assert_eq!(s.tested["passed"], json!(true));
    }
    assert_eq!(app.dt.ran("llm test").len(), 1);
    assert!(app.dt.ran("llm status").len() > before);
}

#[test]
fn testing_an_agent_shows_what_dt_read() {
    let dt = settings_dt();
    dt.reply(
        "harness detect",
        json!({"sources": [
            {"id": "codex", "name": "Codex", "origin": "bundled", "enabled": true, "found": true, "supported": true,
             "last_activity": "2026-03-09T13:40:00+00:00", "path": null, "problem": null},
            {"id": "other", "name": "Elsewhere", "origin": "bundled", "enabled": true, "found": true,
             "supported": false}]}),
    );
    dt.reply("harness test", json!({"sessions": [], "problem": null, "usage": null, "left_out": 0}));
    let mut app = opened(dt);
    {
        let s = app.c.shell.settings.borrow();
        let names: Vec<&str> = s.agents.iter().map(|a| a.name.as_str()).collect();
        assert_eq!(names, ["Codex"], "one that cannot run here is not listed");
    }
    app.c.shell.settings.borrow_mut().tested_agent =
        Some(settings::Tested { id: "codex".into(), name: "Codex".into(), reply: None });
    app.send(Msg::Settings(settings::Event::TestAgent("codex".into())));
    assert_eq!(app.dt.ran("harness test")[0].0, "harness test codex --day today");
    let s = app.c.shell.settings.borrow();
    let reply = s.tested_agent.as_ref().and_then(|t| t.reply.as_ref()).expect("an answer");
    assert_eq!(reply["sessions"], json!([]));
}

#[test]
fn the_capture_panel_hands_over_to_settings() {
    let mut app = App::new(settings_dt());
    app.send(Msg::Hotkey);
    app.send(Msg::Capture(daily_tracker_app::capture::Event::Settings));
    assert!(!*app.c.shell.capture_shown.borrow());
    assert!(*app.c.shell.settings_shown.borrow());
}

#[test]
fn vault_changes_go_one_at_a_time_against_the_last_write() {
    let mut app = opened(settings_dt());
    app.hold();
    set(&mut app, Scope::Vault, "checkins.start", Some(json!("10:00")));
    set(&mut app, Scope::Vault, "checkins.days", Some(json!(["mon"])));
    assert_eq!(app.jobs.lock().unwrap().len(), 1, "the second waits for the first");
    app.release();
    assert_eq!(
        writes(&app),
        [
            "settings set --scope vault --key checkins.start --value 10:00 --base-hash h1",
            "settings set --scope vault --key checkins.days --value [\"mon\"] --base-hash h2",
        ]
    );
}

#[test]
fn a_device_change_needs_no_base_hash() {
    let mut app = opened(settings_dt());
    set(&mut app, Scope::Device, "notifications", Some(json!(false)));
    set(&mut app, Scope::Device, "checkins.enabled", None);
    assert_eq!(
        writes(&app),
        [
            "settings set --scope device --key notifications --value false",
            "settings unset --scope device --key checkins.enabled",
        ]
    );
    // The tray and the app's own preferences follow at once; no prompt is asked for, so
    // none can pop up over the window.
    assert_eq!(app.dt.ran("due").len(), 1);
    assert!(app.dt.ran("status").len() >= 4);
}

#[test]
fn a_vault_changed_elsewhere_is_reloaded_and_can_be_applied_again() {
    let dt = settings_dt();
    let mut app = opened(dt.clone());
    dt.fail("settings set", "changed", "vault.md changed since you read it");
    dt.reply("settings get", found("h9", json!({"checkins.start": "08:00"})));
    set(&mut app, Scope::Vault, "checkins.start", Some(json!("10:00")));
    {
        let s = app.c.shell.settings.borrow();
        assert!(s.stale);
        assert_eq!(s.value(Scope::Vault, "checkins.start"), json!("08:00"));
    }
    dt.reply("settings set", json!({"base_hash": "h10"}));
    app.send(Msg::Settings(settings::Event::Reapply));
    assert_eq!(
        writes(&app).last().unwrap(),
        "settings set --scope vault --key checkins.start --value 10:00 --base-hash h9"
    );
}

#[test]
fn a_refused_value_is_explained_and_undone() {
    let dt = settings_dt();
    let mut app = opened(dt.clone());
    dt.fail("settings set", "bad_value", "checkins.end: invalid value. End must be after start.");
    set(&mut app, Scope::Vault, "checkins.end", Some(json!("08:00")));
    let s = app.c.shell.settings.borrow();
    assert_eq!(s.errors.get("checkins.end").map(String::as_str), Some("End must be after start."));
    assert_eq!(s.value(Scope::Vault, "checkins.end"), json!("17:00"));
    assert!(!s.stale);
}

#[test]
fn a_warning_from_dt_is_shown_by_the_setting() {
    let dt = settings_dt();
    let mut app = opened(dt.clone());
    dt.reply("settings set", json!({"warnings": ["this device overrides checkins.enabled, so it does not apply"]}));
    set(&mut app, Scope::Vault, "checkins.enabled", Some(json!(true)));
    let s = app.c.shell.settings.borrow();
    assert!(s.notes["checkins.enabled"].starts_with("This device overrides"));
}

#[test]
fn the_appearance_changes_before_dt_answers() {
    let mut app = opened(settings_dt());
    app.hold();
    set(&mut app, Scope::Device, "appearance", Some(json!("dark")));
    assert_eq!(app.c.shell.settings.borrow().dark, Some(true));
    assert_eq!(app.c.shell.capture.borrow().dark, Some(true));
}

#[test]
fn pause_and_backup_from_settings() {
    let dt = settings_dt();
    let mut app = opened(dt.clone());
    app.send(Msg::Settings(settings::Event::Pause("1h")));
    app.send(Msg::Settings(settings::Event::Pause("off")));
    assert_eq!(app.dt.ran("pause").into_iter().map(|(c, _)| c).collect::<Vec<_>>(), ["pause --for 1h", "pause --off"]);

    dt.fail("backup", "git_failed", "git is not installed");
    app.send(Msg::Settings(settings::Event::BackupNow));
    let s = app.c.shell.settings.borrow();
    assert_eq!(s.errors.get("backup.run").map(String::as_str), Some("Git is not installed"));
}

// --- updates ---------------------------------------------------------------------

/// `dt update status` for an install from releases, with `more` on top.
fn updates(more: Value) -> Value {
    let mut status = json!({"version": "0.4.2", "source": "release", "mode": "notify", "offer": false,
                            "available": null, "running": false, "notice": null, "previous": null,
                            "summary": "Checked today 12:00 · up to date"});
    for (key, value) in more.as_object().expect("an object") {
        status[key.as_str()] = value.clone();
    }
    status
}

fn offered(version: &str) -> Value {
    updates(json!({"offer": true, "available": {"version": version, "notes": "- News", "requires_migration": false}}))
}

fn outcome(kind: &str, trigger: &str, at: &str) -> Value {
    updates(json!({"notice": {"kind": kind, "version": "0.5.0", "from": "0.4.2", "message": "It broke.",
                              "notes": "- News", "trigger": trigger, "seen": false, "at": at}}))
}

impl App {
    fn shows(&self) -> Option<View> {
        self.c.shell.update.borrow().view.clone().filter(|_| *self.c.shell.update_shown.borrow())
    }

    fn item(&self) -> UpdateItem {
        self.c.shell.tray.borrow().as_ref().map(|(model, _)| model.update.clone()).unwrap_or_default()
    }

    fn commands(&self, prefix: &str) -> Vec<String> {
        self.dt.ran(prefix).into_iter().map(|(command, _)| command).collect()
    }

    fn said(&self) -> Vec<String> {
        self.c.shell.log.borrow().iter().filter(|l| l.starts_with("notify")).cloned().collect()
    }

    fn hello(&self) -> Value {
        daily_tracker_app::ipc::handle(r#"{"cmd": "hello"}"#, &self.c.health).0
    }
}

fn with_update(status: Value) -> (Arc<MockDt>, App) {
    let dt = mock_dt();
    dt.reply("update status", status);
    let app = App::new(dt.clone());
    (dt, app)
}

#[test]
fn an_update_is_looked_for_at_start_and_every_six_hours() {
    let (_, mut app) = with_update(updates(json!({})));
    assert_eq!(app.commands("update check"), ["update check --idle-seconds 3"]);
    app.wait(6.0 * 3600.0 - 10.0);
    assert_eq!(app.commands("update check").len(), 1);
    app.wait(20.0);
    assert_eq!(app.commands("update check").len(), 2);
}

#[test]
fn an_offer_is_in_the_tray_and_can_be_skipped_or_put_off() {
    let (_, mut app) = with_update(offered("0.5.0"));
    assert_eq!(app.item(), UpdateItem::Available { version: "0.5.0".into() });
    app.send(Msg::Tray("update:open".into()));
    assert_eq!(
        app.shows(),
        Some(View::Available {
            version: "0.5.0".into(),
            current: "0.4.2".into(),
            notes: "- News".into(),
            upgrades: false,
        })
    );
    app.send(Msg::Update(update::Event::Skip));
    assert_eq!((app.shows(), app.commands("update skip")), (None, vec!["update skip".to_owned()]));
    app.send(Msg::Tray("update:tomorrow".into()));
    assert_eq!(app.commands("update snooze"), ["update snooze"]);
    assert!(app.commands("update apply").is_empty());
}

#[test]
fn updating_follows_the_progress_and_ends_with_what_is_new() {
    let (dt, mut app) = with_update(offered("0.5.0"));
    // `dt update apply --detach` returns once the update holds its lock.
    dt.reply("update status", updates(json!({"running": true})));
    app.send(Msg::Tray("update:apply".into()));
    assert_eq!(app.commands("update apply"), ["update apply --detach --trigger manual"]);
    assert!(matches!(app.shows(), Some(View::Running(r)) if r.step == "waiting"));
    assert_eq!(app.item(), UpdateItem::Running);

    dt.reply(
        "update status",
        updates(json!({"running": true, "progress": {
        "version": "0.5.0", "step": "downloading", "done": 8, "total": 19, "cancellable": true}})),
    );
    app.wait(1.0);
    assert!(matches!(app.shows(), Some(View::Running(r)) if r.step == "downloading" && r.total == 19));
    app.send(Msg::Update(update::Event::Cancel));
    assert_eq!(app.commands("update cancel"), ["update cancel"]);

    dt.reply("update status", outcome("updated", "manual", "t1"));
    app.wait(1.0);
    assert_eq!(app.shows(), Some(View::Updated { version: "0.5.0".into(), notes: "- News".into() }));
    assert_eq!(app.item(), UpdateItem::Updated { version: "0.5.0".into() });
    app.send(Msg::Update(update::Event::Close));
    assert_eq!((app.shows(), app.commands("update seen")), (None, vec!["update seen".to_owned()]));
}

#[test]
fn the_app_that_was_started_by_an_update_says_how_it_went() {
    // The updater is still waiting for the handshake when the new app first asks.
    let (dt, mut app) = with_update(updates(json!({"running": true, "progress": {"step": "restarting"}})));
    assert_eq!(app.shows(), None);
    assert_eq!(app.hello()["dt_ok"], true);
    dt.reply("update status", outcome("updated", "manual", "t1"));
    app.wait(1.0);
    assert!(matches!(app.shows(), Some(View::Updated { .. })));
}

#[test]
fn a_rolled_back_update_is_explained() {
    let (_, app) = with_update(outcome("rolled_back", "manual", "t1"));
    assert_eq!(
        app.shows(),
        Some(View::Failed { title: "Update failed. You're back on 0.4.2.".into(), message: "It broke.".into() })
    );
}

#[test]
fn on_its_own_an_update_is_applied_and_only_mentioned() {
    let dt = mock_dt();
    let mut ready = offered("0.5.0");
    ready["mode"] = json!("auto");
    ready["apply_now"] = json!(true);
    dt.reply("update check", ready);
    dt.reply("update status", updates(json!({"running": true})));
    let mut app = App::new(dt.clone());
    assert_eq!(app.commands("update apply"), ["update apply --detach --trigger auto"]);
    assert_eq!(app.shows(), None);

    dt.reply("update status", outcome("updated", "auto", "t1"));
    app.wait(2.0);
    assert_eq!(app.shows(), None);
    assert_eq!(app.said(), ["notify: Updated to 0.5.0 / Click to see what's new."]);
    app.send(Msg::NotificationClicked);
    assert!(matches!(app.shows(), Some(View::Updated { .. })));
    // Once: the same notice is not said again.
    app.wait(120.0);
    assert_eq!(app.said().len(), 1);
}

#[test]
fn in_auto_mode_a_bad_moment_is_tried_again_soon() {
    let dt = mock_dt();
    let mut waiting = offered("0.5.0");
    waiting["mode"] = json!("auto");
    waiting["apply_now"] = json!(false);
    dt.reply("update check", waiting);
    dt.reply("update status", offered("0.5.0"));
    let mut app = App::new(dt.clone());
    app.wait(601.0);
    assert_eq!(app.commands("update check").len(), 2);
    assert!(app.commands("update apply").is_empty());
}

#[test]
fn settings_installs_an_update_but_shows_a_vault_upgrade_first() {
    let (dt, mut app) = with_update(offered("0.5.0"));
    dt.reply("update status", updates(json!({"running": true})));
    app.send(Msg::Settings(settings::Event::ApplyUpdate));
    assert_eq!(app.commands("update apply"), ["update apply --detach --trigger manual"]);
    assert!(app.c.shell.settings.borrow().updating);

    let mut upgrade = offered("0.6.0");
    upgrade["available"]["requires_migration"] = json!(true);
    let (_, mut app) = with_update(upgrade);
    app.send(Msg::Settings(settings::Event::ApplyUpdate));
    assert!(matches!(app.shows(), Some(View::Available { upgrades: true, .. })));
    assert!(app.commands("update apply").is_empty());
}

#[test]
fn settings_says_an_automatic_update_is_being_installed() {
    let dt = mock_dt();
    let mut ready = offered("0.5.0");
    ready["mode"] = json!("auto");
    ready["apply_now"] = json!(true);
    dt.reply("update check", ready);
    dt.reply("update status", updates(json!({"running": true})));
    let mut app = App::new(dt.clone());
    assert!(app.c.shell.settings.borrow().updating);
    app.send(Msg::Settings(settings::Event::ShowUpdate));
    assert!(matches!(app.shows(), Some(View::Running(_))));
}

#[test]
fn an_update_that_cannot_start_says_why() {
    let (dt, mut app) = with_update(offered("0.5.0"));
    dt.fail("update apply", "busy", "an update is already running");
    app.send(Msg::Tray("update:apply".into()));
    assert_eq!(
        app.shows(),
        Some(View::Failed {
            title: "Update failed. You're still on 0.4.2.".into(),
            message: "An update is already running".into(),
        })
    );
}

#[test]
fn a_read_only_device_queues_and_offers_the_update() {
    let mut read_only = status();
    (read_only["read_only"], read_only["queued"], read_only["upgraded_by"]) =
        (json!(true), json!(2), json!("Laptop B"));
    let dt = mock_dt();
    dt.reply("status", read_only);
    dt.reply("update status", updates(json!({})));
    dt.reply("log", json!({"kind": "log", "path": "", "time": "14:05", "queued": 3}));
    let mut app = App::new(dt.clone());
    assert_eq!(app.said(), ["notify: Update required / Your vault was upgraded by Laptop B."]);
    assert_eq!(app.item(), UpdateItem::Required { by: Some("Laptop B".into()), mismatch: false });
    app.send(Msg::NotificationClicked);
    assert_eq!(app.shows(), Some(View::ReadOnly { by: Some("Laptop B".into()), queued: 2 }));
    app.send(Msg::Update(update::Event::Close));

    app.send(Msg::OpenCapture(None));
    assert_eq!(app.c.shell.capture.borrow().queued, Some(2));
    app.type_capture("written while read-only");
    app.save_capture(false);
    assert_eq!(app.commands("log --stdin"), ["log --stdin --via app"]);
    assert!(matches!(&app.c.shell.capture.borrow().phase, Phase::Saved(done) if done.line.starts_with("Queued")));
    app.wait(2.0);

    app.send(Msg::OpenCapture(None));
    app.send(Msg::Capture(daily_tracker_app::capture::Event::UpdateNow));
    assert!(!app.capture_shown());
    assert_eq!(app.commands("update apply").len(), 1);
}

#[test]
fn a_mismatched_dt_asks_for_an_update() {
    let dt = mock_dt();
    let mut old = status();
    old["api_version"] = json!(2);
    dt.reply("status", old);
    let mut app = App::new(dt);
    assert_eq!(app.hello()["dt_ok"], false);
    assert_eq!(app.item(), UpdateItem::Required { by: None, mismatch: true });
    app.send(Msg::NotificationClicked);
    assert_eq!(app.shows(), Some(View::Mismatch));
}

#[test]
fn an_update_hears_why_not_now() {
    let (_, mut app) = with_update(updates(json!({})));
    assert_eq!(app.hello()["busy"], Value::Null);
    app.send(Msg::OpenCapture(None));
    assert_eq!(app.hello()["busy"], "quick capture is open");
    app.send(Msg::Capture(daily_tracker_app::capture::Event::Close));
    assert_eq!(app.hello()["busy"], Value::Null);
}

#[test]
fn settings_checks_rolls_back_and_drives_a_checkout() {
    let (_, mut app) = with_update(updates(json!({"previous": "0.4.1"})));
    app.send(Msg::Tray("settings".into()));
    assert_eq!(app.c.shell.settings.borrow().update["previous"], "0.4.1");
    app.send(Msg::Settings(settings::Event::CheckUpdates));
    assert_eq!(app.commands("update check --force").len(), 1);
    app.send(Msg::Settings(settings::Event::ViewLog));
    assert_eq!(app.commands("update log"), ["update log --open"]);
    app.send(Msg::Settings(settings::Event::RollBack));
    assert_eq!(app.commands("update rollback"), ["update rollback --detach"]);
    // It ends with nothing to say: the window goes away.
    app.wait(2.0);
    assert_eq!(app.shows(), None);
    app.send(Msg::Settings(settings::Event::Reload));
    assert_eq!(app.commands("dev reload"), ["dev reload --detach"]);
}

#[test]
fn a_checkout_shows_how_far_behind_it_is() {
    let dev = updates(json!({"source": "checkout", "offer": true,
                             "dev": {"label": "3 new commits on main", "commits": 3, "blocked": null}}));
    let (dt, mut app) = with_update(dev.clone());
    let mut running = dev;
    running["running"] = json!(true);
    dt.reply("update status", running);
    assert_eq!(app.item(), UpdateItem::Checkout { label: "3 new commits on main".into(), commits: 3, blocked: false });
    app.send(Msg::Tray("update:apply".into()));
    assert!(matches!(app.shows(), Some(View::Running(r)) if r.checkout));
}

// --- the wrap-up (plan §9.4) ------------------------------------------------------

/// `dt due` at the wrap-up time: the question, and the flow where this device owes it.
fn evening(owed: bool) -> Value {
    let mut found = due("wrapup");
    if owed {
        found["flows"] = json!([{"kind": "wrapup", "date": "2026-03-09", "role": "primary"}]);
    }
    found
}

fn wrap_dt(owed: bool) -> Arc<MockDt> {
    let dt = mock_dt();
    dt.reply("due", evening(owed));
    dt.reply(
        "wrap",
        json!({"status": "ran", "path": "Daily/2026/2026-03-09.md", "sessions": 4,
                            "entries": 7, "usd": 0.0026, "warnings": ["Codex logs couldn't be read"]}),
    );
    dt.steps.lock().unwrap().push(json!({"progress": "wrapup", "sessions": 4}));
    dt
}

const SCHEDULED: &str = "wrap --headless --progress --date 2026-03-09 --if-not-done";
const BY_HAND: &str = "wrap --headless --progress --date 2026-03-09";

fn wraps(app: &App) -> Vec<String> {
    app.dt.ran("wrap").into_iter().map(|(command, _)| command).collect()
}

fn notified(app: &App) -> Vec<String> {
    app.c.shell.log.borrow().iter().filter(|l| l.starts_with("notify:")).cloned().collect()
}

fn card_wrap(app: &App) -> Option<Wrap> {
    app.c.shell.card.borrow().wrap.clone()
}

#[test]
fn saving_the_last_question_saves_the_entry_and_then_wraps_up() {
    let dt = wrap_dt(true);
    let mut app = App::new(dt.clone());
    assert!(app.card_shown());
    assert_eq!(app.c.shell.card.borrow().question, Question::Wrapup);
    assert!(app.c.shell.card.borrow().can_wrap);
    // Not written while the card is still asking: the answer belongs in it.
    assert!(wraps(&app).is_empty());
    app.type_card("shipped the retry wrapper");
    app.save_card();
    assert_eq!(app.commands("log"), ["log --stdin --via prompt"]);
    assert_eq!(wraps(&app), [BY_HAND]);
    let facts = "4 sessions · 7 entries · $0.0026".to_owned();
    assert_eq!(card_wrap(&app), Some(Wrap::Saved { facts, warnings: vec!["Codex logs couldn't be read".into()] }));
    assert_eq!(app.acks(), ["shown", "saved"]);
    app.wait(11.0);
    assert!(!app.card_shown(), "the card leaves by itself");
}

#[test]
fn save_and_wrap_up_works_with_nothing_typed() {
    let mut app = App::new(wrap_dt(true));
    app.save_card();
    assert!(app.commands("log").is_empty());
    assert_eq!(wraps(&app), [BY_HAND]);
}

#[test]
fn skipping_still_wraps_up_and_keeps_the_words() {
    let mut app = App::new(wrap_dt(false));
    app.type_card("half a thought");
    app.send(Msg::CheckIn(checkin::Event::Skip("half a thought".into())));
    assert_eq!(wraps(&app), [BY_HAND]);
    assert!(app.card_shown(), "it shows how far it is");
    assert_eq!(app.c.shell.capture.borrow().text.text, "");
    app.send(Msg::OpenCapture(None));
    assert_eq!(app.c.shell.capture.borrow().text.text, "half a thought");
}

#[test]
fn nobody_at_the_card_wraps_up_only_on_the_device_that_owes_it() {
    for (owed, expected) in [(true, vec![SCHEDULED]), (false, vec![])] {
        let dt = wrap_dt(owed);
        let mut app = App::new(dt.clone());
        dt.reply("due", json!({"due": []}));
        app.wait(121.0);
        assert!(!app.card_shown());
        assert_eq!(wraps(&app), expected, "owed: {owed}");
    }
}

#[test]
fn not_now_leaves_the_day_unwritten() {
    let dt = wrap_dt(true);
    let mut app = App::new(dt.clone());
    app.send(Msg::CheckIn(checkin::Event::More(true)));
    assert!(app.c.shell.card.borrow().more);
    app.wait(30.0);
    assert!(app.card_shown(), "an open menu stops the countdown");
    app.send(Msg::CheckIn(checkin::Event::NotNow));
    assert!(!app.card_shown());
    assert_eq!(app.acks(), ["shown", "declined"]);
    app.wait(61.0);
    assert!(wraps(&app).is_empty());
}

#[test]
fn a_wrap_up_with_no_card_is_written_once_and_said() {
    let dt = wrap_dt(true);
    let mut found = evening(true);
    found["due"] = json!([]);
    dt.reply("due", found);
    let mut app = App::new(dt);
    app.wait(61.0);
    assert_eq!(wraps(&app), [SCHEDULED]);
    assert_eq!(notified(&app), ["notify: Wrap-up saved / 4 sessions · 7 entries"]);
    app.send(Msg::NotificationClicked);
    assert_eq!(app.commands("edit"), ["edit -- Daily/2026/2026-03-09.md"]);
}

#[test]
fn a_wrap_up_that_fails_shows_on_the_card_and_opens_the_panel() {
    let dt = wrap_dt(true);
    dt.reply(
        "wrap",
        json!({"status": "issue", "message": "summary was missing \"Accomplishments\"",
                            "issue": {"id": "2026-03-09-wrapup-3f2a"}}),
    );
    dt.reply("issues show", shown("quality"));
    let mut app = App::new(dt);
    app.save_card();
    assert_eq!(card_wrap(&app), Some(Wrap::Attention("Summary was missing \"Accomplishments\"".into())));
    app.send(Msg::CheckIn(checkin::Event::Show));
    assert!(!app.card_shown());
    assert!(*app.c.shell.issue_shown.borrow());
    assert_eq!(app.commands("issues show"), ["issues show 2026-03-09-wrapup-3f2a"]);
}

#[test]
fn wrap_up_from_the_menu_asks_first_and_is_written_even_if_nobody_answers() {
    let dt = wrap_dt(false);
    dt.reply("due", json!({"due": []}));
    let mut app = App::new(dt);
    app.send(Msg::Tray("wrapup".into()));
    assert!(app.card_shown());
    assert_eq!(app.c.shell.card.borrow().question, Question::Wrapup);
    app.wait(121.0);
    assert_eq!(wraps(&app), [BY_HAND]);
}

// --- needs attention (plan §8.4) --------------------------------------------------

const ISSUE: &str = "2026-03-09-wrapup-3f2a";

fn with_issue(dt: &MockDt) {
    let mut found = status();
    found["issues"] = json!([{"id": ISSUE, "label": "Wrap-up", "date": "2026-03-09"}]);
    dt.reply("status", found);
}

/// `dt issues show`.
fn shown(class: &str) -> Value {
    json!({
        "issue": {"id": ISSUE, "label": "Wrap-up", "step": "wrapup", "date": "2026-03-09", "class": class,
                  "message": "Summary was missing \"Accomplishments\"", "attempts": 2, "cost": 0.0026,
                  "path": "Daily/2026/2026-03-09.md"},
        "details": {"checks": [["\"Accomplishments\" heading present", false]], "answer": "## In progress",
                    "code": "checks", "at": "2026-03-09T17:02:00+00:00"},
        "device_name": "Desktop A",
        "model_label": "Haiku 5.5",
        "estimates": {"retry": {"model": "claude-haiku-5.5", "label": "Haiku 5.5", "usd": 0.001},
                      "escalate": {"model": "claude-sonnet-5.5", "label": "Sonnet 5.5", "usd": 0.03}},
    })
}

fn attention() -> (Arc<MockDt>, App) {
    let dt = mock_dt();
    with_issue(&dt);
    dt.reply("issues show", shown("quality"));
    let app = App::new(dt.clone());
    (dt, app)
}

fn view(app: &App) -> IssueView {
    app.c.shell.issue.borrow().view.clone()
}

#[test]
fn an_issue_gets_a_red_dot_a_menu_item_and_one_notification() {
    let (_, mut app) = attention();
    let (model, icon) = app.c.shell.tray.borrow().clone().expect("a tray update");
    assert_eq!(icon, IconState::Attention);
    assert_eq!(model.attention, [(ISSUE.to_owned(), "Wrap-up · Mon 9 Mar".to_owned())]);
    app.wait(125.0);
    assert_eq!(notified(&app), ["notify: Wrap-up needs attention / Open to retry."]);
    let remembered = std::fs::read_to_string(app.state.join("v1.notified.json")).expect("remembered");
    assert!(remembered.contains(ISSUE));
    app.send(Msg::NotificationClicked);
    assert!(*app.c.shell.issue_shown.borrow());
    assert!(matches!(view(&app), IssueView::Open(found) if found.title() == "Wrap-up · Mon 9 Mar"));
}

#[test]
fn a_retry_runs_the_step_again_on_the_model_that_was_pressed() {
    for (event, command) in [
        (issue::Event::Retry, format!("issues retry {ISSUE}")),
        (issue::Event::Escalate, format!("issues retry {ISSUE} --model claude-sonnet-5.5")),
    ] {
        let (dt, mut app) = attention();
        dt.reply("issues retry", json!({"status": "ran", "path": "note.md", "usd": 0.031}));
        app.send(Msg::Tray(format!("issue:{ISSUE}")));
        app.send(Msg::Issue(event));
        assert_eq!(app.commands("issues retry"), [command]);
        assert!(!*app.c.shell.issue_shown.borrow(), "the panel closes");
        assert!(
            notified(&app).contains(&"notify: Wrap-up saved · $0.0310 / The warning is gone from the note.".to_owned())
        );
    }
}

#[test]
fn a_retry_that_fails_again_shows_the_issue_as_it_is_now() {
    let (dt, mut app) = attention();
    dt.fail("issues retry", "still_failing", "Summary was missing \"Accomplishments\"");
    app.send(Msg::Tray(format!("issue:{ISSUE}")));
    app.send(Msg::Issue(issue::Event::Retry));
    assert_eq!(app.commands("issues show").len(), 2);
    assert!(matches!(view(&app), IssueView::Open(_)));
    assert!(*app.c.shell.issue_shown.borrow());
}

#[test]
fn always_using_the_pricier_model_asks_first() {
    let (_, mut app) = attention();
    app.send(Msg::Tray(format!("issue:{ISSUE}")));
    app.send(Msg::Issue(issue::Event::Always));
    assert!(matches!(view(&app), IssueView::Confirm(_)));
    assert!(app.commands("settings set").is_empty());
    app.send(Msg::Issue(issue::Event::Use));
    assert_eq!(
        app.commands("settings set"),
        ["settings set --scope vault --key llm.flow_models.wrapup --value claude-sonnet-5.5"]
    );
    assert!(app.commands("issues retry").is_empty(), "choosing a model spends nothing by itself");
}

#[test]
fn dismiss_says_so_and_closes() {
    let (_, mut app) = attention();
    app.send(Msg::Tray(format!("issue:{ISSUE}")));
    app.send(Msg::Issue(issue::Event::Dismiss));
    assert_eq!(app.commands("issues dismiss"), [format!("issues dismiss {ISSUE}")]);
    assert!(matches!(view(&app), IssueView::Dismissed { .. }));
    app.wait(4.0);
    assert!(!*app.c.shell.issue_shown.borrow());
}

#[test]
fn an_issue_resolved_elsewhere_says_where_and_runs_nothing() {
    let (dt, mut app) = attention();
    app.send(Msg::Tray(format!("issue:{ISSUE}")));
    dt.fail("issues retry", "already_resolved", "already resolved on Laptop B");
    app.send(Msg::Issue(issue::Event::Retry));
    assert!(matches!(view(&app), IssueView::Resolved { message, .. } if message == "Already resolved on Laptop B."));
}

#[test]
fn regenerate_writes_one_section_again() {
    let dt = mock_dt();
    dt.reply("wrap", json!({"status": "ran", "path": "note.md"}));
    let mut app = App::new(dt);
    app.send(Msg::Tray("regen:chat_summary".into()));
    app.send(Msg::Tray("regen:wrapup".into()));
    app.send(Msg::Tray("regen:plan".into()));
    assert_eq!(
        wraps(&app),
        ["wrap --headless --only chat_summary --date 2026-03-09", "wrap --headless --refresh --date 2026-03-09"]
    );
    assert_eq!(app.commands("plan --headless"), ["plan --headless --date 2026-03-09 --refresh"]);
    assert!(notified(&app).iter().any(|l| l.starts_with("notify: Wrap-up written again")));
}

#[test]
fn the_weekly_rollup_is_written_again_from_the_menu() {
    let dt = mock_dt();
    dt.reply("week", json!({"status": "ran", "path": "Weekly/2026/2026-W10.md", "week": "2026-W10"}));
    let mut app = App::new(dt.clone());
    app.send(Msg::Tray("regen:weekly".into()));
    assert_eq!(app.commands("week"), ["week --headless --refresh --week latest"]);
    assert!(
        notified(&app).iter().any(|l| l.starts_with("notify: Weekly rollup written again") && l.contains("2026-W10"))
    );
}

#[test]
fn a_wrap_up_that_writes_the_rollup_too_says_so() {
    let dt = wrap_dt(true);
    dt.reply(
        "wrap",
        json!({"status": "ran", "path": "Daily/2026/2026-03-09.md", "sessions": 0, "entries": 1,
               "weekly": {"status": "ran", "path": "Weekly/2026/2026-W11.md", "week": "2026-W11"}}),
    );
    let mut app = App::new(dt.clone());
    app.send(Msg::CheckIn(checkin::Event::Skip(String::new())));
    assert!(notified(&app).iter().any(|l| l.contains("Weekly rollup written") && l.contains("2026-W11")));
}

const MISSED: &str = "missed:2026-W10";

fn with_missed_week() -> Arc<MockDt> {
    let dt = mock_dt();
    let mut found = status();
    found["issues"] = json!([]);
    found["missed_weeks"] = json!([{"week": "2026-W10", "from": "2026-03-02", "to": "2026-03-08", "early": false}]);
    dt.reply("status", found);
    dt
}

#[test]
fn a_missed_week_is_said_once_and_written_from_its_window() {
    let dt = with_missed_week();
    dt.reply("week", json!({"status": "ran", "path": "Weekly/2026/2026-W10.md", "week": "2026-W10"}));
    let mut app = App::new(dt.clone());
    assert_eq!(notified(&app), ["notify: Weekly rollup missed / Week of Mon 2 Mar. Open to write it."]);
    app.send(Msg::Tray(format!("issue:{MISSED}")));
    let IssueView::Missed(missed) = view(&app) else { panic!("the missed week") };
    assert_eq!(missed.title(), "Weekly rollup · week of Mon 2 Mar");
    assert!(app.commands("week").is_empty()); // nothing is spent until you press
    app.send(Msg::Issue(issue::Event::Write));
    assert_eq!(app.commands("week"), ["week --headless --if-not-done --week 2026-W10"]);
    assert!(notified(&app).iter().any(|l| l.contains("Weekly rollup written")));
}

#[test]
fn a_missed_week_can_be_dismissed() {
    let dt = with_missed_week();
    dt.reply("week", json!({"status": "dismissed", "week": "2026-W10"}));
    let mut app = App::new(dt.clone());
    app.send(Msg::Tray(format!("issue:{MISSED}")));
    app.send(Msg::Issue(issue::Event::Dismiss));
    assert_eq!(app.commands("week"), ["week --dismiss --week 2026-W10"]);
    assert!(matches!(view(&app), IssueView::Skipped { .. }));
    assert!(app.commands("issues").is_empty());
}

#[test]
fn a_missed_week_that_cannot_be_written_says_why_and_stays() {
    let dt = with_missed_week();
    dt.reply("week", json!({"status": "unavailable", "message": "Copilot CLI is not installed"}));
    let mut app = App::new(dt.clone());
    app.send(Msg::Tray(format!("issue:{MISSED}")));
    app.send(Msg::Issue(issue::Event::Write));
    assert!(matches!(view(&app), IssueView::Missed(_)));
    assert_eq!(app.c.shell.issue.borrow().error.as_deref(), Some("Copilot CLI is not installed"));
}

#[test]
fn a_due_rollup_is_written_once() {
    let dt = mock_dt();
    dt.reply("week", json!({"status": "ran", "path": "Weekly/2026/2026-W11.md", "week": "2026-W11"}));
    let due = json!({"due": [], "flows": [{"kind": "weekly", "date": "2026-03-13", "role": "primary"}]});
    let mut app = App::new(dt.clone());
    dt.reply("due", due.clone());
    dt.reply("due", due);
    app.wait(125.0);
    assert_eq!(app.commands("week"), ["week --headless --if-not-done --date 2026-03-13"]);
    assert_eq!(notified(&app).iter().filter(|l| l.contains("Weekly rollup written")).count(), 1);
}

#[test]
fn a_rollup_waits_for_a_wrap_up_that_is_due_with_it() {
    let dt = wrap_dt(true);
    let mut app = App::new(dt.clone());
    dt.reply(
        "due",
        json!({"due": [], "flows": [
            {"kind": "wrapup", "date": "2026-03-13", "role": "primary"},
            {"kind": "weekly", "date": "2026-03-13", "role": "primary"},
        ]}),
    );
    app.wait(65.0);
    assert!(app.commands("week").is_empty());
}

#[test]
fn suggested_tags_are_accepted_and_aliased_through_dt() {
    let dt = mock_dt();
    dt.reply("settings schema", json!({"schema": {"properties": {}}, "choices": {}}));
    dt.reply("settings get", json!({"values": {}, "base_hash": "h1"}));
    dt.reply("tags list", json!({"suggestions": [{"tag": "caching", "count": 4}]}));
    let mut app = App::new(dt);
    app.send(Msg::Tray("settings".into()));
    app.send(Msg::Settings(settings::Event::AcceptTag("caching".into())));
    app.send(Msg::Settings(settings::Event::AliasTag("cache".into(), "caching".into())));
    app.send(Msg::Settings(settings::Event::RebuildTags));
    assert_eq!(app.commands("tags accept"), ["tags accept caching --base-hash h1"]);
    assert_eq!(app.commands("tags alias"), ["tags alias cache caching --base-hash h1"]);
    assert_eq!(app.commands("tags rebuild"), ["tags rebuild"]);
}

#[test]
fn a_failed_briefing_is_said_once() {
    let dt = mock_dt();
    with_issue(&dt);
    dt.reply("plan --headless", json!({"status": "issue", "issue": {"id": ISSUE}, "message": "no"}));
    let mut app = App::new(dt.clone());
    dt.reply("due", plan_due("primary"));
    dt.reply("due", json!({"due": [], "flows": [{"kind": "plan", "date": "2026-03-09", "role": "primary"}]}));
    app.wait(125.0);
    assert_eq!(app.commands("plan --headless").len(), 1);
    assert_eq!(notified(&app), ["notify: Wrap-up needs attention / Open to retry."]);
}

#[test]
fn not_now_on_a_card_from_the_menu_leaves_the_evening_as_it_was() {
    let dt = wrap_dt(true);
    dt.reply("due", json!({"due": []}));
    let mut app = App::new(dt.clone());
    app.send(Msg::Tray("wrapup".into()));
    app.send(Msg::CheckIn(checkin::Event::NotNow));
    assert!(!app.card_shown());
    assert!(app.acks().is_empty());
    let mut later = evening(true);
    later["due"] = json!([]);
    dt.reply("due", later);
    app.wait(61.0);
    assert_eq!(wraps(&app), [SCHEDULED]);
}

#[test]
fn after_always_use_a_retry_names_the_model_it_runs_on() {
    let (dt, mut app) = attention();
    let mut reply = shown("quality");
    reply["always"] = json!(true);
    reply["estimates"] = json!({"retry": {"model": "claude-sonnet-5.5", "label": "Sonnet 5.5", "usd": 0.03},
                                "escalate": null});
    dt.reply("issues show", reply);
    app.send(Msg::Tray(format!("issue:{ISSUE}")));
    app.hold();
    app.send(Msg::Issue(issue::Event::Retry));
    assert!(matches!(view(&app), IssueView::Retrying { model: Some(model), .. } if model == "Sonnet 5.5"));
    app.release();
    // No `--model`: the setting already says which.
    assert_eq!(app.commands("issues retry"), [format!("issues retry {ISSUE}")]);
}

#[test]
fn attempts_are_named_for_the_model_that_ran_them() {
    let mut reply = shown("quality");
    // **Always use …** has since changed what a retry runs on.
    reply["estimates"]["retry"]["label"] = json!("Sonnet 5.5");
    reply["always"] = json!(true);
    let found = issue::Open::from(&reply, "Mon 9 Mar".into());
    assert!(found.always);
    assert_eq!((found.ran_on.as_str(), found.retry.label.as_str()), ("Haiku 5.5", "Sonnet 5.5"));
}

// --- the editor ------------------------------------------------------------------

const NOTE: &str = "Notes/plan.md";
const FRONT: &str = "---\ntype: note\n---\n";

fn note(path: &str, body: &str, hash: &str) -> Value {
    json!({
        "path": path, "content": format!("{FRONT}{body}"), "body_start": FRONT.len(), "base_hash": hash,
        "file": format!("/vault/{path}"), "vault_id": "v1", "vault": "Sample", "type": "note",
        "read_only": false, "properties": [], "generated": [], "issues": [], "tags": [],
    })
}

/// The app with `NOTE` open in the editor.
fn editing() -> App {
    let dt = mock_dt();
    dt.reply("read --path", note(NOTE, "one\n", "h1"));
    dt.reply("write", json!({"path": NOTE, "base_hash": "h2"}));
    let mut app = App::new(dt);
    app.send(Msg::OpenEditor(NOTE.into()));
    app
}

impl App {
    fn window(&self) -> std::cell::Ref<'_, Editor> {
        self.c.shell.editor.borrow()
    }

    fn edit(&mut self, event: editor::Event) {
        self.send(Msg::Editor(event));
    }

    /// Text typed into the window, as it tells the controller.
    fn typed(&mut self, body: &str) {
        self.c.shell.editor.borrow_mut().text = TextEdit::new(body);
        self.edit(editor::Event::Changed(Some(editor::Unsaved { front: FRONT.into(), body: body.into() })));
    }

    fn save_note(&mut self) {
        self.c.shell.editor.borrow_mut().save();
        self.pump();
    }

    fn written(&self) -> Vec<(String, String)> {
        self.dt.ran("write").into_iter().map(|(c, stdin)| (c, stdin.unwrap_or_default())).collect()
    }
}

#[test]
fn a_note_is_read_shown_and_watched() {
    let app = editing();
    assert_eq!(app.dt.ran("read"), [(format!("read --path {NOTE}"), None)]);
    assert_eq!(app.window().text.text, "one\n");
    assert_eq!(app.window().note.front, FRONT);
    assert!(*app.c.shell.editor_shown.borrow());
    assert_eq!(*app.c.shell.watched.borrow(), Some(PathBuf::from(format!("/vault/{NOTE}"))));
}

#[test]
fn a_note_that_cannot_be_read_says_why() {
    let dt = mock_dt();
    dt.fail("read --path", "no_such_note", "Notes/plan.md does not exist");
    let mut app = App::new(dt);
    app.send(Msg::OpenEditor(NOTE.into()));
    assert!(app.window().problem.as_deref().is_some_and(|p| p.contains("does not exist")));
}

#[test]
fn a_save_is_checked_against_what_was_read() {
    let mut app = editing();
    app.typed("two\n");
    app.save_note();
    assert_eq!(app.written(), [(format!("write --path {NOTE} --base-hash h1 --stdin"), format!("{FRONT}two\n"))]);
    assert!(!app.window().dirty());
    assert!(app.window().saved_at.is_some());
    app.typed("three\n");
    app.save_note();
    assert_eq!(app.written()[1].0, format!("write --path {NOTE} --base-hash h2 --stdin"));
}

#[test]
fn a_refused_save_keeps_your_text_and_offers_a_way() {
    let mut app = editing();
    app.dt.fail("write", "conflict", "changed since you read it");
    app.typed("mine\n");
    app.save_note();
    assert!(app.window().conflict);
    assert!(app.window().dirty());

    app.dt.reply("write", json!({"path": NOTE, "base_hash": "h4"}));
    app.dt.reply("read --path", note(NOTE, "theirs\n", "h3"));
    let mine = format!("{FRONT}mine\n");
    app.edit(editor::Event::Overwrite(mine.clone()));
    let last = app.written().pop().expect("a write");
    assert_eq!(last, (format!("write --path {NOTE} --base-hash h3 --stdin"), mine));
    assert!(!app.window().conflict);
}

#[test]
fn saving_a_copy_opens_the_copy() {
    let mut app = editing();
    app.typed("mine\n");
    let copy = "Notes/plan (copy).md";
    app.dt.reply("write", json!({"path": copy, "base_hash": "h9"}));
    app.dt.reply("read --path", note(copy, "mine\n", "h9"));
    app.edit(editor::Event::SaveCopy(format!("{FRONT}mine\n")));
    assert_eq!(app.written()[0].0, format!("write --path {NOTE} --copy --stdin"));
    assert_eq!(app.window().note.path, copy);
}

#[test]
fn a_change_underneath_is_offered_once() {
    let mut app = editing();
    app.edit(editor::Event::FileChanged);
    assert!(!app.window().changed_on_disk, "the same bytes are no change");
    app.dt.reply("read --path", note(NOTE, "theirs\n", "h3"));
    app.edit(editor::Event::FileChanged);
    assert!(app.window().changed_on_disk);
    assert_eq!(app.window().text.text, "one\n", "nothing is taken without asking");

    app.edit(editor::Event::KeepMine);
    app.edit(editor::Event::FileChanged);
    app.c.shell.editor.borrow_mut().changed_on_disk = false;
    app.edit(editor::Event::FileChanged);
    assert!(!app.window().changed_on_disk);

    app.edit(editor::Event::Reload);
    assert_eq!(app.window().text.text, "theirs\n");
}

#[test]
fn our_own_write_is_not_a_change_from_outside() {
    let mut app = editing();
    app.typed("two\n");
    app.hold();
    app.save_note();
    app.edit(editor::Event::FileChanged);
    assert_eq!(app.dt.ran("read").len(), 1, "not read while dt writes");
    app.dt.reply("read --path", note(NOTE, "two\n", "h2"));
    app.release();
    app.release();
    assert!(!app.window().changed_on_disk);
}

#[test]
fn unsaved_text_outlives_the_window() {
    let mut app = editing();
    app.typed("draft\n");
    app.wait(1.0);
    app.edit(editor::Event::Closed);
    assert!(!*app.c.shell.editor_shown.borrow());
    assert_eq!(*app.c.shell.watched.borrow(), None);

    app.send(Msg::OpenEditor(NOTE.into()));
    assert_eq!(app.window().text.text, "draft\n");
    assert!(app.window().dirty());
    assert!(!app.window().changed_on_disk);
    assert!(app.written().is_empty(), "a draft never goes to the vault by itself");
}

#[test]
fn a_draft_over_a_file_that_changed_cannot_overwrite_it_unasked() {
    let mut app = editing();
    app.typed("draft\n");
    app.edit(editor::Event::Closed);
    app.dt.reply("read --path", note(NOTE, "theirs\n", "h3"));
    app.send(Msg::OpenEditor(NOTE.into()));
    assert!(app.window().changed_on_disk);
    app.save_note();
    assert_eq!(app.written()[0].0, format!("write --path {NOTE} --base-hash h1 --stdin"));
}

#[test]
fn text_back_to_the_saved_one_leaves_no_draft() {
    let mut app = editing();
    app.typed("draft\n");
    app.wait(1.0);
    app.edit(editor::Event::Changed(None));
    app.edit(editor::Event::Closed);
    app.send(Msg::OpenEditor(NOTE.into()));
    assert_eq!(app.window().text.text, "one\n");
}

#[test]
fn a_paste_is_looked_through_by_dt() {
    let mut app = editing();
    app.dt.reply("redact", json!({"text": "[REDACTED]", "redactions": {"github-token": 1}}));
    app.c.shell.editor.borrow_mut().text = TextEdit::new("one\nsecret");
    app.edit(editor::Event::Redact { at: 4, text: "secret".into() });
    assert_eq!(app.dt.ran("redact"), [("redact --stdin".to_owned(), Some("secret".to_owned()))]);
    assert_eq!(app.window().text.text, "one\n[REDACTED]");
    assert_eq!(app.window().notice, Some(editor::Notice::Redacted { count: 1 }));
}

#[test]
fn a_property_is_changed_by_dt_and_saved_by_you() {
    let mut app = editing();
    let front = "---\ntype: note\ntags: [a]\n---\n";
    app.dt.reply("frontmatter", json!({"front": front, "properties": [{"key": "tags", "value": "a", "owned": false}]}));
    app.edit(editor::Event::SetProperty { key: "tags".into(), value: "a".into(), front: FRONT.into() });
    assert_eq!(app.dt.ran("frontmatter"), [("frontmatter --set tags=a --stdin".to_owned(), Some(FRONT.to_owned()))]);
    assert_eq!(app.window().note.front, front);
    assert!(app.window().dirty());
    assert!(app.written().is_empty());
}

#[test]
fn a_run_saves_first_then_reads_what_dt_wrote() {
    let mut app = editing();
    app.typed("mine\n");
    app.dt.reply("plan", json!({"status": "ran"}));
    app.dt.reply("read --path", note(NOTE, "made\n", "h5"));
    let args: Vec<String> = ["plan", "--refresh"].map(str::to_owned).into();
    app.edit(editor::Event::Run { args, save: Some(format!("{FRONT}mine\n")) });
    assert_eq!(app.written()[0].0, format!("write --path {NOTE} --base-hash h1 --stdin"));
    assert_eq!(app.dt.ran("plan --refresh").len(), 1);
    assert_eq!(app.window().text.text, "made\n");
    assert_eq!(app.window().running, None);
    assert_eq!(app.window().problem, None);
}

#[test]
fn a_run_that_fails_says_so_on_the_note() {
    let mut app = editing();
    app.dt.fail("issues retry", "still_failing", "Summary was short.");
    let args: Vec<String> = ["issues", "retry", "x"].map(str::to_owned).into();
    app.edit(editor::Event::Run { args, save: None });
    assert!(app.window().problem.as_deref().is_some_and(|p| p.contains("Summary was short")));
}

#[test]
fn an_answer_about_a_note_that_was_left_is_dropped() {
    let mut app = editing();
    app.hold();
    app.edit(editor::Event::Reload);
    app.dt.reply("read --path Notes/other.md", note("Notes/other.md", "other\n", "o1"));
    app.send(Msg::OpenEditor("Notes/other.md".into()));
    app.release();
    assert_eq!(app.window().note.path, "Notes/other.md");
    assert_eq!(app.window().text.text, "other\n");
}
