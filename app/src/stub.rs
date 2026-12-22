//! The Windows launcher stubs. A running program cannot be overwritten there, so the
//! stable `dt.exe` and `daily-tracker.exe` never change: each reads `current.txt` beside
//! itself, which names the version folder, and starts the program inside it
//! (`platform/layout.py`). Standard library only, so a stub stays small and unchanging.
//!
//! Not yet run on Windows.

use std::ffi::OsStr;
use std::path::{Path, PathBuf};
use std::process::{Command, ExitCode};

/// What a stub with this name starts, and whether it waits for it.
fn target(stub: &OsStr, version_folder: &Path) -> (PathBuf, bool) {
    let name = Path::new(stub).file_stem().unwrap_or_default().to_string_lossy().to_ascii_lowercase();
    match name.as_str() {
        // `dtw` is `dt` with no console window, for the scheduled jobs.
        "dt" | "dtw" => (version_folder.join("core").join("bin").join("dt.exe"), true),
        _ => (version_folder.join("app").join("daily-tracker-app.exe"), false),
    }
}

pub fn run() -> ExitCode {
    let Ok(own) = std::env::current_exe() else { return ExitCode::from(127) };
    let Ok(folder) = std::fs::read_to_string(own.with_file_name("current.txt")) else {
        eprintln!("daily-tracker is not installed: current.txt is missing");
        return ExitCode::from(127);
    };
    let (program, waits) = target(own.file_name().unwrap_or_default(), Path::new(folder.trim()));
    let mut command = Command::new(&program);
    command.args(std::env::args_os().skip(1));
    #[cfg(windows)]
    if !own.file_stem().is_some_and(|n| n.eq_ignore_ascii_case("dt")) {
        use std::os::windows::process::CommandExt;
        command.creation_flags(0x0800_0000); // CREATE_NO_WINDOW
    }
    let started = if waits {
        command.status().map(|status| ExitCode::from(status.code().map_or(1, |c| c.clamp(0, 255) as u8)))
    } else {
        command.spawn().map(|_| ExitCode::SUCCESS)
    };
    started.unwrap_or_else(|error| {
        eprintln!("cannot start {}: {error}", program.display());
        ExitCode::from(127)
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn each_stub_starts_its_own_program() {
        let folder = Path::new("versions/1.0.0");
        let found = |stub: &str| target(OsStr::new(stub), folder);
        assert_eq!(found("dt.exe"), (folder.join("core/bin/dt.exe"), true));
        assert_eq!(found("DTW.EXE"), (folder.join("core/bin/dt.exe"), true));
        assert_eq!(found("daily-tracker.exe"), (folder.join("app/daily-tracker-app.exe"), false));
    }
}
