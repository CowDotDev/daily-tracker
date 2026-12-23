//! The running app: real windows, tray, hotkey and notifications around the
//! [`controller`](daily_tracker_app::controller).
//!
//! `daily-tracker-app [--dt <path>] [--open capture|settings|editor --path <note>]`. It
//! starts with no window.
//! `--version` prints the version and the `api_version`, and does nothing else.

#![cfg_attr(windows, windows_subsystem = "windows")]

use std::path::PathBuf;
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::mpsc::{self, Receiver, RecvTimeoutError, Sender};
use std::sync::{Arc, Mutex, OnceLock};
use std::time::{Duration, Instant};

use daily_tracker_app::capture::{self, Capture};
use daily_tracker_app::checkin::{self, CheckIn, default_hotkey};
use daily_tracker_app::controller::{Controller, Job, Msg, Shell};
use daily_tracker_app::draft::Drafts;
use daily_tracker_app::dt::{Cli, Dt};
use daily_tracker_app::editor::{self, Editor};
use daily_tracker_app::fallback::{self, Fallback};
use daily_tracker_app::icon::{IconState, tray_icon};
use daily_tracker_app::idle::Idle;
use daily_tracker_app::issue::{self, IssuePanel};
use daily_tracker_app::menu::{TrayModel, menu};
use daily_tracker_app::settings::{self, Settings, default_accelerator};
use daily_tracker_app::ui::{FRAME, Ui, keeps_keys};
use daily_tracker_app::update::{self, Update};
use daily_tracker_app::watch::{self, Watch};
use daily_tracker_app::{APP_ID, ipc};
use daily_tracker_theme::{FAMILIES, FONTS, kit, space, window};
use rune::{
    Align, App, AppHandle, AppSpec, CloseResponse, Cx, El, KeyEvent, KeyPolicy, LaunchArgs, MessageButton,
    MessageDialog, OverlayHandle, OverlayInput, OverlayOptions, OverlaySpec, ScreenEdge, Shortcut, ShortcutError,
    ShortcutId, Tray, TrayEvent, TraySpec, Tx, WindowSpec,
};

const NAME: &str = "daily-tracker";
const FALLBACK: (f32, f32) = (460.0, 360.0);
/// The overlay leaves room around the panel for its shadow, and keeps one size, tall enough
/// for any tab with a list open. A compositor animates a layer surface that changes size,
/// stretching what is in it. Only the panel takes the pointer, so the empty part below it
/// clicks through.
const CAPTURE_SURFACE: (f32, f32) = (window::CAPTURE.0 + 2.0 * space::XL, 640.0);
const CHECK_IN_SURFACE: (f32, f32) = (window::CHECK_IN_WIDTH + 2.0 * space::XL, 330.0);
const SETTINGS_SMALLEST: (f32, f32) = (640.0, 420.0);

/// Rune's hooks are plain functions, so they reach the controller through this.
static SENDER: OnceLock<Mutex<Sender<Msg>>> = OnceLock::new();

fn send(msg: Msg) {
    if let Some(tx) = SENDER.get()
        && let Ok(tx) = tx.lock()
    {
        let _ = tx.send(msg);
    }
}

fn ui(cx: &mut Cx<impl Sized>, dark: Option<bool>, mac: bool) -> Ui {
    Ui { k: kit(dark.unwrap_or_else(|| cx.system_dark())), mac, layer: Vec::new(), compact: true }
}

fn capture_view(s: &Capture, cx: &mut Cx<Capture>) -> El {
    let mut ui = ui(cx, s.dark, s.mac);
    let content = capture::panel(&mut ui, s);
    // The room left for the shadow is part of the surface, so clicks land there too.
    let mut content = keeps_keys::<Capture>(ui.shot(content));
    if s.list_open() {
        // While a list is open a click anywhere is ours, to close it.
        content = content.w_full().h_full().hit();
    }
    rune_kit::root(content, ui.layer)
}

/// The main window: capture where there are no overlays, and the tray's stand-in.
fn main_view(s: &Capture, cx: &mut Cx<Capture>) -> El {
    let mut ui = ui(cx, s.dark, s.mac);
    let Some(found) = &s.fallback else { return capture::window(ui, s) };
    ui.compact = false;
    let page = fallback::page(&mut ui, found, s.fallback_more, true);
    let page = rune::col().w_full().h_full().fill(ui.k.c.bg_base).child(page);
    rune_kit::root(page, ui.layer)
}

fn check_in_view(s: &CheckIn, cx: &mut Cx<CheckIn>) -> El {
    let mut ui = ui(cx, s.dark, s.mac);
    let content = checkin::card(&mut ui, s);
    let content = keeps_keys::<CheckIn>(ui.shot(content));
    rune_kit::root(content, ui.layer)
}

fn settings_view(s: &Settings, cx: &mut Cx<Settings>) -> El {
    let mut ui = ui(cx, s.dark, s.mac);
    ui.compact = false;
    let content = settings::body(&mut ui, s, cx);
    rune_kit::root(content, ui.layer)
}

fn update_view(s: &Update, cx: &mut Cx<Update>) -> El {
    let mut ui = ui(cx, s.dark, s.mac);
    ui.compact = false;
    let content = update::body(&mut ui, s, cx);
    rune_kit::root(content, ui.layer)
}

fn issue_view(s: &IssuePanel, cx: &mut Cx<IssuePanel>) -> El {
    let mut ui = ui(cx, s.dark, s.mac);
    ui.compact = false;
    cx.press_on_return();
    let content = issue::body(&mut ui, s);
    let content = rune::col().w_full().h_full().fill(ui.k.c.bg_base).child(content);
    let content = keeps_keys::<IssuePanel>(content.on_key_preview(|s: &mut IssuePanel, event, _| s.key(event)));
    rune_kit::root(content, ui.layer)
}

fn editor_view(s: &Editor, cx: &mut Cx<Editor>) -> El {
    let mut ui = ui(cx, s.dark, s.mac);
    ui.compact = false;
    let content = editor::view::body(&mut ui, s, cx);
    rune_kit::root(content, ui.layer)
}

/// The global shortcut, where the app holds it itself and so can change it.
type Held = Mutex<Option<(ShortcutId, Shortcut)>>;

/// Takes `keys` in place of what is held; on failure the old keys stay.
fn take_hotkey(app: &AppHandle<Capture>, held: &Held, keys: Shortcut) -> Result<(), ShortcutError> {
    let register = |keys: Shortcut| {
        app.register_shortcut_named(keys, "capture", "Quick capture", |_: &mut Capture, _: &mut Tx| send(Msg::Hotkey))
    };
    let mut held = held.lock().unwrap_or_else(std::sync::PoisonError::into_inner);
    let before = held.take();
    if let Some((id, _)) = &before {
        let _ = app.unregister_shortcut(*id);
    }
    match register(keys.clone()) {
        Ok(id) => {
            *held = Some((id, keys));
            Ok(())
        }
        Err(error) => {
            if let Some((_, old)) = before
                && let Ok(id) = register(old.clone())
            {
                *held = Some((id, old));
            }
            Err(error)
        }
    }
}

struct Surfaces {
    app: AppHandle<Capture>,
    /// Layer-shell panel; elsewhere quick capture is the main window.
    panel: Option<OverlayHandle<Capture>>,
    card: OverlayHandle<CheckIn>,
    settings: AppHandle<Settings>,
    update: AppHandle<Update>,
    issue: AppHandle<IssuePanel>,
    editor: AppHandle<Editor>,
    /// The watch on the file in the editor.
    watched: Mutex<Option<Watch>>,
    tray: Arc<Mutex<Option<Tray>>>,
    /// The taskbar's appearance, where the system reports it.
    taskbar_dark: Arc<Mutex<bool>>,
    last_icon: Mutex<Option<(IconState, bool)>>,
    /// The stand-in window is up.
    standing: AtomicBool,
}

impl Shell for Surfaces {
    fn capture(&self, change: Box<dyn FnOnce(&mut Capture) + Send>) {
        match &self.panel {
            Some(panel) => panel.update(move |s, _| change(s)),
            None => self.app.update(move |s, _| change(s)),
        }
    }

    fn show_capture(&self) {
        let focus = |_: &mut Capture, tx: &mut Tx| tx.focus(capture::ENTRY, true);
        match &self.panel {
            Some(panel) => {
                panel.show();
                panel.request_keys();
                panel.update(focus);
            }
            None => {
                self.app.open();
                self.app.focus();
                self.app.update(focus);
            }
        }
    }

    fn hide_capture(&self) {
        match &self.panel {
            Some(panel) => {
                panel.release_keys();
                panel.hide();
            }
            None => {
                self.standing.store(false, Ordering::Relaxed);
                self.app.close();
            }
        }
    }

    fn check_in(&self, change: Box<dyn FnOnce(&mut CheckIn) + Send>) {
        self.card.update(move |s, _| change(s));
    }

    fn show_check_in(&self) -> bool {
        self.card.show();
        self.card.failure().is_none()
    }

    fn hide_check_in(&self) {
        self.card.release_keys();
        self.card.hide();
    }

    fn focus_check_in(&self) {
        self.card.request_keys();
        self.card.update(|_, tx| tx.focus(checkin::ENTRY, true));
    }

    fn settings(&self, change: Box<dyn FnOnce(&mut Settings) + Send>) {
        self.settings.update(move |s, tx| {
            change(s);
            if let Some(name) = s.data.as_ref().and_then(|d| d.info["name"].as_str()) {
                tx.set_title(format!("Settings — {name}"));
            }
        });
    }

    fn show_settings(&self) {
        self.settings.open();
        self.settings.focus();
        // The keyboard starts in the sidebar, where the arrows change tab.
        self.settings.update(|s, tx| tx.focus(settings::tab_key(s.tab), true));
    }

    fn hide_settings(&self) {
        self.settings.close();
    }

    fn update(&self, change: Box<dyn FnOnce(&mut Update) + Send>) {
        self.update.update(move |s, tx| {
            change(s);
            if let Some(view) = &s.view {
                tx.set_title(view.title());
            }
        });
    }

    fn show_update(&self) {
        self.update.open();
        self.update.focus();
        // The keyboard starts on the main button, so Enter does the obvious thing.
        self.update.update(|_, tx| tx.focus(update::PRIMARY, true));
    }

    fn hide_update(&self) {
        self.update.close();
    }

    fn issue(&self, change: Box<dyn FnOnce(&mut IssuePanel) + Send>) {
        self.issue.update(move |s, tx| {
            let before = std::mem::discriminant(&s.view);
            change(s);
            // The keyboard starts on the main button of each page, so Enter does the obvious thing.
            if std::mem::discriminant(&s.view) != before {
                tx.focus(issue::PRIMARY, true);
            }
        });
    }

    fn show_issue(&self) {
        self.issue.open();
        self.issue.focus();
        self.issue.update(|_, tx| tx.focus(issue::PRIMARY, true));
    }

    fn hide_issue(&self) {
        self.issue.close();
    }

    fn editor(&self, change: Box<dyn FnOnce(&mut Editor) + Send>) {
        self.editor.update(move |s, tx| s.settle(change, tx));
    }

    fn show_editor(&self) {
        self.editor.open();
        self.editor.focus();
        self.editor.update(|_, tx| tx.focus(editor::FIELD, false));
    }

    fn hide_editor(&self) {
        self.editor.close();
    }

    fn watch(&self, file: Option<PathBuf>) {
        let Ok(mut watched) = self.watched.lock() else { return };
        *watched = file.and_then(|file| {
            watch::watch(&file, || send(Msg::Editor(editor::Event::FileChanged)))
                .inspect_err(|error| eprintln!("watch: {error}"))
                .ok()
        });
    }

    fn tray(&self, model: TrayModel, icon: IconState) {
        let Ok(tray) = self.tray.lock() else { return };
        let Some(tray) = tray.as_ref() else { return };
        tray.set_menu(menu(&model));
        tray.set_tooltip(if model.vault.is_empty() { NAME.into() } else { format!("{NAME} · {}", model.vault) });
        let dark = self.taskbar_dark.lock().map(|d| *d).unwrap_or(true);
        if let Ok(mut last) = self.last_icon.lock()
            && *last != Some((icon, dark))
        {
            if let Err(error) = tray.set_icon(tray_icon(icon, dark)) {
                eprintln!("tray icon: {error}");
            }
            *last = Some((icon, dark));
        }
    }

    fn fallback(&self, fallback: Fallback) {
        self.app.update(move |s, _| s.fallback = Some(fallback));
        // Opened once: opening it on every refresh would take the focus each time.
        if !self.standing.swap(true, Ordering::Relaxed) {
            self.app.open();
        }
    }

    fn notify(&self, title: &str, body: &str) {
        let notification = rune_notify::Notification::new("daily-tracker", title).body(body);
        if !rune_notify::post(&notification) {
            eprintln!("could not notify: {title}: {body}");
        }
    }

    fn relaunch(&self) {
        self.app.relaunch();
    }

    fn quit(&self) {
        self.app.quit();
    }
}

fn run_controller(mut controller: Controller<Surfaces>, rx: Receiver<Msg>) {
    loop {
        match rx.recv_timeout(Duration::from_millis(100)) {
            Ok(msg) => {
                controller.tick(Instant::now());
                controller.handle(msg);
            }
            Err(RecvTimeoutError::Timeout) => controller.tick(Instant::now()),
            Err(RecvTimeoutError::Disconnected) => break,
        }
    }
}

/// What the command line asked for.
struct Args {
    dt: PathBuf,
    open: Option<String>,
    /// The note for `--open editor`.
    path: Option<String>,
}

/// The message for `--open`.
fn open_message(what: &str, path: Option<String>) -> Option<Msg> {
    match what {
        "capture" => Some(Msg::OpenCapture(None)),
        "settings" => Some(Msg::OpenSettings),
        "editor" => path.map(Msg::OpenEditor),
        _ => None,
    }
}

fn parse_args(mut given: impl Iterator<Item = std::ffi::OsString>) -> Args {
    let mut found = Args { dt: daily_tracker_app::dt::default_program(), open: None, path: None };
    while let Some(arg) = given.next() {
        match arg.to_str() {
            Some("--dt") => found.dt = given.next().map(PathBuf::from).unwrap_or(found.dt),
            Some("--open") => found.open = given.next().map(|v| v.to_string_lossy().into_owned()),
            Some("--path") => found.path = given.next().map(|v| v.to_string_lossy().into_owned()),
            _ => {}
        }
    }
    found
}

fn main() {
    // Before anything else: an update asks this of a version it has just unpacked, and
    // it must not start the app or reach the one already running.
    if std::env::args_os().skip(1).any(|a| a == "--version") {
        println!("daily-tracker-app {} api {}", ipc::VERSION, ipc::API_VERSION);
        return;
    }
    let args = parse_args(std::env::args_os().skip(1));
    rune::set_app_id(APP_ID);
    if !rune::single_instance(APP_ID) {
        return; // the running app got these arguments
    }

    let (tx, rx) = mpsc::channel();
    let _ = SENDER.set(Mutex::new(tx.clone()));
    let dt: Arc<dyn Dt> = Arc::new(Cli::new(args.dt));
    // Needed before the app is built; the controller reads everything else.
    let hotkey = dt
        .call(&["settings", "get"], None)
        .ok()
        .and_then(|found| found["values"]["hotkey"].as_str().map(str::to_owned));

    // Wayland can't place a window, so quick capture is a layer-shell panel there.
    let wayland = cfg!(target_os = "linux") && std::env::var_os("WAYLAND_DISPLAY").is_some();
    let size = if wayland { FALLBACK } else { window::CAPTURE };
    let spec = AppSpec { fonts: FONTS, families: FAMILIES, ..AppSpec::new(NAME, size, Capture::default, main_view) };
    let mac = cfg!(target_os = "macos");
    let accelerator = hotkey.clone().unwrap_or_else(|| default_accelerator(mac).into());
    let mut app = App::new(spec).with_state(Capture::connected(tx.clone())).chrome(FRAME).windowless();
    // Elsewhere this window is quick capture, which is only as tall as what it shows.
    if !wayland {
        app = app.fit_content_height();
    }
    // On Wayland the portal takes it once, and the compositor decides the keys.
    if wayland {
        app = app.global_shortcut_named(&accelerator, "capture", "Quick capture", |_: &mut Capture, _: &mut Tx| {
            send(Msg::Hotkey)
        });
    }
    let mut app = app
        .on_open_args(|_: &mut Capture, launch: LaunchArgs, _: &mut Tx| {
            let asked = parse_args(launch.args.into_iter());
            if let Some(msg) = asked.open.and_then(|what| open_message(&what, asked.path)) {
                send(msg);
            }
        })
        .on_close_request(|s: &mut Capture, tx: &mut Tx| {
            if s.fallback.is_none() {
                send(Msg::Capture(capture::Event::Close));
                return CloseResponse::Close;
            }
            // Closing the stand-in for the tray ends the app, so ask.
            let answer = MessageDialog::warning("Quit? Check-ins stop until you reopen.")
                .button(MessageButton::destructive("Quit"))
                .button(MessageButton::cancel("Cancel"))
                .show();
            if answer.is_none_or(|picked| picked == 0) {
                tx.quit();
                CloseResponse::Close
            } else {
                CloseResponse::Defer
            }
        });

    let keys = OverlayOptions { keys: KeyPolicy::Exclusive, input: OverlayInput::All, ..OverlayOptions::default() };
    let panel = wayland.then(|| {
        let options = OverlayOptions { input: OverlayInput::Regions, ..keys.clone() };
        let mut overlay = OverlaySpec::new("daily-tracker-capture", CAPTURE_SURFACE, capture_view).options(options);
        overlay.edge = ScreenEdge::Top;
        overlay.align = Align::Center;
        overlay.margin = 96.0;
        overlay.inset = 0.0;
        overlay.on_key = Some(|s: &mut Capture, event: &KeyEvent, tx: &mut Tx| s.key(event, tx));
        app.overlay(overlay, Capture::connected(tx.clone()))
    });
    let mut overlay =
        OverlaySpec::new("daily-tracker-checkin", CHECK_IN_SURFACE, check_in_view).options(keys).fit_content_height();
    overlay.edge = ScreenEdge::Bottom;
    overlay.align = Align::End;
    overlay.margin = 0.0;
    overlay.inset = 0.0;
    overlay.on_key = Some(|s: &mut CheckIn, event: &KeyEvent, _: &mut Tx| s.key(event));
    let card = app.overlay(overlay, CheckIn::connected(tx.clone()));

    let spec = AppSpec {
        fonts: FONTS,
        families: FAMILIES,
        min_size: Some(SETTINGS_SMALLEST),
        ..AppSpec::new("Settings", window::SETTINGS, Settings::default, settings_view)
    };
    let mut state = Settings::connected(tx.clone());
    state.wayland = wayland;
    let held = Arc::new(Held::default());
    if !wayland {
        let (app, held) = (app.handle(), held.clone());
        state.binder = Some(Arc::new(move |keys: Option<&Shortcut>| {
            let keys = match keys {
                Some(keys) => keys.clone(),
                None => default_accelerator(mac).parse().map_err(|_| ShortcutError::NotRunning)?,
            };
            take_hotkey(&app, &held, keys)
        }));
    }
    let page = App::new(spec).with_state(state).chrome(FRAME).windowless().float_on_open().on_close_request(
        |_: &mut Settings, _: &mut Tx| {
            send(Msg::Settings(settings::Event::Closed));
            CloseResponse::Close
        },
    );
    let (preferences, _) = app.window(WindowSpec::from_app("settings", page));

    let spec = AppSpec {
        fonts: FONTS,
        families: FAMILIES,
        ..AppSpec::new("Update — daily-tracker", window::UPDATE, Update::default, update_view)
    };
    let page = App::new(spec)
        .with_state(Update::connected(tx.clone()))
        .chrome(FRAME)
        .windowless()
        .float_on_open()
        .on_close_request(|_: &mut Update, _: &mut Tx| {
            send(Msg::Update(update::Event::Closed));
            CloseResponse::Close
        });
    let (updates, _) = app.window(WindowSpec::from_app("update", page));

    let spec = AppSpec {
        fonts: FONTS,
        families: FAMILIES,
        ..AppSpec::new("Needs attention — daily-tracker", window::ISSUE, IssuePanel::default, issue_view)
    };
    let page = App::new(spec)
        .with_state(IssuePanel::connected(tx.clone()))
        .chrome(FRAME)
        .windowless()
        .float_on_open()
        .on_close_request(|_: &mut IssuePanel, _: &mut Tx| {
            send(Msg::Issue(issue::Event::Closed));
            CloseResponse::Close
        });
    let (issues, _) = app.window(WindowSpec::from_app("issue", page));

    let spec = AppSpec {
        fonts: FONTS,
        families: FAMILIES,
        min_size: Some(window::EDITOR_MIN),
        ..AppSpec::new("daily-tracker", window::EDITOR, Editor::default, editor_view)
    };
    let page = App::new(spec).with_state(Editor::connected(tx.clone())).chrome(FRAME).windowless().on_close_request(
        |_: &mut Editor, _: &mut Tx| {
            send(Msg::Editor(editor::Event::Closed));
            CloseResponse::Close
        },
    );
    let (editors, _) = app.window(WindowSpec::from_app("editor", page));

    let identity = rune_notify::Identity::new(APP_ID, NAME);
    if let Err(error) = rune_notify::register(&identity) {
        eprintln!("notifications: {error}");
    }
    rune_notify::on_click(|_| send(Msg::NotificationClicked));

    let tray = Arc::new(Mutex::new(None));
    let taskbar_dark = Arc::new(Mutex::new(true));
    let dark = taskbar_dark.clone();
    let spec =
        TraySpec::new(APP_ID, NAME, tray_icon(IconState::Normal, true)).tooltip(NAME).menu(menu(&TrayModel::default()));
    let created = Tray::new(spec, move |event| match event {
        TrayEvent::Menu(id) => send(Msg::Tray(id)),
        TrayEvent::Activate { .. } => send(Msg::OpenCapture(None)),
        TrayEvent::HostChanged(false) => send(Msg::NoTray),
        TrayEvent::ThemeChanged(now) => {
            if let Ok(mut dark) = dark.lock() {
                *dark = now;
            }
        }
        _ => {}
    });
    match created {
        Ok(found) => *tray.lock().expect("a new lock") = Some(found),
        Err(error) => {
            eprintln!("no tray: {error}");
            send(Msg::NoTray);
        }
    }
    // What `dt doctor` learns about this desktop by asking.
    let health = Arc::new(ipc::Health::default());

    // A tray that nothing shows is as good as none; give the host time to answer.
    let shown = tray.clone();
    let answered = health.clone();
    std::thread::spawn(move || {
        std::thread::sleep(Duration::from_secs(3));
        let Ok(tray) = shown.lock() else { return };
        match tray.as_ref().map(Tray::host_shown) {
            Some(Some(false)) => send(Msg::NoTray),
            Some(_) => answered.set_tray(true),
            None => {} // it could not be made, which has been said
        }
    });

    #[cfg(target_os = "linux")]
    {
        let dark = taskbar_dark.clone();
        daily_tracker_app::appearance::watch(move |scheme| {
            if let Ok(mut dark) = dark.lock() {
                // Bars are usually dark, so only a clear preference for light counts.
                *dark = scheme.unwrap_or(true);
            }
            send(Msg::SystemTheme(scheme));
        });
    }

    match ipc::listen(&ipc::endpoint()) {
        Ok(listener) => ipc::serve_forever(listener, tx.clone(), health.clone()),
        Err(error) => eprintln!("dt capture will not reach this app: {error}"),
    }

    let handle = app.handle();
    let surfaces = Surfaces {
        app: handle.clone(),
        panel,
        card,
        settings: preferences.clone(),
        update: updates,
        issue: issues,
        editor: editors,
        watched: Mutex::new(None),
        tray,
        taskbar_dark,
        last_icon: Mutex::new(None),
        standing: AtomicBool::new(false),
    };
    let idle = Idle::start();
    let spawn: Box<dyn Fn(Job) + Send> = Box::new(|job| {
        std::thread::spawn(job);
    });
    let mut controller = Controller::new(
        dt,
        surfaces,
        tx.clone(),
        spawn,
        Box::new(move || idle.seconds()),
        Drafts::new(Drafts::default_folder()),
        Instant::now(),
    );
    let label = hotkey.unwrap_or_else(|| default_hotkey(cfg!(target_os = "macos")).into());
    controller.hotkey = Some(label);
    controller.health = health.clone();

    // Start once the event loop runs, so the first updates have somewhere to go.
    let waiting = Mutex::new(Some((controller, rx)));
    let errors = handle.clone();
    handle.update(move |_, _| {
        // Elsewhere it is registered here, keeping the id so Settings can change it.
        if !wayland {
            match accelerator.parse() {
                Ok(keys) => {
                    if let Err(error) = take_hotkey(&errors, &held, keys) {
                        eprintln!("hotkey: {error}");
                        health.set_hotkey_error(error.to_string());
                    }
                }
                Err(_) => {
                    eprintln!("hotkey: {accelerator} is not a shortcut");
                    health.set_hotkey_error(format!("{accelerator} is not a shortcut"));
                }
            }
        }
        for error in errors.take_shortcut_errors() {
            eprintln!("hotkey: {error:?}");
            health.set_hotkey_error(format!("{error:?}"));
        }
        if let Some((controller, rx)) = waiting.lock().ok().and_then(|mut w| w.take()) {
            std::thread::spawn(move || run_controller(controller, rx));
        }
    });
    if let Some(msg) = args.open.and_then(|what| open_message(&what, args.path)) {
        send(msg);
    }
    app.run();
}
