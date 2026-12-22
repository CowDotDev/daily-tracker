//! TRAY-05: the small window used when nothing can show a tray icon. It offers what
//! the tray menu offers.

use daily_tracker_theme::space;
use rune::{El, col, row};
use rune_kit::glyphs;

use crate::capture::Capture;
use crate::controller::Msg;
use crate::ui::{Press, Ui};

#[derive(Clone, Debug, Default, PartialEq, Eq)]
pub struct Fallback {
    pub todos: usize,
    pub entries: u64,
    pub paused: bool,
}

fn action(ui: &Ui, label: &str, press: Press, id: Option<&'static str>) -> El {
    match id {
        Some(id) => ui.button(label, press).on_press(move |s: &mut Capture| s.out.send(Msg::Tray(id.into()))),
        // Not built yet.
        None => ui.disabled(label, press),
    }
}

/// The page. `live` is false in renders, where nothing is disabled.
pub fn page(ui: &mut Ui, s: &Fallback, live: bool) -> El {
    let later = |ui: &Ui, label: &str, press: Press| {
        if live { action(ui, label, press, None) } else { ui.button(label, press) }
    };
    let pair =
        |a: El, b: El| row().w_full().gap(space::SM).child(col().w(200.0).child(a)).child(col().w(200.0).child(b));
    let list = |label: String| ui.split(ui.text(label), ui.icon(&glyphs::CHEVRON_RIGHT, ui.k.c.text_muted));
    let pause = if s.paused { "Resume" } else { "Pause ▾" };
    let pause_id = if s.paused { "resume" } else { "pause:1h" };
    let mut body = col()
        .w_full()
        .gap(space::MD)
        .child(pair(
            action(ui, "Quick capture", Press::Primary, Some("capture")),
            action(ui, "Plan my day", Press::Neutral, Some("plan")),
        ))
        .child(pair(later(ui, "Wrap up", Press::Neutral), action(ui, "Today's note", Press::Neutral, Some("edit"))))
        .child(ui.divider())
        .child(ui.buttons([
            action(ui, "New… ▾", Press::Ghost, Some("capture:note")),
            later(ui, "Regenerate ▾", Press::Ghost),
            action(ui, pause, Press::Ghost, Some(pause_id)),
        ]))
        .child(list(format!("Open todos ({})", s.todos)));
    if !live {
        body = body.child(ui.split(ui.warn("Needs attention (1)"), ui.icon(&glyphs::CHEVRON_RIGHT, ui.k.c.text_muted)));
    }
    let footer = ui.split(
        ui.caption(match s.entries {
            _ if !live => "7 entries · $0.0041".into(),
            1 => "1 entry".into(),
            n => format!("{n} entries"),
        }),
        action(ui, "Settings", Press::Neutral, Some("settings")),
    );
    ui.page(Some(ui.muted("No system tray found, so here is a window.")), body, Some(footer))
}
