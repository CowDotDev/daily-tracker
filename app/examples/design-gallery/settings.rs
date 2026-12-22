//! Settings (SET). Fields follow `settings/schema.json`; status blocks are per tab.

use std::borrow::Cow;

use daily_tracker_theme::{space, window};
use rune::{El, col, el, row};
use rune_kit::{
    Badge, BadgeVariant, Callout, Cell, Checkbox, Keybind, RadioGroup, RadioItem, SegmentedControl, Select,
    SelectAppearance, ShortcutRecorder, Sidebar, SidebarRow, Table, TableColumn,
};

use crate::State;
use crate::ui::{Press, Ui};

const TABS: [&str; 9] =
    ["General", "Check-ins", "Calendar", "Flows", "AI", "Agents", "Tags", "Backup & Sync", "Updates"];
const LABEL: f32 = 176.0;
/// The width of `rune-kit`'s select in its field look.
const SELECT: f32 = 280.0;

const AGENTS: [(&str, &str, &str, Option<bool>); 6] = [
    ("Claude Code", "today 13:40", "default", Some(true)),
    ("Codex", "Fri 6 Mar", "default", Some(true)),
    ("Copilot", "today 11:05", "default", Some(true)),
    ("OpenCode", "today 09:12", "~/oc-data", Some(false)),
    ("Gemini CLI", "not found", "", None),
    ("Antigravity", "not found", "", None),
];

fn heading(ui: &Ui, title: &str, synced: bool) -> El {
    let badge = if synced {
        Badge::new("synced").variant(BadgeVariant::Neutral)
    } else {
        Badge::new("this device").variant(BadgeVariant::Subtle)
    };
    ui.split(ui.strong(title), badge.build(&ui.k))
}

fn field(ui: &Ui, label: &str, control: El) -> El {
    row().gap(space::MD).center_y().min_h(28.0).child(col().w(LABEL).child(ui.text(label))).child(control)
}

fn note(ui: &Ui, text: &str) -> El {
    row().w_full().child(el().w(LABEL + space::MD)).child(ui.caption(text))
}

fn select(ui: &mut Ui, key: &str, label: &str, value: &str) -> El {
    let control = Select::new(key.to_owned(), &[value])
        .current(Some(value))
        .appearance(SelectAppearance::Field)
        .build(&ui.k, &mut ui.layer)
        .label(label.to_owned());
    col().w(SELECT).child(control)
}

fn group(ui: &Ui, rows: impl IntoIterator<Item = El>) -> El {
    let _ = ui;
    col().w_full().gap(space::SM).children(rows)
}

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

fn general(s: &State, ui: &mut Ui) -> Vec<El> {
    let hotkey = hotkey_field(s, ui);
    let meetings = select(ui, "meetings", "Meetings open in", "This app");
    vec![
        heading(ui, "Vault", true),
        group(ui, [field(ui, "Name", ui.text("Sample")), field(ui, "Path", ui.mono("~/Notes/Sample"))]),
        ui.divider(),
        heading(ui, "App", false),
        group(
            ui,
            [
                field(
                    ui,
                    "Appearance",
                    SegmentedControl::new(&["Auto", "Light", "Dark"], Some(0)).label("Appearance").build(&ui.k),
                ),
                note(ui, "Follows your system. Changes at once."),
                field(ui, "Hotkey", hotkey),
                note(ui, "Click the field, then press the new keys."),
                field(ui, "Launch at login", ui.switch("Launch at login", true)),
                field(ui, "Notifications", ui.switch("Notifications", true)),
                field(ui, "Meetings open in", meetings),
            ],
        ),
    ]
}

fn check_ins(ui: &mut Ui) -> Vec<El> {
    let every = select(ui, "every", "Every", "60 min");
    let days = row().gap(space::MD).children(
        ["Mo", "Tu", "We", "Th", "Fr", "Sa", "Su"]
            .iter()
            .enumerate()
            .map(|(i, day)| Checkbox::new(i < 5).label(*day).build(&ui.k)),
    );
    let time = |ui: &Ui, label: &str, value: &str| ui.input(label, value, "", 72.0, false);
    let timed = |ui: &Ui, label: &str, at: &str| {
        row().gap(space::SM).center_y().child(ui.switch(label, true)).child(ui.muted("at")).child(time(ui, label, at))
    };
    let after = |ui: &Ui, lead: El, tail: &str| row().gap(space::SM).center_y().child(lead).child(ui.muted(tail));
    vec![
        heading(ui, "Schedule", true),
        group(
            ui,
            [
                field(ui, "Check-ins", after(ui, ui.switch("Check-ins", true), "On")),
                field(ui, "Days", days),
                field(
                    ui,
                    "Hours",
                    row()
                        .gap(space::SM)
                        .center_y()
                        .child(time(ui, "From", "09:00"))
                        .child(ui.muted("to"))
                        .child(time(ui, "To", "17:00")),
                ),
                field(ui, "Every", every),
                field(ui, "Plan prompt", timed(ui, "Plan prompt", "09:00")),
                field(ui, "Wrap-up prompt", timed(ui, "Wrap-up prompt", "17:00")),
                field(ui, "Skip if logged", after(ui, time(ui, "Skip if logged", "30"), "min ago or less")),
                field(ui, "Stop after wrap-up", ui.switch("Stop after wrap-up", true)),
                field(ui, "Close prompt after", after(ui, time(ui, "Close prompt after", "120"), "s")),
            ],
        ),
        ui.divider(),
        heading(ui, "On this device", false),
        group(
            ui,
            [
                field(ui, "Check-ins here", ui.switch("Check-ins here", true)),
                field(ui, "Skip when idle", after(ui, ui.switch("Skip when idle", true), "more than 10 min")),
                field(
                    ui,
                    "Pause",
                    ui.buttons([ui.button("1 hour", Press::Neutral), ui.button("Today", Press::Neutral)]),
                ),
            ],
        ),
    ]
}

fn calendar(ui: &mut Ui) -> Vec<El> {
    let zone = select(ui, "zone", "Time zone", "Europe/London");
    let country = select(ui, "holidays", "Holidays", "GB");
    let extra = ui.split(
        row().gap(space::LG).child(ui.mono("2026-03-20")).child(ui.text("Company day")),
        ui.button("×", Press::Ghost).label("Remove 2026-03-20"),
    );
    vec![
        heading(ui, "Calendar", true),
        group(
            ui,
            [
                field(ui, "Time zone", zone),
                field(ui, "Holidays", row().gap(space::SM).center_y().child(country).child(ui.muted("or none"))),
                field(
                    ui,
                    "Saturday holidays",
                    row()
                        .gap(space::SM)
                        .center_y()
                        .child(ui.switch("Observe Saturday holidays on Friday", false))
                        .child(ui.muted("Observe on Friday")),
                ),
            ],
        ),
        ui.strong("Extra holidays"),
        extra,
        row().child(ui.button("Add date", Press::Neutral)),
        ui.strong("Work anyway"),
        ui.muted("None."),
        row().child(ui.button("Add date", Press::Neutral)),
        ui.caption("Next holiday: Fri 3 Apr (Good Friday)"),
    ]
}

fn flows(ui: &mut Ui) -> Vec<El> {
    let runs = select(ui, "primary", "Run first on", "Desktop A (this device)");
    let device = |ui: &Ui, name: &str, os: &str, seen: &str| {
        row()
            .gap(space::MD)
            .child(col().w(120.0).child(ui.text(name)))
            .child(col().w(90.0).child(ui.muted(os)))
            .child(ui.muted(seen))
    };
    vec![
        heading(ui, "Automatic flows", true),
        group(
            ui,
            [
                field(ui, "Morning plan", ui.switch("Morning plan", true)),
                field(ui, "Wrap-up", ui.switch("Wrap-up", true)),
                field(ui, "Weekly rollup", ui.switch("Weekly rollup", true)),
            ],
        ),
        group(
            ui,
            [
                field(ui, "Run first on", runs),
                field(
                    ui,
                    "Others take over after",
                    row()
                        .gap(space::SM)
                        .center_y()
                        .child(ui.input("Minutes", "45", "", 72.0, false))
                        .child(ui.muted("minutes")),
                ),
            ],
        ),
        ui.divider(),
        ui.strong("Devices"),
        group(
            ui,
            [
                device(ui, "Desktop A", "linux", "seen today"),
                device(ui, "Laptop B", "macos", "seen Fri 6 Mar"),
                device(ui, "Desktop C", "windows", "seen Sun 1 Mar"),
            ],
        ),
    ]
}

fn ai(ui: &mut Ui, frame: u8) -> Vec<El> {
    let mut out = vec![heading(ui, "GitHub Copilot", false)];
    let test = |ui: &Ui, label: &str| row().w_full().justify_end().child(ui.button(label, Press::Neutral));
    match frame {
        6 => {
            out.push(group(
                ui,
                [ui.ok("Installed · 1.0.129"), ui.fail("Signed out"), ui.pending("Haiku 5.5 · not checked")],
            ));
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
            out.push(group(
                ui,
                [
                    ui.ok("Installed · 1.0.129"),
                    ui.ok("Signed in"),
                    ui.fail("Haiku 5.5 isn't available on this account"),
                ],
            ));
            out.push(ui.text("Check your Copilot plan and AI credits, then test again."));
            out.push(test(ui, "Test again"));
            out.push(ui.muted("Briefings and wrap-ups wait. Nothing else is affected."));
        }
        _ => {
            out.push(group(
                ui,
                [
                    ui.ok("Installed · 1.0.129"),
                    ui.ok("Signed in"),
                    ui.split(ui.ok("Haiku 5.5 available"), ui.button("Test", Press::Neutral)),
                ],
            ));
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

fn tags(ui: &mut Ui) -> Vec<El> {
    let chip = |ui: &Ui, tag: &str| {
        row()
            .gap(space::XS)
            .center_y()
            .px(space::SM)
            .py(space::XXS)
            .radius(ui.k.radius.md)
            .fill(ui.k.c.layer_02)
            .child(ui.text(tag))
            .child(ui.caption("×"))
    };
    let suggestion = |ui: &Ui, tag: &str, count: &str| {
        ui.split(
            row().gap(space::MD).child(col().w(100.0).child(ui.text(tag))).child(ui.muted(count)),
            ui.buttons([ui.button("Accept", Press::Neutral), ui.button("Alias…", Press::Ghost)]),
        )
    };
    vec![
        heading(ui, "Vocabulary", true),
        row()
            .w_full()
            .flex_wrap()
            .gap(space::SM)
            .children(["auth", "flaky-tests", "ci", "release", "performance", "oncall"].map(|t| chip(ui, t))),
        ui.input("Add tag", "", "Add tag", 280.0, false),
        ui.divider(),
        ui.strong("Suggested"),
        suggestion(ui, "caching", "4 entries this week"),
        suggestion(ui, "rollback", "2 entries this week"),
        ui.muted("Suggestions are never added until you accept them."),
        row().child(ui.button("Rebuild tag indexes", Press::Neutral)),
    ]
}

fn backup(ui: &mut Ui) -> Vec<El> {
    let mode = select(ui, "backup", "Mode", "Local git");
    let copy = |ui: &Ui, path: &str| ui.split(ui.mono(path), ui.button("Open", Press::Neutral));
    vec![
        heading(ui, "Backup", false),
        field(ui, "Mode", mode),
        ui.split(ui.muted("Last backup today 09:02 · 2 files"), ui.button("Back up now", Press::Neutral)),
        ui.divider(),
        ui.warn("2 conflict copies"),
        copy(ui, "Daily/2026/2026-03-06 (Conflicted copy).md"),
        copy(ui, "Notes/2026/2026-03-02 Ideas (Conflicted…).md"),
        ui.muted("Merge them in Obsidian, then delete the copy. daily-tracker never merges or deletes them."),
    ]
}

fn updates(ui: &mut Ui, checkout: bool) -> Vec<El> {
    let mut out = vec![heading(ui, "Version", false)];
    if checkout {
        out.push(ui.text("0.4.2 · from checkout ~/code/daily-tracker"));
        out.push(ui.split(ui.muted("3 new commits on main"), ui.button("Check now", Press::Neutral)));
        out.push(ui.buttons([
            ui.disabled("Update", Press::Primary),
            ui.button("View log", Press::Neutral),
            ui.button("Reload from checkout", Press::Neutral),
        ]));
        out.push(
            Callout::warning()
                .title("Uncommitted changes")
                .description("Update is off until the tree is clean.")
                .build(&ui.k),
        );
    } else {
        out.push(ui.text("0.4.2 · from releases"));
        out.push(ui.split(ui.muted("Checked today 12:00 · up to date"), ui.button("Check now", Press::Neutral)));
        out.push(field(
            ui,
            "Channel",
            SegmentedControl::new(&["Stable", "Edge"], Some(0)).label("Channel").width(Some(180.0)).build(&ui.k),
        ));
        out.push(field(
            ui,
            "Updates",
            RadioGroup::new()
                .item(RadioItem::new("Tell me", true))
                .item(RadioItem::new("Install automatically", false))
                .build(&ui.k)
                .label("Updates"),
        ));
        out.push(ui.divider());
        out.push(ui.split(ui.muted("Previous version 0.4.1"), ui.button("Roll back to 0.4.1", Press::Neutral)));
    }
    out
}

pub fn view(s: &State, ui: &mut Ui, frame: u8) -> El {
    let tab = match frame {
        1 => 0,
        2 | 13 => 1,
        3 => 2,
        4 => 3,
        5..=7 => 4,
        8 => 5,
        9 => 6,
        10 => 7,
        _ => 8,
    };
    let rows = match frame {
        1 => general(s, ui),
        2 => check_ins(ui),
        3 => calendar(ui),
        4 => flows(ui),
        5..=7 => ai(ui, frame),
        8 => agents(s, ui),
        9 => tags(ui),
        10 => backup(ui),
        11 => updates(ui, false),
        12 => updates(ui, true),
        13 => {
            let mut rows = vec![
                Callout::warning()
                    .title("Settings changed on another device and were reloaded.")
                    .description("Your last change was not applied.")
                    .action(ui.button("Apply again", Press::Neutral))
                    .build(&ui.k),
            ];
            rows.extend(check_ins(ui));
            rows
        }
        _ => unreachable!("no settings frame {frame}"),
    };

    let mut sidebar = Sidebar::new();
    for (i, name) in TABS.iter().enumerate() {
        sidebar = sidebar.child(SidebarRow::new(*name).selected(i == tab).build(&ui.k));
    }
    let content = row()
        .w_full()
        .h_full()
        .items_start()
        .child(
            col().w(window::SETTINGS_SIDEBAR).h_full().pt(space::XS).fill(ui.k.c.layer_01).child(sidebar.build(&ui.k)),
        )
        .child(el().w(1.0).h_full().fill(ui.k.c.border_base))
        .child(col().grow(1.0).h_full().padding(space::LG).gap(space::MD).clip_rounded(0.0).children(rows));
    ui.window("Settings — Sample", window::SETTINGS, content)
}
