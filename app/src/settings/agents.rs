//! Settings › Agents (SET-08): whose session logs are read, and from where.
//!
//! What each row says comes from `dt harness detect`; a switch or a path is a device
//! setting like any other, and Test asks `dt harness test`.

use std::borrow::Cow;

use daily_tracker_theme::space;
use rune::{El, TextEdit, Tx, col, row};
use rune_kit::{Cell, Table, TableColumn, TextInput};
use serde_json::{Value, json};

use super::{
    Event, Scope, Settings, add_button_key, add_field, field, field_key, heading, remove_button, said, sentence, tilde,
    tracked,
};
use crate::clock::Moment;
use crate::ui::{Press, Ui};

const INCLUDE: &str = "harness.include_paths";
const EXCLUDE: &str = "harness.exclude_paths";
/// The one path field, and the name the window keeps its text under.
pub(super) const PATH_FIELD: &str = "agent-path";
const ROW: f32 = 28.0;

/// One agent source, as `dt harness detect` describes it.
#[derive(Clone, Debug, Default, PartialEq)]
pub struct Agent {
    pub id: String,
    pub name: String,
    pub enabled: bool,
    pub found: bool,
    /// Where you told `dt` to look, when not the usual place.
    pub path: Option<String>,
    /// When a session was last written, as `dt` stamps it.
    pub last: Option<String>,
    /// Why its logs cannot be read.
    pub problem: Option<String>,
    /// A plugin file: it can be switched on before there is anything to find.
    pub plugin: bool,
}

/// The last Test pressed.
#[derive(Clone, Debug, PartialEq)]
pub struct Tested {
    pub id: String,
    pub name: String,
    /// `None` while `dt` is looking.
    pub reply: Option<Value>,
}

pub(super) fn parse(reply: &Value) -> Vec<Agent> {
    let text = |value: &Value| value.as_str().map(str::to_owned);
    reply["sources"]
        .as_array()
        .into_iter()
        .flatten()
        .filter(|source| source["supported"].as_bool() != Some(false))
        .map(|source| Agent {
            id: text(&source["id"]).unwrap_or_default(),
            name: text(&source["name"]).unwrap_or_default(),
            enabled: source["enabled"].as_bool() == Some(true),
            found: source["found"].as_bool() == Some(true),
            path: text(&source["path"]).filter(|path| !path.is_empty()),
            last: text(&source["last_activity"]),
            problem: text(&source["problem"]),
            plugin: source["origin"].as_str() == Some("plugin"),
        })
        .collect()
}

fn key_of(id: &str, leaf: &str) -> String {
    format!("harness.adapters.{id}.{leaf}")
}

pub(super) fn path_button_key(id: &str) -> String {
    format!("settings-agent-path-{id}")
}

impl Settings {
    fn switch_agent(&mut self, id: &str, on: bool) {
        if let Some(agent) = self.agents.iter_mut().find(|a| a.id == id) {
            agent.enabled = on;
        }
        self.change(Scope::Device, &key_of(id, "enabled"), Some(json!(on)));
    }

    /// Enter in the path field. An empty one goes back to the usual place.
    fn save_path(&mut self) {
        let Some(id) = self.path_for.take() else { return };
        self.adding = None;
        let typed = self.edits.remove(&format!("add:{PATH_FIELD}")).map(|e| e.text.trim().to_owned());
        let Some(typed) = typed else { return };
        let Some(agent) = self.agents.iter_mut().find(|a| a.id == id) else { return };
        let path = Some(typed).filter(|p| !p.is_empty());
        if agent.path == path {
            return;
        }
        agent.path.clone_from(&path);
        // What Test showed was read from the old place.
        self.tested_agent.take_if(|test| test.id == id);
        self.change(Scope::Device, &key_of(&id, "path"), path.map(Value::String));
    }

    fn test_agent(&mut self, id: &str) {
        let Some(agent) = self.agents.iter().find(|a| a.id == id) else { return };
        self.tested_agent = Some(Tested { id: agent.id.clone(), name: agent.name.clone(), reply: None });
        self.ask(Event::TestAgent(id.to_owned()));
    }
}

/// `today 13:40`, or `Fri 6 Mar` for an older day.
fn last_session(agent: &Agent, today: &str) -> String {
    if !agent.found {
        return "not found".to_owned();
    }
    let Some(stamp) = agent.last.as_deref() else { return "–".to_owned() };
    match Moment::parse(stamp) {
        Some(at) if !today.is_empty() && stamp.starts_with(today) => format!("today {}", at.time_label()),
        Some(at) => at.day_label(),
        None => "–".to_owned(),
    }
}

/// Opens the path field for one agent, holding what was typed for it before.
fn path_button(ui: &Ui, agent: &Agent) -> El {
    let (id, held) = (agent.id.clone(), agent.path.clone().unwrap_or_default());
    ui.button("Set path", Press::Neutral)
        .label(format!("Set path for {}", agent.name))
        .on_press(move |s: &mut Settings, tx: &mut Tx| {
            s.path_for = Some(id.clone());
            s.adding = Some(PATH_FIELD.to_owned());
            s.edits.insert(format!("add:{PATH_FIELD}"), TextEdit::new(held.clone()));
            tx.focus(field_key(&format!("add:{PATH_FIELD}")), true);
        })
        .key(path_button_key(&agent.id))
}

fn table(ui: &Ui, s: &Settings) -> El {
    let (k, mac) = (ui.k.clone(), ui.mac);
    let today = s.data.as_ref().and_then(|d| d.status["date"].as_str()).unwrap_or_default().to_owned();
    let home = s.home.clone();
    // Static: its switches and buttons take the keyboard, the table itself does not.
    let table =
        Table::new_static(|s: &Settings| s.agents.len(), |s: &Settings, i| Cow::Borrowed(s.agents[i].id.as_str()))
            .name("Agents on this device")
            .column(TableColumn::new("agent", "Agent").width(108.0))
            .column(TableColumn::new("on", "On").width(56.0))
            .column(TableColumn::new("last", "Last session").width(104.0))
            .column(TableColumn::new("path", "Path").flex(1.0))
            .column(TableColumn::new("act", "").width(148.0))
            .cell(move |s: &Settings, i, column| {
                let agent = &s.agents[i];
                let cell = Ui { k: k.clone(), mac, layer: Vec::new(), compact: true };
                match column {
                    "agent" => Cell::text(agent.name.clone()),
                    "on" if agent.found || agent.plugin || agent.path.is_some() || !agent.enabled => {
                        let (id, on) = (agent.id.clone(), agent.enabled);
                        Cell::el(
                            rune_kit::Switch::new(on)
                                .on_toggle(move |s: &mut Settings| s.switch_agent(&id, !on))
                                .build(&cell.k)
                                .label(format!("Read {}", agent.name)),
                        )
                    }
                    "on" => Cell::text("–"),
                    "last" => Cell::text(last_session(agent, &today)),
                    "path" if agent.problem.is_some() => Cell::el(cell.warn("Can't read these logs")),
                    "path" => match &agent.path {
                        Some(path) => Cell::text(tilde(path, &home)),
                        None if agent.found => Cell::text("default"),
                        None => Cell::text(""),
                    },
                    // A plugin that is off has not been read, so there is nowhere to point it.
                    _ if agent.plugin && !agent.enabled && !agent.found => Cell::text(""),
                    _ => {
                        // To the end of the cell, so Set path lines up with or without Test.
                        let mut buttons = row().w_full().gap(space::XS).justify_end();
                        if agent.found {
                            let id = agent.id.clone();
                            buttons = buttons.child(
                                cell.button("Test", Press::Neutral)
                                    .label(format!("Test {}", agent.name))
                                    .on_press(move |s: &mut Settings| s.test_agent(&id)),
                            );
                        }
                        Cell::el(buttons.child(path_button(&cell, agent)))
                    }
                }
            })
            .build(s, &ui.k);
    col().w_full().h(ROW * 2.0 + ROW * s.agents.len() as f32 + space::XS).child(table.h_full().w_full())
}

fn path_field(ui: &Ui, s: &Settings, out: &mut Vec<El>) {
    if s.adding.as_deref() != Some(PATH_FIELD) {
        return;
    }
    let Some(agent) = s.agents.iter().find(|a| Some(&a.id) == s.path_for.as_ref()) else { return };
    let name = format!("add:{PATH_FIELD}");
    let held = s.edits.get(&name).cloned().unwrap_or_else(|| TextEdit::new(""));
    let edit = name.clone();
    let label = format!("Path for {}", agent.name);
    let input = TextInput::new(&held)
        .label(label.clone())
        .placeholder("Its data folder")
        .width(Some(super::SELECT))
        .on_edit(move |s: &mut Settings| s.edits.entry(edit.clone()).or_insert_with(|| TextEdit::new("")))
        .on_submit(|s: &mut Settings, _| s.save_path())
        .build(&ui.k);
    out.push(field(ui, &label, tracked(input, Scope::Device, name, false)));
    out.push(field(ui, "", ui.caption(ui.keys("Enter saves, Esc cancels. Leave it empty for the default."))));
}

/// One of the two folder lists. `empty` says what no entry means.
fn folders(ui: &Ui, s: &Settings, key: &'static str, label: &str, empty: &str, add: &str, out: &mut Vec<El>) {
    let adder = || {
        if s.adding.as_deref() == Some(key) {
            return row().child(add_field(ui, s, Scope::Vault, key, add, "~/code/project", 200.0));
        }
        if s.locked(Scope::Vault) {
            return row().child(ui.disabled("Add", Press::Neutral).label(add.to_owned()));
        }
        let button =
            ui.button("Add", Press::Neutral).label(add.to_owned()).on_press(move |s: &mut Settings, tx: &mut Tx| {
                s.adding = Some(key.to_owned());
                tx.focus(field_key(&format!("add:{key}")), true);
            });
        row().child(button.key(add_button_key(key)))
    };
    let listed = s.list(Scope::Vault, key);
    if listed.is_empty() {
        out.push(ui.split(field(ui, label, ui.text(empty)), adder()));
    } else {
        for (n, path) in listed.iter().enumerate() {
            let remove = remove_button(ui, s, Scope::Vault, key, path, format!("Remove {path}"));
            out.push(ui.split(field(ui, if n == 0 { label } else { "" }, ui.mono(path.clone())), remove));
        }
        out.push(field(ui, "", adder()));
    }
    said(ui, s, out, key);
}

/// `42k` for 42 000.
fn short(tokens: u64) -> String {
    match tokens {
        n if n < 1000 => n.to_string(),
        n if n < 999_500 => format!("{}k", (n + 500) / 1000),
        n => format!("{:.1}M", n as f64 / 1e6),
    }
}

fn tested(ui: &Ui, test: &Tested, out: &mut Vec<El>) {
    let name = &test.name;
    let Some(reply) = &test.reply else {
        out.push(ui.busy(format!("Testing {name}…")));
        return;
    };
    if let Some(why) = reply["error"]["message"].as_str() {
        out.push(ui.fail(sentence(why)));
        return;
    }
    if let Some(problem) = reply["problem"].as_str() {
        out.push(ui.strong(format!("Test · {name}: can't read these logs")));
        out.push(ui.muted(sentence(problem)));
        return;
    }
    let sessions = reply["sessions"].as_array().map_or(&[][..], Vec::as_slice);
    let count = sessions.len();
    let mut said = format!("Test · {name}: {count} session{} today", if count == 1 { "" } else { "s" });
    let usage = &reply["usage"];
    if usage["recorded"].as_bool() == Some(true) {
        let tokens = ["input_tokens", "cached_tokens", "cache_write_tokens", "output_tokens"]
            .iter()
            .filter_map(|key| usage[*key].as_u64())
            .sum();
        said.push_str(&format!(", {} tokens", short(tokens)));
    }
    out.push(ui.strong(said));
    for session in sessions {
        let text = |key: &str| session[key].as_str().unwrap_or_default().to_owned();
        let time = Moment::parse(&text("started")).map_or_else(String::new, Moment::time_label);
        out.push(
            row()
                .w_full()
                .gap(space::MD)
                .child(ui.mono(time))
                .child(col().w(110.0).child(ui.text(text("repo"))))
                .child(ui.muted(text("title")).shrink()),
        );
    }
    match reply["left_out"].as_u64() {
        Some(n) if n > 0 => out.push(ui.caption(format!("{n} left out: marked private, or by your folder rules."))),
        _ => {}
    }
}

pub(super) fn rows(ui: &mut Ui, s: &Settings) -> Vec<El> {
    let data = s.data.as_ref().expect("loaded");
    let mut out = vec![heading(ui, "Agents found on this device", false)];
    if let Some(why) = data.agents["error"]["message"].as_str() {
        out.push(ui.fail(sentence(why)));
    } else {
        out.push(table(ui, s));
        path_field(ui, s, &mut out);
        for (key, why) in s.errors.iter().filter(|(key, _)| key.starts_with("harness.adapters.")) {
            out.push(ui.fail(format!("{}: {why}", key.trim_start_matches("harness.adapters."))));
        }
    }
    out.push(ui.divider());
    out.push(heading(ui, "Only count sessions under", true));
    folders(ui, s, INCLUDE, "Include", "all folders", "Add included folder", &mut out);
    folders(ui, s, EXCLUDE, "Exclude", "none", "Add excluded folder", &mut out);
    if let Some(test) = &s.tested_agent {
        out.push(ui.divider());
        tested(ui, test, &mut out);
    }
    out
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_row_says_when_and_how_much() {
        let agent = |found, last: Option<&str>| Agent { found, last: last.map(str::to_owned), ..Agent::default() };
        let today = "2026-03-09";
        assert_eq!(last_session(&agent(true, Some("2026-03-09T13:40:00+00:00")), today), "today 13:40");
        assert_eq!(last_session(&agent(true, Some("2026-03-06T13:40:00+00:00")), today), "Fri 6 Mar");
        assert_eq!(last_session(&agent(false, None), today), "not found");
        assert_eq!((short(999), short(42_000), short(1_250_000)), ("999".into(), "42k".into(), "1.2M".into()));
    }
}
