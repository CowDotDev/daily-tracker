//! The tray menu (TRAY). The OS draws the real menu; these show items, order and words.

use daily_tracker_theme::space;
use rune::{El, col, el, row};
use rune_kit::{Kit, glyphs};

use crate::ui::{Press, Ui};

const MENU: f32 = 300.0;

/// One line of a native menu.
enum Line<'a> {
    Item(&'a str),
    With(&'a str, &'a str),
    Sub(&'a str),
    Off(&'a str),
    Rule,
}

use Line::{Item, Off, Rule, Sub, With};

fn menu(ui: &Ui, lines: &[Line]) -> El {
    let k: &Kit = &ui.k;
    let mut list = col().w(MENU).py(space::XS).radius(k.radius.lg).fill(k.c.bg_base).border(1.0, k.c.border_base);
    for line in lines {
        let item = |left: El, right: El| {
            row().w_full().h(26.0).px(space::MD).justify_between().center_y().child(left).child(right)
        };
        list = list.child(match line {
            Item(label) => item(ui.text(*label), el()),
            With(label, note) => item(ui.text(*label), ui.caption(*note)),
            Sub(label) => item(ui.text(*label), ui.icon(&glyphs::CHEVRON_RIGHT, k.c.text_muted)),
            Off(label) => item(ui.muted(*label), el()),
            Rule => col().w_full().py(space::XS).child(ui.divider()),
        });
    }
    k.elevate(list, &k.elevation.overlay)
}

/// TRAY-01's items below the first block.
fn normal_tail<'a>(ui: &'a Ui) -> Vec<Line<'a>> {
    vec![
        With("Quick capture", ui.hotkey()),
        Item("New note…"),
        Item("New snippet…"),
        Item("New meeting…"),
        Rule,
        Item("Edit today's note"),
        Item("Open today in Obsidian"),
        Sub("Open todos (3)"),
        Rule,
        Item("Plan my day"),
        Item("Wrap up"),
        Sub("Regenerate"),
        Sub("Pause check-ins"),
        Rule,
        Off("Today: 7 entries · $0.0041"),
        Item("Settings…"),
        Item("Quit"),
    ]
}

fn side_by_side(ui: &Ui, main: Vec<Line>, subs: Vec<Vec<Line>>) -> El {
    let subs = col().gap(space::MD).children(subs.iter().map(|lines| menu(ui, lines)));
    row().gap(space::SM).items_start().child(menu(ui, &main)).child(subs)
}

pub fn view(ui: &mut Ui, frame: u8) -> El {
    let content = match frame {
        1 => {
            let mut main = vec![Off("Sample"), Rule];
            main.extend(normal_tail(ui));
            side_by_side(
                ui,
                main,
                vec![
                    vec![
                        With("Review PR #412", "due today"),
                        Item("Write rollback notes for web-shop"),
                        With("Reply to @alex about DEMO-142", "2 days"),
                        Rule,
                        Item("Edit today's note"),
                    ],
                    vec![
                        Item("Briefing"),
                        Item("Standup"),
                        Item("Agent Chat Summary"),
                        Item("Wrap-Up"),
                        Item("Weekly"),
                    ],
                    vec![Item("For 1 hour"), Item("For the rest of today")],
                ],
            )
        }
        2 => {
            let mut main = vec![Off("Sample"), Rule, Sub("Needs attention (2)"), Rule];
            main.extend(normal_tail(ui));
            side_by_side(ui, main, vec![vec![Item("Wrap-up · Mon 9 Mar"), Item("Agent Chat Summary · Fri 6 Mar")]])
        }
        3 => {
            let mut main = vec![Off("Sample"), Rule];
            main.extend(normal_tail(ui));
            let at = main.len() - 3;
            main.splice(at..at, [Sub("Update available: v0.5.0"), Rule]);
            side_by_side(
                ui,
                main,
                vec![
                    vec![
                        Item("What's new…"),
                        Item("Update now"),
                        Rule,
                        Item("Skip this version"),
                        Item("Remind me tomorrow"),
                    ],
                    vec![
                        Off("3 new commits on main"),
                        Rule,
                        Item("Update"),
                        Item("View log"),
                        Item("Reload from checkout"),
                    ],
                ],
            )
        }
        4 => {
            let mut main = vec![Off("Sample"), Off("Check-ins paused until 15:10"), Item("Resume check-ins"), Rule];
            main.extend(normal_tail(ui).into_iter().filter(|l| !matches!(l, Sub("Pause check-ins"))));
            menu(ui, &main)
        }
        _ => unreachable!("no tray menu frame {frame}"),
    };
    ui.shot(content)
}

/// TRAY-05: the window used when nothing can show a tray icon.
pub fn fallback(ui: &mut Ui) -> El {
    let pair =
        |a: El, b: El| row().w_full().gap(space::SM).child(col().w(200.0).child(a)).child(col().w(200.0).child(b));
    let list = |label: &str| ui.split(ui.text(label), ui.icon(&glyphs::CHEVRON_RIGHT, ui.k.c.text_muted));
    let body = col()
        .w_full()
        .gap(space::MD)
        .child(pair(ui.button("Quick capture", Press::Primary), ui.button("Plan my day", Press::Neutral)))
        .child(pair(ui.button("Wrap up", Press::Neutral), ui.button("Today's note", Press::Neutral)))
        .child(ui.divider())
        .child(ui.buttons([
            ui.button("New… ▾", Press::Ghost),
            ui.button("Regenerate ▾", Press::Ghost),
            ui.button("Pause ▾", Press::Ghost),
        ]))
        .child(list("Open todos (3)"))
        .child(ui.split(ui.warn("Needs attention (1)"), ui.icon(&glyphs::CHEVRON_RIGHT, ui.k.c.text_muted)));
    let footer = ui.split(ui.caption("7 entries · $0.0041"), ui.button("Settings", Press::Neutral));
    let page = ui.page(Some(ui.muted("No system tray found, so here is a window.")), body, Some(footer));
    ui.window("daily-tracker — Sample", (460.0, 360.0), page)
}

/// TRAY-06: the icon states. The glyph is a placeholder until the app icon is drawn.
pub fn icons(ui: &mut Ui) -> El {
    let k = &ui.k;
    let dot = |size: f32, color| el().size(size, size).radius(size / 2.0).fill(color);
    let glyph = |alpha: f32, badge: Option<(El, bool)>| {
        let base = col()
            .size(32.0, 32.0)
            .justify_center()
            .items_center()
            .opacity(alpha)
            .child(rune::icon(&glyphs::FILE_TEXT, 22.0).color(k.c.text_base));
        let mut stack = el().size(32.0, 32.0).child(base.absolute(0.0, 0.0));
        if let Some((mark, top)) = badge {
            let corner = col().size(32.0, 32.0).items_end();
            stack = stack.child(if top { corner } else { corner.justify_end() }.child(mark).absolute(0.0, 0.0));
        }
        stack
    };
    let state = |g: El, name: &str, note: &str| {
        row().gap(space::MD).center_y().child(g).child(col().w(120.0).child(ui.strong(name))).child(ui.muted(note))
    };
    let list = col()
        .w(420.0)
        .padding(space::LG)
        .gap(space::MD)
        .radius(k.radius.lg)
        .border(1.0, k.c.border_base)
        .fill(k.c.bg_base)
        .child(state(glyph(1.0, None), "Normal", "no badge"))
        .child(state(glyph(1.0, Some((dot(7.0, k.c.text_muted), false))), "Done", "small neutral dot, bottom right"))
        .child(state(
            glyph(1.0, Some((dot(11.0, k.c.danger.icon), true))),
            "Needs attention",
            "larger red dot, top right",
        ))
        .child(state(glyph(0.4, None), "Paused", "glyph at 40%"))
        .child(state(glyph(1.0, None), "Update available", "unchanged; menu item only"));
    ui.shot(list)
}
