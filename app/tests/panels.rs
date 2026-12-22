//! The real panel and card in a headless runtime, driven by key presses.

use std::sync::mpsc::{self, Receiver};

use daily_tracker_app::capture::{self, Capture};
use daily_tracker_app::checkin::{self, CheckIn};
use daily_tracker_app::controller::Msg;
use daily_tracker_app::ui::Ui;
use daily_tracker_theme::kit;
use rune::{Cx, El, Env, Key, KeyEvent, Mods, Runtime};

fn ui() -> Ui {
    Ui { k: kit(false), mac: false, layer: Vec::new(), compact: true }
}

fn capture_view(s: &Capture, _: &mut Cx<Capture>) -> El {
    let mut ui = ui();
    let content = capture::panel(&mut ui, s);
    rune_kit::root(content, ui.layer)
}

fn card_view(s: &CheckIn, _: &mut Cx<CheckIn>) -> El {
    let mut ui = ui();
    let content = checkin::card(&mut ui, s);
    rune_kit::root(content, ui.layer)
}

fn runtime<S: 'static>(state: S, view: fn(&S, &mut Cx<S>) -> El, key: &str) -> Runtime<S> {
    let mut rt = Runtime::new(state, view, (640.0, 480.0), Env::new(false, 1.0));
    draw(&mut rt);
    let key = key.to_owned();
    rt.update(move |_, tx| tx.focus(key, true));
    draw(&mut rt);
    rt
}

/// A change is on screen only after a frame.
fn draw<S: 'static>(rt: &mut Runtime<S>) {
    rt.frame(1.0 / 60.0);
    rt.settle_all();
    rt.frame(1.0 / 60.0);
}

fn press<S: 'static>(rt: &mut Runtime<S>, key: Key, mods: Mods) {
    rt.key(KeyEvent { key, mods });
    draw(rt);
}

fn type_text<S: 'static>(rt: &mut Runtime<S>, text: &str) {
    for c in text.chars() {
        press(rt, Key::Text(c.to_string()), Mods::default());
    }
}

fn saves(rx: &Receiver<Msg>) -> Vec<(Vec<String>, Option<String>, bool)> {
    rx.try_iter()
        .filter_map(|msg| match msg {
            Msg::Capture(capture::Event::Save(r)) => Some((r.args, r.stdin, r.keep_open)),
            _ => None,
        })
        .collect()
}

fn command(line: &str) -> Vec<String> {
    line.split(' ').map(str::to_owned).collect()
}

#[test]
fn typing_a_prefix_and_enter_saves_a_todo() {
    let (tx, rx) = mpsc::channel();
    let mut rt = runtime(Capture::connected(tx), capture_view, capture::ENTRY);
    type_text(&mut rt, "t: buy milk");
    press(&mut rt, Key::Enter, Mods::default());
    assert_eq!(saves(&rx), [(command("todo --stdin --via app"), Some("buy milk".into()), false)]);
}

#[test]
fn command_enter_keeps_the_panel_open() {
    let (tx, rx) = mpsc::channel();
    let mut rt = runtime(Capture::connected(tx), capture_view, capture::ENTRY);
    type_text(&mut rt, "done");
    press(&mut rt, Key::Enter, Mods { cmd: true, ..Mods::default() });
    assert_eq!(saves(&rx), [(command("log --stdin --via app"), Some("done".into()), true)]);
}

#[test]
fn number_keys_pick_a_tab_and_escape_closes() {
    let (tx, rx) = mpsc::channel();
    let mut rt = runtime(Capture::connected(tx), capture_view, capture::ENTRY);
    press(&mut rt, Key::Command('3'), Mods { cmd: true, ..Mods::default() });
    type_text(&mut rt, "an idea");
    press(&mut rt, Key::Enter, Mods::default());
    assert_eq!(saves(&rx), [(command("thought --stdin --via app"), Some("an idea".into()), false)]);

    let (tx, rx) = mpsc::channel();
    let mut rt = runtime(Capture::connected(tx), capture_view, capture::ENTRY);
    press(&mut rt, Key::Escape, Mods::default());
    assert!(rx.try_iter().any(|m| matches!(m, Msg::Capture(capture::Event::Close))));
}

#[test]
fn answering_the_card_from_the_keyboard() {
    let (tx, rx) = mpsc::channel();
    let mut rt = runtime(CheckIn::connected(tx), card_view, checkin::ENTRY);
    type_text(&mut rt, "Reviewing");
    press(&mut rt, Key::Enter, Mods::default());
    let events: Vec<checkin::Event> = rx
        .try_iter()
        .filter_map(|m| match m {
            Msg::CheckIn(event) => Some(event),
            _ => None,
        })
        .collect();
    assert_eq!(events, [checkin::Event::Typed, checkin::Event::Save("Reviewing".into())]);
}

#[test]
fn a_title_prefix_keeps_the_keys_too() {
    let (tx, rx) = mpsc::channel();
    let mut rt = runtime(Capture::connected(tx), capture_view, capture::ENTRY);
    type_text(&mut rt, "m: Sprint planning");
    press(&mut rt, Key::Enter, Mods::default());
    let expected = "meeting --via app --open app -- Sprint planning";
    let mut words: Vec<String> = command(expected).into_iter().take(6).collect();
    words.push("Sprint planning".into());
    assert_eq!(saves(&rx), [(words, None, false)]);
}

#[test]
fn backspace_gives_a_prefix_back() {
    let (tx, rx) = mpsc::channel();
    let mut rt = runtime(Capture::connected(tx), capture_view, capture::ENTRY);
    type_text(&mut rt, "t: ");
    press(&mut rt, Key::Backspace, Mods::default());
    type_text(&mut rt, "x");
    press(&mut rt, Key::Enter, Mods::default());
    assert_eq!(saves(&rx), [(command("log --stdin --via app"), Some("t:x".into()), false)]);
}

#[test]
fn the_field_takes_the_next_entry_after_keep_open() {
    let (tx, rx) = mpsc::channel();
    let mut rt = runtime(Capture::connected(tx), capture_view, capture::ENTRY);
    type_text(&mut rt, "one");
    press(&mut rt, Key::Enter, Mods { cmd: true, ..Mods::default() });
    // What the controller does once `dt` has answered.
    rt.update(|s, _| s.reset());
    draw(&mut rt);
    type_text(&mut rt, "two");
    press(&mut rt, Key::Enter, Mods::default());
    let texts: Vec<_> = saves(&rx).into_iter().filter_map(|(_, stdin, _)| stdin).collect();
    assert_eq!(texts, ["one", "two"]);
}

fn click<S: 'static>(rt: &mut Runtime<S>, x: f32, y: f32) {
    rt.pointer_down(x, y);
    rt.pointer_up(x, y);
    draw(rt);
}

/// Where things are in the panel at the top left of the test window.
const HEADER: (f32, f32) = (280.0, 18.0);
const TODO_TAB: (f32, f32) = (147.0, 64.0);

fn tabs_from_the_field() -> (Runtime<Capture>, Receiver<Msg>) {
    let (tx, rx) = mpsc::channel();
    let mut rt = runtime(Capture::connected(tx), capture_view, capture::ENTRY);
    press(&mut rt, Key::Tab, Mods { shift: true, ..Mods::default() });
    (rt, rx)
}

#[test]
fn arrow_keys_go_through_the_tabs_without_leaving_them() {
    let (mut rt, _rx) = tabs_from_the_field();
    press(&mut rt, Key::Right, Mods::default());
    press(&mut rt, Key::Right, Mods::default());
    assert_eq!(rt.state.kind().name, "thought");
    press(&mut rt, Key::Left, Mods::default());
    assert_eq!(rt.state.kind().name, "todo");
}

#[test]
fn enter_saves_from_the_tabs() {
    let (tx, rx) = mpsc::channel();
    let mut rt = runtime(Capture::connected(tx), capture_view, capture::ENTRY);
    type_text(&mut rt, "call the bank");
    press(&mut rt, Key::Tab, Mods { shift: true, ..Mods::default() });
    press(&mut rt, Key::Right, Mods::default());
    press(&mut rt, Key::Enter, Mods::default());
    assert_eq!(saves(&rx), [(command("todo --stdin --via app"), Some("call the bank".into()), false)]);
}

#[test]
fn enter_saves_from_the_due_list_which_space_opens() {
    let (tx, rx) = mpsc::channel();
    let mut rt = runtime(Capture::connected(tx), capture_view, capture::ENTRY);
    type_text(&mut rt, "t: buy milk");
    press(&mut rt, Key::Tab, Mods::default());
    // Space opens the list; Enter in it picks and does not save.
    press(&mut rt, Key::Text(" ".into()), Mods::default());
    assert!(rt.state.due_select.is_open());
    press(&mut rt, Key::Down, Mods::default());
    press(&mut rt, Key::Enter, Mods::default());
    assert!(!rt.state.due_select.is_open());
    assert_eq!(saves(&rx), []);
    press(&mut rt, Key::Enter, Mods::default());
    let expected = "todo --stdin --due today --via app";
    assert_eq!(saves(&rx), [(command(expected), Some("buy milk".into()), false)]);
}

#[test]
fn a_click_on_a_tab_or_on_nothing_leaves_you_typing() {
    let (tx, _rx) = mpsc::channel();
    let mut rt = runtime(Capture::connected(tx), capture_view, capture::ENTRY);
    click(&mut rt, HEADER.0, HEADER.1);
    type_text(&mut rt, "a");
    assert_eq!(rt.state.text.text, "a", "a click on the header took the keys");
    click(&mut rt, TODO_TAB.0, TODO_TAB.1);
    assert_eq!(rt.state.kind().name, "todo");
    type_text(&mut rt, "b");
    assert_eq!(rt.state.text.text, "ab", "a click on a tab took the keys");
}

#[test]
fn a_saved_entry_is_not_saved_again() {
    let (tx, rx) = mpsc::channel();
    let mut rt = runtime(Capture::connected(tx), capture_view, capture::ENTRY);
    type_text(&mut rt, "call the bank");
    press(&mut rt, Key::Tab, Mods { shift: true, ..Mods::default() });
    press(&mut rt, Key::Enter, Mods::default());
    assert_eq!(saves(&rx).len(), 1);
    // What the controller does once `dt` has answered; the panel closes a moment later.
    rt.update(|s, _| s.phase = capture::Phase::Saved(capture::Saved::default()));
    draw(&mut rt);
    press(&mut rt, Key::Enter, Mods::default());
    press(&mut rt, Key::Enter, Mods { cmd: true, ..Mods::default() });
    assert_eq!(saves(&rx), []);
    press(&mut rt, Key::Right, Mods::default());
    assert_eq!((rt.state.kind().name.as_str(), rt.state.text.text.as_str()), ("todo", ""));
    press(&mut rt, Key::Enter, Mods::default());
    assert_eq!(saves(&rx), []);
}
