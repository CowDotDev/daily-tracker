//! The check-in overlay (CHK), drawn by the app's own card.

use daily_tracker_app::checkin::{Briefing, CheckIn, Question, Wrap, card as app_card};
use rune::{El, TextEdit};

use crate::ui::Ui;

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
        7..=10 => {
            s.question = Question::Wrapup;
            s.can_wrap = true;
            s.wrap = match frame {
                8 => Some(Wrap::Writing { sessions: Some(4) }),
                9 => Some(Wrap::Saved { facts: "4 sessions · 7 entries · $0.0026".into(), warnings: Vec::new() }),
                10 => Some(Wrap::Attention("Summary was missing \"Accomplishments\"".into())),
                _ => None,
            };
        }
        _ => unreachable!("no check-in fixture {frame}"),
    }
    s
}

pub fn view(ui: &mut Ui, frame: u8) -> El {
    let state = fixture(ui, frame);
    let content = app_card(ui, &state);
    ui.shot(content)
}
