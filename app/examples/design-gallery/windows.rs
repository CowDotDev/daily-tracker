//! The issue panel (ISS), updates (UPD) and first run (RUN).

use daily_tracker_theme::{space, window};
use rune::{El, col, row};
use rune_kit::{Badge, BadgeVariant, Callout, Collapsible, Markdown, Progress, RadioGroup, RadioItem, Toast, glyphs};

use crate::State;
use crate::ui::{Press, Ui};

fn footer_split(ui: &Ui, left: Vec<El>, right: Vec<El>) -> El {
    ui.split(ui.buttons(left), ui.buttons(right))
}

fn attempts(ui: &Ui, rows: &[(&str, &str)]) -> El {
    col().gap(space::XS).children(
        rows.iter().map(|(label, value)| {
            row().gap(space::MD).child(col().w(80.0).child(ui.muted(*label))).child(ui.text(*value))
        }),
    )
}

pub fn issue(ui: &mut Ui, frame: u8) -> El {
    let badge = |ui: &Ui, class: &str| {
        let variant = if class == "Account" { BadgeVariant::Danger } else { BadgeVariant::Warning };
        Badge::new(class).variant(variant).build(&ui.k)
    };
    let header = |ui: &Ui, title: &str, class: Option<&str>| {
        let right = class.map_or_else(rune::el, |class| badge(ui, class));
        ui.split(ui.title(title), right)
    };
    let details = |ui: &Ui, open: bool| {
        Collapsible::new(if open { "Hide details" } else { "Show details" }, open)
            .arrow_start()
            .arrow_always()
            .build(&ui.k)
    };
    let escalate = |ui: &Ui| {
        col()
            .w_full()
            .gap(space::SM)
            .child(ui.caption("Sonnet 5.5 costs about $0.03 a retry, Haiku 5.5 $0.001."))
            .child(ui.split(ui.button("Retry with Sonnet 5.5", Press::Neutral), ui.focused("Retry", Press::Primary)))
    };

    let (head, body, foot): (Option<El>, El, Option<El>) = match frame {
        1 => (
            Some(header(ui, "Wrap-up · Mon 9 Mar", Some("Quality"))),
            col()
                .w_full()
                .gap(space::MD)
                .child(ui.text(
                    "The summary was missing \"Accomplishments\", even after one repair retry. Your entries are saved.",
                ))
                .child(attempts(ui, &[("Attempts", "2 (Haiku 5.5)"), ("So far", "$0.0026")]))
                .child(details(ui, false))
                .child(ui.divider())
                .child(escalate(ui))
                .child(row().child(ui.button("Always use Sonnet for wrap-up…", Press::Ghost))),
            Some(footer_split(
                ui,
                vec![ui.button("Dismiss", Press::Ghost)],
                vec![ui.button("Open note", Press::Neutral)],
            )),
        ),
        2 => {
            let answer = col()
                .w_full()
                .padding(space::SM)
                .radius(ui.k.radius.md)
                .fill(ui.k.c.layer_01)
                .child(ui.mono("## In progress\n- DEMO-142 retry handling …"));
            (
                Some(header(ui, "Wrap-up · Mon 9 Mar", Some("Quality"))),
                col()
                    .w_full()
                    .gap(space::SM)
                    .child(details(ui, true))
                    .child(ui.strong("Failed checks"))
                    .child(ui.fail("\"Accomplishments\" heading present"))
                    .child(ui.ok("\"In progress\" heading present"))
                    .child(ui.ok("Under the word limit"))
                    .child(ui.strong("Start of the answer"))
                    .child(answer)
                    .child(ui.caption("These stay on this device.")),
                Some(escalate(ui)),
            )
        }
        3 => {
            let step = |ui: &Ui, n: &str, text: &str, extra: El| {
                ui.split(row().gap(space::SM).child(ui.muted(n)).child(ui.text(text)), extra)
            };
            (
                Some(header(ui, "Morning plan · Mon 9 Mar", Some("Account"))),
                col()
                    .w_full()
                    .gap(space::MD)
                    .child(ui.text("Copilot is signed out, so the briefing wasn't written. Capture still works."))
                    .child(step(ui, "1.", "Open a terminal and run copilot", ui.button("Copy", Press::Neutral)))
                    .child(step(ui, "2.", "Type /login and follow the steps.", rune::el()))
                    .child(step(ui, "3.", "Come back and retry.", rune::el())),
                Some(footer_split(
                    ui,
                    vec![ui.button("Dismiss", Press::Ghost)],
                    vec![ui.button("Open sign-in help", Press::Neutral), ui.focused("Retry", Press::Primary)],
                )),
            )
        }
        4 => (
            Some(header(ui, "Agent Chat Summary · Mon 9 Mar", Some("Temporary"))),
            col()
                .w_full()
                .gap(space::MD)
                .child(ui.text("Couldn't reach Copilot for 2 hours, so retrying stopped."))
                .child(attempts(ui, &[("Attempts", "7, last at 19:12"), ("So far", "$0.00")]))
                .child(details(ui, false)),
            Some(footer_split(
                ui,
                vec![ui.button("Dismiss", Press::Ghost)],
                vec![ui.button("Open note", Press::Neutral), ui.focused("Retry", Press::Primary)],
            )),
        ),
        5 => (
            Some(header(ui, "Wrap-up · Mon 9 Mar", Some("Quality"))),
            col()
                .w_full()
                .gap(space::MD)
                .child(ui.busy("Retrying with Sonnet 5.5…"))
                .child(Progress::new(Some(0.45)).color(ui.k.c.bg_accent).build(&ui.k))
                .child(ui.muted("Agent sessions are reused, so they aren't paid for again.")),
            Some(ui.split(ui.caption("You can close this; it carries on."), ui.button("Close", Press::Neutral))),
        ),
        6 => (
            Some(header(ui, "Wrap-up · Mon 9 Mar", None)),
            col()
                .w_full()
                .gap(space::SM)
                .child(ui.ok("Already resolved on Laptop B."))
                .child(ui.muted("Nothing was run and nothing was spent.")),
            Some(footer_split(
                ui,
                vec![],
                vec![ui.button("Open note", Press::Neutral), ui.button("Close", Press::Primary)],
            )),
        ),
        7 => (
            None,
            col().w_full().gap(space::MD).child(ui.title("Use Sonnet 5.5 for every wrap-up?")).child(
                ui.text("About $0.03 a day instead of $0.001, on every device. You can undo this in Settings › AI."),
            ),
            Some(footer_split(
                ui,
                vec![],
                vec![ui.focused("Cancel", Press::Neutral), ui.button("Use Sonnet 5.5", Press::Primary)],
            )),
        ),
        // ISS-08: what is left after Dismiss.
        8 => (
            Some(header(ui, "Wrap-up · Mon 9 Mar", None)),
            col()
                .w_full()
                .gap(space::MD)
                .child(Toast::new("dismissed", "Dismissed. The section is yours to write.").build(&ui.k)),
            None,
        ),
        _ => unreachable!("no issue frame {frame}"),
    };
    let page = ui.page(head, body, foot);
    ui.window("Needs attention — Sample", window::ISSUE, page)
}

fn notes(ui: &Ui, items: &str) -> El {
    col().w_full().gap(space::SM).child(ui.strong("What's new")).child(Markdown::new(items.to_owned()).build(&ui.k))
}

pub fn update(ui: &mut Ui, frame: u8) -> El {
    let actions = |ui: &Ui| {
        footer_split(
            ui,
            vec![ui.button("Skip this version", Press::Ghost), ui.button("Tomorrow", Press::Neutral)],
            vec![ui.button("Update now", Press::Primary)],
        )
    };
    let failed = |ui: &Ui| {
        footer_split(
            ui,
            vec![ui.button("View log", Press::Ghost)],
            vec![ui.button("Close", Press::Neutral), ui.button("Try again", Press::Primary)],
        )
    };
    let available = |ui: &Ui, version: &str, current: &str| {
        ui.split(ui.title(format!("Version {version} is available")), ui.caption(format!("you have {current}")))
    };
    let list = "- Snippet language picker\n- Wrap-up retries reuse agent summaries\n- Fix: check-ins after sleep";

    let mut title = "Update — daily-tracker";
    let (head, body, foot): (El, El, El) = match frame {
        1 => (available(ui, "0.5.0", "0.4.2"), notes(ui, list), actions(ui)),
        2 => (
            available(ui, "0.6.0", "0.5.0"),
            col()
                .w_full()
                .gap(space::MD)
                .child(
                    Callout::warning()
                        .title("This update upgrades your vault format.")
                        .description(
                            "Other devices using this vault will need to update too. You can't roll back past it.",
                        )
                        .build(&ui.k),
                )
                .child(notes(ui, "- Weekly rollup\n- Faster search")),
            actions(ui),
        ),
        3 => (
            ui.title("Updating to 0.5.0"),
            col()
                .w_full()
                .gap(space::MD)
                .child(ui.ok("Waited for a safe moment"))
                .child(ui.busy("Downloading · 8 of 19 MB"))
                .child(Progress::new(Some(8.0 / 19.0)).color(ui.k.c.bg_accent).build(&ui.k))
                .child(ui.pending("Checking"))
                .child(ui.pending("Installing"))
                .child(ui.pending("Restarting")),
            footer_split(ui, vec![], vec![ui.button("Cancel", Press::Neutral)]),
        ),
        4 => (
            ui.ok("Updated to 0.5.0"),
            notes(ui, list),
            footer_split(ui, vec![], vec![ui.button("Close", Press::Primary)]),
        ),
        5 => (
            ui.warn("Update failed. You're back on 0.4.2."),
            col()
                .w_full()
                .gap(space::SM)
                .child(ui.text("0.5.0 didn't pass its health check: the app and dt couldn't connect."))
                .child(ui.text("Your notes and settings weren't changed.")),
            failed(ui),
        ),
        6 => {
            title = "Update required — daily-tracker";
            (
                ui.title("Your vault was upgraded by Laptop B."),
                col()
                    .w_full()
                    .gap(space::SM)
                    .child(ui.text("This device is read-only until it updates."))
                    .child(ui.muted("2 captured entries are queued and will be written after.")),
                footer_split(ui, vec![ui.button("Later", Press::Ghost)], vec![ui.button("Update now", Press::Primary)]),
            )
        }
        7 => (
            ui.title("3 new commits on main"),
            Callout::warning()
                .title("The checkout has uncommitted changes, so nothing was pulled.")
                .description("Commit or set them aside, then try again.")
                .build(&ui.k),
            failed(ui),
        ),
        _ => unreachable!("no update frame {frame}"),
    };
    let page = ui.page(Some(head), body, Some(foot));
    ui.window(title, window::UPDATE, page)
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
