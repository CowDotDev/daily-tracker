//! Updates, as the app sees them (plan §16.5 and §16.9): when to ask `dt`, what the
//! tray and the windows say, and what happens after a restart. `dt` does the work.

use std::time::{Duration, Instant, SystemTime};

use super::{Controller, Done, Shell};
use crate::dt::{DtError, Value};
use crate::menu::UpdateItem;
use crate::update::{Event, Running, View};

/// On start, after a sleep, and then this often.
const CHECK_EVERY: Duration = Duration::from_secs(6 * 3600);
/// In auto mode, when now is not the moment.
const TRY_AGAIN: Duration = Duration::from_secs(600);
/// While an update runs.
const FOLLOW: Duration = Duration::from_millis(300);
const STATUS: Duration = Duration::from_secs(60);
/// A wall clock this far ahead of the steady one means the machine was asleep.
const SLEPT: Duration = Duration::from_secs(120);

/// What the update window is about.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(super) enum Showing {
    Offer,
    Running,
    Outcome,
    Required,
}

pub(super) struct Updates {
    /// The last `dt update status`.
    pub status: Value,
    pub showing: Option<Showing>,
    /// What a click on the last notification opens.
    pub click: Option<Showing>,
    /// An update was asked for or is running.
    applying: bool,
    /// `dt` has not yet said that it started.
    starting: bool,
    /// Counts starts; a status asked for before the latest one is out of date.
    starts: u64,
    asked: bool,
    pub checking: bool,
    /// When the outcome already dealt with happened.
    handled: String,
    /// Why this version could not be started.
    failure: Option<String>,
    told_required: bool,
    next_check: Instant,
    next_status: Instant,
    last_tick: (Instant, SystemTime),
}

impl Updates {
    pub fn new(now: Instant) -> Self {
        Updates {
            status: Value::Null,
            showing: None,
            click: None,
            applying: false,
            starting: false,
            starts: 0,
            asked: false,
            checking: false,
            handled: String::new(),
            failure: None,
            told_required: false,
            next_check: now,
            next_status: now,
            last_tick: (now, SystemTime::now()),
        }
    }

    fn text(&self, name: &str) -> String {
        self.status[name].as_str().unwrap_or_default().to_owned()
    }

    fn checkout(&self) -> bool {
        self.status["source"] == "checkout"
    }

    fn notice(&self) -> Option<&Value> {
        Some(&self.status["notice"]).filter(|n| n.is_object())
    }

    /// The view of how the last update ended, if it did.
    fn outcome(&self) -> Option<View> {
        if let Some(message) = &self.failure {
            let title = format!("Update failed. You're still on {}.", self.text("version"));
            return Some(View::Failed { title, message: message.clone() });
        }
        let notice = self.notice()?;
        let said = |name: &str| notice[name].as_str().unwrap_or_default().to_owned();
        let (version, from, message) = (said("version"), said("from"), said("message"));
        let from = if from.is_empty() { self.text("version") } else { from };
        match notice["kind"].as_str()? {
            "updated" => Some(View::Updated { version, notes: said("notes") }),
            "rolled_back" => Some(View::Failed { title: format!("Update failed. You're back on {from}."), message }),
            "failed" => Some(View::Failed { title: format!("Update failed. You're still on {from}."), message }),
            "blocked" => Some(View::Blocked { label: version, reason: message }),
            _ => None,
        }
    }

    fn offer(&self) -> Option<View> {
        let offer = &self.status["available"];
        let version = offer["version"].as_str()?.to_owned();
        Some(View::Available {
            version,
            current: self.text("version"),
            notes: offer["notes"].as_str().unwrap_or_default().to_owned(),
            upgrades: offer["requires_migration"].as_bool() == Some(true),
        })
    }

    fn running(&self) -> View {
        let version = self.status["available"]["version"].as_str().unwrap_or_default();
        View::Running(Running::from(&self.status["progress"], version, self.checkout()))
    }
}

/// The words after "Update required:".
pub(super) struct Required {
    pub mismatch: bool,
    pub by: Option<String>,
}

impl<S: Shell> Controller<S> {
    pub(super) fn tick_updates(&mut self, now: Instant) {
        let (then, wall) = self.updates.last_tick;
        let now_wall = SystemTime::now();
        self.updates.last_tick = (now, now_wall);
        let slept = now_wall.duration_since(wall).unwrap_or_default();
        if slept > now.saturating_duration_since(then) + SLEPT {
            self.updates.next_check = now;
        }
        if now >= self.updates.next_check {
            self.updates.next_check = now + CHECK_EVERY;
            self.check_updates(false);
        }
        if now >= self.updates.next_status && !self.updates.asked {
            self.updates.next_status = now + if self.updates.applying { FOLLOW } else { STATUS };
            self.ask_update_status();
        }
    }

    fn ask_update_status(&mut self) {
        self.updates.asked = true;
        let asked = self.updates.starts;
        self.background(move |dt| Done::UpdateStatus(asked, dt.call(&["update", "status"], None)));
    }

    /// `force` asks the server even if it said to wait.
    pub(super) fn check_updates(&mut self, force: bool) {
        if self.updates.checking {
            return;
        }
        self.updates.checking = true;
        self.show_in_settings();
        let idle = (self.idle)().map(|seconds| format!("{seconds:.0}"));
        self.background(move |dt| {
            let mut args = vec!["update", "check"];
            if force {
                args.push("--force");
            }
            if let Some(idle) = &idle {
                args.extend(["--idle-seconds", idle.as_str()]);
            }
            Done::UpdateChecked(dt.call(&args, None))
        });
    }

    pub(super) fn update_checked(&mut self, result: Result<Value, DtError>) {
        self.updates.checking = false;
        let Ok(found) = result else {
            self.show_in_settings();
            return;
        };
        let apply = found["apply_now"].as_bool();
        let waiting = found["mode"] == "auto" && found["offer"].as_bool() == Some(true);
        self.take_status(found);
        match apply {
            Some(true) => self.apply_update("auto"),
            Some(false) if waiting => self.updates.next_check = self.now + TRY_AGAIN,
            _ => {}
        }
    }

    pub(super) fn update_status(&mut self, asked: u64, result: Result<Value, DtError>) {
        self.updates.asked = false;
        // Asked before the latest start: it cannot know about it.
        if asked != self.updates.starts {
            return;
        }
        if let Ok(status) = result {
            self.take_status(status);
        }
    }

    fn take_status(&mut self, status: Value) {
        self.updates.status = status;
        let running = self.updates.status["running"].as_bool() == Some(true);
        if running {
            // Followed closely, whoever started it.
            self.updates.applying = true;
            self.updates.next_status = self.updates.next_status.min(self.now + FOLLOW);
        } else if !self.updates.starting {
            self.updates.applying = false;
            self.settle_outcome();
        }
        self.show_update_window();
        self.show_in_settings();
        self.refresh_tray();
    }

    /// Nothing is running: say how the last one ended, once.
    fn settle_outcome(&mut self) {
        let notice = self.updates.notice().filter(|n| n["seen"].as_bool() != Some(true)).cloned();
        let fresh = notice.filter(|n| n["at"].as_str().is_some_and(|at| at != self.updates.handled));
        let Some(notice) = fresh else {
            // Over without a word: a rollback, or a run that had nothing to say.
            if self.updates.showing == Some(Showing::Running) {
                self.close_update_window();
            }
            return;
        };
        self.updates.handled = notice["at"].as_str().unwrap_or_default().to_owned();
        self.updates.failure = None;
        let kind = notice["kind"].as_str().unwrap_or_default();
        if kind == "cancelled" {
            self.close_update_window();
            self.action_quietly(&["update", "seen"]);
            return;
        }
        // Asked for by hand, so the answer is shown; on its own, only said.
        if notice["trigger"] != "auto" {
            self.open_update_window(Showing::Outcome);
            return;
        }
        let version = notice["version"].as_str().unwrap_or_default();
        let (title, body) = match kind {
            "updated" => (format!("Updated to {version}"), "Click to see what's new.".to_owned()),
            _ => ("Update failed".to_owned(), notice["message"].as_str().unwrap_or_default().to_owned()),
        };
        self.notify(&title, &body);
        self.updates.click = Some(Showing::Outcome);
    }

    pub(super) fn required(&self) -> Option<Required> {
        if self.mismatch {
            return Some(Required { mismatch: true, by: None });
        }
        self.read_only.then(|| Required { mismatch: false, by: self.status["upgraded_by"].as_str().map(str::to_owned) })
    }

    /// The vault is newer than this version, or `dt` is: say so once.
    pub(super) fn notice_required(&mut self) {
        let Some(required) = self.required() else {
            self.updates.told_required = false;
            return;
        };
        if std::mem::replace(&mut self.updates.told_required, true) {
            return;
        }
        // The mismatch is already said as the app's problem.
        if !required.mismatch {
            let by = required.by.as_deref().unwrap_or("another device");
            self.notify("Update required", &format!("Your vault was upgraded by {by}."));
        }
        self.updates.click = Some(Showing::Required);
        self.check_updates(false);
    }

    fn view(&self, showing: Showing) -> Option<View> {
        match showing {
            Showing::Running => Some(self.updates.running()),
            Showing::Outcome => self.updates.outcome(),
            Showing::Offer => self.updates.offer().or_else(|| self.updates.outcome()),
            Showing::Required => self.required().map(|r| {
                if r.mismatch { View::Mismatch } else { View::ReadOnly { by: r.by, queued: self.queued.unwrap_or(0) } }
            }),
        }
    }

    pub(super) fn open_update_window(&mut self, showing: Showing) {
        let Some(view) = self.view(showing) else { return };
        self.updates.showing = Some(showing);
        let dark = self.dark();
        self.shell.update(Box::new(move |s| (s.view, s.dark) = (Some(view), dark)));
        self.shell.show_update();
    }

    /// What is in the window follows what `dt` says.
    fn show_update_window(&mut self) {
        let Some(showing) = self.updates.showing else { return };
        if let Some(view) = self.view(showing) {
            self.shell.update(Box::new(move |s| s.view = Some(view)));
        }
    }

    fn close_update_window(&mut self) {
        if self.updates.showing.take().is_some() {
            self.shell.hide_update();
        }
    }

    /// The window goes away; an outcome it showed has been seen.
    fn dismissed(&mut self) {
        let seen = matches!(self.updates.showing, Some(Showing::Outcome)) && self.updates.failure.is_none();
        self.updates.failure = None;
        if seen {
            self.action_quietly(&["update", "seen"]);
            if self.updates.status["notice"].is_object() {
                self.updates.status["notice"]["seen"] = Value::Bool(true);
            }
        }
    }

    /// Update now, in Settings. An update that upgrades the vault is shown first,
    /// with its warning; that window has its own Update now.
    pub(super) fn apply_from_settings(&mut self) {
        if !self.updates.applying && self.updates.status["available"]["requires_migration"] == true {
            self.open_update_window(Showing::Offer);
        } else {
            self.apply_update("manual");
        }
    }

    pub(super) fn apply_update(&mut self, trigger: &'static str) {
        if self.updates.applying {
            if trigger == "manual" {
                self.open_update_window(Showing::Running);
            }
            return;
        }
        self.start_update(trigger, vec!["update", "apply", "--detach", "--trigger", trigger]);
    }

    fn start_update(&mut self, trigger: &'static str, args: Vec<&'static str>) {
        (self.updates.applying, self.updates.starting) = (true, true);
        self.updates.starts += 1;
        self.updates.failure = None;
        if let Some(status) = self.updates.status.as_object_mut() {
            status.remove("progress");
        }
        if trigger == "manual" {
            self.open_update_window(Showing::Running);
        }
        self.refresh_tray();
        self.show_in_settings();
        self.background(move |dt| Done::UpdateStarted(trigger, dt.call(&args, None)));
    }

    pub(super) fn update_started(&mut self, trigger: &str, result: Result<Value, DtError>) {
        self.updates.starting = false;
        self.updates.asked = false;
        self.updates.starts += 1;
        match result {
            Ok(_) => self.ask_update_status(),
            Err(error) => {
                self.updates.applying = false;
                let message = super::told(&error);
                if trigger == "manual" {
                    self.updates.failure = Some(message);
                    self.open_update_window(Showing::Outcome);
                } else {
                    self.notify("Update failed", &message);
                }
                self.refresh_tray();
                self.show_in_settings();
            }
        }
    }

    pub(super) fn on_update(&mut self, event: Event) {
        match event {
            Event::Apply => self.apply_update("manual"),
            Event::Skip => self.choose(&["update", "skip"]),
            Event::Tomorrow => self.choose(&["update", "snooze"]),
            Event::Cancel => self.action_quietly(&["update", "cancel"]),
            Event::ViewLog => self.action(None, vec!["update".into(), "log".into(), "--open".into()]),
            Event::Close => {
                self.dismissed();
                self.close_update_window();
            }
            Event::Closed => {
                self.dismissed();
                self.updates.showing = None;
            }
        }
    }

    /// Skip or tomorrow: the offer is put away.
    fn choose(&mut self, args: &'static [&'static str]) {
        self.close_update_window();
        self.background(move |dt| Done::UpdateChose(dt.call(args, None)));
    }

    pub(super) fn update_chose(&mut self, result: Result<Value, DtError>) {
        if let Err(error) = result {
            self.notify("daily-tracker", &super::told(&error));
        }
        self.updates.asked = false;
        self.updates.starts += 1;
        self.ask_update_status();
    }

    pub(super) fn roll_back(&mut self) {
        if !self.updates.applying {
            self.start_update("manual", vec!["update", "rollback", "--detach"]);
        }
    }

    pub(super) fn reload_checkout(&mut self) {
        if !self.updates.applying {
            self.start_update("manual", vec!["dev", "reload", "--detach"]);
        }
    }

    pub(super) fn show_in_settings(&self) {
        let (status, checking) = (self.updates.status.clone(), self.updates.checking);
        let busy = self.updates.applying;
        self.shell.settings(Box::new(move |s| {
            (s.update, s.checking, s.updating) = (status, checking, busy);
        }));
    }

    pub(super) fn update_item(&self) -> UpdateItem {
        let status = &self.updates.status;
        if self.updates.applying {
            return UpdateItem::Running;
        }
        if let Some(required) = self.required() {
            return UpdateItem::Required { by: required.by, mismatch: required.mismatch };
        }
        let unseen = self.updates.notice().filter(|n| n["kind"] == "updated" && n["seen"] != true);
        if let Some(version) = unseen.and_then(|n| n["version"].as_str()) {
            return UpdateItem::Updated { version: version.to_owned() };
        }
        if self.updates.checkout() {
            let label = status["dev"]["label"].as_str().unwrap_or("Up to date with upstream").to_owned();
            return UpdateItem::Checkout {
                label,
                commits: status["dev"]["commits"].as_u64().unwrap_or(0),
                blocked: status["dev"]["blocked"].is_string(),
            };
        }
        match status["available"]["version"].as_str() {
            Some(version) if status["offer"].as_bool() == Some(true) => {
                UpdateItem::Available { version: version.to_owned() }
            }
            _ => UpdateItem::None,
        }
    }

    /// The tray's `update:…` items.
    pub(super) fn on_update_item(&mut self, what: &str) {
        match what {
            "open" => self.open_update_window(Showing::Offer),
            "done" => self.open_update_window(Showing::Outcome),
            "progress" => self.open_update_window(Showing::Running),
            "apply" => self.apply_update("manual"),
            "skip" => self.on_update(Event::Skip),
            "tomorrow" => self.on_update(Event::Tomorrow),
            "log" => self.on_update(Event::ViewLog),
            "reload" => self.reload_checkout(),
            _ => {}
        }
    }
}
