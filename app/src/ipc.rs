//! The app's own channel for `dt` (plan §12.6): one JSON line in, one out. Rune's
//! single instance only forwards a launch's arguments, so this sits beside it.

use std::io::{self, BufRead, BufReader, Read, Write};
use std::sync::Arc;
use std::sync::mpsc::Sender;

use interprocess::local_socket::{GenericFilePath, Listener, ListenerOptions, Stream, prelude::*};
use serde_json::{Value, json};

use crate::controller::Msg;

pub const API_VERSION: u64 = 2;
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

/// What one request means, and the answer to it.
pub fn handle(line: &str) -> (Value, Option<Msg>) {
    let refuse = |error: &str| (json!({"ok": false, "error": error, "api_version": API_VERSION}), None);
    let Ok(message) = serde_json::from_str::<Value>(line) else { return refuse("bad_message") };
    if message["api_version"].as_u64() != Some(API_VERSION) {
        return refuse("api_version");
    }
    let msg = match message["cmd"].as_str() {
        Some("open_capture") => Msg::OpenCapture(message["kind"].as_str().map(str::to_owned)),
        Some("reload_status" | "reload_settings") => Msg::Reload,
        Some("restart") => Msg::Relaunch,
        // The editor arrives in Phase 12; `dt` falls back to the system one.
        Some("open_editor") => return refuse("unsupported"),
        _ => return refuse("unknown_cmd"),
    };
    (json!({"ok": true, "api_version": API_VERSION}), Some(msg))
}

fn serve(mut stream: Stream, tx: &Sender<Msg>) -> io::Result<()> {
    // Not every platform can time a read out; each client has its own thread regardless.
    let _ = stream.set_recv_timeout(Some(std::time::Duration::from_secs(2)));
    let mut line = String::new();
    BufReader::new((&mut stream).take(MAX_LINE)).read_line(&mut line)?;
    if line.is_empty() {
        return Ok(()); // a liveness probe
    }
    let (answer, msg) = if line.ends_with('\n') { handle(&line) } else { handle("") };
    stream.write_all(format!("{answer}\n").as_bytes())?;
    stream.flush()?;
    if let Some(msg) = msg {
        let _ = tx.send(msg);
    }
    Ok(())
}

/// Serves in the background until the process ends.
pub fn serve_forever(listener: Listener, tx: Sender<Msg>) {
    let tx = Arc::new(std::sync::Mutex::new(tx));
    std::thread::spawn(move || {
        for stream in listener.incoming() {
            let Ok(stream) = stream else {
                std::thread::sleep(std::time::Duration::from_millis(100));
                continue;
            };
            let Ok(sender) = tx.lock().map(|t| t.clone()) else { continue };
            std::thread::spawn(move || {
                if let Err(error) = serve(stream, &sender) {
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
        let (answer, msg) = handle(r#"{"cmd": "open_capture", "api_version": 2, "kind": "todo"}"#);
        assert_eq!(answer["ok"], true);
        assert!(matches!(msg, Some(Msg::OpenCapture(Some(kind))) if kind == "todo"));
        for (line, error) in [
            (r#"{"cmd": "open_capture", "api_version": 3}"#, "api_version"),
            (r#"{"cmd": "format_disk", "api_version": 2}"#, "unknown_cmd"),
            (r#"{"cmd": "open_editor", "api_version": 2}"#, "unsupported"),
            ("not json", "bad_message"),
        ] {
            let (answer, msg) = handle(line);
            assert_eq!(answer["error"], error, "{line}");
            assert!(msg.is_none());
        }
    }

    #[cfg(unix)]
    #[test]
    fn a_stale_socket_is_replaced_and_a_live_one_is_not() {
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
