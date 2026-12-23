//! The app's own channel for `dt` (plan §12.6): one JSON line in, one out. Rune's
//! single instance only forwards a launch's arguments, so this sits beside it.

use std::io::{self, BufRead, BufReader, Read, Write};
use std::sync::mpsc::Sender;
use std::sync::{Arc, Mutex};

use interprocess::local_socket::{GenericFilePath, Listener, ListenerOptions, Stream, prelude::*};
use serde_json::{Value, json};

use crate::controller::Msg;

pub const API_VERSION: u64 = 10;
/// What `--version` and `hello` say this app is.
pub const VERSION: &str = env!("CARGO_PKG_VERSION");
const MAX_LINE: u64 = 64 * 1024;

/// Must match `platform/ipc.py`.
pub fn endpoint() -> String {
    if let Ok(set) = std::env::var("DT_SOCKET") {
        return set;
    }
    if cfg!(windows) {
        return format!(r"\\.\pipe\daily-tracker-{}", std::env::var("USERNAME").unwrap_or_default());
    }
    if !cfg!(target_os = "macos")
        && let Some(runtime) = std::env::var_os("XDG_RUNTIME_DIR").filter(|v| !v.is_empty())
    {
        return std::path::Path::new(&runtime).join("daily-tracker.sock").to_string_lossy().into_owned();
    }
    // Drafts live in `<state>/app`; `dt` looks for the socket in `<state>`.
    let drafts = crate::draft::Drafts::default_folder();
    drafts.parent().unwrap_or(&drafts).join("app.sock").to_string_lossy().into_owned()
}

pub fn listen(path: &str) -> io::Result<Listener> {
    let create = || ListenerOptions::new().name(path.to_fs_name::<GenericFilePath>()?).create_sync();
    match create() {
        // A socket file left by a crash. Remove it only if nothing answers on it.
        Err(e) if cfg!(unix) && e.kind() == io::ErrorKind::AddrInUse => {
            if Stream::connect(path.to_fs_name::<GenericFilePath>()?).is_ok() {
                return Err(e);
            }
            std::fs::remove_file(path)?;
            create()
        }
        other => other,
    }
}

/// What an update asks a running app about, kept current by the controller.
#[derive(Debug, Default)]
pub struct Health {
    state: Mutex<State>,
}

#[derive(Debug, Default)]
struct State {
    /// Why the app should not be restarted right now.
    busy: Option<String>,
    /// Whether this app and its `dt` understand each other; `None` until asked.
    dt_ok: Option<bool>,
    /// The vault the app works in, once `dt` has said.
    vault_id: String,
    /// Whether this desktop shows the tray icon; `None` until known.
    tray: Option<bool>,
    /// Why the app has no global hotkey, if the desktop refused it.
    hotkey_error: Option<String>,
}

impl Health {
    fn state(&self) -> std::sync::MutexGuard<'_, State> {
        self.state.lock().unwrap_or_else(std::sync::PoisonError::into_inner)
    }

    pub fn set_busy(&self, why: Option<&str>) {
        self.state().busy = why.map(str::to_owned);
    }

    pub fn set_vault(&self, vault_id: &str) {
        vault_id.clone_into(&mut self.state().vault_id);
    }

    pub fn set_dt_ok(&self, ok: bool) {
        self.state().dt_ok = Some(ok);
    }

    pub fn set_tray(&self, shown: bool) {
        self.state().tray = Some(shown);
    }

    pub fn set_hotkey_error(&self, why: String) {
        self.state().hotkey_error = Some(why);
    }
}

/// What one request means, and the answer to it.
pub fn handle(line: &str, health: &Health) -> (Value, Option<Msg>) {
    let refuse = |error: &str| (json!({"ok": false, "error": error, "api_version": API_VERSION}), None);
    let Ok(message) = serde_json::from_str::<Value>(line) else { return refuse("bad_message") };
    // An update talks to the version it is replacing, and to the one it just installed,
    // so these two are answered whatever `dt` speaks.
    match message["cmd"].as_str() {
        Some("hello") => {
            let state = health.state();
            let answer = json!({"ok": true, "api_version": API_VERSION, "version": VERSION,
                                "pid": std::process::id(), "busy": state.busy, "dt_ok": state.dt_ok,
                                "tray": state.tray, "hotkey_error": state.hotkey_error});
            return (answer, None);
        }
        Some("quit") => return (json!({"ok": true, "api_version": API_VERSION}), Some(Msg::Quit)),
        _ => {}
    }
    if message["api_version"].as_u64() != Some(API_VERSION) {
        return refuse("api_version");
    }
    let msg = match message["cmd"].as_str() {
        Some("open_capture") => Msg::OpenCapture(message["kind"].as_str().map(str::to_owned)),
        Some("reload_status" | "reload_settings") => Msg::Reload,
        Some("restart") => Msg::Relaunch,
        Some("open_editor") => {
            let Some(path) = message["path"].as_str().filter(|p| !p.is_empty()) else { return refuse("bad_message") };
            // A path in another vault would open the wrong file.
            let ours = health.state().vault_id.clone();
            let theirs = message["vault_id"].as_str().unwrap_or_default();
            if !ours.is_empty() && !theirs.is_empty() && ours != theirs {
                return refuse("other_vault");
            }
            Msg::OpenEditor(path.to_owned())
        }
        _ => return refuse("unknown_cmd"),
    };
    (json!({"ok": true, "api_version": API_VERSION}), Some(msg))
}

fn serve(mut stream: Stream, tx: &Sender<Msg>, health: &Health) -> io::Result<()> {
    // Not every platform can time a read out; each client has its own thread regardless.
    let _ = stream.set_recv_timeout(Some(std::time::Duration::from_secs(2)));
    let mut line = String::new();
    BufReader::new((&mut stream).take(MAX_LINE)).read_line(&mut line)?;
    if line.is_empty() {
        return Ok(()); // a liveness probe
    }
    let (answer, msg) = if line.ends_with('\n') { handle(&line, health) } else { handle("", health) };
    stream.write_all(format!("{answer}\n").as_bytes())?;
    stream.flush()?;
    if let Some(msg) = msg {
        let _ = tx.send(msg);
    }
    Ok(())
}

/// Serves in the background until the process ends.
pub fn serve_forever(listener: Listener, tx: Sender<Msg>, health: Arc<Health>) {
    let tx = Arc::new(Mutex::new(tx));
    std::thread::spawn(move || {
        for stream in listener.incoming() {
            let Ok(stream) = stream else {
                std::thread::sleep(std::time::Duration::from_millis(100));
                continue;
            };
            let Ok(sender) = tx.lock().map(|t| t.clone()) else { continue };
            let health = health.clone();
            std::thread::spawn(move || {
                if let Err(error) = serve(stream, &sender, &health) {
                    eprintln!("ipc: {error}");
                }
            });
        }
    });
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn requests_are_checked_before_anything_happens() {
        let health = Health::default();
        let (answer, msg) = handle(r#"{"cmd": "open_capture", "api_version": 10, "kind": "todo"}"#, &health);
        assert_eq!(answer["ok"], true);
        assert!(matches!(msg, Some(Msg::OpenCapture(Some(kind))) if kind == "todo"));
        for (line, error) in [
            (r#"{"cmd": "open_capture", "api_version": 4}"#, "api_version"),
            (r#"{"cmd": "format_disk", "api_version": 10}"#, "unknown_cmd"),
            (r#"{"cmd": "open_editor", "api_version": 10}"#, "bad_message"),
            ("not json", "bad_message"),
        ] {
            let (answer, msg) = handle(line, &health);
            assert_eq!(answer["error"], error, "{line}");
            assert!(msg.is_none());
        }
    }

    #[test]
    fn a_note_is_opened_only_in_the_apps_vault() {
        let health = Health::default();
        health.set_vault("abc");
        let ask = |vault: &str| {
            handle(
                &format!(r#"{{"cmd": "open_editor", "api_version": 10, "vault_id": "{vault}", "path": "Notes/x.md"}}"#),
                &health,
            )
        };
        assert!(matches!(ask("abc").1, Some(Msg::OpenEditor(path)) if path == "Notes/x.md"));
        assert_eq!(ask("zzz").0["error"], "other_vault");
    }

    #[test]
    fn an_update_is_answered_whatever_version_asks() {
        let health = Health::default();
        let hello = |health: &Health| handle(r#"{"cmd": "hello", "api_version": 109}"#, health).0;
        let first = hello(&health);
        assert_eq!((&first["ok"], &first["version"]), (&json!(true), &json!(VERSION)));
        assert_eq!((&first["busy"], &first["dt_ok"]), (&Value::Null, &Value::Null));
        health.set_busy(Some("a check-in is open"));
        health.set_dt_ok(true);
        health.set_tray(false);
        health.set_hotkey_error("taken".to_owned());
        let second = hello(&health);
        assert_eq!((&second["tray"], &second["hotkey_error"]), (&json!(false), &json!("taken")));
        assert_eq!((&second["busy"], &second["dt_ok"]), (&json!("a check-in is open"), &json!(true)));
        let (_, msg) = handle(r#"{"cmd": "quit", "api_version": 109}"#, &health);
        assert!(matches!(msg, Some(Msg::Quit)));
    }

    #[cfg(unix)]
    #[test]
    fn a_stale_socket_is_replaced_and_a_live_one_is_not() {
        let _alone = crate::one_at_a_time();
        let path = std::env::temp_dir().join(format!("dt-ipc-{}.sock", std::process::id()));
        let path = path.to_str().expect("a UTF-8 path");
        let _ = std::fs::remove_file(path);
        drop(std::os::unix::net::UnixListener::bind(path).expect("a socket to abandon"));
        let live = listen(path).expect("the stale file is replaced");
        assert_eq!(listen(path).expect_err("one server only").kind(), io::ErrorKind::AddrInUse);
        drop(live);
        let _ = std::fs::remove_file(path);
    }
}
