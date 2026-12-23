//! Every screen and state of the design, drawn with real `rune-kit` components and made-up
//! data. These renders are the designs (plan §12.8.5 step 3).
//!
//! `design/render-screens.sh` renders them all without opening a window. Each frame is a
//! scene, with a `-mac` twin for macOS chrome and key names. `--list` prints the frames.

use daily_tracker_theme::{FAMILIES, FONTS, kit};
use rune::{AppSpec, Cx, El};
use rune_kit::{PaneState, ShortcutRecorderState, TableState};

#[cfg(test)]
#[path = "design-gallery/a11y.rs"]
mod a11y;
#[path = "design-gallery/capture.rs"]
mod capture;
#[path = "design-gallery/checkin.rs"]
mod checkin;
#[path = "design-gallery/editor.rs"]
mod editor;
#[path = "design-gallery/settings.rs"]
mod settings;
#[path = "design-gallery/tray.rs"]
mod tray;
#[path = "design-gallery/windows.rs"]
mod windows;

use capture::{Extra, Phase, Tab};
use daily_tracker_app::editor::Editor;
// The same helpers and views the app uses, so these renders are the app's.
use daily_tracker_app::ui;

pub struct State {
    frame: &'static str,
    mac: bool,
    pub recorder: ShortcutRecorderState,
    pub table: TableState,
    pub pane: PaneState,
}

impl Default for State {
    fn default() -> Self {
        State {
            frame: "cap-01",
            mac: false,
            recorder: ShortcutRecorderState::new("Ctrl+Alt+N".parse().ok()),
            table: TableState::new(),
            pane: PaneState::new(daily_tracker_theme::window::SETTINGS_SIDEBAR),
        }
    }
}

/// One list of frames gives both the register and the scenes.
macro_rules! frames {
    ($(($id:literal, $surface:literal, $name:literal, $width:literal, $height:literal)),* $(,)?) => {
        /// `(id, surface, name, canvas width, canvas height)`; a height of 0 means the render
        /// is cropped to its content.
        const FRAMES: &[(&str, &str, &str, u32, u32)] = &[$(($id, $surface, $name, $width, $height)),*];
        const SCENES: &[(&str, fn(&mut State))] = &[$(
            ($id, |s: &mut State| s.frame = $id),
            (concat!($id, "-mac"), |s: &mut State| {
                s.frame = $id;
                s.mac = true;
            }),
        )*];
    };
}

frames![
    ("tray-01", "Tray menu", "Normal", 960, 0),
    ("tray-02", "Tray menu", "Needs attention", 960, 0),
    ("tray-03", "Tray menu", "Update available", 960, 0),
    ("tray-04", "Tray menu", "Paused", 400, 0),
    ("tray-05", "Tray menu", "Windowed fallback", 460, 392),
    ("tray-06", "Tray menu", "Icon states", 480, 0),
    ("cap-01", "Quick capture", "Log, empty", 620, 0),
    ("cap-02", "Quick capture", "Log, typing", 620, 0),
    ("cap-03", "Quick capture", "Prefix detected", 620, 0),
    ("cap-04", "Quick capture", "Saving", 620, 0),
    ("cap-05", "Quick capture", "Saved", 620, 0),
    ("cap-05b", "Quick capture", "Saved and kept open", 620, 0),
    ("cap-06", "Quick capture", "Error", 620, 0),
    ("cap-07", "Quick capture", "Draft restored", 620, 0),
    ("cap-08", "Quick capture", "Vault read-only", 620, 0),
    ("cap-09a", "Quick capture", "Todo, empty", 620, 0),
    ("cap-09b", "Quick capture", "Thought, empty", 620, 0),
    ("cap-10a", "Quick capture", "Meeting", 620, 0),
    ("cap-10b", "Quick capture", "Note", 620, 0),
    ("cap-11", "Quick capture", "Snippet, clipboard pre-filled", 620, 0),
    ("cap-12", "Quick capture", "Language picker open", 620, 0),
    ("cap-todo-typing", "Quick capture", "Todo, typing", 620, 0),
    ("cap-todo-saving", "Quick capture", "Todo, saving", 620, 0),
    ("cap-todo-saved", "Quick capture", "Todo, saved", 620, 0),
    ("cap-todo-error", "Quick capture", "Todo, error", 620, 0),
    ("cap-thought-typing", "Quick capture", "Thought, typing", 620, 0),
    ("cap-thought-prefix", "Quick capture", "Thought, prefix", 620, 0),
    ("cap-thought-saving", "Quick capture", "Thought, saving", 620, 0),
    ("cap-thought-saved", "Quick capture", "Thought, saved", 620, 0),
    ("cap-thought-error", "Quick capture", "Thought, error", 620, 0),
    ("cap-meeting-empty", "Quick capture", "Meeting, empty", 620, 0),
    ("cap-meeting-prefix", "Quick capture", "Meeting, prefix", 620, 0),
    ("cap-meeting-saving", "Quick capture", "Meeting, creating", 620, 0),
    ("cap-meeting-saved", "Quick capture", "Meeting, created", 620, 0),
    ("cap-meeting-error", "Quick capture", "Meeting, error", 620, 0),
    ("cap-snippet-empty", "Quick capture", "Snippet, empty title", 620, 0),
    ("cap-snippet-prefix", "Quick capture", "Snippet, prefix", 620, 0),
    ("cap-snippet-saving", "Quick capture", "Snippet, saving", 620, 0),
    ("cap-snippet-saved", "Quick capture", "Snippet, saved", 620, 0),
    ("cap-snippet-error", "Quick capture", "Snippet, error", 620, 0),
    ("cap-note-empty", "Quick capture", "Note, empty", 620, 0),
    ("cap-note-prefix", "Quick capture", "Note, prefix", 620, 0),
    ("cap-note-saving", "Quick capture", "Note, creating", 620, 0),
    ("cap-note-saved", "Quick capture", "Note, saved", 620, 0),
    ("cap-note-error", "Quick capture", "Note, error", 620, 0),
    ("chk-01", "Check-in", "Waiting", 428, 0),
    ("chk-02", "Check-in", "Typing", 428, 0),
    ("chk-03", "Check-in", "Countdown near the end", 428, 0),
    ("chk-04", "Check-in", "Saved", 428, 0),
    ("chk-05", "Check-in", "Plan, briefing being written", 428, 0),
    ("chk-06", "Check-in", "Plan, briefing ready", 428, 0),
    ("chk-07", "Check-in", "Wrap-up, asking", 428, 0),
    ("chk-08", "Check-in", "Wrap-up, being written", 428, 0),
    ("chk-09", "Check-in", "Wrap-up saved", 428, 0),
    ("chk-10", "Check-in", "Generating failed", 428, 0),
    ("set-01", "Settings", "General", 800, 612),
    ("set-02", "Settings", "Check-ins", 800, 612),
    ("set-03", "Settings", "Calendar", 800, 612),
    ("set-04", "Settings", "Flows", 800, 612),
    ("set-05", "Settings", "AI, ready", 800, 612),
    ("set-06", "Settings", "AI, signed out", 800, 612),
    ("set-07", "Settings", "AI, Haiku unavailable", 800, 612),
    ("set-08", "Settings", "Agents", 800, 612),
    ("set-09", "Settings", "Tags", 800, 612),
    ("set-10", "Settings", "Backup & Sync, conflict copies", 800, 612),
    ("set-11", "Settings", "Updates", 800, 612),
    ("set-12", "Settings", "Updates, checkout mode", 800, 612),
    ("set-13", "Settings", "Changed elsewhere", 800, 612),
    ("iss-01", "Issue panel", "Quality", 480, 552),
    ("iss-02", "Issue panel", "Quality, details open", 480, 552),
    ("iss-03", "Issue panel", "Account", 480, 552),
    ("iss-04", "Issue panel", "Temporary, gave up", 480, 552),
    ("iss-05", "Issue panel", "Retrying", 480, 552),
    ("iss-06", "Issue panel", "Resolved elsewhere", 480, 552),
    ("iss-07", "Issue panel", "Confirm \"always use\"", 480, 552),
    ("iss-08", "Issue panel", "Dismissed", 480, 552),
    ("upd-01", "Updates", "Available", 480, 452),
    ("upd-02", "Updates", "Upgrades the vault", 480, 452),
    ("upd-03", "Updates", "Downloading", 480, 452),
    ("upd-04", "Updates", "Updated", 480, 452),
    ("upd-05", "Updates", "Rolled back", 480, 452),
    ("upd-06", "Updates", "Update required", 480, 452),
    ("upd-07", "Updates", "Checkout can't update", 480, 452),
    ("edt-01", "Editor", "Note", 760, 672),
    ("edt-02", "Editor", "Snippet, code mode", 760, 672),
    ("edt-03", "Editor", "Meeting template", 760, 672),
    ("edt-04", "Editor", "Generated section", 760, 672),
    ("edt-05", "Editor", "Issue placeholder", 760, 672),
    ("edt-06", "Editor", "Conflict on save", 760, 672),
    ("edt-07", "Editor", "Changed on disk", 760, 672),
    ("edt-08", "Editor", "Read-only", 760, 672),
    ("edt-09", "Editor", "Tag completion and paste hint", 760, 672),
    ("run-01", "First run", "Choose the vault", 600, 652),
    ("run-02", "First run", "Vault created", 600, 652),
    ("run-03", "First run", "Vault adopted", 600, 652),
    ("run-04", "First run", "Copilot missing", 600, 652),
    ("run-05", "First run", "Wayland hotkey", 600, 652),
    ("run-06", "First run", "Checks, all good", 600, 652),
    ("run-07", "First run", "Checks with problems", 600, 652),
];

fn capture_view(ui: &mut ui::Ui, rest: &str) -> El {
    use Extra::{Draft, Picker, ReadOnly};
    use Phase::{Empty, Error, Prefix, Saved, Saving, Typing};
    let none = Extra::None;
    let (tab, phase, extra) = match rest {
        "01" => (Tab::Log, Empty, none),
        "02" => (Tab::Log, Typing, none),
        "03" => (Tab::Todo, Prefix, none),
        "04" => (Tab::Log, Saving, none),
        "05" => (Tab::Log, Saved, none),
        "05b" => (Tab::Log, Empty, Extra::KeptOpen),
        "06" => (Tab::Log, Error, none),
        "07" => (Tab::Log, Typing, Draft),
        "08" => (Tab::Log, Empty, ReadOnly),
        "09a" => (Tab::Todo, Empty, none),
        "09b" => (Tab::Thought, Empty, none),
        "10a" => (Tab::Meeting, Typing, none),
        "10b" => (Tab::Note, Typing, none),
        "11" => (Tab::Snippet, Typing, none),
        "12" => (Tab::Snippet, Typing, Picker),
        cell => {
            let (tab, phase) = cell.split_once('-').expect("a tab and a phase");
            let tab = match tab {
                "todo" => Tab::Todo,
                "thought" => Tab::Thought,
                "meeting" => Tab::Meeting,
                "snippet" => Tab::Snippet,
                "note" => Tab::Note,
                other => unreachable!("no capture tab {other}"),
            };
            let phase = match phase {
                "empty" => Empty,
                "typing" => Typing,
                "prefix" => Prefix,
                "saving" => Saving,
                "saved" => Saved,
                "error" => Error,
                other => unreachable!("no capture phase {other}"),
            };
            (tab, phase, none)
        }
    };
    capture::view(ui, tab, phase, extra)
}

fn view(s: &State, cx: &mut Cx<State>) -> El {
    let (surface, rest) = s.frame.split_once('-').expect("a surface and a number");
    let compact = matches!(surface, "cap" | "chk") && rest != "13";
    let mut ui = ui::Ui { k: kit(cx.system_dark()), mac: s.mac, layer: Vec::new(), compact };
    let number = || rest.parse::<u8>().expect("a frame number");
    let content = match surface {
        "tray" => match number() {
            5 => tray::fallback(&mut ui),
            6 => tray::icons(&mut ui),
            n => tray::view(&mut ui, n),
        },
        "cap" => capture_view(&mut ui, rest),
        "chk" => checkin::view(&mut ui, number()),
        "set" => settings::view(s, &mut ui, number()),
        "iss" => windows::issue(&mut ui, number()),
        "upd" => windows::update(&mut ui, number()),
        "run" => windows::first_run(s, &mut ui, number()),
        other => unreachable!("no surface {other}"),
    };
    let page = rune::col().w_full().h_full().items_start().fill(ui.k.c.page).child(content);
    rune_kit::root(page, ui.layer)
}

fn main() {
    if std::env::args().any(|a| a == "--list") {
        for (id, surface, name, width, height) in FRAMES {
            println!("{id}\t{surface}\t{name}\t{width}\t{height}");
        }
        return;
    }
    // The editor's frames are the app's own view, which needs the editor's state.
    let mut args = std::env::args().skip_while(|a| a != "--scene").skip(1);
    if args.next().is_some_and(|scene| editor::SCENES.iter().any(|(name, _)| *name == scene)) {
        rune::run(AppSpec {
            fonts: FONTS,
            families: FAMILIES,
            scenes: editor::SCENES,
            ..AppSpec::new("daily-tracker design", (760.0, 672.0), Editor::default, editor::view)
        });
        return;
    }
    rune::run(AppSpec {
        fonts: FONTS,
        families: FAMILIES,
        scenes: SCENES,
        ..AppSpec::new("daily-tracker design", (800.0, 612.0), State::default, view)
    });
}
