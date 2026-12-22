//! The system's light or dark preference, on Linux.
//!
//! Rune follows the XDG portal for ordinary windows, but a visible overlay is not
//! redrawn on a change, and the tray needs the answer while nothing is on screen.
//! So the app asks the portal itself. macOS tints a template tray icon by itself
//! and Windows reports the taskbar through the tray.

#[cfg(target_os = "linux")]
pub use linux::watch;

/// `gdbus` prints the portal's answer as `(<uint32 2>,)`, or nested once more.
/// 1 prefers dark, 2 prefers light, 0 says nothing.
#[cfg_attr(not(target_os = "linux"), allow(dead_code))]
fn prefers_dark(reply: &str) -> Option<bool> {
    match reply.split("uint32 ").nth(1)?.chars().next()? {
        '1' => Some(true),
        '2' => Some(false),
        _ => None,
    }
}

#[cfg(target_os = "linux")]
mod linux {
    use std::process::Command;
    use std::time::Duration;

    const EVERY: Duration = Duration::from_secs(10);

    fn ask() -> Option<bool> {
        let reply = Command::new("gdbus")
            .args(["call", "--session", "--timeout", "3", "--dest", "org.freedesktop.portal.Desktop"])
            .args(["--object-path", "/org/freedesktop/portal/desktop"])
            .args(["--method", "org.freedesktop.portal.Settings.Read"])
            .args(["org.freedesktop.appearance", "color-scheme"])
            .output()
            .ok()?;
        reply.status.success().then(|| super::prefers_dark(&String::from_utf8_lossy(&reply.stdout))).flatten()
    }

    /// Calls `changed` with the answer now and whenever it differs later. `None` when
    /// there is no portal or it has no preference.
    pub fn watch(mut changed: impl FnMut(Option<bool>) + Send + 'static) {
        std::thread::spawn(move || {
            let mut last = None;
            loop {
                let dark = ask();
                if last != Some(dark) {
                    changed(dark);
                    last = Some(dark);
                }
                std::thread::sleep(EVERY);
            }
        });
    }
}

#[cfg(test)]
mod tests {
    use super::prefers_dark;

    #[test]
    fn the_portals_answer_is_read() {
        assert_eq!(prefers_dark("(<<uint32 2>>,)\n"), Some(false));
        assert_eq!(prefers_dark("(<uint32 1>,)"), Some(true));
        assert_eq!(prefers_dark("(<uint32 0>,)"), None);
        assert_eq!(prefers_dark(""), None);
    }
}
