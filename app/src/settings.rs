//! Settings (SET): the window's state and how it is drawn.
//!
//! Types, choices, defaults and scopes come from `dt settings schema`; this file only says
//! where each setting sits and what the design calls it. A setting it does not know is
//! still shown, on the tab its `x-group` names. Nothing is checked here: `dt` accepts or
//! refuses each change.

mod agents;

pub use agents::{Agent, Tested};

use std::collections::BTreeMap;
use std::sync::Arc;
use std::sync::mpsc::Sender;

use daily_tracker_theme::{space, window};
use rune::{Cx, El, Key, KeyEvent, ScrollSpec, Shortcut, ShortcutError, TextEdit, Tx, col, el, row};
use rune_kit::{
    Badge, BadgeVariant, Callout, Checkbox, Keybind, RadioGroup, RadioItem, SegmentedControl, Select, SelectAppearance,
    SelectOption, SelectState, ShortcutRecorder, ShortcutRecorderState, Sidebar, SidebarRow, TextInput,
};
use serde_json::{Value, json};

use crate::clock::Moment;
use crate::controller::{Msg, Outbox};
use crate::ui::{Press, Ui};
use crate::update::{Running, megabytes};

pub const TABS: [&str; 9] =
    ["General", "Check-ins", "Calendar", "Flows", "AI", "Agents", "Tags", "Backup & Sync", "Updates"];
const GENERAL: usize = 0;
const CHECK_INS: usize = 1;
const CALENDAR: usize = 2;
const FLOWS: usize = 3;
const AI: usize = 4;
const AGENTS: usize = 5;
const TAGS: usize = 6;
const BACKUP: usize = 7;
const UPDATES: usize = 8;

const CAP: &str = "llm.escalation_daily_cap_usd";
const LABEL: f32 = 176.0;
/// The width of `rune-kit`'s select in its field look.
pub const SELECT: f32 = 280.0;
const SHORT: f32 = 72.0;
const INTERVALS: [u64; 5] = [30, 60, 90, 120, 180];
const DAYS: [(&str, &str); 7] =
    [("mon", "Mo"), ("tue", "Tu"), ("wed", "We"), ("thu", "Th"), ("fri", "Fr"), ("sat", "Sa"), ("sun", "Su")];

/// Settings that are laid out by name below.
const PLACED: [&str; 29] = [
    "appearance",
    "hotkey",
    "launch_at_login",
    "notifications",
    "meeting.open_in",
    "checkins.enabled",
    "checkins.days",
    "checkins.start",
    "checkins.end",
    "checkins.every_minutes",
    "checkins.times",
    "checkins.plan_prompt.enabled",
    "checkins.plan_prompt.at",
    "checkins.wrapup_prompt.enabled",
    "checkins.wrapup_prompt.at",
    "checkins.skip_if_logged_within_minutes",
    "checkins.suppress_after_wrapup",
    "checkins.auto_dismiss_seconds",
    "checkins.skip_when_idle",
    "timezone",
    "calendar.holidays",
    "calendar.observe_saturday_on_friday",
    "calendar.extra_holidays",
    "calendar.work_anyway",
    "flows.auto_plan",
    "flows.auto_wrapup",
    "flows.weekly_rollup",
    "flows.primary_device",
    "flows.grace_minutes",
];
const PLACED_MORE: [&str; 4] = ["tags.vocabulary", "backup.mode", "updates.channel", "updates.mode"];
/// Settings the approved screens leave out, or whose tab is not built yet.
const HIDDEN: [&str; 18] = [
    "me.handles",
    "capture.inline_max_lines",
    "capture.redact_on_save",
    "llm.model",
    "llm.escalation",
    "llm.escalation_model",
    "llm.escalation_daily_cap_usd",
    "llm.flow_models",
    "copilot.path",
    "harness.include_paths",
    "harness.exclude_paths",
    "harness.adapters",
    "tags.aliases",
    "tags.repos",
    "tags.patterns",
    "tags.keywords",
    "updates.source",
    "updates.repo",
];
const HIDDEN_MORE: [&str; 1] = ["updates.require_attestation"];

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Scope {
    Vault,
    Device,
}

impl Scope {
    pub fn name(self) -> &'static str {
        match self {
            Scope::Vault => "vault",
            Scope::Device => "device",
        }
    }
}

/// One value to store, or with `None` to remove.
#[derive(Clone, Debug, PartialEq)]
pub struct Change {
    pub scope: Scope,
    pub key: String,
    pub value: Option<Value>,
}

/// What the window asks of the controller.
#[derive(Clone, Debug, PartialEq)]
pub enum Event {
    Change(Change),
    /// Send again what was refused because the vault had changed.
    Reapply,
    /// `1h`, `today` or `off`.
    Pause(&'static str),
    BackupNow,
    OpenNote(String),
    /// Ask for a newer version now.
    CheckUpdates,
    /// Pull what is new into a checkout.
    ApplyUpdate,
    /// Open the window that follows a running update.
    ShowUpdate,
    RollBack,
    ViewLog,
    /// Restart on what is in the checkout.
    Reload,
    /// Ask Copilot for one tiny answer.
    TestCopilot,
    /// What one agent's logs give for today.
    TestAgent(String),
    /// Add a suggested tag to the vocabulary.
    AcceptTag(String),
    /// Say a suggested tag means one in the vocabulary.
    AliasTag(String, String),
    /// Write every day's tag index again.
    RebuildTags,
    /// Hide the window.
    Close,
    /// The window was closed by its frame.
    Closed,
}

/// What `dt` said.
#[derive(Clone, Debug, Default, PartialEq)]
pub struct Data {
    /// `properties` of `dt settings schema`.
    pub schema: Value,
    pub choices: Value,
    /// What the vault sets, and what this device sets.
    pub vault: Value,
    pub device: Value,
    pub base_hash: String,
    /// Values `dt` found but could not use.
    pub problems: Vec<String>,
    /// `dt vault show`.
    pub info: Value,
    pub status: Value,
    pub conflicts: Vec<String>,
    /// `dt tags list`.
    pub tags: Value,
    /// `dt llm status`, or why it could not be had.
    pub llm: Value,
    /// `dt harness detect`, or why it could not be had.
    pub agents: Value,
}

/// Parts that are not built. Only the design renders fill this in.
#[derive(Clone, Debug, Default)]
pub struct Later {
    /// A name beside an extra holiday.
    pub holiday_names: BTreeMap<String, String>,
    /// Tag and how often it came up.
    pub suggestions: Vec<(String, String)>,
}

/// Takes the new global shortcut, or says why it cannot.
pub type Binder = Arc<dyn Fn(Option<&Shortcut>) -> Result<(), ShortcutError> + Send + Sync>;

pub struct Settings {
    pub tab: usize,
    pub dark: Option<bool>,
    pub mac: bool,
    /// The compositor assigns the capture key.
    pub wayland: bool,
    /// False in renders, which show later phases too.
    pub live: bool,
    pub data: Option<Data>,
    /// Why nothing could be loaded.
    pub problem: Option<String>,
    pub version: String,
    pub home: String,
    /// Fields being typed in, by key.
    pub edits: BTreeMap<String, TextEdit>,
    /// Said under a field.
    pub errors: BTreeMap<String, String>,
    pub notes: BTreeMap<String, String>,
    /// The suggested tag whose **Alias…** list is open.
    pub aliasing: Option<String>,
    /// Which lists are open.
    pub selects: BTreeMap<String, SelectState>,
    pub recorder: ShortcutRecorderState,
    pub binder: Option<Binder>,
    /// The list that has its field for a new line open.
    pub adding: Option<String>,
    /// "custom" was picked and no time added yet.
    pub custom: bool,
    pub show_setup: bool,
    /// A change `dt` refused because the vault had changed.
    pub stale: bool,
    pub idle_available: bool,
    /// Auto has nothing to follow.
    pub theme_unknown: bool,
    pub backing_up: bool,
    /// A Copilot test is with `dt`.
    pub testing: bool,
    /// What the last test said: `passed`, `seconds`, `usd`.
    pub tested: Value,
    /// The agent sources, as last heard.
    pub agents: Vec<Agent>,
    /// The last agent tested.
    pub tested_agent: Option<Tested>,
    /// Whose path is being typed.
    pub path_for: Option<String>,
    /// `dt update status`.
    pub update: Value,
    /// A check is with `dt`.
    pub checking: bool,
    /// An update, rollback or reload is running.
    pub updating: bool,
    pub later: Later,
    pub out: Outbox,
    /// The field that has the focus.
    pub focused: Option<(Scope, String)>,
}

impl Default for Settings {
    fn default() -> Self {
        Settings {
            tab: GENERAL,
            dark: None,
            mac: cfg!(target_os = "macos"),
            wayland: false,
            live: true,
            data: None,
            problem: None,
            version: env!("CARGO_PKG_VERSION").into(),
            home: std::env::var("HOME").unwrap_or_default(),
            edits: BTreeMap::new(),
            errors: BTreeMap::new(),
            notes: BTreeMap::new(),
            aliasing: None,
            selects: BTreeMap::new(),
            recorder: ShortcutRecorderState::new(None),
            binder: None,
            adding: None,
            custom: false,
            show_setup: false,
            stale: false,
            idle_available: true,
            theme_unknown: false,
            backing_up: false,
            testing: false,
            tested: Value::Null,
            agents: Vec::new(),
            tested_agent: None,
            path_for: None,
            update: Value::Null,
            checking: false,
            updating: false,
            later: Later::default(),
            out: Outbox::default(),
            focused: None,
        }
    }
}

/// The key of a tab in the sidebar, for focus.
pub fn tab_key(tab: usize) -> String {
    format!("settings-tab-{tab}")
}

fn field_key(key: &str) -> String {
    format!("settings-field-{key}")
}

fn add_button_key(key: &str) -> String {
    format!("settings-add-{key}")
}

/// Puts other text in a box without taking the focus from it.
fn replace(edit: &mut TextEdit, text: String) {
    let focused = edit.focused;
    *edit = TextEdit::new(text);
    edit.focused = focused;
}

/// `ctrl+alt+n` as it is written on screen.
pub fn key_label(keys: &str) -> String {
    let word = |part: &str| {
        let mut word = part.to_owned();
        if let Some(first) = word.get_mut(0..1) {
            first.make_ascii_uppercase();
        }
        word
    };
    keys.split('+').map(word).collect::<Vec<_>>().join("+")
}

fn sentence(text: &str) -> String {
    let mut text = text.to_owned();
    if let Some(first) = text.get_mut(0..1) {
        first.make_ascii_uppercase();
    }
    if !text.ends_with('.') {
        text.push('.');
    }
    text
}

/// The reason in `dt`'s refusal, without the setting's name in front of it.
pub fn reason(message: &str) -> String {
    match message.split_once("invalid value. ") {
        Some((_, why)) => sentence(why),
        None => sentence(message),
    }
}

impl Settings {
    pub fn connected(tx: Sender<Msg>) -> Self {
        Settings { out: Outbox::new(tx), ..Settings::default() }
    }

    fn ask(&self, event: Event) {
        self.out.send(Msg::Settings(event));
    }

    fn rule(&self, key: &str) -> &Value {
        self.data.as_ref().map_or(&Value::Null, |d| &d.schema[key])
    }

    /// What one scope says, else the default.
    pub fn value(&self, scope: Scope, key: &str) -> Value {
        let Some(data) = &self.data else { return Value::Null };
        let held = match scope {
            Scope::Vault => &data.vault,
            Scope::Device => &data.device,
        };
        held.get(key).cloned().unwrap_or_else(|| data.schema[key]["default"].clone())
    }

    fn flag(&self, scope: Scope, key: &str) -> bool {
        self.value(scope, key).as_bool() == Some(true)
    }

    /// The suggested tags, each with how often it came up.
    fn suggested(&self) -> Vec<(String, String)> {
        let found = self.data.as_ref().and_then(|d| d.tags["suggestions"].as_array());
        found
            .into_iter()
            .flatten()
            .filter_map(|item| {
                let count = item["count"].as_u64().unwrap_or(1);
                let entries = if count == 1 { "entry" } else { "entries" };
                Some((item["tag"].as_str()?.to_owned(), format!("{count} {entries} this week")))
            })
            .collect()
    }

    fn list(&self, scope: Scope, key: &str) -> Vec<String> {
        self.value(scope, key).as_array().into_iter().flatten().filter_map(|v| v.as_str().map(str::to_owned)).collect()
    }

    /// What a text field shows while it is not being typed in.
    fn shown(&self, scope: Scope, key: &str) -> String {
        // "start" and "end" follow the window, so show the time they stand for.
        let value = self.value(scope, key);
        if key == CAP && value.is_number() {
            return format!("${:.2}", value.as_f64().unwrap_or_default());
        }
        match value.as_str() {
            Some("start") => self.shown(scope, "checkins.start"),
            Some("end") => self.shown(scope, "checkins.end"),
            Some(text) => text.to_owned(),
            None if value.is_null() => String::new(),
            None => value.to_string(),
        }
    }

    pub fn read_only(&self) -> bool {
        self.data.as_ref().is_some_and(|d| d.info["read_only"].as_bool() == Some(true))
    }

    fn locked(&self, scope: Scope) -> bool {
        scope == Scope::Vault && self.read_only()
    }

    /// Shows the new value at once and sends it to `dt`.
    pub fn change(&mut self, scope: Scope, key: &str, value: Option<Value>) {
        if self.locked(scope) {
            return;
        }
        let Some(data) = &mut self.data else { return };
        let held = match scope {
            Scope::Vault => &mut data.vault,
            Scope::Device => &mut data.device,
        };
        if let Some(held) = held.as_object_mut() {
            match &value {
                Some(value) => held.insert(key.to_owned(), value.clone()),
                None => held.remove(key),
            };
        }
        self.errors.remove(key);
        self.notes.remove(key);
        self.stale = false;
        self.ask(Event::Change(Change { scope, key: key.to_owned(), value }));
    }

    /// Whether the field has been typed in. A text box makes its edit state as soon as it
    /// is focused, so an entry alone says nothing.
    fn typed(&self, scope: Scope, key: &str) -> bool {
        self.edits.get(key).is_some_and(|edit| {
            let before = if key.starts_with("add:") { String::new() } else { self.shown(scope, key) };
            edit.text != before
        })
    }

    /// New answers from `dt`. A field being typed in keeps its text.
    pub fn load(&mut self, data: Data) {
        let focused = self.focused.clone();
        let typed = focused.as_ref().is_some_and(|(scope, key)| self.typed(*scope, key));
        let held = focused.as_ref().map(|(_, key)| key);
        self.edits.retain(|key, _| Some(key) == held || key.starts_with("add:"));
        self.agents = agents::parse(&data.agents);
        self.data = Some(data);
        // A field that is only focused shows the new value.
        if let Some((scope, key)) = focused.filter(|(_, key)| !typed && !key.starts_with("add:")) {
            let shown = self.shown(scope, &key);
            if let Some(edit) = self.edits.get_mut(&key) {
                replace(edit, shown);
            }
        }
        self.problem = None;
        let keys = self.shown(Scope::Device, "hotkey");
        let keys = if keys.is_empty() { default_accelerator(self.mac).to_owned() } else { keys };
        if !self.recorder.is_recording() && self.recorder.rejection().is_none() {
            self.recorder = ShortcutRecorderState::new(keys.parse().ok());
        }
    }

    /// The text of a field, made from the stored value when typing starts.
    fn edit_mut(&mut self, scope: Scope, key: &str) -> &mut TextEdit {
        let shown = self.shown(scope, key);
        self.edits.entry(key.to_owned()).or_insert_with(|| TextEdit::new(shown))
    }

    /// Enter, or the focus leaving the field.
    fn commit(&mut self, scope: Scope, key: &str) {
        if !self.typed(scope, key) {
            self.settle(scope, key);
            return;
        }
        let Some(edit) = self.edits.get(key) else { return };
        let mut typed = edit.text.trim().to_owned();
        if key == CAP {
            typed = typed.trim_start_matches('$').to_owned();
        }
        if typed != self.shown(scope, key) {
            let kind = self.rule(key)["type"].as_str().unwrap_or_default();
            let value = match kind {
                "integer" => typed.parse::<i64>().map_or_else(|_| json!(typed), |n| json!(n)),
                "number" => typed.parse::<f64>().map_or_else(|_| json!(typed), |n| json!(n)),
                _ => json!(typed),
            };
            self.change(scope, key, Some(value));
        }
        self.settle(scope, key);
    }

    /// A field shows the stored value again. While it has the focus its state is kept, as
    /// a new one would drop it.
    fn settle(&mut self, scope: Scope, key: &str) {
        if self.focused.as_ref().is_some_and(|(_, held)| held == key) {
            let shown = self.shown(scope, key);
            if let Some(edit) = self.edits.get_mut(key) {
                replace(edit, shown);
            }
        } else {
            self.edits.remove(key);
        }
    }

    fn add(&mut self, scope: Scope, key: &str) {
        let name = format!("add:{key}");
        let Some(edit) = self.edits.get_mut(&name) else { return };
        let typed = edit.text.trim().trim_start_matches('#').trim().to_owned();
        // The field stays for the next one.
        replace(edit, String::new());
        if typed.is_empty() {
            return;
        }
        let mut items = self.list(scope, key);
        if !items.contains(&typed) {
            items.push(typed);
            // Dates and times read in order.
            if key != "tags.vocabulary" {
                items.sort();
            }
            self.change(scope, key, Some(json!(items)));
        }
        if key == "checkins.times" {
            self.custom = false;
        }
    }

    fn remove(&mut self, scope: Scope, key: &str, item: &str) {
        let mut items = self.list(scope, key);
        items.retain(|i| i != item);
        if key == "checkins.times" && items.is_empty() {
            self.custom = true;
        }
        self.change(scope, key, Some(json!(items)));
    }

    fn select_open(&self) -> bool {
        self.selects.values().any(SelectState::is_open)
    }

    /// Esc closes the topmost thing: a list, an edit, then the window.
    pub fn key(&mut self, event: &KeyEvent, tx: &mut Tx) -> bool {
        if event.key != Key::Escape || self.select_open() || self.recorder.is_recording() {
            return false;
        }
        let typed = self.focused.clone().filter(|(scope, key)| self.typed(*scope, key));
        match typed {
            Some((scope, key)) if !key.starts_with("add:") => self.settle(scope, &key),
            _ if self.adding.is_some() => {
                let adding = self.adding.take().unwrap_or_default();
                self.edits.remove(&format!("add:{adding}"));
                // Back on the button that opened the field.
                let back = match self.path_for.take() {
                    Some(id) if adding == agents::PATH_FIELD => agents::path_button_key(&id),
                    _ => add_button_key(&adding),
                };
                tx.focus(back, true);
            }
            Some((_, key)) => {
                if let Some(edit) = self.edits.get_mut(&key) {
                    replace(edit, String::new());
                }
            }
            None => self.ask(Event::Close),
        }
        true
    }

    /// Settings of a tab that nothing above lays out.
    fn unplaced(&self, tab: usize) -> Vec<String> {
        let Some(rules) = self.data.as_ref().and_then(|d| d.schema.as_object()) else { return Vec::new() };
        rules
            .iter()
            .filter(|(key, rule)| {
                let known = [&PLACED[..], &PLACED_MORE, &HIDDEN, &HIDDEN_MORE].concat();
                !known.contains(&key.as_str()) && rule["x-group"].as_str() == Some(TABS[tab])
            })
            .map(|(key, _)| key.clone())
            .collect()
    }
}

/// The hotkey used when the setting is empty.
pub fn default_accelerator(mac: bool) -> &'static str {
    if mac { "cmd+alt+n" } else { "ctrl+alt+n" }
}

// --- pieces --------------------------------------------------------------------

pub fn heading(ui: &Ui, title: &str, synced: bool) -> El {
    let badge = if synced {
        Badge::new("synced").variant(BadgeVariant::Neutral)
    } else {
        Badge::new("this device").variant(BadgeVariant::Subtle)
    };
    ui.split(ui.strong(title), badge.build(&ui.k))
}

pub fn field(ui: &Ui, label: &str, control: El) -> El {
    row().gap(space::MD).center_y().min_h(28.0).child(col().w(LABEL).child(ui.text(label))).child(control.shrink())
}

fn under(ui: &Ui, text: &str) -> El {
    row().w_full().child(el().w(LABEL + space::MD)).child(ui.caption(text).wrap().shrink())
}

fn group(rows: impl IntoIterator<Item = El>) -> El {
    col().w_full().gap(space::SM).children(rows)
}

fn inline(items: impl IntoIterator<Item = El>) -> El {
    row().gap(space::SM).center_y().children(items)
}

/// A labelled row, with what `dt` said about it underneath.
fn item(ui: &Ui, s: &Settings, out: &mut Vec<El>, key: &str, label: &str, control: El) {
    out.push(field(ui, label, control));
    said(ui, s, out, key);
}

fn said(ui: &Ui, s: &Settings, out: &mut Vec<El>, key: &str) {
    let problem = || {
        let named = format!(" {key}");
        s.data.as_ref()?.problems.iter().find(|p| p.contains(&named)).map(|p| reason(p))
    };
    if let Some(error) = s.errors.get(key).cloned() {
        out.push(row().w_full().child(el().w(LABEL + space::MD)).child(ui.fail(error).shrink()));
    } else if let Some(note) = s.notes.get(key) {
        out.push(under(ui, note));
    } else if let Some(problem) = problem() {
        out.push(under(ui, &problem));
    }
}

/// A switch bound to a setting.
fn switch(ui: &Ui, s: &Settings, scope: Scope, key: &'static str, label: &str) -> El {
    let on = s.flag(scope, key);
    let owned = key.to_owned();
    rune_kit::Switch::new(on)
        .disabled(s.locked(scope))
        .on_toggle(move |s: &mut Settings| s.change(scope, &owned, Some(json!(!on))))
        .build(&ui.k)
        .label(label.to_owned())
}

fn text_field(ui: &Ui, s: &Settings, scope: Scope, key: &str, label: &str, width: f32) -> El {
    let held = s.edits.get(key).cloned().unwrap_or_else(|| TextEdit::new(s.shown(scope, key)));
    let (edit, submit) = (key.to_owned(), key.to_owned());
    let input = TextInput::new(&held)
        .label(label.to_owned())
        .width(Some(width))
        .disabled(s.locked(scope))
        .on_edit(move |s: &mut Settings| s.edit_mut(scope, &edit))
        .on_submit(move |s: &mut Settings, _| s.commit(scope, &submit))
        .build(&ui.k);
    tracked(input, scope, key.to_owned(), true)
}

/// The box a text field sits in, which knows when the focus is inside it. With `save`,
/// leaving the field sends what was typed.
fn tracked(input: El, scope: Scope, key: String, save: bool) -> El {
    col().key(field_key(&key)).child(input).on_focus_within_change(move |s: &mut Settings, focused, _| {
        if focused {
            s.focused = Some((scope, key.clone()));
            return;
        }
        if save {
            s.commit(scope, &key);
        }
        if s.focused.as_ref().is_some_and(|(_, held)| *held == key) {
            s.focused = None;
        }
    })
}

/// A list to pick one of `options` (value, words shown) from.
#[allow(clippy::too_many_arguments)]
fn choose(
    ui: &mut Ui,
    s: &Settings,
    key: &str,
    label: &str,
    options: Vec<SelectOption>,
    current: &str,
    disabled: bool,
    picked: impl Fn(&mut Settings, &str) + Clone + 'static,
) -> El {
    let state = s.selects.get(key).copied().unwrap_or_default();
    let owned = key.to_owned();
    let control = Select::options(key.to_owned(), options)
        .current((!current.is_empty()).then_some(current))
        .placeholder("Choose a tag")
        .appearance(SelectAppearance::Field)
        .max_height(280.0)
        .disabled(disabled)
        .open_state(&state, move |s: &mut Settings| s.selects.entry(owned.clone()).or_default())
        .on_choose(move |s: &mut Settings, id, _| picked(s, id))
        .build(&ui.k, &mut ui.layer)
        .label(label.to_owned());
    // A row, so the box narrows with a narrow window.
    row().w(SELECT).shrink().child(control.shrink())
}

fn options<'a>(items: impl IntoIterator<Item = &'a (String, String)>) -> Vec<SelectOption> {
    items.into_iter().map(|(id, label)| SelectOption::new(id.clone(), label.clone())).collect()
}

fn pairs(items: &[(&str, &str)]) -> Vec<SelectOption> {
    items.iter().map(|(id, label)| SelectOption::new(*id, *label)).collect()
}

/// A select over the values the schema allows, or `dt` offers for its format.
#[allow(clippy::too_many_arguments)]
fn pick(ui: &mut Ui, s: &Settings, scope: Scope, key: &'static str, label: &str, words: &[(&str, &str)]) -> El {
    let current = s.shown(scope, key);
    let offered = s.data.as_ref().map_or(Value::Null, |d| {
        let rule = &d.schema[key];
        if rule["enum"].is_array() { rule["enum"].clone() } else { d.choices[key].clone() }
    });
    let mut found: Vec<(String, String)> = offered
        .as_array()
        .into_iter()
        .flatten()
        .filter_map(Value::as_str)
        .map(|v| {
            let word = words.iter().find(|(id, _)| *id == v).map_or(v, |(_, word)| word);
            (v.to_owned(), word.to_owned())
        })
        .collect();
    // A value set by hand that is not on offer still shows.
    if !found.iter().any(|(id, _)| *id == current) {
        let word = words.iter().find(|(id, _)| *id == current).map_or(current.as_str(), |(_, w)| w).to_owned();
        found.push((current.clone(), word));
    }
    let owned = key.to_owned();
    choose(ui, s, key, label, options(&found), &current, s.locked(scope), move |s, id| {
        s.change(scope, &owned, Some(json!(id)));
    })
}

fn remove_button(ui: &Ui, s: &Settings, scope: Scope, key: &'static str, item: &str, label: String) -> El {
    let item = item.to_owned();
    if s.locked(scope) {
        return ui.disabled("×", Press::Ghost).label(label);
    }
    ui.button("×", Press::Ghost).label(label).on_press(move |s: &mut Settings| s.remove(scope, key, &item))
}

/// "Add …", which turns into a field. Enter adds, Esc puts the button back.
fn adder(ui: &Ui, s: &Settings, scope: Scope, key: &'static str, label: &str, hint: &str) -> El {
    if s.adding.as_deref() == Some(key) {
        return row().child(add_field(ui, s, scope, key, label, hint, 160.0));
    }
    let button = if s.locked(scope) {
        ui.disabled(label, Press::Neutral)
    } else {
        ui.button(label, Press::Neutral).on_press(move |s: &mut Settings, tx: &mut Tx| {
            s.adding = Some(key.to_owned());
            tx.focus(field_key(&format!("add:{key}")), true);
        })
    };
    row().child(button.key(add_button_key(key)))
}

fn add_field(ui: &Ui, s: &Settings, scope: Scope, key: &'static str, label: &str, hint: &str, width: f32) -> El {
    let name = format!("add:{key}");
    let held = s.edits.get(&name).cloned().unwrap_or_else(|| TextEdit::new(""));
    let edit = name.clone();
    let input = TextInput::new(&held)
        .label(label.to_owned())
        .placeholder(hint.to_owned())
        .width(Some(width))
        .disabled(s.locked(scope))
        .on_edit(move |s: &mut Settings| s.edits.entry(edit.clone()).or_insert_with(|| TextEdit::new("")))
        .on_submit(move |s: &mut Settings, _| s.add(scope, key))
        .build(&ui.k);
    tracked(input, scope, name, false)
}

// --- tabs ----------------------------------------------------------------------

fn general(ui: &mut Ui, s: &Settings) -> Vec<El> {
    let data = s.data.as_ref().expect("loaded");
    let name = data.info["name"].as_str().unwrap_or_default().to_owned();
    let mut path = data.info["path"].as_str().unwrap_or_default().to_owned();
    if let Some(rest) = path.strip_prefix(&s.home)
        && !s.home.is_empty()
        && rest.starts_with('/')
    {
        path = format!("~{rest}");
    }

    let mut app = Vec::new();
    let theme = s.shown(Scope::Device, "appearance");
    const THEMES: [&str; 3] = ["auto", "light", "dark"];
    let appearance = SegmentedControl::new(&["Auto", "Light", "Dark"], THEMES.iter().position(|t| *t == theme))
        .label("Appearance")
        .on_pick(|s: &mut Settings, i, _| s.change(Scope::Device, "appearance", Some(json!(THEMES[i]))))
        .build(&ui.k);
    item(ui, s, &mut app, "appearance", "Appearance", appearance);
    app.push(under(
        ui,
        match theme.as_str() {
            "auto" if s.theme_unknown => "Auto: couldn't detect your system theme, using Light.",
            "auto" => "Follows your system. Changes at once.",
            _ => "Changes at once.",
        },
    ));
    hotkey(ui, s, &mut app);
    let login = switch(ui, s, Scope::Device, "launch_at_login", "Launch at login");
    item(ui, s, &mut app, "launch_at_login", "Launch at login", login);
    let notify = switch(ui, s, Scope::Device, "notifications", "Notifications");
    item(ui, s, &mut app, "notifications", "Notifications", notify);
    let meetings = pick(
        ui,
        s,
        Scope::Device,
        "meeting.open_in",
        "Meetings open in",
        &[("app", "This app"), ("obsidian", "Obsidian"), ("none", "Nowhere")],
    );
    item(ui, s, &mut app, "meeting.open_in", "Meetings open in", meetings);

    vec![
        heading(ui, "Vault", true),
        group([field(ui, "Name", ui.text(name)), field(ui, "Path", ui.mono(path).truncate())]),
        ui.divider(),
        heading(ui, "App", false),
        group(app),
    ]
}

/// The recorder takes its edge from the faint line token, so it is given the field edge
/// (3:1) instead.
fn hotkey(ui: &Ui, s: &Settings, out: &mut Vec<El>) {
    // The recorder names keys for the machine it runs on, so the macOS mock draws its own.
    let control = if ui.mac && !s.live {
        row()
            .w(220.0)
            .h(32.0)
            .px(space::SM)
            .center_y()
            .radius(ui.k.radius.md)
            .border(1.0, ui.k.c.border_strong)
            .child(Keybind::new(&["⌥", "⌘", "N"]).build(&ui.k))
    } else {
        let mut edged = ui.k.clone();
        edged.c.border_base = edged.c.border_strong;
        let (wayland, binder) = (s.wayland, s.binder.clone());
        ShortcutRecorder::new("hotkey", &s.recorder, |s: &mut Settings| &mut s.recorder)
            .label("Hotkey")
            .width(220.0)
            .error_message(|error, keys| match (error, keys) {
                (ShortcutError::Conflict, Some(keys)) => {
                    format!("{} is used by another app.", key_label(&keys.to_string()))
                }
                _ => sentence(&error.to_string()),
            })
            .on_change(move |s: &mut Settings, keys, _| {
                // Where the compositor assigns the key there is nothing to take.
                if let (false, Some(bind)) = (wayland, &binder) {
                    bind(keys)?;
                }
                s.change(Scope::Device, "hotkey", keys.map(|k| json!(k.to_string())));
                Ok(())
            })
            .build(&edged)
    };
    item(ui, s, out, "hotkey", "Hotkey", control);
    if !s.wayland {
        out.push(under(ui, "Click the field, then press the new keys."));
        return;
    }
    out.push(under(ui, "Your compositor assigns the key."));
    let hint = s.data.as_ref().and_then(|d| d.info["hotkey_hint"].as_str());
    let Some(hint) = hint else { return };
    let label = if s.show_setup { "Hide setup" } else { "Show setup" };
    let show = ui.button(label, Press::Neutral).on_press(|s: &mut Settings| s.show_setup = !s.show_setup);
    out.push(row().child(el().w(LABEL + space::MD)).child(show));
    if s.show_setup {
        let copied = hint.to_owned();
        let copy =
            ui.button("Copy", Press::Neutral).on_press(move |_: &mut Settings, tx: &mut Tx| tx.copy(copied.clone()));
        out.push(
            col()
                .w_full()
                .gap(space::SM)
                .padding(space::SM)
                .radius(ui.k.radius.md)
                .fill(ui.k.c.layer_01)
                .child(ui.mono(sentence(hint).trim_end_matches('.').to_owned()).wrap())
                .child(row().justify_end().child(copy)),
        );
    }
}

fn check_ins(ui: &mut Ui, s: &Settings) -> Vec<El> {
    use Scope::{Device, Vault};
    let mut schedule = Vec::new();
    let on = if s.flag(Vault, "checkins.enabled") { "On" } else { "Off" };
    let enabled = inline([switch(ui, s, Vault, "checkins.enabled", "Check-ins"), ui.muted(on)]);
    item(ui, s, &mut schedule, "checkins.enabled", "Check-ins", enabled);

    let chosen = s.list(Vault, "checkins.days");
    let days = row().flex_wrap().gap(space::MD).children(DAYS.iter().map(|(id, label)| {
        let on = chosen.iter().any(|d| d == id);
        Checkbox::new(on)
            .label(*label)
            .disabled(s.locked(Vault))
            .on_toggle(move |s: &mut Settings| {
                let held = s.list(Vault, "checkins.days");
                let next: Vec<&str> = DAYS
                    .iter()
                    .map(|(d, _)| *d)
                    .filter(|d| if d == id { !on } else { held.iter().any(|h| h == d) })
                    .collect();
                s.change(Vault, "checkins.days", Some(json!(next)));
            })
            .build(&ui.k)
    }));
    item(ui, s, &mut schedule, "checkins.days", "Days", days);

    let hours = inline([
        text_field(ui, s, Vault, "checkins.start", "From", SHORT),
        ui.muted("to"),
        text_field(ui, s, Vault, "checkins.end", "To", SHORT),
    ]);
    item(ui, s, &mut schedule, "checkins.start", "Hours", hours);
    said(ui, s, &mut schedule, "checkins.end");
    every(ui, s, &mut schedule);

    for (label, switched, at) in [
        ("Plan prompt", "checkins.plan_prompt.enabled", "checkins.plan_prompt.at"),
        ("Wrap-up prompt", "checkins.wrapup_prompt.enabled", "checkins.wrapup_prompt.at"),
    ] {
        let control =
            inline([switch(ui, s, Vault, switched, label), ui.muted("at"), text_field(ui, s, Vault, at, label, SHORT)]);
        item(ui, s, &mut schedule, switched, label, control);
        said(ui, s, &mut schedule, at);
    }
    let key = "checkins.skip_if_logged_within_minutes";
    let skip = inline([text_field(ui, s, Vault, key, "Skip if logged", SHORT), ui.muted("min ago or less")]);
    item(ui, s, &mut schedule, key, "Skip if logged", skip);
    let stop = switch(ui, s, Vault, "checkins.suppress_after_wrapup", "Stop after wrap-up");
    item(ui, s, &mut schedule, "checkins.suppress_after_wrapup", "Stop after wrap-up", stop);
    let key = "checkins.auto_dismiss_seconds";
    let close = inline([text_field(ui, s, Vault, key, "Close prompt after", SHORT), ui.muted("s")]);
    item(ui, s, &mut schedule, key, "Close prompt after", close);

    // "Here" is off only when this device says so; on follows the vault.
    let here = s.value(Device, "checkins.enabled");
    let here_on = s.data.as_ref().is_none_or(|d| d.device.get("checkins.enabled").is_none() || here == json!(true));
    let mut device = Vec::new();
    let control = rune_kit::Switch::new(here_on)
        .on_toggle(move |s: &mut Settings| {
            s.change(Device, "checkins.enabled", here_on.then_some(Value::Bool(false)));
        })
        .build(&ui.k)
        .label("Check-ins here");
    item(ui, s, &mut device, "checkins.enabled@device", "Check-ins here", control);
    let idle = s.flag(Device, "checkins.skip_when_idle");
    let control = rune_kit::Switch::new(idle && s.idle_available)
        .disabled(!s.idle_available)
        .on_toggle(move |s: &mut Settings| s.change(Device, "checkins.skip_when_idle", Some(json!(!idle))))
        .build(&ui.k)
        .label("Skip when idle");
    item(
        ui,
        s,
        &mut device,
        "checkins.skip_when_idle",
        "Skip when idle",
        inline([control, ui.muted("more than 10 min")]),
    );
    if !s.idle_available {
        device.push(under(ui, "Not available on this desktop."));
    }
    let paused = s.data.as_ref().and_then(|d| d.status["paused_until"].as_str()).and_then(Moment::parse);
    let pause = |ui: &Ui, label: &str, length: &'static str| {
        ui.button(label, Press::Neutral).on_press(move |s: &mut Settings| s.ask(Event::Pause(length)))
    };
    let control = match paused {
        Some(until) => {
            let words = if (until.hour, until.minute) == (0, 0) {
                "Paused for today".to_owned()
            } else {
                format!("Paused until {}", until.time_label())
            };
            inline([ui.muted(words), pause(ui, "Resume", "off")])
        }
        None => ui.buttons([pause(ui, "1 hour", "1h"), pause(ui, "Today", "today")]),
    };
    item(ui, s, &mut device, "pause", "Pause", control);

    vec![
        heading(ui, "Schedule", true),
        group(schedule),
        ui.divider(),
        heading(ui, "On this device", false),
        group(device),
    ]
}

/// The interval, or with "custom" the list of times.
fn every(ui: &mut Ui, s: &Settings, out: &mut Vec<El>) {
    let times = s.list(Scope::Vault, "checkins.times");
    let minutes = s.value(Scope::Vault, "checkins.every_minutes").as_u64().unwrap_or(60);
    let custom = s.custom || !times.is_empty();
    let mut choices: Vec<u64> = INTERVALS.to_vec();
    if !choices.contains(&minutes) {
        choices.push(minutes);
        choices.sort_unstable();
    }
    let mut offered: Vec<(String, String)> = choices.iter().map(|m| (m.to_string(), format!("{m} min"))).collect();
    offered.push(("custom".into(), "custom".into()));
    let current = if custom { "custom".to_owned() } else { minutes.to_string() };
    let control =
        choose(ui, s, "every", "Every", options(&offered), &current, s.locked(Scope::Vault), |s, id| {
            match id.parse::<u64>() {
                Ok(minutes) => {
                    s.custom = false;
                    s.adding = None;
                    if !s.list(Scope::Vault, "checkins.times").is_empty() {
                        s.change(Scope::Vault, "checkins.times", Some(json!([])));
                    }
                    if s.value(Scope::Vault, "checkins.every_minutes").as_u64() != Some(minutes) {
                        s.change(Scope::Vault, "checkins.every_minutes", Some(json!(minutes)));
                    }
                }
                Err(_) => s.custom = true,
            }
        });
    item(ui, s, out, "checkins.every_minutes", "Every", control);
    if !custom {
        return;
    }
    for time in &times {
        let remove = remove_button(ui, s, Scope::Vault, "checkins.times", time, format!("Remove {time}"));
        out.push(field(ui, "", inline([ui.mono(time.clone()), remove])));
    }
    if times.is_empty() {
        out.push(under(ui, &format!("No times yet: every {minutes} min until you add one.")));
    }
    let add = adder(ui, s, Scope::Vault, "checkins.times", "Add time", "HH:MM");
    out.push(field(ui, "", add));
    said(ui, s, out, "checkins.times");
}

fn calendar(ui: &mut Ui, s: &Settings) -> Vec<El> {
    use Scope::Vault;
    let mut top = Vec::new();
    let zone = pick(ui, s, Vault, "timezone", "Time zone", &[]);
    item(ui, s, &mut top, "timezone", "Time zone", zone);
    let country = pick(ui, s, Vault, "calendar.holidays", "Holidays", &[]);
    item(ui, s, &mut top, "calendar.holidays", "Holidays", inline([country, ui.muted("or none")]));
    let key = "calendar.observe_saturday_on_friday";
    let saturday =
        inline([switch(ui, s, Vault, key, "Observe Saturday holidays on Friday"), ui.muted("Observe on Friday")]);
    item(ui, s, &mut top, key, "Saturday holidays", saturday);

    let mut out = vec![heading(ui, "Calendar", true), group(top)];
    for (title, key, adding) in
        [("Extra holidays", "calendar.extra_holidays", "Add date"), ("Work anyway", "calendar.work_anyway", "Add date")]
    {
        out.push(ui.strong(title));
        let dates = s.list(Vault, key);
        if dates.is_empty() {
            out.push(ui.muted("None."));
        }
        for date in dates {
            let mut words = row().gap(space::LG).child(ui.mono(date.clone()));
            if let Some(name) = s.later.holiday_names.get(&date) {
                words = words.child(ui.text(name.clone()));
            }
            out.push(ui.split(words, remove_button(ui, s, Vault, key, &date, format!("Remove {date}"))));
        }
        out.push(adder(ui, s, Vault, key, adding, "YYYY-MM-DD"));
        said(ui, s, &mut out, key);
    }
    let next = s.data.as_ref().map(|d| &d.status["next_holiday"]);
    if let Some(next) = next
        && let Some(date) = next["date"].as_str()
        && let Some(day) = Moment::parse(&format!("{date}T00:00:00"))
    {
        let name = next["name"].as_str().map(|n| format!(" ({n})")).unwrap_or_default();
        out.push(ui.caption(format!("Next holiday: {}{name}", day.day_label())));
    }
    out
}

fn flows(ui: &mut Ui, s: &Settings) -> Vec<El> {
    use Scope::Vault;
    let mut switches = Vec::new();
    for (label, key) in [
        ("Morning plan", "flows.auto_plan"),
        ("Wrap-up", "flows.auto_wrapup"),
        ("Weekly rollup", "flows.weekly_rollup"),
    ] {
        let control = switch(ui, s, Vault, key, label);
        item(ui, s, &mut switches, key, label, control);
    }

    let info = s.data.as_ref().map_or(&Value::Null, |d| &d.info);
    let this = info["device"]["device_id"].as_str().unwrap_or_default().to_owned();
    let devices: Vec<&Value> = info["devices"].as_array().into_iter().flatten().collect();
    let name = |d: &Value| d["name"].as_str().or(d["device_id"].as_str()).unwrap_or_default().to_owned();
    let mut offered: Vec<(String, String)> = devices
        .iter()
        .map(|d| {
            let id = d["device_id"].as_str().unwrap_or_default().to_owned();
            let here = if id == this { " (this device)" } else { "" };
            (id, format!("{}{here}", name(d)))
        })
        .collect();
    let primary = s.shown(Vault, "flows.primary_device");
    if !offered.iter().any(|(id, _)| *id == primary) {
        let words = if primary.is_empty() { "No device".to_owned() } else { primary.clone() };
        offered.push((primary.clone(), words));
    }
    let mut runs = Vec::new();
    let control = choose(ui, s, "primary", "Run first on", options(&offered), &primary, s.locked(Vault), |s, id| {
        s.change(Vault, "flows.primary_device", Some(json!(id)));
    });
    item(ui, s, &mut runs, "flows.primary_device", "Run first on", control);
    let grace = inline([text_field(ui, s, Vault, "flows.grace_minutes", "Minutes", SHORT), ui.muted("minutes")]);
    item(ui, s, &mut runs, "flows.grace_minutes", "Others take over after", grace);

    let today = s.data.as_ref().and_then(|d| d.status["date"].as_str()).unwrap_or_default().to_owned();
    let listed = devices.iter().map(|d| {
        let seen = match d["last_seen"].as_str() {
            Some(date) if date == today => "seen today".to_owned(),
            Some(date) => Moment::parse(&format!("{date}T00:00:00"))
                .map_or_else(String::new, |m| format!("seen {}", m.day_label())),
            None => String::new(),
        };
        row()
            .gap(space::MD)
            .child(col().w(120.0).child(ui.text(name(d))))
            .child(col().w(90.0).child(ui.muted(d["os"].as_str().unwrap_or_default().to_owned())))
            .child(ui.muted(seen))
    });
    let listed: Vec<El> = listed.collect();
    let mut out = vec![heading(ui, "Automatic flows", true), group(switches)];
    if s.live {
        out.push(ui.caption("Wrap-ups are not built yet. Their settings apply when they are.").wrap());
    }
    out.extend([group(runs), ui.divider(), ui.strong("Devices"), group(listed)]);
    out
}

fn ai(ui: &mut Ui, s: &Settings) -> Vec<El> {
    let llm = &s.data.as_ref().expect("loaded").llm;
    let mut out = vec![heading(ui, "GitHub Copilot", false)];
    let Some(installed) = llm["installed"].as_bool() else {
        let why = llm["error"]["message"].as_str().unwrap_or("dt could not say");
        out.push(ui.fail(sentence(why)));
        return out;
    };
    let signed_in = llm["signed_in"].as_bool();
    let available = llm["model_available"].as_bool();
    let model = llm["model_label"].as_str().unwrap_or_default().to_owned();
    let version = llm["version"].as_str().map_or_else(|| "Installed".to_owned(), |v| format!("Installed · {v}"));
    let waiting = "Briefings and wrap-ups wait. Nothing else is affected.";
    let test = |ui: &Ui, label: &str| {
        if s.testing {
            return ui.busy("Testing…");
        }
        ui.button(label, Press::Neutral).on_press(|s: &mut Settings| s.ask(Event::TestCopilot))
    };
    let again = |ui: &Ui| row().w_full().justify_end().child(test(ui, "Test again"));
    let command = |ui: &Ui, before: &str, command: &str, after: Option<&str>| {
        let copied = command.to_owned();
        let copy =
            ui.button("Copy", Press::Neutral).on_press(move |_: &mut Settings, tx: &mut Tx| tx.copy(copied.clone()));
        let mut said = row().gap(space::SM).center_y().child(ui.text(before)).child(ui.mono(command));
        if let Some(after) = after {
            said = said.child(ui.text("then")).child(ui.mono(after));
        }
        ui.split(said, copy)
    };

    if !installed {
        out.push(group([ui.fail("Not installed")]));
        out.push(command(ui, "Run", llm["install_hint"].as_str().unwrap_or_default(), None));
        out.push(again(ui));
        out.push(ui.muted(waiting));
        return out;
    }
    if signed_in == Some(false) {
        out.push(group([ui.ok(version), ui.fail("Signed out"), ui.pending(format!("{model} · not checked"))]));
        out.push(command(ui, "Run", "copilot", Some("/login")));
        out.push(again(ui));
        out.push(
            ui.muted("Briefings and wrap-ups wait until you sign in. Capture, check-ins and the editor still work."),
        );
        return out;
    }
    if available == Some(false) {
        out.push(group([
            ui.ok(version),
            ui.ok("Signed in"),
            ui.fail(format!("{model} isn't available on this account")),
        ]));
        out.push(ui.text("Check your Copilot plan and AI credits, then test again."));
        out.push(again(ui));
        out.push(ui.muted(waiting));
        return out;
    }

    let account = if signed_in == Some(true) { ui.ok("Signed in") } else { ui.pending("Signed in · not checked") };
    let answers = if available == Some(true) {
        ui.ok(format!("{model} available"))
    } else {
        ui.pending(format!("{model} · not checked"))
    };
    out.push(group([ui.ok(version), account, ui.split(answers, test(ui, "Test"))]));
    let tested = &s.tested;
    if tested["passed"].as_bool() == Some(true) {
        let seconds = tested["seconds"].as_f64().unwrap_or_default();
        let cost = money(tested["usd"].as_f64().unwrap_or_default());
        out.push(ui.caption(format!("Answered in {seconds:.1} s · {cost}")));
    } else if let Some(why) = tested["error"]["message"].as_str().or(llm["error"]["message"].as_str()) {
        out.push(ui.fail(sentence(why)).shrink());
    }
    out.push(ui.divider());
    escalation(ui, s, &mut out);
    let spent = |key: &str| money(llm["spent"][key].as_f64().unwrap_or_default());
    out.push(ui.caption(format!("Spent today: {} · this week: {}", spent("today"), spent("week"))));
    out
}

/// What happens when an answer fails its checks, and the models approved for single flows.
fn escalation(ui: &mut Ui, s: &Settings, out: &mut Vec<El>) {
    use Scope::Vault;
    let key = "llm.escalation";
    out.push(heading(ui, "When output fails its checks", true));
    let chosen = s.shown(Vault, key);
    let mut radios = RadioGroup::new().disabled(s.locked(Vault));
    for (value, words) in [("ask", "Ask me"), ("never", "Never escalate"), ("auto_once", "Retry once")] {
        radios = radios.item(
            RadioItem::new(words, chosen == value)
                .on_select(move |s: &mut Settings| s.change(Vault, "llm.escalation", Some(json!(value)))),
        );
    }
    out.push(radios.build(&ui.k).label("When output fails its checks"));
    said(ui, s, out, key);

    let offered: Vec<(String, String)> = s
        .data
        .as_ref()
        .and_then(|d| d.llm["models"].as_array())
        .into_iter()
        .flatten()
        .map(|m| {
            let text = |key: &str| m[key].as_str().unwrap_or_default().to_owned();
            (text("id"), text("label"))
        })
        .collect();
    let label_of =
        |id: &str| offered.iter().find(|(known, _)| known == id).map_or_else(|| id.to_owned(), |(_, l)| l.clone());
    let current = s.shown(Vault, "llm.escalation_model");
    let mut listed = offered.clone();
    if !listed.iter().any(|(id, _)| *id == current) {
        listed.push((current.clone(), current.clone()));
    }
    let control = choose(ui, s, "model", "Escalation model", options(&listed), &current, s.locked(Vault), |s, id| {
        s.change(Vault, "llm.escalation_model", Some(json!(id)));
    });
    item(ui, s, out, "llm.escalation_model", "Escalation model", control);
    let cap = if chosen == "auto_once" {
        text_field(ui, s, Vault, CAP, "Daily cap", 100.0)
    } else {
        ui.read_only_input("Daily cap", &s.shown(Vault, CAP), 100.0)
    };
    item(ui, s, out, CAP, "Daily cap (retry once)", cap);

    out.push(ui.strong("Models you approved per flow"));
    let approved = s.value(Vault, "llm.flow_models");
    let approved = approved.as_object().cloned().unwrap_or_default();
    if approved.is_empty() {
        let normal = label_of(&s.shown(Vault, "llm.model"));
        out.push(ui.muted(format!("Every flow uses {normal}.")));
    }
    for (flow, model) in &approved {
        let name = match flow.as_str() {
            "plan" => "Morning plan",
            "wrapup" => "Wrap-up",
            "chat_summary" => "Agent chat summary",
            "weekly" => "Weekly rollup",
            "ask" => "Ask",
            "query_plan" => "Query plan",
            "meeting_tidy" => "Meeting tidy-up",
            other => other,
        };
        let words = format!("{name} → {}", label_of(model.as_str().unwrap_or_default()));
        let mut rest = approved.clone();
        rest.remove(flow);
        let remove = if s.locked(Vault) {
            ui.disabled("×", Press::Ghost)
        } else {
            ui.button("×", Press::Ghost)
                .on_press(move |s: &mut Settings| s.change(Vault, "llm.flow_models", Some(json!(rest))))
        };
        out.push(ui.split(ui.text(words), remove.label("Remove approval")));
    }
    said(ui, s, out, "llm.flow_models");
}

/// A small amount with the digits that say something.
fn money(usd: f64) -> String {
    match usd {
        u if u <= 0.0 => "$0.00".to_owned(),
        u if u < 0.01 => format!("${u:.4}"),
        u if u < 1.0 => format!("${u:.3}"),
        u => format!("${u:.2}"),
    }
}

fn tags(ui: &mut Ui, s: &Settings) -> Vec<El> {
    use Scope::Vault;
    let key = "tags.vocabulary";
    let chips = s.list(Vault, key).into_iter().map(|tag| {
        let chip = row()
            .gap(space::XS)
            .center_y()
            .px(space::SM)
            .py(space::XXS)
            .radius(ui.k.radius.md)
            .fill(ui.k.c.layer_02)
            .child(ui.text(tag.clone()))
            .child(ui.caption("×"));
        if s.locked(Vault) {
            return chip;
        }
        chip.label(format!("Remove tag {tag}"))
            .role("button")
            .on_press(move |s: &mut Settings| s.remove(Vault, key, &tag))
    });
    let chips: Vec<El> = chips.collect();
    let mut out = vec![heading(ui, "Vocabulary", true), row().w_full().flex_wrap().gap(space::SM).children(chips)];
    out.push(add_field(ui, s, Vault, key, "Add tag", "Add tag", SELECT));
    said(ui, s, &mut out, key);
    out.extend([ui.divider(), ui.strong("Suggested")]);
    let suggestions = if s.live { s.suggested() } else { s.later.suggestions.clone() };
    let none = suggestions.is_empty();
    for (tag, count) in suggestions {
        let right = if s.aliasing.as_ref() == Some(&tag) {
            alias_of(ui, s, &tag)
        } else {
            let (accept, alias) = (tag.clone(), tag.clone());
            let button = |label: &str, press: Press| {
                if s.locked(Vault) { ui.disabled(label, press) } else { ui.button(label, press) }
            };
            ui.buttons([
                button("Accept", Press::Neutral)
                    .on_press(move |s: &mut Settings| s.ask(Event::AcceptTag(accept.clone()))),
                button("Alias…", Press::Ghost).on_press(move |s: &mut Settings| s.aliasing = Some(alias.clone())),
            ])
        };
        out.push(
            ui.split(row().gap(space::MD).child(col().w(100.0).child(ui.text(tag))).child(ui.muted(count)), right),
        );
    }
    out.push(ui.muted(if none {
        "No suggestions. They appear after a wrap-up."
    } else {
        "Suggestions are never added until you accept them."
    }));
    let rebuild = if s.locked(Vault) {
        ui.disabled("Rebuild tag indexes", Press::Neutral)
    } else {
        ui.button("Rebuild tag indexes", Press::Neutral).on_press(|s: &mut Settings| s.ask(Event::RebuildTags))
    };
    out.push(row().child(rebuild));
    // Under the button, not in the column the settings' own notes sit in.
    if let Some(error) = s.errors.get("tags.rebuild") {
        out.push(ui.fail(error.clone()));
    } else if let Some(note) = s.notes.get("tags.rebuild") {
        out.push(ui.muted(note.clone()));
    }
    out
}

/// Narrower than the settings lists, so the row it opens in still fits.
const ALIAS_LIST: f32 = 160.0;

/// **Alias…**: which tag of yours a suggested one stands for.
fn alias_of(ui: &mut Ui, s: &Settings, tag: &str) -> El {
    let mine = s.list(Scope::Vault, "tags.vocabulary");
    let found: Vec<(String, String)> = mine.into_iter().map(|t| (t.clone(), t)).collect();
    let name = tag.to_owned();
    let label = format!("{tag} means");
    let list = choose(ui, s, "tags.alias", &label, options(&found), "", false, move |s: &mut Settings, id| {
        s.aliasing = None;
        s.ask(Event::AliasTag(name.clone(), id.to_owned()));
    });
    let cancel = ui.button("Cancel", Press::Ghost).on_press(|s: &mut Settings| s.aliasing = None);
    row().gap(space::SM).center_y().child(ui.caption("means")).child(list.w(ALIAS_LIST)).child(cancel)
}

/// `today 09:02`, or with the day before that.
fn when(stamp: &str, today: &str) -> Option<String> {
    let at = Moment::parse(stamp)?;
    let day = if stamp.starts_with(today) && !today.is_empty() { "today".to_owned() } else { at.day_label() };
    Some(format!("{day} {}", at.time_label()))
}

fn backup(ui: &mut Ui, s: &Settings) -> Vec<El> {
    let data = s.data.as_ref().expect("loaded");
    let state = &data.status["backup"];
    let other = state["other_pusher"].as_str();
    let mode = s.shown(Scope::Device, "backup.mode");
    let mut modes = pairs(&[("git-local", "Local git"), ("git-remote", "Git with remote"), ("none", "None")]);
    if other.is_some() {
        modes[1] = SelectOption::new("git-remote", "Git with remote").disabled(true);
    }
    let control = choose(ui, s, "backup", "Mode", modes, &mode, false, |s, id| {
        s.change(Scope::Device, "backup.mode", Some(json!(id)));
    });
    let mut out = vec![heading(ui, "Backup", false)];
    item(ui, s, &mut out, "backup.mode", "Mode", control);
    if let Some(other) = other {
        out.push(under(ui, &format!("{other} already pushes this vault.")));
    }

    let today = data.status["date"].as_str().unwrap_or_default();
    let last = match state["last_success"].as_str().and_then(|at| when(at, today)) {
        Some(at) => match state["files"].as_u64() {
            Some(1) => format!("Last backup {at} · 1 file"),
            Some(n) if n > 0 => format!("Last backup {at} · {n} files"),
            _ => format!("Last backup {at}"),
        },
        None => "No backup yet".to_owned(),
    };
    // Not disabled while it runs: that would throw the keyboard off the button.
    let now = if mode == "none" {
        ui.disabled("Back up now", Press::Neutral)
    } else {
        let label = if s.backing_up { "Backing up…" } else { "Back up now" };
        ui.button(label, Press::Neutral).on_press(|s: &mut Settings| {
            if !s.backing_up {
                s.backing_up = true;
                s.ask(Event::BackupNow);
            }
        })
    };
    out.push(ui.split(ui.muted(last), now));
    let failed = s.errors.get("backup.run").map(String::as_str).or(state["last_error"].as_str());
    if let Some(failed) = failed {
        out.push(ui.warn(sentence(failed)));
    }
    out.push(ui.divider());

    if data.conflicts.is_empty() {
        out.push(ui.ok("No conflict copies."));
        return out;
    }
    let plural = if data.conflicts.len() == 1 { "copy" } else { "copies" };
    out.push(ui.warn(format!("{} conflict {plural}", data.conflicts.len())));
    for path in &data.conflicts {
        let opened = path.clone();
        let open = ui
            .button("Open", Press::Neutral)
            .label(format!("Open {path}"))
            .on_press(move |s: &mut Settings| s.ask(Event::OpenNote(opened.clone())));
        out.push(ui.split(ui.mono(path.clone()).truncate().shrink(), open));
    }
    out.push(ui.muted("Merge them in Obsidian, then delete the copy. daily-tracker never merges or deletes them."));
    out
}

/// `/home/sam/code/x` as `~/code/x`.
fn tilde(path: &str, home: &str) -> String {
    match path.strip_prefix(home) {
        Some(rest) if !home.is_empty() && rest.starts_with(['/', '\\']) => format!("~{rest}"),
        _ => path.to_owned(),
    }
}

/// A button that asks the controller for something, off while an update runs.
fn asks(ui: &Ui, s: &Settings, label: &str, press: Press, off: bool, event: Event) -> El {
    if off || s.updating {
        return ui.disabled(label, press);
    }
    ui.button(label, press).on_press(move |s: &mut Settings| s.ask(event.clone()))
}

fn updates(ui: &mut Ui, s: &Settings) -> Vec<El> {
    use Scope::Device;
    let status = &s.update;
    let source = s.shown(Device, "updates.source");
    let checkout = status["checkout"].as_str().or_else(|| source.strip_prefix("checkout:"));
    let from = match checkout {
        Some(path) => format!("from checkout {}", tilde(path, &s.home)),
        None => "from releases".to_owned(),
    };
    let version = status["version"].as_str().unwrap_or(&s.version);
    let mut out = vec![heading(ui, "Version", false), ui.text(format!("{version} · {from}"))];
    if s.updating {
        // However it started: on its own, from the tray or from here.
        let show = ui.button("Show progress", Press::Neutral).on_press(|s: &mut Settings| s.ask(Event::ShowUpdate));
        out.push(ui.split(ui.busy(installing(status, checkout.is_some())).shrink(), show));
    } else {
        let summary = if s.checking { "Checking…" } else { status["summary"].as_str().unwrap_or("Not checked yet") };
        let check = asks(ui, s, "Check now", Press::Neutral, s.checking, Event::CheckUpdates);
        // Skipped or put off too: whoever is looking here may have changed their mind.
        let offer = &status["available"];
        let offered =
            checkout.is_none() && offer["version"].is_string() && offer["blocked"].as_str().is_none_or(str::is_empty);
        if offered {
            let install = asks(ui, s, "Update now", Press::Primary, false, Event::ApplyUpdate);
            out.push(ui.split(ui.muted(summary).shrink(), ui.buttons([install, check])));
            if s.shown(Device, "updates.mode") == "auto" && status["offer"] == true {
                out.push(ui.caption("It installs by itself outside check-in hours, or once you're away."));
            }
        } else {
            out.push(ui.split(ui.muted(summary).shrink(), check));
        }
    }
    if checkout.is_some() {
        checkout_rows(ui, s, &mut out);
        return out;
    }

    const CHANNELS: [&str; 2] = ["stable", "edge"];
    let channel = s.shown(Device, "updates.channel");
    let control = SegmentedControl::new(&["Stable", "Edge"], CHANNELS.iter().position(|c| *c == channel))
        .label("Channel")
        .width(Some(180.0))
        .on_pick(|s: &mut Settings, i, _| s.change(Device, "updates.channel", Some(json!(CHANNELS[i]))))
        .build(&ui.k);
    item(ui, s, &mut out, "updates.channel", "Channel", control);
    let mode = s.shown(Device, "updates.mode");
    let radio = |label: &str, id: &'static str| {
        RadioItem::new(label, mode == id)
            .on_select(move |s: &mut Settings| s.change(Device, "updates.mode", Some(json!(id))))
    };
    let control =
        RadioGroup::new().item(radio("Tell me", "notify")).item(radio("Install automatically", "auto")).build(&ui.k);
    item(ui, s, &mut out, "updates.mode", "Updates", control.label("Updates"));
    if let Some(previous) = status["previous"].as_str() {
        let blocked = status["rollback_blocked"].as_str();
        let label = format!("Roll back to {previous}");
        let back = asks(ui, s, &label, Press::Neutral, blocked.is_some(), Event::RollBack);
        out.push(ui.divider());
        out.push(ui.split(ui.muted(format!("Previous version {previous}")), back));
        if let Some(reason) = blocked {
            out.push(ui.caption(reason.to_owned()).wrap());
        }
    }
    out
}

/// What a running update is doing, in a line.
fn installing(status: &Value, checkout: bool) -> String {
    let offered = status["available"]["version"].as_str().unwrap_or_default();
    let running = Running::from(&status["progress"], offered, checkout);
    let what = match running.version.as_str() {
        _ if checkout => "Updating from the checkout".to_owned(),
        "" => "Installing".to_owned(),
        version => format!("Installing {version}"),
    };
    let step = match (running.step.as_str(), &running.waiting) {
        ("waiting", Some(why)) => format!("waiting: {why}"),
        ("waiting", None) => "waiting for a safe moment".to_owned(),
        ("downloading", _) if checkout => "pulling".to_owned(),
        ("downloading", _) if running.total > 0 => {
            format!("downloading, {} of {} MB", megabytes(running.done), megabytes(running.total))
        }
        (step, _) => step.to_owned(),
    };
    format!("{what}: {step}")
}

/// SET-12: a device that runs from a checkout.
fn checkout_rows(ui: &mut Ui, s: &Settings, out: &mut Vec<El>) {
    let dev = &s.update["dev"];
    let behind = dev["commits"].as_u64().unwrap_or(0);
    let blocked = dev["blocked"].is_string();
    out.push(ui.buttons([
        asks(ui, s, "Update", Press::Primary, blocked || behind == 0, Event::ApplyUpdate),
        asks(ui, s, "View log", Press::Neutral, false, Event::ViewLog),
        asks(ui, s, "Reload from checkout", Press::Neutral, false, Event::Reload),
    ]));
    if let Some(problem) = dev["problem"].as_str() {
        let advice = match problem {
            "Uncommitted changes" => "Update is off until the tree is clean.",
            "Diverged from upstream" => "Update is off until the branch and upstream agree.",
            _ => "Update is off until the branch follows one.",
        };
        out.push(Callout::warning().title(problem.to_owned()).description(advice).build(&ui.k));
    }
}

/// A setting with no place of its own, drawn from its schema.
fn plain(ui: &mut Ui, s: &Settings, key: &str, out: &mut Vec<El>) {
    let rule = s.rule(key).clone();
    let scopes: Vec<&str> = rule["x-scopes"].as_array().into_iter().flatten().filter_map(Value::as_str).collect();
    let scope = if scopes.contains(&"vault") { Scope::Vault } else { Scope::Device };
    let title = rule["title"].as_str().unwrap_or(key).to_owned();
    let held = s.value(scope, key);
    let control = match rule["x-widget"].as_str() {
        Some("toggle") => {
            let on = held.as_bool() == Some(true);
            let owned = key.to_owned();
            rune_kit::Switch::new(on)
                .disabled(s.locked(scope))
                .on_toggle(move |s: &mut Settings| s.change(scope, &owned, Some(json!(!on))))
                .build(&ui.k)
                .label(title.clone())
        }
        Some("select") if rule["enum"].is_array() => {
            let found: Vec<(String, String)> = rule["enum"]
                .as_array()
                .into_iter()
                .flatten()
                .filter_map(Value::as_str)
                .map(|v| (v.to_owned(), v.to_owned()))
                .collect();
            let current = s.shown(scope, key);
            let owned = key.to_owned();
            choose(ui, s, key, &title, options(&found), &current, s.locked(scope), move |s, id| {
                s.change(scope, &owned, Some(json!(id)));
            })
        }
        Some("time" | "number" | "minutes" | "text" | "path") => text_field(ui, s, scope, key, &title, SELECT),
        _ => ui.muted("Set this with dt."),
    };
    out.push(heading(ui, &title, scope == Scope::Vault));
    item(ui, s, out, key, "", control);
    if let Some(description) = rule["description"].as_str() {
        out.push(under(ui, description));
    }
}

/// The tab's content.
pub fn rows(ui: &mut Ui, s: &Settings) -> Vec<El> {
    if s.data.is_none() {
        return match &s.problem {
            Some(problem) => vec![
                Callout::danger().title("Couldn't load your settings.").description(sentence(problem)).build(&ui.k),
            ],
            None => vec![ui.busy("Loading…")],
        };
    }
    let mut out = match s.tab {
        GENERAL => general(ui, s),
        CHECK_INS => check_ins(ui, s),
        CALENDAR => calendar(ui, s),
        FLOWS => flows(ui, s),
        AI => ai(ui, s),
        AGENTS => agents::rows(ui, s),
        TAGS => tags(ui, s),
        BACKUP => backup(ui, s),
        UPDATES => updates(ui, s),
        _ => Vec::new(),
    };
    for key in s.unplaced(s.tab) {
        plain(ui, s, &key, &mut out);
    }
    let mut above = Vec::new();
    if s.read_only() {
        above.push(
            Callout::warning()
                .title("Read-only. Your vault was upgraded on another device.")
                .description("Update daily-tracker to change the synced settings.")
                .build(&ui.k),
        );
    }
    if let Some(problem) = &s.problem {
        above.push(Callout::danger().title(sentence(problem)).build(&ui.k));
    }
    if s.stale {
        let again = ui.button("Apply again", Press::Neutral).on_press(|s: &mut Settings| {
            s.stale = false;
            s.ask(Event::Reapply);
        });
        above.push(
            Callout::warning()
                .title("Settings changed on another device and were reloaded.")
                .description("Your last change was not applied.")
                .action(again)
                .build(&ui.k),
        );
    }
    above.extend(out);
    above
}

/// Sidebar beside the content, which scrolls when it is taller than the window.
pub fn frame(ui: &Ui, tab: usize, rows: Vec<El>) -> El {
    let mut sidebar = Sidebar::new();
    for (i, name) in TABS.iter().enumerate() {
        let entry = SidebarRow::new(*name).selected(i == tab).on_select(move |s: &mut Settings, _| {
            if s.tab != i {
                s.tab = i;
                s.adding = None;
                s.show_setup = false;
            }
        });
        sidebar = sidebar.child(entry.build(&ui.k).key(tab_key(i)));
    }
    let content = col()
        .key(format!("settings-content-{tab}"))
        .grow(1.0)
        .shrink()
        .h_full()
        .padding(space::LG)
        .gap(space::MD)
        .scroll(ScrollSpec { stick_bottom: false })
        // A tab's fields are there at once; one never morphs into the next.
        .children(rows)
        .instant_changes();
    row()
        .w_full()
        .h_full()
        .items_start()
        .child(
            col().w(window::SETTINGS_SIDEBAR).h_full().pt(space::XS).fill(ui.k.c.layer_01).child(sidebar.build(&ui.k)),
        )
        .child(el().w(1.0).h_full().fill(ui.k.c.border_base))
        .child(content)
}

/// The window's content.
pub fn body(ui: &mut Ui, s: &Settings, cx: &mut Cx<Settings>) -> El {
    // Enter presses buttons and opens lists here, as Space does.
    cx.press_on_return();
    let rows = rows(ui, s);
    frame(ui, s.tab, rows).fill(ui.k.c.bg_base).on_key_preview(|s: &mut Settings, event, tx| s.key(event, tx))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn keys_and_reasons_read_like_the_design() {
        assert_eq!(key_label("ctrl+alt+n"), "Ctrl+Alt+N");
        assert_eq!(reason("checkins.end: invalid value. End must be after start."), "End must be after start.");
        assert_eq!(reason("vault.md changed since you read it"), "Vault.md changed since you read it.");
    }
}
