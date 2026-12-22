//! The check-in overlay (CHK). The frames of what is built are the app's own card; the
//! flow states of later phases are drawn here.

use daily_tracker_app::checkin::{Briefing, CheckIn, Question, card as app_card};
use daily_tracker_theme::{space, window};
use rune::{El, TextEdit, col};
use rune_kit::Callout;

use crate::ui::{Press, Ui};

const WIDTH: f32 = window::CHECK_IN_WIDTH;

fn card(ui: &Ui, title: &str, right: El, body: El, footer: El) -> El {
    ui.panel(WIDTH, Some(ui.split(ui.caption(title), right)), body, Some(footer))
}

/// What the app's state would be for one frame.
fn fixture(ui: &Ui, frame: u8) -> CheckIn {
    let mut s = CheckIn {
        vault: "Sample".into(),
        day: "Mon 9 Mar".into(),
        hotkey: ui.hotkey().into(),
        mac: ui.mac,
        still: true,
        ..CheckIn::default()
    };
    match frame {
        1 => s.seconds = 118,
        2 => {
            s.text = TextEdit::new("Reviewing PR #412");
            s.typing = true;
        }
        3 => s.seconds = 9,
        4 => s.saved = Some("Saved to Log · 15:02".into()),
        5 => {
            s.question = Question::Plan;
            s.seconds = 112;
            s.text = TextEdit::new("Finish DEMO-142; review PR #412");
            s.busy = Some("Writing your briefing…".into());
        }
        6 => {
            s.question = Question::Plan;
            s.seconds = 87;
            s.briefing = Some(Briefing::Ready {
                yesterday: "Retry wrapper merged".into(),
                today: "DEMO-142, release notes".into(),
                blockers: "none".into(),
            });
        }
        7 => {
            s.question = Question::Wrapup;
            s.can_wrap = true;
        }
        _ => unreachable!("no check-in fixture {frame}"),
    }
    s
}

pub fn view(ui: &mut Ui, frame: u8) -> El {
    if matches!(frame, 1..=7) {
        let state = fixture(ui, frame);
        let content = app_card(ui, &state);
        return ui.shot(content);
    }
    let none = || rune::el();
    let wrap = "Wrap-up · Mon 9 Mar";
    let shot = match frame {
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
