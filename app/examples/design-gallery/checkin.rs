//! The check-in overlay (CHK).

use daily_tracker_theme::{space, window};
use rune::{El, col, row};
use rune_kit::{Callout, ProgressCircle, Toast};

use crate::ui::{Press, Ui};

const WIDTH: f32 = window::CHECK_IN_WIDTH;

/// The auto-dismiss countdown: a ring with the seconds beside it.
fn countdown(ui: &Ui, seconds: u32) -> El {
    let k = &ui.k;
    let color = if seconds < 10 { k.c.warning.icon } else { k.c.bg_accent };
    row()
        .gap(space::XS)
        .center_y()
        .child(
            ProgressCircle::new(seconds as f32 / 120.0)
                .size(16.0)
                .color(color)
                .label(format!("{seconds} seconds left"))
                .build(k),
        )
        .child(ui.caption(seconds.to_string()))
}

fn entry(ui: &Ui, value: &str, focused: bool) -> El {
    ui.input("Entry", value, "Type here…", Ui::inner(WIDTH), focused)
}

fn skip_save(ui: &Ui) -> El {
    ui.buttons([ui.button("Skip", Press::Ghost), ui.button("Save", Press::Primary)])
}

fn open_footer(ui: &Ui) -> El {
    ui.split(ui.caption(format!("{} to type", ui.hotkey())), skip_save(ui))
}

fn card(ui: &Ui, title: &str, right: El, body: El, footer: El) -> El {
    ui.panel(WIDTH, Some(ui.split(ui.caption(title), right)), body, Some(footer))
}

/// A focused card shows an accent edge: it has the keys.
fn with_keys(ui: &Ui, card: El) -> El {
    card.border(1.0, ui.k.c.border_focus)
}

pub fn view(ui: &mut Ui, frame: u8) -> El {
    let none = || rune::el();
    let check = "Check-in · Sample";
    let plan = "Plan · Mon 9 Mar";
    let wrap = "Wrap-up · Mon 9 Mar";
    let question = "What have you been working on?";
    let shot = match frame {
        1 => card(
            ui,
            check,
            countdown(ui, 118),
            col().w_full().gap(space::SM).child(ui.text(question)).child(entry(ui, "", false)),
            open_footer(ui),
        ),
        2 => with_keys(
            ui,
            card(
                ui,
                check,
                ui.caption("paused"),
                col().w_full().gap(space::SM).child(ui.text(question)).child(entry(ui, "Reviewing PR #412", true)),
                ui.split(ui.caption(format!("{} save · Esc skip", ui.keys("Enter"))), skip_save(ui)),
            ),
        ),
        3 => card(
            ui,
            check,
            countdown(ui, 9),
            col().w_full().gap(space::SM).child(ui.text(question)).child(entry(ui, "", false)),
            ui.split(ui.caption("Closes in 9 s"), skip_save(ui)),
        ),
        4 => Toast::new("saved", "Saved to Log · 15:02").build(&ui.k),
        5 => card(
            ui,
            plan,
            countdown(ui, 112),
            col()
                .w_full()
                .gap(space::SM)
                .child(ui.text("What's the plan today?"))
                .child(entry(ui, "Finish DEMO-142; review PR #412", true))
                .child(ui.caption("Separate items with ; to make them todos.")),
            ui.split(ui.busy("Writing your briefing…"), skip_save(ui)),
        ),
        6 => {
            let standup = |label: &str, value: &str| {
                row().gap(space::MD).child(col().w(72.0).child(ui.caption(label))).child(ui.text(value))
            };
            card(
                ui,
                plan,
                countdown(ui, 87),
                col()
                    .w_full()
                    .gap(space::SM)
                    .child(ui.split(ui.ok("Briefing and standup are ready"), ui.button("Open", Press::Neutral)))
                    .child(ui.divider())
                    .child(standup("Yesterday", "Retry wrapper merged"))
                    .child(standup("Today", "DEMO-142, release notes"))
                    .child(standup("Blockers", "none"))
                    .child(ui.divider())
                    .child(ui.text("What's the plan today?"))
                    .child(entry(ui, "", false)),
                open_footer(ui),
            )
        }
        7 => {
            let overflow = row()
                .gap(space::SM)
                .center_y()
                .child(ui.button("⋯", Press::Ghost).label("More options"))
                .child(countdown(ui, 120));
            card(
                ui,
                wrap,
                overflow,
                col().w_full().gap(space::SM).child(ui.text("Anything else from today?")).child(entry(ui, "", false)),
                ui.split(ui.button("Skip", Press::Ghost), ui.button("Save and wrap up", Press::Primary)),
            )
        }
        8 => card(
            ui,
            wrap,
            none(),
            col()
                .w_full()
                .gap(space::SM)
                .child(ui.ok("Agent sessions summarised (4)"))
                .child(ui.busy("Writing the wrap-up…"))
                .child(ui.pending("Cost")),
            ui.split(ui.caption("You can close this; it carries on."), ui.button("Close", Press::Neutral)),
        ),
        9 => card(
            ui,
            wrap,
            none(),
            col()
                .w_full()
                .gap(space::SM)
                .child(ui.ok("Wrap-up saved"))
                .child(ui.muted("4 sessions · 7 entries · $0.0026")),
            ui.split(none(), ui.buttons([ui.button("Close", Press::Neutral), ui.button("Open note", Press::Primary)])),
        ),
        10 => card(
            ui,
            wrap,
            none(),
            Callout::warning()
                .title("Wrap-up needs attention")
                .description("Summary was missing \"Accomplishments\". Your entries are saved.")
                .build(&ui.k),
            ui.split(none(), ui.buttons([ui.button("Close", Press::Neutral), ui.button("Show", Press::Primary)])),
        ),
        _ => unreachable!("no check-in frame {frame}"),
    };
    ui.shot(shot)
}
