//! Running `dt`. Everything the app knows or changes goes through here.

use std::io::{Read, Write};
use std::path::PathBuf;
use std::process::{Command, Stdio};
use std::time::{Duration, Instant};

pub use serde_json::Value;

/// How long a command may take before the app gives up on it.
const TIMEOUT: Duration = Duration::from_secs(30);
/// A flow asks the model, up to three times at two minutes each, and may first wait for
/// another `dt` that is writing the same thing.
const LONG_TIMEOUT: Duration = Duration::from_secs(12 * 60);

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct DtError {
    pub code: String,
    pub message: String,
}

impl DtError {
    pub fn new(code: &str, message: impl Into<String>) -> Self {
        DtError { code: code.into(), message: message.into() }
    }
}

/// `dt --json <args>`. Text from the user goes on stdin, never on the command line.
pub trait Dt: Send + Sync {
    fn call(&self, args: &[&str], stdin: Option<&str>) -> Result<Value, DtError>;

    /// The same, for a command that writes a briefing and so takes as long as it takes.
    fn call_long(&self, args: &[&str]) -> Result<Value, DtError> {
        self.call(args, None)
    }
}

/// The `dt` to run when the command line does not name one: `DT_BIN`, else the
/// installer's stable path, which the desktop's PATH may not include, else `dt`.
pub fn default_program() -> PathBuf {
    program_from(|name| std::env::var_os(name).filter(|v| !v.is_empty()), |path| path.is_file())
}

fn program_from(
    var: impl Fn(&str) -> Option<std::ffi::OsString>,
    exists: impl Fn(&std::path::Path) -> bool,
) -> PathBuf {
    if let Some(set) = var("DT_BIN") {
        return set.into();
    }
    // Must match `platform/layout.py`.
    let stable = if cfg!(windows) {
        var("LOCALAPPDATA").map(|local| PathBuf::from(local).join("Programs/daily-tracker/dt.exe"))
    } else {
        var("XDG_BIN_HOME")
            .map(PathBuf::from)
            .or_else(|| var("HOME").map(|home| PathBuf::from(home).join(".local/bin")))
            .map(|folder| folder.join("dt"))
    };
    stable.filter(|path| exists(path)).unwrap_or_else(|| "dt".into())
}

pub struct Cli {
    program: PathBuf,
}

impl Cli {
    pub fn new(program: PathBuf) -> Self {
        Cli { program }
    }
}

/// Reads the one JSON object `dt` prints.
pub fn parse(stdout: &str, stderr: &str) -> Result<Value, DtError> {
    let line = stdout.lines().rev().find(|line| !line.trim().is_empty()).unwrap_or_default();
    let Ok(value) = serde_json::from_str::<Value>(line) else {
        let said = stderr.lines().rev().find(|line| !line.trim().is_empty());
        return Err(DtError::new("bad_reply", said.unwrap_or("dt gave no answer")));
    };
    if value["ok"].as_bool() == Some(true) {
        return Ok(value);
    }
    let error = &value["error"];
    Err(DtError::new(
        error["code"].as_str().unwrap_or("failed"),
        error["message"].as_str().unwrap_or("dt could not do that"),
    ))
}

fn drain(pipe: Option<impl Read + Send + 'static>) -> std::thread::JoinHandle<String> {
    std::thread::spawn(move || {
        let mut bytes = Vec::new();
        if let Some(mut pipe) = pipe {
            let _ = pipe.read_to_end(&mut bytes);
        }
        String::from_utf8_lossy(&bytes).into_owned()
    })
}

impl Dt for Cli {
    fn call(&self, args: &[&str], stdin: Option<&str>) -> Result<Value, DtError> {
        self.run(args, stdin, TIMEOUT)
    }

    fn call_long(&self, args: &[&str]) -> Result<Value, DtError> {
        self.run(args, None, LONG_TIMEOUT)
    }
}

impl Cli {
    fn run(&self, args: &[&str], stdin: Option<&str>, timeout: Duration) -> Result<Value, DtError> {
        let mut command = Command::new(&self.program);
        command.arg("--json").args(args);
        command.stdin(if stdin.is_some() { Stdio::piped() } else { Stdio::null() });
        command.stdout(Stdio::piped()).stderr(Stdio::piped());
        #[cfg(windows)]
        {
            use std::os::windows::process::CommandExt;
            command.creation_flags(0x0800_0000); // CREATE_NO_WINDOW
        }
        let mut child = command
            .spawn()
            .map_err(|e| DtError::new("no_dt", format!("cannot run {}: {e}", self.program.display())))?;
        let out = drain(child.stdout.take());
        let err = drain(child.stderr.take());
        if let (Some(text), Some(mut pipe)) = (stdin, child.stdin.take()) {
            // A command that failed early closes the pipe; its JSON says why.
            let _ = pipe.write_all(text.as_bytes());
        }
        let started = Instant::now();
        while child.try_wait().map_err(|e| DtError::new("no_dt", e.to_string()))?.is_none() {
            if started.elapsed() > timeout {
                let _ = child.kill();
                let _ = child.wait();
                return Err(DtError::new("timeout", "dt did not answer"));
            }
            std::thread::sleep(Duration::from_millis(5));
        }
        parse(&out.join().unwrap_or_default(), &err.join().unwrap_or_default())
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn replies_are_read_from_the_last_line() {
        let ok = parse("noise\n{\"ok\": true, \"n\": 1}\n", "").expect("a reply");
        assert_eq!(ok["n"], 1);
        let failed = parse(r#"{"ok": false, "error": {"code": "locked", "message": "busy"}}"#, "");
        assert_eq!(failed, Err(DtError::new("locked", "busy")));
        assert_eq!(parse("", "Traceback\nboom\n"), Err(DtError::new("bad_reply", "boom")));
    }

    #[cfg(unix)]
    #[test]
    fn the_installed_dt_is_found_without_a_path() {
        let vars = |name: &str| (name == "HOME").then(|| "/home/sam".into());
        assert_eq!(program_from(vars, |_| true), PathBuf::from("/home/sam/.local/bin/dt"));
        assert_eq!(program_from(vars, |_| false), PathBuf::from("dt"));
        let set = |name: &str| (name == "DT_BIN").then(|| "/opt/dt".into());
        assert_eq!(program_from(set, |_| true), PathBuf::from("/opt/dt"));
    }

    #[test]
    fn a_missing_program_is_reported() {
        let error = Cli::new("/no/such/dt".into()).call(&["status"], None).expect_err("no program");
        assert_eq!(error.code, "no_dt");
    }
}
