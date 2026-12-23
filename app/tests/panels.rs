//! The real panel and card in a headless runtime, driven by key presses.

use std::sync::mpsc::{self, Receiver};

use daily_tracker_app::capture::{self, Capture};
use daily_tracker_app::checkin::{self, CheckIn};
use daily_tracker_app::controller::Msg;
use daily_tracker_app::settings::{self, Change, Data, Scope, Settings};
use daily_tracker_app::ui::Ui;
use daily_tracker_app::update::{self, Update, View};
use daily_tracker_theme::{kit, window};
use rune::{Cx, El, Env, Key, KeyEvent, Mods, Runtime};
use serde_json::{Value, json};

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
fn a_card_that_stays_open_shows_no_countdown() {
    // Few seconds left is when an ordinary card says the most about them.
    let shown = |total| {
        let state = CheckIn { seconds: total, total, ..CheckIn::default() };
        let rt = runtime(state, card_view, checkin::ENTRY);
        rune::rune_json::to_string_pretty(&rt.accessibility_json()).expect("a JSON tree")
    };
    let timed = shown(9);
    assert!(timed.contains("Closes in 9 s") && timed.contains("9 seconds left"), "{timed}");
    let open = shown(0);
    assert!(!open.contains("Closes in") && !open.contains("seconds left"), "{open}");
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
fn the_expand_shortcut_opens_titled_notes_only() {
    let expand = |typed: &str| {
        let (tx, rx) = mpsc::channel();
        let mut rt = runtime(Capture::connected(tx), capture_view, capture::ENTRY);
        type_text(&mut rt, typed);
        press(&mut rt, Key::Command('e'), Mods { cmd: true, shift: true, ..Mods::default() });
        saves(&rx).into_iter().map(|(args, _, _)| args.join(" ")).collect::<Vec<_>>()
    };
    assert_eq!(expand("m: Sync"), ["meeting --via app --open app -- Sync"]);
    assert_eq!(expand("n: Idea"), ["note --via app --editor -- Idea"]);
    assert_eq!(expand("s: Retry"), ["snip --via app --editor -- Retry"]);
    // An entry has nothing to open, and a note needs its title first.
    assert!(expand("t: buy milk").is_empty());
    assert!(expand("m: ").is_empty());
}

#[test]
fn an_expanded_snippet_takes_the_copied_code_with_it() {
    let (tx, rx) = mpsc::channel();
    let mut rt = runtime(Capture::connected(tx), capture_view, capture::ENTRY);
    type_text(&mut rt, "s: Retry");
    rt.update(|s, _| s.clipboard = Some("retry()".into()));
    draw(&mut rt);
    press(&mut rt, Key::Command('e'), Mods { cmd: true, shift: true, ..Mods::default() });
    let sent: Vec<_> = saves(&rx).into_iter().map(|(args, stdin, _)| (args.join(" "), stdin)).collect();
    assert_eq!(sent, [("snip --via app --editor -- Retry".to_owned(), Some("retry()".to_owned()))]);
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

fn window_view(s: &Capture, _: &mut Cx<Capture>) -> El {
    capture::window(ui(), s)
}

/// A native capture window, sized to its content as the app's is.
fn native(state: Capture) -> Runtime<Capture> {
    let mut rt = runtime(state, window_view, capture::ENTRY);
    rt.host.set_fit_height(true);
    draw(&mut rt);
    rt
}

#[test]
fn a_capture_window_is_only_as_tall_as_the_panel() {
    for tab in 0..capture::builtin_kinds().len() {
        let height = native(Capture { tab, ..Capture::default() }).content_height();
        assert!((100.0..window::CAPTURE_MAX_HEIGHT).contains(&height), "tab {tab} opens {height} tall");
    }
}

#[test]
fn a_capture_window_grows_to_hold_an_open_list() {
    let mut rt = native(Capture { tab: 1, ..Capture::default() });
    assert!(rt.content_height() < window::CAPTURE_MAX_HEIGHT);
    press(&mut rt, Key::Tab, Mods::default());
    press(&mut rt, Key::Text(" ".into()), Mods::default());
    assert!(rt.state.due_select.is_open());
    assert_eq!(rt.content_height(), window::CAPTURE_MAX_HEIGHT);
}

fn settings_view(s: &Settings, cx: &mut Cx<Settings>) -> El {
    let mut ui = ui();
    ui.compact = false;
    let content = settings::body(&mut ui, s, cx);
    rune_kit::root(content, ui.layer)
}

/// The settings window on `tab` of a fresh vault, with the focus in the sidebar.
fn settings_on(tab: usize) -> (Runtime<Settings>, Receiver<Msg>) {
    let (tx, rx) = mpsc::channel();
    let schema: Value =
        serde_json::from_str(include_str!("../../src/daily_tracker/settings/schema.json")).expect("the schema");
    let mut state = Settings::connected(tx);
    state.load(Data {
        schema: schema["properties"].clone(),
        vault: json!({}),
        device: json!({}),
        info: json!({"name": "Sample"}),
        ..Data::default()
    });
    state.tab = tab;
    let mut rt = Runtime::new(state, settings_view, daily_tracker_theme::window::SETTINGS, Env::new(false, 1.0));
    draw(&mut rt);
    focus(&mut rt, &settings::tab_key(tab));
    (rt, rx)
}

fn focus<S: 'static>(rt: &mut Runtime<S>, key: &str) {
    let key = key.to_owned();
    rt.update(move |_, tx| tx.focus(key, true));
    draw(rt);
}

fn asked(rx: &Receiver<Msg>) -> Vec<settings::Event> {
    rx.try_iter()
        .filter_map(|msg| match msg {
            Msg::Settings(event) => Some(event),
            _ => None,
        })
        .collect()
}

fn vault(key: &str, value: Value) -> settings::Event {
    settings::Event::Change(Change { scope: Scope::Vault, key: key.into(), value: Some(value) })
}

/// Replaces what the focused field holds.
fn retype(rt: &mut Runtime<Settings>, text: &str) {
    press(rt, Key::Command('a'), Mods { cmd: true, ..Mods::default() });
    type_text(rt, text);
}

#[test]
fn arrows_move_between_settings_tabs_and_escape_closes() {
    let (mut rt, rx) = settings_on(0);
    press(&mut rt, Key::Down, Mods::default());
    assert_eq!(rt.state.tab, 1);
    press(&mut rt, Key::Down, Mods::default());
    assert_eq!(rt.state.tab, 2);
    press(&mut rt, Key::Up, Mods::default());
    assert_eq!(rt.state.tab, 1);
    assert_eq!(asked(&rx), []);
    press(&mut rt, Key::Escape, Mods::default());
    assert_eq!(asked(&rx), [settings::Event::Close]);
}

#[test]
fn tab_reaches_the_first_control_and_space_uses_it() {
    let (mut rt, rx) = settings_on(1);
    press(&mut rt, Key::Tab, Mods::default());
    press(&mut rt, Key::Text(" ".into()), Mods::default());
    assert_eq!(asked(&rx), [vault("checkins.enabled", json!(true))]);
}

#[test]
fn a_field_is_sent_by_enter_and_by_leaving_it() {
    let (mut rt, rx) = settings_on(1);
    focus(&mut rt, "settings-field-checkins.start");
    retype(&mut rt, "10:00");
    press(&mut rt, Key::Enter, Mods::default());
    assert_eq!(asked(&rx), [vault("checkins.start", json!("10:00"))]);

    focus(&mut rt, "settings-field-checkins.end");
    retype(&mut rt, "18:30");
    press(&mut rt, Key::Tab, Mods::default());
    assert_eq!(asked(&rx), [vault("checkins.end", json!("18:30"))]);

    focus(&mut rt, "settings-field-checkins.auto_dismiss_seconds");
    retype(&mut rt, "90");
    press(&mut rt, Key::Enter, Mods::default());
    assert_eq!(asked(&rx), [vault("checkins.auto_dismiss_seconds", json!(90))]);
}

#[test]
fn escape_puts_a_field_back_before_it_closes() {
    let (mut rt, rx) = settings_on(1);
    focus(&mut rt, "settings-field-checkins.start");
    retype(&mut rt, "11");
    press(&mut rt, Key::Escape, Mods::default());
    assert_eq!(asked(&rx), []);
    assert_eq!(rt.state.edits["checkins.start"].text, "09:00");
    press(&mut rt, Key::Escape, Mods::default());
    assert_eq!(asked(&rx), [settings::Event::Close]);
}

#[test]
fn a_date_is_added_from_the_keyboard() {
    let (mut rt, rx) = settings_on(2);
    rt.state.adding = Some("calendar.extra_holidays".into());
    rt.update(|_, _| {});
    draw(&mut rt);
    focus(&mut rt, "settings-field-add:calendar.extra_holidays");
    type_text(&mut rt, "2026-03-20");
    press(&mut rt, Key::Enter, Mods::default());
    assert_eq!(asked(&rx), [vault("calendar.extra_holidays", json!(["2026-03-20"]))]);
}

#[test]
fn a_focused_field_takes_what_another_device_wrote() {
    let (mut rt, rx) = settings_on(1);
    focus(&mut rt, "settings-field-checkins.start");
    let mut data = rt.state.data.clone().expect("loaded");
    data.vault = json!({"checkins.start": "08:15"});
    rt.update(move |s, _| s.load(data));
    draw(&mut rt);
    // Leaving it must not send the old time back.
    press(&mut rt, Key::Tab, Mods::default());
    assert_eq!(asked(&rx), []);
    assert_eq!(rt.state.value(Scope::Vault, "checkins.start"), json!("08:15"));
}

#[test]
fn escape_clears_a_typed_tag_before_it_closes() {
    let (mut rt, rx) = settings_on(6);
    focus(&mut rt, "settings-field-add:tags.vocabulary");
    type_text(&mut rt, "ci");
    press(&mut rt, Key::Escape, Mods::default());
    assert_eq!(asked(&rx), []);
    press(&mut rt, Key::Escape, Mods::default());
    assert_eq!(asked(&rx), [settings::Event::Close]);
}

#[test]
fn a_field_keeps_the_keyboard_after_enter_and_after_a_reload() {
    let (mut rt, rx) = settings_on(1);
    focus(&mut rt, "settings-field-checkins.start");
    retype(&mut rt, "10:00");
    press(&mut rt, Key::Enter, Mods::default());
    assert_eq!(asked(&rx), [vault("checkins.start", json!("10:00"))]);

    let mut data = rt.state.data.clone().expect("loaded");
    data.vault = json!({"checkins.start": "10:00"});
    rt.update(move |s, _| s.load(data));
    draw(&mut rt);
    retype(&mut rt, "11:00");
    press(&mut rt, Key::Enter, Mods::default());
    assert_eq!(asked(&rx), [vault("checkins.start", json!("11:00"))]);
}

#[test]
fn several_tags_are_added_one_after_another() {
    let (mut rt, rx) = settings_on(6);
    focus(&mut rt, "settings-field-add:tags.vocabulary");
    type_text(&mut rt, "ci");
    press(&mut rt, Key::Enter, Mods::default());
    type_text(&mut rt, "release");
    press(&mut rt, Key::Enter, Mods::default());
    assert_eq!(
        asked(&rx),
        [vault("tags.vocabulary", json!(["ci"])), vault("tags.vocabulary", json!(["ci", "release"]))]
    );
}

#[test]
fn a_list_is_picked_from_the_keyboard() {
    for open in [Key::Enter, Key::Down, Key::Text(" ".into())] {
        let (mut rt, rx) = settings_on(1);
        // The sidebar, then the switch, seven days, From and To come first.
        for _ in 0..11 {
            press(&mut rt, Key::Tab, Mods::default());
        }
        press(&mut rt, open, Mods::default());
        press(&mut rt, Key::Up, Mods::default());
        press(&mut rt, Key::Enter, Mods::default());
        assert_eq!(asked(&rx), [vault("checkins.every_minutes", json!(30))]);
    }
}

#[test]
fn the_add_button_opens_its_field_from_the_keyboard() {
    for press_it in [Key::Enter, Key::Text(" ".into())] {
        let (mut rt, rx) = settings_on(2);
        // The sidebar, then the time zone, the holidays and the Saturday switch.
        for _ in 0..4 {
            press(&mut rt, Key::Tab, Mods::default());
        }
        press(&mut rt, press_it.clone(), Mods::default());
        assert_eq!(rt.state.adding.as_deref(), Some("calendar.extra_holidays"), "{press_it:?}");
        type_text(&mut rt, "2026-12-24");
        press(&mut rt, Key::Enter, Mods::default());
        assert_eq!(asked(&rx), [vault("calendar.extra_holidays", json!(["2026-12-24"]))], "{press_it:?}");
        press(&mut rt, Key::Escape, Mods::default());
        assert_eq!(rt.state.adding, None);
        press(&mut rt, press_it, Mods::default());
        assert_eq!(rt.state.adding.as_deref(), Some("calendar.extra_holidays"), "Esc went back to the button");
    }
}

#[test]
fn a_backup_in_progress_keeps_the_keyboard_and_is_not_started_twice() {
    let (mut rt, rx) = settings_on(7);
    press(&mut rt, Key::Tab, Mods::default());
    press(&mut rt, Key::Tab, Mods::default());
    press(&mut rt, Key::Enter, Mods::default());
    press(&mut rt, Key::Enter, Mods::default());
    assert_eq!(asked(&rx), [settings::Event::BackupNow]);
    rt.update(|s, _| s.backing_up = false);
    draw(&mut rt);
    press(&mut rt, Key::Enter, Mods::default());
    assert_eq!(asked(&rx), [settings::Event::BackupNow]);
}

#[test]
fn custom_times_are_added_from_the_keyboard() {
    let (mut rt, rx) = settings_on(1);
    for _ in 0..11 {
        press(&mut rt, Key::Tab, Mods::default());
    }
    // "custom" is the last in the list.
    press(&mut rt, Key::Enter, Mods::default());
    press(&mut rt, Key::End, Mods::default());
    press(&mut rt, Key::Enter, Mods::default());
    assert!(rt.state.custom);
    assert_eq!(asked(&rx), [], "nothing is stored until a time is added");
    press(&mut rt, Key::Tab, Mods::default());
    press(&mut rt, Key::Enter, Mods::default());
    type_text(&mut rt, "13:30");
    press(&mut rt, Key::Enter, Mods::default());
    assert_eq!(asked(&rx), [vault("checkins.times", json!(["13:30"]))]);
}

// --- the update window -------------------------------------------------------------

fn update_view(s: &Update, cx: &mut Cx<Update>) -> El {
    let mut ui = ui();
    let content = update::body(&mut ui, s, cx);
    rune_kit::root(content, ui.layer)
}

fn update_asked(rx: &Receiver<Msg>) -> Vec<update::Event> {
    rx.try_iter().filter_map(|msg| if let Msg::Update(event) = msg { Some(event) } else { None }).collect()
}

fn offer(tx: mpsc::Sender<Msg>) -> Runtime<Update> {
    let view = View::Available {
        version: "0.5.0".into(),
        current: "0.4.2".into(),
        notes: "- One thing".into(),
        upgrades: false,
    };
    let state = Update { view: Some(view), ..Update::connected(tx) };
    runtime(state, update_view, update::PRIMARY)
}

#[test]
fn the_update_window_starts_on_update_now_and_escape_closes_it() {
    let (tx, rx) = mpsc::channel();
    let mut rt = offer(tx);
    press(&mut rt, Key::Enter, Mods::default());
    assert_eq!(update_asked(&rx), [update::Event::Apply]);
    press(&mut rt, Key::Escape, Mods::default());
    assert_eq!(update_asked(&rx), [update::Event::Close]);
}

#[test]
fn every_button_of_the_update_window_is_reached_with_tab() {
    let (tx, rx) = mpsc::channel();
    let mut rt = offer(tx);
    // From Update now, round through the other two.
    for _ in 0..2 {
        press(&mut rt, Key::Tab, Mods::default());
        press(&mut rt, Key::Enter, Mods::default());
    }
    let found = update_asked(&rx);
    assert!(found.contains(&update::Event::Skip) && found.contains(&update::Event::Tomorrow), "{found:?}");
}

/// The Agents tab, with one agent that is there and one that is not.
fn agents_tab() -> (Runtime<Settings>, Receiver<Msg>) {
    let (mut rt, rx) = settings_on(5);
    rt.update(|s, _| {
        let mut data = s.data.clone().expect("loaded");
        data.status = json!({"date": "2026-03-09"});
        data.agents = json!({"sources": [
            {"id": "codex", "name": "Codex", "enabled": true, "found": true,
             "last_activity": "2026-03-09T13:40:00+00:00"},
            {"id": "gemini-cli", "name": "Gemini CLI", "enabled": true, "found": false}]});
        s.load(data);
    });
    draw(&mut rt);
    (rt, rx)
}

/// The Updates tab with a release on offer.
fn updates_tab(blocked: Option<&str>) -> (Runtime<Settings>, Receiver<Msg>) {
    let (mut rt, rx) = settings_on(8);
    rt.update(move |s, _| {
        s.update = json!({"version": "0.4.2", "source": "release", "mode": "notify", "offer": true,
                          "summary": "Checked today 12:00 · 0.5.0 available",
                          "available": {"version": "0.5.0", "blocked": blocked}});
    });
    draw(&mut rt);
    (rt, rx)
}

#[test]
fn an_update_on_offer_is_installed_from_the_updates_tab() {
    let (mut rt, rx) = updates_tab(None);
    press(&mut rt, Key::Tab, Mods::default());
    press(&mut rt, Key::Enter, Mods::default());
    assert_eq!(asked(&rx), [settings::Event::ApplyUpdate]);
    // While it runs, the one button left opens the window that follows it.
    rt.update(|s, _| s.updating = true);
    draw(&mut rt);
    focus(&mut rt, &settings::tab_key(8));
    press(&mut rt, Key::Tab, Mods::default());
    press(&mut rt, Key::Enter, Mods::default());
    assert_eq!(asked(&rx), [settings::Event::ShowUpdate]);

    // One that cannot be installed is not offered: the first button is Check now.
    let (mut rt, rx) = updates_tab(Some("Too new for this computer."));
    press(&mut rt, Key::Tab, Mods::default());
    press(&mut rt, Key::Enter, Mods::default());
    assert_eq!(asked(&rx), [settings::Event::CheckUpdates]);
}

fn device(key: &str, value: Option<Value>) -> settings::Event {
    settings::Event::Change(Change { scope: Scope::Device, key: key.into(), value })
}

#[test]
fn an_agent_is_switched_and_tested_from_the_keyboard() {
    let (mut rt, rx) = agents_tab();
    // From the sidebar: Codex's switch, then its Test.
    press(&mut rt, Key::Tab, Mods::default());
    press(&mut rt, Key::Enter, Mods::default());
    assert_eq!(asked(&rx), [device("harness.adapters.codex.enabled", Some(json!(false)))]);
    press(&mut rt, Key::Tab, Mods::default());
    press(&mut rt, Key::Enter, Mods::default());
    assert_eq!(asked(&rx), [settings::Event::TestAgent("codex".into())]);
    assert_eq!(rt.state.tested_agent.as_ref().map(|t| t.name.as_str()), Some("Codex"));
}

#[test]
fn a_path_is_typed_for_an_agent_that_was_not_found() {
    let (mut rt, rx) = agents_tab();
    focus(&mut rt, "settings-agent-path-gemini-cli");
    press(&mut rt, Key::Enter, Mods::default());
    type_text(&mut rt, "~/elsewhere/.gemini");
    press(&mut rt, Key::Enter, Mods::default());
    let key = "harness.adapters.gemini-cli.path";
    assert_eq!(asked(&rx), [device(key, Some(json!("~/elsewhere/.gemini")))]);
    // Saved empty, it goes back to the usual place.
    focus(&mut rt, "settings-agent-path-gemini-cli");
    press(&mut rt, Key::Enter, Mods::default());
    for _ in 0..30 {
        press(&mut rt, Key::Backspace, Mods::default());
    }
    press(&mut rt, Key::Enter, Mods::default());
    assert_eq!(asked(&rx), [device(key, None)]);
}

#[test]
fn a_found_agents_path_is_changed_and_reset() {
    let (mut rt, rx) = agents_tab();
    // Switch, Test, then Set path.
    for _ in 0..3 {
        press(&mut rt, Key::Tab, Mods::default());
    }
    press(&mut rt, Key::Enter, Mods::default());
    assert_eq!(rt.state.path_for.as_deref(), Some("codex"));
    rt.update(|s, _| {
        s.tested_agent = Some(settings::Tested { id: "codex".into(), name: "Codex".into(), reply: None });
    });
    draw(&mut rt);
    type_text(&mut rt, "/srv/codex");
    press(&mut rt, Key::Enter, Mods::default());
    let key = "harness.adapters.codex.path";
    assert_eq!(asked(&rx), [device(key, Some(json!("/srv/codex")))]);
    assert_eq!(rt.state.tested_agent, None, "it was read from the old place");
    // The field comes back with what is set, ready to be cleared.
    draw(&mut rt);
    focus(&mut rt, "settings-agent-path-codex");
    press(&mut rt, Key::Enter, Mods::default());
    assert_eq!(rt.state.edits["add:agent-path"].text, "/srv/codex");
    for _ in 0..30 {
        press(&mut rt, Key::Backspace, Mods::default());
    }
    press(&mut rt, Key::Enter, Mods::default());
    assert_eq!(asked(&rx), [device(key, None)]);
}

#[test]
fn escape_leaves_the_path_field_without_saving() {
    let (mut rt, rx) = agents_tab();
    focus(&mut rt, "settings-agent-path-gemini-cli");
    press(&mut rt, Key::Enter, Mods::default());
    type_text(&mut rt, "/tmp/x");
    press(&mut rt, Key::Escape, Mods::default());
    assert_eq!((rt.state.adding.clone(), rt.state.path_for.clone()), (None, None));
    assert_eq!(asked(&rx), []);
}

#[test]
fn a_folder_is_excluded_from_the_keyboard() {
    let (mut rt, rx) = agents_tab();
    focus(&mut rt, "settings-add-harness.exclude_paths");
    press(&mut rt, Key::Enter, Mods::default());
    type_text(&mut rt, "~/code/private");
    press(&mut rt, Key::Enter, Mods::default());
    assert_eq!(asked(&rx), [vault("harness.exclude_paths", json!(["~/code/private"]))]);
}

/// The AI tab of a signed-in device.
fn ai_tab(vault: Value) -> (Runtime<Settings>, Receiver<Msg>) {
    let (mut rt, rx) = settings_on(4);
    rt.update(move |s, _| {
        let data = s.data.as_mut().expect("loaded");
        data.vault = vault;
        data.llm = json!({"installed": true, "version": "1.0.129", "signed_in": true, "model_available": true,
            "model_label": "Haiku 5.5", "models": [{"id": "claude-haiku-5.5", "label": "Haiku 5.5"}],
            "spent": {"today": 0.0, "week": 0.0}});
    });
    draw(&mut rt);
    (rt, rx)
}

#[test]
fn the_daily_cap_is_typed_with_or_without_the_dollar() {
    let (mut rt, rx) = ai_tab(json!({"llm.escalation": "auto_once"}));
    let key = "llm.escalation_daily_cap_usd";
    focus(&mut rt, &format!("settings-field-{key}"));
    for _ in 0..8 {
        press(&mut rt, Key::Backspace, Mods::default());
    }
    type_text(&mut rt, "$0.5");
    press(&mut rt, Key::Enter, Mods::default());
    let change = Change { scope: Scope::Vault, key: key.into(), value: Some(json!(0.5)) };
    assert!(asked(&rx).contains(&settings::Event::Change(change)));
}
