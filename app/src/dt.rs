//! Running `dt`. Everything the app knows or changes goes through here.

use std::io::{BufRead, BufReader, Read, Write};
use std::path::PathBuf;
use std::process::{Command, Stdio};
use std::sync::mpsc::{self, Sender};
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

    /// [`Dt::call_long`] for a command run with `--progress`: each step it says it has
    /// started is passed to `on_step` as it comes, before the reply.
    fn call_steps(&self, args: &[&str], on_step: &mut dyn FnMut(&Value)) -> Result<Value, DtError> {
        let _ = on_step;
        self.call_long(args)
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

/// Sends each line of a pipe as it comes, and returns all of it at the end.
fn follow(pipe: Option<impl Read + Send + 'static>, lines: Sender<String>) -> std::thread::JoinHandle<String> {
    std::thread::spawn(move || {
        let mut all = String::new();
        let mut bytes = Vec::new();
        if let Some(pipe) = pipe {
            let mut pipe = BufReader::new(pipe);
            while pipe.read_until(b'\n', &mut bytes).is_ok_and(|read| read > 0) {
                let line = String::from_utf8_lossy(&bytes).into_owned();
                let _ = lines.send(line.clone());
                all.push_str(&line);
                bytes.clear();
            }
        }
        all
    })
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
        self.run(args, stdin, TIMEOUT, &mut |_| {})
    }

    fn call_long(&self, args: &[&str]) -> Result<Value, DtError> {
        self.run(args, None, LONG_TIMEOUT, &mut |_| {})
    }

    fn call_steps(&self, args: &[&str], on_step: &mut dyn FnMut(&Value)) -> Result<Value, DtError> {
        self.run(args, None, LONG_TIMEOUT, on_step)
    }
}

impl Cli {
    fn run(
        &self,
        args: &[&str],
        stdin: Option<&str>,
        timeout: Duration,
        on_step: &mut dyn FnMut(&Value),
    ) -> Result<Value, DtError> {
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
        let (said, lines) = mpsc::channel();
        let out = follow(child.stdout.take(), said);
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
            if let Ok(line) = lines.recv_timeout(Duration::from_millis(5)) {
                step(&line, on_step);
            } else {
                // The pipe may close a moment before the process is gone.
                std::thread::sleep(Duration::from_millis(1));
            }
        }
        // The reader can be behind the exit: once it is done, every line has been sent.
        let out = out.join().unwrap_or_default();
        lines.try_iter().for_each(|line| step(&line, on_step));
        parse(&out, &err.join().unwrap_or_default())
    }
}

/// A line of `--progress`: an object that names a step, unlike the reply.
fn step(line: &str, on_step: &mut dyn FnMut(&Value)) {
    if let Ok(value) = serde_json::from_str::<Value>(line)
        && value["progress"].is_string()
    {
        on_step(&value);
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

    /// A stand-in `dt` to run. Hold [`crate::one_at_a_time`] from before this.
    #[cfg(unix)]
    fn stand_in(name: &str, body: &str) -> PathBuf {
        use std::os::unix::fs::PermissionsExt;
        let file = std::env::temp_dir().join(format!("dt-{name}-{}", std::process::id()));
        std::fs::write(&file, body).expect("written");
        std::fs::set_permissions(&file, std::fs::Permissions::from_mode(0o700)).expect("runnable");
        file
    }

    #[cfg(unix)]
    #[test]
    fn steps_arrive_before_the_reply() {
        let _alone = crate::one_at_a_time();
        let body = "#!/bin/sh\necho '{\"progress\": \"wrapup\", \"sessions\": 2}'\necho '{\"ok\": true}'\n";
        let file = stand_in("steps", body);
        let mut steps = Vec::new();
        let reply = Cli::new(file.clone()).call_steps(&["wrap"], &mut |step| steps.push(step.clone()));
        let _ = std::fs::remove_file(file);
        assert_eq!(reply.expect("a reply")["ok"], true);
        assert_eq!(steps.len(), 1);
        assert_eq!(steps[0]["sessions"], 2);
    }

    /// `dt` can be gone before its last lines have been read. Here something it started
    /// writes them a moment after it has exited.
    #[cfg(unix)]
    #[test]
    fn a_step_read_after_dt_has_exited_is_not_lost() {
        let _alone = crate::one_at_a_time();
        let body = "#!/bin/sh\n(sleep 0.2; echo '{\"progress\": \"wrapup\"}'; echo '{\"ok\": true}') &\n";
        let file = stand_in("late", body);
        let mut steps = 0;
        let reply = Cli::new(file.clone()).call_steps(&["wrap"], &mut |_| steps += 1);
        let _ = std::fs::remove_file(file);
        assert_eq!(reply.expect("a reply")["ok"], true);
        assert_eq!(steps, 1);
    }

    #[test]
    fn a_missing_program_is_reported() {
        let _alone = crate::one_at_a_time();
        let error = Cli::new("/no/such/dt".into()).call(&["status"], None).expect_err("no program");
        assert_eq!(error.code, "no_dt");
    }
}
