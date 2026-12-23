//! The wrap-up, the summaries that need attention and writing one again (plan §8.4 and
//! §9.4): when to ask `dt`, what the card, the tray and the issue panel say.

use std::collections::BTreeSet;
use std::path::PathBuf;
use std::time::Duration;

use super::{Controller, Done, Msg, Shell, Timer, Writing, card_seconds, day_label, sentence, told};
use crate::checkin::{Question, Wrap};
use crate::dt::{DtError, Value};
use crate::issue::{Event, Missed, Open, View};

/// How long the card says the wrap-up is saved (CHK-09).
const SAVED_SHOWS: Duration = Duration::from_secs(10);
/// How long the panel says an issue is dismissed.
const DISMISSED_SHOWS: Duration = Duration::from_secs(3);
/// Marks a week without a rollup among the issues' ids.
const MISSED: &str = "missed:";

/// An open issue, as `dt status` lists it.
struct Listed {
    id: String,
    label: String,
    date: String,
    /// Not an issue of a note: a week with no rollup.
    missed: Option<Missed>,
}

impl Listed {
    /// `Wrap-up · Mon 9 Mar`
    fn title(&self) -> String {
        match &self.missed {
            Some(missed) => format!("Weekly rollup missed · week of {}", missed.from),
            None => format!("{} · {}", self.label, day_label(&self.date)),
        }
    }
}

/// The issue the panel is about.
struct Panel {
    id: String,
    title: String,
    found: Option<Box<Open>>,
    retrying: bool,
}

#[derive(Default)]
pub(super) struct Evening {
    /// The day `dt wrap` is writing now.
    pub wrapping: Option<String>,
    /// The sessions it has summarised so far.
    sessions: Option<u64>,
    /// The day the schedule last had it written here. `dt` says when to try again.
    started: Option<String>,
    /// The day this device should write once the card has been answered.
    pub owed: Option<String>,
    /// What is being written again from the menu.
    pub regenerating: Option<&'static str>,
    /// The missed week that is being written from the panel.
    pub writing_week: Option<String>,
    issues: Vec<Listed>,
    /// Issues that have had their one notification, on this device.
    notified: Option<BTreeSet<String>>,
    panel: Option<Panel>,
    /// The issue a click on the last notification opens.
    pub click: Option<String>,
}

fn many(count: u64, one: &str, more: &str) -> String {
    format!("{count} {}", if count == 1 { one } else { more })
}

fn said(reply: &Value, name: &str) -> String {
    reply[name].as_str().unwrap_or_default().to_owned()
}

/// A reply, with a command that could not be run put the same way.
fn reply(result: Result<Value, DtError>) -> Value {
    result.unwrap_or_else(|error| serde_json::json!({"status": "failed", "message": told(&error)}))
}

impl<S: Shell> Controller<S> {
    // --- the wrap-up -------------------------------------------------------------

    /// Whether the card is still asking about that day's wrap-up.
    fn asking_about(&self, date: &str) -> bool {
        self.prompt.as_ref().is_some_and(|p| p.question == Question::Wrapup && p.date == date && !p.saved)
    }

    /// Whether the card is following that day's wrap-up being written.
    fn following(&self, date: &str) -> bool {
        self.prompt.as_ref().is_some_and(|p| p.question == Question::Wrapup && p.date == date && p.wrapping)
    }

    /// `dt due` says this device should write the wrap-up now.
    pub(super) fn wrap_due(&mut self, date: String, retry: bool) {
        // The answer on the card may belong in it, so the card goes first.
        if self.asking_about(&date) {
            self.evening.owed = Some(date);
            return;
        }
        if !retry && self.evening.started.as_ref() == Some(&date) {
            return;
        }
        self.wrap(date, false);
    }

    /// Starts `dt wrap` off to one side. `asked` means you asked for it here, so it is
    /// written even if another device already has.
    pub(super) fn wrap(&mut self, date: String, asked: bool) {
        self.evening.owed = None;
        if self.evening.wrapping.is_some() {
            return;
        }
        self.evening.wrapping = Some(date.clone());
        self.evening.started = Some(date.clone());
        self.evening.sessions = None;
        let tx = self.tx.clone();
        self.background(move |dt| {
            let mut args = vec!["wrap", "--headless", "--progress", "--date", date.as_str()];
            if !asked {
                args.push("--if-not-done");
            }
            let result = dt.call_steps(&args, &mut |step| {
                let _ = tx.send(Msg::Done(Done::Step(date.clone(), step.clone())));
            });
            Done::Wrapped(date, asked, result)
        });
    }

    /// The card turns into the progress of the wrap-up (CHK-08).
    pub(super) fn card_wraps(&mut self, asked: bool) {
        let Some(prompt) = &mut self.prompt else { return };
        (prompt.saved, prompt.wrapping) = (true, true);
        let date = prompt.date.clone();
        self.cancel(Timer::HideCheckIn);
        self.wrap(date, asked);
        let sessions = self.evening.sessions;
        self.shell.check_in(Box::new(move |s| {
            (s.more, s.error, s.typing) = (false, None, false);
            s.wrap = Some(Wrap::Writing { sessions });
        }));
    }

    pub(super) fn wrap_step(&mut self, date: &str, step: &Value) {
        if step["progress"] != "wrapup" {
            return;
        }
        let sessions = step["sessions"].as_u64().unwrap_or(0);
        self.evening.sessions = Some(sessions);
        if self.following(date) {
            self.shell.check_in(Box::new(move |s| s.wrap = Some(Wrap::Writing { sessions: Some(sessions) })));
        }
    }

    pub(super) fn wrapped(&mut self, date: &str, asked: bool, result: Result<Value, DtError>) {
        self.evening.wrapping = None;
        let found = reply(result);
        // The week's last wrap-up writes the weekly rollup too.
        let weekly = (said(&found["weekly"], "status") == "ran").then(|| found["weekly"].clone());
        let status = said(&found, "status");
        let message = sentence(&said(&found, "message"));
        let path = said(&found, "path");
        let count = |name: &str| found[name].as_u64().unwrap_or(0);
        let sessions = many(count("sessions"), "session", "sessions");
        let entries = many(count("entries"), "entry", "entries");
        if self.following(date) {
            let shown = match status.as_str() {
                "ran" => {
                    let usd = found["usd"].as_f64().unwrap_or(0.0);
                    let warnings = found["warnings"].as_array().into_iter().flatten();
                    let warnings = warnings.filter_map(|w| w.as_str().map(sentence)).collect();
                    Wrap::Saved { facts: format!("{sessions} · {entries} · ${usd:.4}"), warnings }
                }
                "skipped" => Wrap::Note("Already written today.".into()),
                "issue" => {
                    if let Some(prompt) = &mut self.prompt {
                        prompt.issue = said(&found["issue"], "id");
                    }
                    Wrap::Attention(message)
                }
                "retry_later" => Wrap::Note(format!("{message}. Trying again by itself.")),
                _ => Wrap::Note(message),
            };
            if matches!(shown, Wrap::Saved { .. }) {
                self.briefing_note = path;
                self.after(SAVED_SHOWS, Timer::HideCheckIn);
            }
            self.shell.check_in(Box::new(move |s| s.wrap = Some(shown)));
        } else {
            match status.as_str() {
                "ran" if weekly.is_none() => {
                    self.notify("Wrap-up saved", &format!("{sessions} · {entries}"));
                    self.note_click = (!path.is_empty()).then_some(path);
                }
                "unavailable" | "failed" if asked => self.notify("Couldn't write the wrap-up", &message),
                "issue" if asked => self.say_again(&found),
                // An issue has its own notification; the rest sorts itself out.
                _ => {}
            }
        }
        if let Some(weekly) = weekly {
            self.say_rolled_up(&weekly, "Weekly rollup written");
        }
        self.poll(false);
    }

    /// The scheduled rollup came back. A failure has its own notification, or sorts
    /// itself out.
    pub(super) fn rolled_up(&mut self, result: Result<Value, DtError>) {
        self.rolling = false;
        let found = reply(result);
        if said(&found, "status") == "ran" {
            self.say_rolled_up(&found, "Weekly rollup written");
        }
        self.poll(false);
    }

    /// Says which week was written; a click opens it.
    pub(super) fn say_rolled_up(&mut self, reply: &Value, title: &str) {
        let week = said(reply, "week");
        self.notify(title, &format!("{} · {week}", self.vault));
        let path = said(reply, "path");
        self.note_click = (!path.is_empty()).then_some(path);
    }

    /// **Wrap up** from the menu: the last question, then the wrap-up, on this device.
    pub(super) fn wrap_my_day(&mut self) {
        let date = self.status["date"].as_str().unwrap_or_default().to_owned();
        if date.is_empty() || self.read_only || self.mismatch {
            return;
        }
        if !self.asking_about(&date) && !self.following(&date) {
            // Words in another card are kept before it makes way.
            self.set_aside();
            let seconds = card_seconds(self.prefs.auto_dismiss);
            self.show_prompt(Question::Wrapup, date.clone(), String::new(), seconds);
            if self.evening.wrapping.as_ref() == Some(&date) {
                self.card_wraps(true);
            }
        }
        if let Some(prompt) = &mut self.prompt {
            prompt.asked = true;
        }
        self.shell.focus_check_in();
    }

    /// **Not now**: this device leaves today's wrap-up unwritten. On a card you opened
    /// from the menu it only closes the card, and the evening goes as it would have.
    pub(super) fn not_now(&mut self, typed: String) {
        if !typed.is_empty() {
            self.add_to_draft(typed);
        }
        if let Some(prompt) = self.prompt.as_ref().filter(|p| !p.slot.is_empty()) {
            // The schedule leaves it be from here on; `dt` remembers that across restarts.
            self.evening.started = Some(prompt.date.clone());
            self.evening.owed = None;
            self.ack("declined");
        }
        self.prompt = None;
        self.shell.hide_check_in();
    }

    // --- writing one section again -----------------------------------------------

    pub(super) fn regenerate(&mut self, what: &str) {
        let date = self.status["date"].as_str().unwrap_or_default().to_owned();
        if date.is_empty() || self.read_only || self.mismatch {
            return;
        }
        let (label, args): (&'static str, &[&str]) = match what {
            "plan" => return self.write_briefing(Writing { date, asked: true, refresh: true }),
            "chat_summary" => ("Agent Chat Summary", &["wrap", "--headless", "--only", "chat_summary"]),
            "wrapup" => ("Wrap-up", &["wrap", "--headless", "--refresh"]),
            // The one you have been reading, which early in a week is last week's.
            "weekly" => ("Weekly rollup", &["week", "--headless", "--refresh", "--week", "latest"]),
            _ => return,
        };
        if self.evening.regenerating.is_some() || self.evening.wrapping.is_some() {
            return;
        }
        self.evening.regenerating = Some(label);
        let dated = what != "weekly";
        self.background(move |dt| {
            let mut args = args.to_vec();
            if dated {
                args.extend(["--date", date.as_str()]);
            }
            let result = dt.call_long(&args);
            Done::Regenerated(label, date, result)
        });
    }

    pub(super) fn regenerated(&mut self, label: &str, date: &str, result: Result<Value, DtError>) {
        self.evening.regenerating = None;
        let found = reply(result);
        if said(&found["weekly"], "status") == "ran" {
            self.say_rolled_up(&found["weekly"], "Weekly rollup written");
        }
        let message = sentence(&said(&found, "message"));
        match found["status"].as_str().unwrap_or_default() {
            "ran" if !said(&found, "week").is_empty() => {
                self.say_rolled_up(&found, &format!("{label} written again"));
            }
            "ran" => {
                let day = format!("{} · {}", self.vault, day_label(date));
                self.notify(&format!("{label} written again"), &day);
                let path = said(&found, "path");
                self.note_click = (!path.is_empty()).then_some(path);
            }
            // The poll below says so.
            "issue" => self.say_again(&found),
            _ => self.notify(&format!("Couldn't write the {label}"), &message),
        }
        self.poll(false);
    }

    // --- needs attention ---------------------------------------------------------

    /// The open issues `dt status` listed, each notified once.
    pub(super) fn take_issues(&mut self, status: &Value) {
        let Some(found) = status["issues"].as_array() else { return };
        self.evening.issues = found
            .iter()
            .filter_map(|issue| {
                let id = issue["id"].as_str()?.to_owned();
                Some(Listed { id, label: said(issue, "label"), date: said(issue, "date"), missed: None })
            })
            .chain(status["missed_weeks"].as_array().into_iter().flatten().filter_map(|found| {
                let week = found["week"].as_str()?.to_owned();
                let from = day_label(found["from"].as_str()?);
                let early = found["early"].as_bool().unwrap_or(false);
                let id = format!("{MISSED}{week}");
                let missed = Some(Missed { week, from, early });
                Some(Listed { id, label: "Weekly rollup".into(), date: String::new(), missed })
            }))
            .collect();
        let file = self.notified_file();
        let notified = self.evening.notified.get_or_insert_with(|| {
            let read = file.as_ref().and_then(|file| std::fs::read(file).ok());
            read.and_then(|bytes| serde_json::from_slice(&bytes).ok()).unwrap_or_default()
        });
        let open: BTreeSet<String> = self.evening.issues.iter().map(|i| i.id.clone()).collect();
        let new: Vec<(String, String, String)> = self
            .evening
            .issues
            .iter()
            .filter(|i| !notified.contains(&i.id))
            .map(|i| match &i.missed {
                Some(missed) => {
                    let body = format!("Week of {}. Open to write it.", missed.from);
                    (i.id.clone(), "Weekly rollup missed".into(), body)
                }
                None => (i.id.clone(), format!("{} needs attention", i.label), "Open to retry.".into()),
            })
            .collect();
        if *notified == open {
            return;
        }
        // Closed ones are forgotten, so the list stays short.
        notified.clone_from(&open);
        if let (Some(file), Ok(bytes)) = (file, serde_json::to_vec(&open)) {
            let written = file.parent().map_or(Ok(()), std::fs::create_dir_all);
            if let Err(error) = written.and_then(|()| std::fs::write(&file, bytes)) {
                eprintln!("could not remember what was notified: {error}");
            }
        }
        for (id, title, body) in new {
            self.notify(&title, &body);
            self.evening.click = Some(id);
        }
    }

    /// You asked for what has just failed, so it is said again if it was said before.
    pub(super) fn say_again(&mut self, reply: &Value) {
        if let (Some(notified), Some(id)) = (&mut self.evening.notified, reply["issue"]["id"].as_str()) {
            notified.remove(id);
        }
    }

    fn notified_file(&self) -> Option<PathBuf> {
        self.drafts.beside(&self.vault_id, "notified.json")
    }

    /// `(id, "Wrap-up · Mon 9 Mar")` for the tray's **Needs attention**.
    pub(super) fn attention(&self) -> Vec<(String, String)> {
        self.evening.issues.iter().map(|i| (i.id.clone(), i.title())).collect()
    }

    // --- the issue panel ---------------------------------------------------------

    pub(super) fn open_issue(&mut self, id: String) {
        if id.is_empty() {
            return;
        }
        // One issue per window; one that is being retried is shown as it is.
        if self.evening.panel.as_ref().is_some_and(|p| p.id == id && p.retrying) {
            self.shell.show_issue();
            return;
        }
        if let Some(week) = id.strip_prefix(MISSED) {
            let week = week.to_owned();
            self.open_missed(id, &week);
            return;
        }
        let title = self.evening.issues.iter().find(|i| i.id == id).map_or_else(String::new, Listed::title);
        self.evening.panel = Some(Panel { id, title, found: None, retrying: false });
        self.cancel(Timer::CloseIssue);
        let dark = self.dark();
        self.shell.issue(Box::new(move |s| {
            (s.view, s.details_open, s.error, s.dark) = (View::Loading, false, None, dark);
        }));
        self.shell.show_issue();
        self.load_issue(None);
    }

    /// The panel for a week without a rollup. `dt status` has said all there is to say.
    fn open_missed(&mut self, id: String, week: &str) {
        let listed = self.evening.issues.iter().find(|i| i.id == id).and_then(|i| i.missed.clone());
        let writing = self.evening.writing_week.as_deref() == Some(week);
        // Written or dismissed since the notification was made.
        let Some(missed) = listed else { return };
        let title = missed.title();
        let view = if writing { View::Writing { title: title.clone() } } else { View::Missed(missed) };
        self.evening.panel = Some(Panel { id, title, found: None, retrying: writing });
        self.cancel(Timer::CloseIssue);
        let dark = self.dark();
        self.shell.issue(Box::new(move |s| {
            (s.view, s.details_open, s.error, s.dark) = (view, false, None, dark);
        }));
        self.shell.show_issue();
    }

    /// The missed week the panel is about.
    fn panel_week(&self) -> Option<String> {
        self.evening.panel.as_ref().and_then(|p| p.id.strip_prefix(MISSED)).map(str::to_owned)
    }

    /// **Write rollup**.
    fn write_missed(&mut self) {
        let Some(week) = self.panel_week() else { return };
        if self.evening.writing_week.is_some() || self.read_only || self.mismatch {
            return;
        }
        let Some(panel) = &mut self.evening.panel else { return };
        panel.retrying = true;
        let title = panel.title.clone();
        self.evening.writing_week = Some(week.clone());
        self.show_view(View::Writing { title }, None);
        self.background(move |dt| {
            let result = dt.call_long(&["week", "--headless", "--if-not-done", "--week", week.as_str()]);
            Done::MissedWritten(week, result)
        });
    }

    pub(super) fn missed_written(&mut self, week: &str, result: Result<Value, DtError>) {
        self.evening.writing_week = None;
        let here = self.panel_week().as_deref() == Some(week);
        if let Some(panel) = self.evening.panel.as_mut().filter(|_| here) {
            panel.retrying = false;
        }
        let found = reply(result);
        let message = sentence(&said(&found, "message"));
        match said(&found, "status").as_str() {
            "ran" => {
                if here {
                    self.close_issue();
                }
                self.say_rolled_up(&found, "Weekly rollup written");
            }
            "skipped" if here => {
                let title = self.evening.panel.as_ref().map(|p| p.title.clone()).unwrap_or_default();
                let message = "Already written.".into();
                self.show_view(View::Resolved { title, message, path: String::new() }, None);
            }
            // It is an issue of the note now, with its own notification and panel.
            "issue" => {
                self.say_again(&found);
                self.poll(false);
                if here {
                    self.evening.panel = None;
                    self.open_issue(said(&found["issue"], "id"));
                }
                return;
            }
            _ if here => {
                let listed = self.evening.issues.iter().find(|i| i.id.strip_prefix(MISSED) == Some(week));
                if let Some(missed) = listed.and_then(|i| i.missed.clone()) {
                    self.show_view(View::Missed(missed), Some(message));
                }
            }
            _ => self.notify("Couldn't write the weekly rollup", &message),
        }
        self.poll(false);
    }

    /// **Dismiss**: this week is not pointed out again, on any device.
    fn dismiss_missed(&mut self, week: String) {
        if self.panel_week().is_none() || self.evening.writing_week.is_some() {
            return;
        }
        self.background(move |dt| {
            let result = dt.call(&["week", "--dismiss", "--week", week.as_str()], None);
            Done::MissedDismissed(week, result)
        });
    }

    pub(super) fn missed_dismissed(&mut self, week: &str, result: Result<Value, DtError>) {
        if self.panel_week().as_deref() == Some(week) {
            match result {
                Ok(_) => {
                    let title = self.evening.panel.as_ref().map(|p| p.title.clone()).unwrap_or_default();
                    self.show_view(View::Skipped { title }, None);
                    self.after(DISMISSED_SHOWS, Timer::CloseIssue);
                }
                Err(error) => self.shell.issue(Box::new(move |s| s.error = Some(told(&error)))),
            }
        }
        self.poll(false);
    }

    /// Reads the panel's issue again. `error` is what the last press could not do.
    fn load_issue(&mut self, error: Option<String>) {
        let Some(panel) = &self.evening.panel else { return };
        let id = panel.id.clone();
        self.background(move |dt| {
            let result = dt.call(&["issues", "show", &id], None);
            Done::IssueShown(id, error, result)
        });
    }

    fn show_view(&self, view: View, error: Option<String>) {
        self.shell.issue(Box::new(move |s| (s.view, s.error) = (view, error)));
    }

    /// Says an issue is gone, in the panel that was about it.
    fn resolved(&mut self, error: &DtError) {
        let Some(panel) = &self.evening.panel else { return };
        let title = panel.title.clone();
        let path = panel.found.as_ref().map(|f| f.path.clone()).unwrap_or_default();
        let message = match error.code.as_str() {
            "already_resolved" => format!("{}.", told(error).trim_end_matches('.')),
            _ => "Already resolved.".into(),
        };
        self.show_view(View::Resolved { title, message, path }, None);
    }

    pub(super) fn issue_shown(&mut self, id: &str, said: Option<String>, result: Result<Value, DtError>) {
        let Some(panel) = self.evening.panel.as_mut().filter(|p| p.id == id && !p.retrying) else { return };
        match result {
            Ok(reply) => {
                let date = reply["issue"]["date"].as_str().unwrap_or_default();
                let found = Box::new(Open::from(&reply, day_label(date)));
                panel.title = found.title();
                panel.found = Some(found.clone());
                self.show_view(View::Open(found), said);
            }
            Err(error) if matches!(error.code.as_str(), "already_resolved" | "no_such_issue") => {
                self.resolved(&error);
            }
            Err(error) => self.show_view(View::Failed(told(&error)), None),
        }
    }

    fn retry(&mut self, escalate: bool) {
        let Some(panel) = &mut self.evening.panel else { return };
        let Some(found) = panel.found.clone().filter(|_| !panel.retrying) else { return };
        let model = found.escalate.clone().filter(|_| escalate);
        if escalate && model.is_none() {
            return;
        }
        panel.retrying = true;
        let id = panel.id.clone();
        // Named whenever it is not the usual one.
        let on = model.as_ref().or(found.always.then_some(&found.retry)).map(|m| m.label.clone());
        self.show_view(
            View::Retrying {
                title: found.title(),
                class: found.class.clone(),
                model: on,
                reused: found.step == "wrapup",
            },
            None,
        );
        let label = found.label.clone();
        self.background(move |dt| {
            let mut args = vec!["issues", "retry", id.as_str()];
            if let Some(model) = &model {
                args.extend(["--model", model.model.as_str()]);
            }
            let result = dt.call_long(&args);
            Done::Retried(id, label, result)
        });
    }

    pub(super) fn retried(&mut self, id: &str, label: &str, result: Result<Value, DtError>) {
        let here = self.evening.panel.as_ref().is_some_and(|p| p.id == id);
        if let Some(panel) = self.evening.panel.as_mut().filter(|p| p.id == id) {
            panel.retrying = false;
        }
        match result {
            Ok(reply) => {
                if here {
                    self.close_issue();
                }
                let usd = reply["usd"].as_f64().map(|usd| format!(" · ${usd:.4}")).unwrap_or_default();
                self.notify(&format!("{label} saved{usd}"), "The warning is gone from the note.");
                let path = said(&reply, "path");
                self.note_click = (!path.is_empty()).then_some(path);
            }
            Err(error) if here && matches!(error.code.as_str(), "already_resolved" | "no_such_issue") => {
                self.resolved(&error);
            }
            // Read it again: the attempt is counted, and the message may have changed.
            Err(error) if here => {
                let said = (error.code != "still_failing").then(|| told(&error));
                self.load_issue(said);
            }
            Err(_) => {
                self.notify(&format!("{label} needs attention"), "Open to retry.");
                self.evening.click = Some(id.to_owned());
            }
        }
        self.poll(false);
    }

    pub(super) fn close_issue(&mut self) {
        self.cancel(Timer::CloseIssue);
        // A retry carries on; its end is notified.
        self.evening.panel = None;
        self.shell.hide_issue();
    }

    pub(super) fn retrying_issue(&self) -> bool {
        self.evening.panel.as_ref().is_some_and(|p| p.retrying)
    }

    pub(super) fn on_issue(&mut self, event: Event) {
        let found = self.evening.panel.as_ref().and_then(|p| p.found.clone());
        match event {
            Event::ToggleDetails => self.shell.issue(Box::new(|s| s.details_open = !s.details_open)),
            Event::Retry => self.retry(false),
            Event::Write => self.write_missed(),
            Event::Escalate => self.retry(true),
            Event::Always => {
                if let Some(found) = found {
                    self.show_view(View::Confirm(found), None);
                }
            }
            Event::Cancel => {
                if let Some(found) = found {
                    self.show_view(View::Open(found), None);
                }
            }
            Event::Use => {
                let Some(found) = found else { return };
                let Some(model) = found.escalate.clone() else { return };
                let key = format!("llm.flow_models.{}", found.step);
                let id = found.id.clone();
                self.show_view(View::Open(found), None);
                self.background(move |dt| {
                    let args = ["settings", "set", "--scope", "vault", "--key", &key, "--value", &model.model];
                    let result = dt.call(&args, None);
                    Done::ModelChosen(id, result)
                });
            }
            Event::Dismiss => {
                if let Some(week) = self.panel_week() {
                    self.dismiss_missed(week);
                    return;
                }
                let Some(found) = found else { return };
                let id = found.id.clone();
                self.background(move |dt| {
                    let result = dt.call(&["issues", "dismiss", &id], None);
                    Done::Dismissed(id, result)
                });
            }
            Event::OpenNote => {
                if let Some(found) = found {
                    self.open_note(found.path.clone());
                }
            }
            Event::Close => self.close_issue(),
            Event::Closed => self.evening.panel = None,
        }
    }

    pub(super) fn model_chosen(&mut self, id: &str, result: Result<Value, DtError>) {
        if self.evening.panel.as_ref().is_some_and(|p| p.id == id) {
            // The estimates change with the usual model.
            self.load_issue(result.err().map(|error| told(&error)));
        }
        self.load_config();
    }

    pub(super) fn issue_dismissed(&mut self, id: &str, result: Result<Value, DtError>) {
        let here = self.evening.panel.as_ref().filter(|p| p.id == id);
        if let Some(title) = here.map(|p| p.title.clone()) {
            match result {
                Ok(_) => {
                    self.show_view(View::Dismissed { title }, None);
                    self.after(DISMISSED_SHOWS, Timer::CloseIssue);
                }
                Err(error) if matches!(error.code.as_str(), "already_resolved" | "no_such_issue") => {
                    self.resolved(&error);
                }
                Err(error) => self.load_issue(Some(told(&error))),
            }
        }
        self.poll(false);
    }
}
