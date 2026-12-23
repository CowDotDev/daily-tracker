//! The issue panel (ISS), updates (UPD) and first run (RUN).

use daily_tracker_app::issue::{self as app_issue, IssuePanel, Open, Price, View};
use daily_tracker_app::update::{Running, View as UpdateView};
use daily_tracker_theme::{space, window};
use rune::{El, col, row};
use rune_kit::{Collapsible, RadioGroup, RadioItem, glyphs};

use crate::State;
use crate::ui::{Press, Ui};

fn footer_split(ui: &Ui, left: Vec<El>, right: Vec<El>) -> El {
    ui.split(ui.buttons(left), ui.buttons(right))
}

/// What `dt issues show` would say for one frame.
fn found(class: &str) -> Open {
    Open {
        label: "Wrap-up".into(),
        step: "wrapup".into(),
        day: "Mon 9 Mar".into(),
        class: class.into(),
        message: "The summary was missing \"Accomplishments\", even after one repair retry".into(),
        attempts: 2,
        ran_on: "Haiku 5.5".into(),
        cost: 0.0026,
        path: "Daily/2026/2026-03-09.md".into(),
        checks: Some(vec![
            ("\"Accomplishments\" heading present".into(), false),
            ("\"In progress\" heading present".into(), true),
            ("Under the word limit".into(), true),
        ]),
        answer: "## In progress\n- DEMO-142 retry handling …".into(),
        retry: Price { model: "claude-haiku-5.5".into(), label: "Haiku 5.5".into(), usd: Some(0.001) },
        escalate: Some(Price { model: "claude-sonnet-5.5".into(), label: "Sonnet 5.5".into(), usd: Some(0.03) }),
        ..Open::default()
    }
}

pub fn issue(ui: &mut Ui, frame: u8) -> El {
    let mut s = IssuePanel { still: true, mac: ui.mac, ..IssuePanel::default() };
    let title = || "Wrap-up · Mon 9 Mar".to_owned();
    s.view = match frame {
        1 => View::Open(Box::new(found("quality"))),
        2 => {
            s.details_open = true;
            View::Open(Box::new(found("quality")))
        }
        3 => View::Open(Box::new(Open {
            label: "Briefing".into(),
            step: "plan".into(),
            message: "Copilot is signed out, so the briefing wasn't written".into(),
            code: "signed_out".into(),
            ..found("account")
        })),
        4 => View::Open(Box::new(Open {
            label: "Agent Chat Summary".into(),
            step: "chat_summary".into(),
            message: "Couldn't reach Copilot".into(),
            attempts: 7,
            cost: 0.0,
            last_at: Some("19:12".into()),
            ..found("transient")
        })),
        5 => {
            s.progress = Some(0.45);
            View::Retrying { title: title(), class: "quality".into(), model: Some("Sonnet 5.5".into()), reused: true }
        }
        6 => View::Resolved { title: title(), message: "Already resolved on Laptop B.".into(), path: "note".into() },
        7 => View::Confirm(Box::new(found("quality"))),
        8 => View::Dismissed { title: title() },
        _ => unreachable!("no issue frame {frame}"),
    };
    let page = app_issue::body(ui, &s);
    ui.window("Needs attention — Sample", window::ISSUE, page)
}

pub fn update(ui: &mut Ui, frame: u8) -> El {
    let list = "- Snippet language picker\n- Wrap-up retries reuse agent summaries\n- Fix: check-ins after sleep";
    let available = |version: &str, current: &str, notes: &str, upgrades: bool| UpdateView::Available {
        version: version.into(),
        current: current.into(),
        notes: notes.into(),
        upgrades,
    };
    let view = match frame {
        1 => available("0.5.0", "0.4.2", list, false),
        2 => available("0.6.0", "0.5.0", "- Weekly rollup\n- Faster search", true),
        3 => UpdateView::Running(Running {
            version: "0.5.0".into(),
            step: "downloading".into(),
            done: 8_000_000,
            total: 19_000_000,
            cancellable: true,
            ..Running::default()
        }),
        4 => UpdateView::Updated { version: "0.5.0".into(), notes: list.into() },
        5 => UpdateView::Failed {
            title: "Update failed. You're back on 0.4.2.".into(),
            message: "0.5.0 didn't pass its health check: the app and dt couldn't connect.".into(),
        },
        6 => UpdateView::ReadOnly { by: Some("Laptop B".into()), queued: 2 },
        7 => UpdateView::Blocked {
            label: "3 new commits on main".into(),
            reason: "The checkout has uncommitted changes, so nothing was pulled.".into(),
        },
        _ => unreachable!("no update frame {frame}"),
    };
    let page = daily_tracker_app::update::page(ui, &view);
    ui.window(view.title(), window::UPDATE, page)
}

pub fn first_run(s: &State, ui: &mut Ui, frame: u8) -> El {
    let cont = |ui: &Ui| footer_split(ui, vec![], vec![ui.button("Continue", Press::Primary)]);
    let skip = |ui: &Ui, enabled: bool| {
        let next =
            if enabled { ui.button("Continue", Press::Primary) } else { ui.disabled("Continue", Press::Primary) };
        footer_split(ui, vec![ui.button("Skip for now", Press::Ghost)], vec![next])
    };
    let field = |ui: &Ui, label: &str, control: El| {
        row().gap(space::MD).center_y().child(col().w(64.0).child(ui.text(label))).child(control)
    };
    let step = |ui: &Ui, text: &str| ui.caption(text);
    let done = |ui: &Ui, title: &str, lines: &[&str]| {
        (ui.ok(title), col().w_full().gap(space::SM).children(lines.iter().map(|l| ui.text(*l))))
    };
    let check_footer = |ui: &Ui| {
        footer_split(ui, vec![ui.button("Run again", Press::Neutral)], vec![ui.button("Done", Press::Primary)])
    };
    let status = |ui: &Ui, mark: El, label: &str, message: &str, action: El| {
        ui.split(
            row()
                .gap(space::MD)
                .center_y()
                .child(mark)
                .child(col().w(36.0).child(ui.strong(label)))
                .child(ui.text(message)),
            action,
        )
    };

    let mut title = "Welcome — daily-tracker";
    let (head, body, foot): (El, El, El) = match frame {
        1 => (
            step(ui, "Step 1 of 3 · Vault"),
            col()
                .w_full()
                .gap(space::MD)
                .child(ui.text("daily-tracker writes Markdown into one Obsidian vault."))
                .child(field(
                    ui,
                    "Folder",
                    row()
                        .gap(space::SM)
                        .child(ui.input("Folder", "~/Notes/Sample", "", 360.0, false))
                        .child(ui.button("Choose…", Press::Neutral)),
                ))
                .child(field(ui, "Name", ui.input("Name", "Sample", "", 360.0, false)))
                .child(field(
                    ui,
                    "Preset",
                    RadioGroup::new()
                        .item(RadioItem::new("Work: weekday check-ins, holidays, flows on", true))
                        .item(RadioItem::new("Personal: check-ins off, flows on", false))
                        .build(&ui.k)
                        .label("Preset"),
                )),
            cont(ui),
        ),
        2 => {
            let (head, body) = done(
                ui,
                "Vault created",
                &[
                    "Added daily-tracker/ and the note folders.",
                    "Pointed Obsidian's Daily notes at Daily/.",
                    "This device runs the scheduled flows.",
                ],
            );
            (head, body, cont(ui))
        }
        3 => {
            let (head, body) = done(
                ui,
                "Joined the vault \"Sample\"",
                &[
                    "Registered this device as Desktop A.",
                    "No shared files were changed.",
                    "Scheduled flows run on Laptop B.",
                ],
            );
            (head, body, cont(ui))
        }
        4 => (
            step(ui, "Step 2 of 3 · GitHub Copilot"),
            col()
                .w_full()
                .gap(space::MD)
                .child(ui.fail("Copilot CLI isn't installed."))
                .child(ui.text("It writes briefings and wrap-ups. Capture works without it."))
                .child(ui.text("Install it, run copilot, then type /login."))
                .child(ui.split(
                    ui.button("Copy install command", Press::Neutral),
                    ui.button("Check again", Press::Neutral),
                )),
            skip(ui, false),
        ),
        // macOS has no compositor to configure: it records the shortcut in the app.
        5 if ui.mac => (
            step(ui, "Step 3 of 3 · Hotkey"),
            col()
                .w_full()
                .gap(space::MD)
                .child(ui.text("Press these keys anywhere to capture. Click the field to change them."))
                .child(crate::settings::hotkey_field(s, ui))
                .child(ui.busy("Waiting for the key… press it to check.")),
            skip(ui, true),
        ),
        5 => {
            let code = col()
                .w_full()
                .padding(space::MD)
                .radius(ui.k.radius.md)
                .fill(ui.k.c.layer_01)
                .child(ui.mono("bind = CTRL ALT, N, global, <app id>:capture"));
            (
                step(ui, "Step 3 of 3 · Hotkey"),
                col()
                    .w_full()
                    .gap(space::MD)
                    .child(
                        ui.text(
                            "On Wayland your compositor assigns global keys. Add this line to your Hyprland config:",
                        ),
                    )
                    .child(code)
                    .child(row().w_full().justify_end().child(ui.button("Copy", Press::Neutral)))
                    .child(ui.busy("Waiting for the key… press it to check.")),
                skip(ui, true),
            )
        }
        6 => {
            title = "Checks — daily-tracker";
            (
                ui.title("Everything is ready"),
                col().w_full().gap(space::MD).children(
                    [
                        "Python, uv, rg, git",
                        "Copilot signed in, Haiku 5.5 answered",
                        "Vault \"Sample\", schema 1",
                        "App running, dt reachable",
                        "Tray, hotkey and overlay supported",
                        "Fallback scheduler installed",
                        "Agents: Claude Code, Codex, Copilot",
                        "No conflict copies",
                    ]
                    .map(|line| ui.ok(line)),
                ),
                check_footer(ui),
            )
        }
        7 => {
            title = "Checks — daily-tracker";
            let mark = |ui: &Ui, icon, color| ui.icon(icon, color);
            let c = &ui.k.c;
            let (bad, warn, good) = (c.danger.fg, c.warning.fg, c.success.fg);
            (
                ui.title("1 problem, 1 warning"),
                col()
                    .w_full()
                    .gap(space::MD)
                    .child(status(
                        ui,
                        mark(ui, &glyphs::CIRCLE_X, bad),
                        "fail",
                        "Copilot is signed out",
                        ui.button("Fix…", Press::Neutral),
                    ))
                    .child(status(
                        ui,
                        mark(ui, &glyphs::WARNING, warn),
                        "warn",
                        "No system tray; the app runs as a window",
                        ui.button("Why", Press::Neutral),
                    ))
                    .child(status(ui, mark(ui, &glyphs::CIRCLE_CHECK, good), "ok", "Python, uv, rg, git", rune::el()))
                    .child(status(
                        ui,
                        mark(ui, &glyphs::CIRCLE_CHECK, good),
                        "ok",
                        "Vault \"Sample\", schema 1",
                        rune::el(),
                    ))
                    .child(Collapsible::new("5 more ok", false).arrow_start().arrow_always().build(&ui.k)),
                check_footer(ui),
            )
        }
        _ => unreachable!("no first-run frame {frame}"),
    };
    let page = ui.page(Some(head), body, Some(foot));
    ui.window(title, window::FIRST_RUN, page)
}
