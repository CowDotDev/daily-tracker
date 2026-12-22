//! The stub without a console window: `daily-tracker.exe` and `dtw.exe` on Windows.

#![cfg_attr(windows, windows_subsystem = "windows")]

#[path = "../stub.rs"]
mod stub;

fn main() -> std::process::ExitCode {
    stub::run()
}
