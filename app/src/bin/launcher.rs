//! The console stub: installed as `dt.exe` on Windows.

#[path = "../stub.rs"]
mod stub;

fn main() -> std::process::ExitCode {
    stub::run()
}
