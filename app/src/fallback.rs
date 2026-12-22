//! TRAY-05: the small window used when nothing can show a tray icon. It offers what
//! the tray menu offers.

use daily_tracker_theme::space;
use rune::{El, col, row};
use rune_kit::{Menu, MenuItem, glyphs};

use crate::capture::Capture;
use crate::controller::Msg;
use crate::ui::{Press, Ui};

#[derive(Clone, Debug, Default, PartialEq, Eq)]
pub struct Fallback {
    pub todos: usize,
    pub entries: u64,
    pub paused: bool,
    /// The summaries that need attention, newest first.
    pub attention: Vec<String>,
}

fn action(ui: &Ui, label: &str, press: Press, id: Option<&'static str>) -> El {
    match id {
        Some(id) => ui.button(label, press).on_press(move |s: &mut Capture| s.out.send(Msg::Tray(id.into()))),
        // Not built yet.
        None => ui.disabled(label, press),
    }
}

/// What can be written again, as the tray's **Regenerate** lists it.
fn again(ui: &mut Ui, open: bool, live: bool) -> El {
    let button = ui.button("Regenerate ▾", Press::Ghost);
    if !live {
        return button;
    }
    let button = button.on_press(|s: &mut Capture| s.fallback_more = true);
    let item = |label: &str, id: &'static str| {
        MenuItem::new(label).on_select(move |s: &mut Capture| {
            s.fallback_more = false;
            s.out.send(Msg::Tray(id.into()));
        })
    };
    Menu::new("fallback-regenerate")
        .label("Regenerate")
        .trigger(button)
        .item(item("Briefing", "regen:plan"))
        .item(item("Standup", "regen:plan"))
        .item(item("Agent Chat Summary", "regen:chat_summary"))
        .item(item("Wrap-Up", "regen:wrapup"))
        .item(item("Weekly", "regen:weekly"))
        .open(open)
        .on_close(|s: &mut Capture| s.fallback_more = false)
        .build(&ui.k, &mut ui.layer)
}

/// The page. `live` is false in renders, where nothing is disabled.
pub fn page(ui: &mut Ui, s: &Fallback, more: bool, live: bool) -> El {
    let regenerate = again(ui, more, live);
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
        .child(pair(
            action(ui, "Wrap up", Press::Neutral, Some("wrapup")),
            action(ui, "Today's note", Press::Neutral, Some("edit")),
        ))
        .child(ui.divider())
        .child(ui.buttons([
            action(ui, "New… ▾", Press::Ghost, Some("capture:note")),
            regenerate,
            action(ui, pause, Press::Ghost, Some(pause_id)),
        ]))
        .child(list(format!("Open todos ({})", s.todos)));
    let waiting = if live { s.attention.len() } else { 1 };
    if waiting > 0 {
        let label = format!("Needs attention ({waiting})");
        let line = ui.split(ui.warn(label.clone()), ui.icon(&glyphs::CHEVRON_RIGHT, ui.k.c.text_muted));
        body = body.child(match s.attention.first().filter(|_| live) {
            Some(id) => {
                let id = format!("issue:{id}");
                line.label(label).role("button").on_press(move |s: &mut Capture| s.out.send(Msg::Tray(id.clone())))
            }
            None => line,
        });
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
