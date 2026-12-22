//! Settings (SET). Drawn by the app's own window from a sample of what `dt` says. The
//! tabs of later phases (AI, Agents, checkout mode) are mocked here.

use std::borrow::Cow;

use daily_tracker_app::settings::{self, Data, Later, SELECT, Settings, field, frame, heading};
use daily_tracker_theme::{space, window};
use rune::{El, col, row};
use rune_kit::{
    Callout, Cell, Keybind, RadioGroup, RadioItem, Select, SelectAppearance, ShortcutRecorder, Table, TableColumn,
};
use serde_json::{Value, json};

use crate::State;
use crate::ui::{Press, Ui};

const SCHEMA: &str = include_str!("../../../src/daily_tracker/settings/schema.json");

const AGENTS: [(&str, &str, &str, Option<bool>); 6] = [
    ("Claude Code", "today 13:40", "default", Some(true)),
    ("Codex", "Fri 6 Mar", "default", Some(true)),
    ("Copilot", "today 11:05", "default", Some(true)),
    ("OpenCode", "today 09:12", "~/oc-data", Some(false)),
    ("Gemini CLI", "not found", "", None),
    ("Antigravity", "not found", "", None),
];

/// The hotkey recorder. It takes its edge from the faint line token, so it is given the
/// field edge (3:1) instead.
pub fn hotkey_field(s: &State, ui: &Ui) -> El {
    // The recorder names keys for the machine it runs on, so the macOS mock draws its own.
    if ui.mac {
        return row()
            .w(220.0)
            .h(32.0)
            .px(space::SM)
            .center_y()
            .radius(ui.k.radius.md)
            .border(1.0, ui.k.c.border_strong)
            .child(Keybind::new(&["⌥", "⌘", "N"]).build(&ui.k));
    }
    let mut edged = ui.k.clone();
    edged.c.border_base = edged.c.border_strong;
    ShortcutRecorder::new("hotkey", &s.recorder, |s: &mut State| &mut s.recorder)
        .label("Hotkey")
        .width(220.0)
        .build(&edged)
}

fn select(ui: &mut Ui, key: &str, label: &str, value: &str) -> El {
    let control = Select::new(key.to_owned(), &[value])
        .current(Some(value))
        .appearance(SelectAppearance::Field)
        .build(&ui.k, &mut ui.layer)
        .label(label.to_owned());
    col().w(SELECT).child(control)
}

fn group(rows: impl IntoIterator<Item = El>) -> El {
    col().w_full().gap(space::SM).children(rows)
}

fn ai(ui: &mut Ui, frame: u8) -> Vec<El> {
    let mut out = vec![heading(ui, "GitHub Copilot", false)];
    let test = |ui: &Ui, label: &str| row().w_full().justify_end().child(ui.button(label, Press::Neutral));
    match frame {
        6 => {
            out.push(group([
                ui.ok("Installed · 1.0.129"),
                ui.fail("Signed out"),
                ui.pending("Haiku 5.5 · not checked"),
            ]));
            out.push(
                ui.split(
                    row()
                        .gap(space::SM)
                        .center_y()
                        .child(ui.text("Run"))
                        .child(ui.mono("copilot"))
                        .child(ui.text("then"))
                        .child(ui.mono("/login")),
                    ui.button("Copy", Press::Neutral),
                ),
            );
            out.push(test(ui, "Test again"));
            out.push(
                ui.muted(
                    "Briefings and wrap-ups wait until you sign in. Capture, check-ins and the editor still work.",
                ),
            );
        }
        7 => {
            out.push(group([
                ui.ok("Installed · 1.0.129"),
                ui.ok("Signed in"),
                ui.fail("Haiku 5.5 isn't available on this account"),
            ]));
            out.push(ui.text("Check your Copilot plan and AI credits, then test again."));
            out.push(test(ui, "Test again"));
            out.push(ui.muted("Briefings and wrap-ups wait. Nothing else is affected."));
        }
        _ => {
            out.push(group([
                ui.ok("Installed · 1.0.129"),
                ui.ok("Signed in"),
                ui.split(ui.ok("Haiku 5.5 available"), ui.button("Test", Press::Neutral)),
            ]));
            out.push(ui.divider());
            out.push(heading(ui, "When output fails its checks", true));
            out.push(
                RadioGroup::new()
                    .item(RadioItem::new("Ask me", true))
                    .item(RadioItem::new("Never escalate", false))
                    .item(RadioItem::new("Retry once", false))
                    .build(&ui.k)
                    .label("When output fails its checks"),
            );
            let model = select(ui, "model", "Escalation model", "Sonnet 5.5");
            out.push(field(ui, "Escalation model", model));
            out.push(field(ui, "Daily cap (retry once)", ui.read_only_input("Daily cap", "$0.25", 100.0)));
            out.push(ui.strong("Models you approved per flow"));
            out.push(ui.split(ui.text("Wrap-up → Sonnet 5.5"), ui.button("×", Press::Ghost).label("Remove approval")));
            out.push(ui.caption("Spent today: $0.0041 · this week: $0.019"));
        }
    }
    out
}

fn agents_table(s: &State, ui: &Ui) -> El {
    let k = ui.k.clone();
    let (mac, compact) = (ui.mac, ui.compact);
    let table = Table::new(
        |s: &State| &s.table,
        |s: &mut State| &mut s.table,
        |_: &State| AGENTS.len(),
        |_: &State, i| Cow::Borrowed(AGENTS[i].0),
    )
    .name("Agents on this device")
    .column(TableColumn::new("agent", "Agent").width(120.0))
    .column(TableColumn::new("on", "On").width(56.0))
    .column(TableColumn::new("last", "Last session").width(110.0))
    .column(TableColumn::new("path", "Path").flex(1.0))
    .column(TableColumn::new("act", "").width(96.0))
    .cell(move |_: &State, i, column| {
        let (name, last, path, on) = AGENTS[i];
        let cell = Ui { k: k.clone(), mac, layer: Vec::new(), compact: true };
        let _ = compact;
        match column {
            "agent" => Cell::text(name),
            "on" => match on {
                Some(on) => Cell::el(cell.switch(name, on)),
                None => Cell::text("–"),
            },
            "last" => Cell::text(last),
            "path" => Cell::text(path),
            _ => Cell::el(cell.button(if on.is_some() { "Test" } else { "Set path" }, Press::Neutral)),
        }
    })
    .build(s, &ui.k);
    col().w_full().h(228.0).child(table.h_full().w_full())
}

fn agents(s: &State, ui: &mut Ui) -> Vec<El> {
    let session = |ui: &Ui, at: &str, project: &str, title: &str| {
        row().gap(space::MD).child(ui.mono(at)).child(col().w(110.0).child(ui.text(project))).child(ui.muted(title))
    };
    vec![
        heading(ui, "Agents found on this device", false),
        agents_table(s, ui),
        ui.divider(),
        heading(ui, "Only count sessions under", true),
        ui.split(field(ui, "Include", ui.text("all folders")), ui.button("Add", Press::Neutral)),
        ui.split(field(ui, "Exclude", ui.mono("~/code/private")), ui.button("×", Press::Ghost).label("Remove")),
        ui.divider(),
        ui.strong("Test · Claude Code: 3 sessions today, 42k tokens"),
        session(ui, "13:40", "payments-api", "Fix flaky retry test"),
        session(ui, "10:15", "web-shop", "Release notes draft"),
    ]
}

/// Checkout mode, which the updater will bring.
fn checkout(ui: &mut Ui) -> Vec<El> {
    vec![
        heading(ui, "Version", false),
        ui.text("0.4.2 · from checkout ~/code/daily-tracker"),
        ui.split(ui.muted("3 new commits on main"), ui.button("Check now", Press::Neutral)),
        ui.buttons([
            ui.disabled("Update", Press::Primary),
            ui.button("View log", Press::Neutral),
            ui.button("Reload from checkout", Press::Neutral),
        ]),
        Callout::warning()
            .title("Uncommitted changes")
            .description("Update is off until the tree is clean.")
            .build(&ui.k),
    ]
}

/// The window as `dt` would fill it for a made-up vault.
fn sample(ui: &Ui, frame: u8) -> Settings {
    let schema: Value = serde_json::from_str(SCHEMA).expect("the schema is JSON");
    let device = |id: &str, name: &str, os: &str, seen: &str| json!({"device_id": id, "name": name, "os": os, "last_seen": seen});
    let conflicts = ["Daily/2026/2026-03-06 (Conflicted copy).md", "Notes/2026/2026-03-02 Ideas (Conflicted…).md"];
    let data = Data {
        schema: schema["properties"].clone(),
        choices: json!({"timezone": ["Europe/London", "UTC"], "calendar.holidays": ["none", "GB"]}),
        vault: json!({
            "checkins.enabled": true,
            "timezone": "Europe/London",
            "calendar.holidays": "GB",
            "calendar.extra_holidays": ["2026-03-20"],
            "flows.primary_device": "a",
            "flows.grace_minutes": 45,
            "tags.vocabulary": ["auth", "flaky-tests", "ci", "release", "performance", "oncall"],
        }),
        device: json!({}),
        info: json!({
            "name": "Sample",
            "path": "/home/sample/Notes/Sample",
            "device": {"device_id": "a"},
            "devices": [
                device("a", "Desktop A", "linux", "2026-03-09"),
                device("b", "Laptop B", "macos", "2026-03-06"),
                device("c", "Desktop C", "windows", "2026-03-01"),
            ],
        }),
        status: json!({
            "date": "2026-03-09",
            "next_holiday": {"date": "2026-04-03", "name": "Good Friday"},
            "backup": {"last_success": "2026-03-09T09:02:00", "files": 2},
        }),
        conflicts: conflicts.map(str::to_owned).into(),
        ..Data::default()
    };
    let later = Later {
        holiday_names: [("2026-03-20".to_owned(), "Company day".to_owned())].into(),
        suggestions: [("caching", "4 entries this week"), ("rollback", "2 entries this week")]
            .map(|(tag, count)| (tag.to_owned(), count.to_owned()))
            .into(),
        checked: Some("Checked today 12:00 · up to date".into()),
        previous: Some("0.4.1".into()),
    };
    let mut s = Settings {
        tab: tab(frame),
        mac: ui.mac,
        live: false,
        version: "0.4.2".into(),
        home: "/home/sample".into(),
        later,
        stale: frame == 13,
        ..Settings::default()
    };
    s.load(data);
    s
}

fn tab(frame: u8) -> usize {
    match frame {
        1 => 0,
        2 | 13 => 1,
        3 => 2,
        4 => 3,
        5..=7 => 4,
        8 => 5,
        9 => 6,
        10 => 7,
        _ => 8,
    }
}

pub fn view(state: &State, ui: &mut Ui, frame_number: u8) -> El {
    let rows = match frame_number {
        5..=7 => ai(ui, frame_number),
        8 => agents(state, ui),
        12 => checkout(ui),
        1..=4 | 9..=11 | 13 => {
            let s = sample(ui, frame_number);
            settings::rows(ui, &s)
        }
        _ => unreachable!("no settings frame {frame_number}"),
    };
    let content = frame(ui, tab(frame_number), rows);
    ui.window("Settings — Sample", window::SETTINGS, content)
}
