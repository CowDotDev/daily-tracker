//! Unsent text, kept on this device so that Esc, a crash or an update never loses it
//! (design principle "never lose words"). Drafts never go into the vault.

use std::path::{Path, PathBuf};

use serde_json::{Value, json};

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Draft {
    pub kind: String,
    pub text: String,
    /// The time it was typed, as `14:52`.
    pub time: String,
}

/// A note's unsaved text, and the hash of the file it was typed over.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct NoteDraft {
    pub base_hash: String,
    pub front: String,
    pub body: String,
}

/// A short, stable file name for a note's path (FNV-1a).
fn note_name(path: &str) -> String {
    let hash = path.bytes().fold(0xcbf2_9ce4_8422_2325_u64, |h, b| (h ^ u64::from(b)).wrapping_mul(0x100_0000_01b3));
    format!("editor-{hash:016x}.json")
}

pub struct Drafts {
    folder: PathBuf,
}

impl Drafts {
    pub fn new(folder: PathBuf) -> Self {
        Drafts { folder }
    }

    /// The app's own folder in this user's state folder.
    pub fn default_folder() -> PathBuf {
        if let Some(set) = std::env::var_os("DT_STATE_DIR") {
            return PathBuf::from(set).join("app");
        }
        let home = || PathBuf::from(std::env::var_os("HOME").unwrap_or_default());
        let base = if cfg!(windows) {
            PathBuf::from(std::env::var_os("LOCALAPPDATA").unwrap_or_default())
        } else if cfg!(target_os = "macos") {
            home().join("Library/Application Support")
        } else {
            std::env::var_os("XDG_STATE_HOME").map(PathBuf::from).unwrap_or_else(|| home().join(".local/state"))
        };
        base.join("daily-tracker").join("app")
    }

    /// One file per vault. The ID comes from a synced file, so it may not name a path.
    fn path(&self, vault_id: &str) -> Option<PathBuf> {
        let plain = !vault_id.is_empty() && vault_id.chars().all(|c| c.is_ascii_alphanumeric() || c == '-');
        plain.then(|| self.folder.join(format!("{vault_id}.draft.json")))
    }

    /// Another file the app keeps for a vault, beside its draft.
    pub fn beside(&self, vault_id: &str, name: &str) -> Option<PathBuf> {
        self.path(vault_id)?;
        Some(self.folder.join(format!("{vault_id}.{name}")))
    }

    pub fn load(&self, vault_id: &str) -> Option<Draft> {
        let value: Value = serde_json::from_slice(&std::fs::read(self.path(vault_id)?).ok()?).ok()?;
        let field = |name: &str| value[name].as_str().map(str::to_owned);
        Some(Draft { kind: field("kind")?, text: field("text")?, time: field("time")? })
    }

    pub fn save(&self, vault_id: &str, draft: &Draft) -> std::io::Result<()> {
        let Some(path) = self.path(vault_id) else { return Ok(()) };
        std::fs::create_dir_all(&self.folder)?;
        let body = json!({"kind": draft.kind, "text": draft.text, "time": draft.time}).to_string();
        let temporary = path.with_extension("new");
        write_private(&temporary, body.as_bytes())?;
        std::fs::rename(temporary, path)
    }

    /// The unsaved text of the note at `path`, if any.
    pub fn load_note(&self, vault_id: &str, path: &str) -> Option<NoteDraft> {
        let file = self.beside(vault_id, &note_name(path))?;
        let value: Value = serde_json::from_slice(&std::fs::read(file).ok()?).ok()?;
        let field = |name: &str| value[name].as_str().map(str::to_owned);
        if field("path")? != path {
            return None;
        }
        Some(NoteDraft { base_hash: field("base_hash")?, front: field("front")?, body: field("body")? })
    }

    pub fn save_note(&self, vault_id: &str, path: &str, draft: &NoteDraft) -> std::io::Result<()> {
        let Some(file) = self.beside(vault_id, &note_name(path)) else { return Ok(()) };
        std::fs::create_dir_all(&self.folder)?;
        let body = json!({"path": path, "base_hash": draft.base_hash, "front": draft.front, "body": draft.body});
        let temporary = file.with_extension("new");
        write_private(&temporary, body.to_string().as_bytes())?;
        std::fs::rename(temporary, file)
    }

    pub fn clear_note(&self, vault_id: &str, path: &str) {
        if let Some(file) = self.beside(vault_id, &note_name(path)) {
            let _ = std::fs::remove_file(file);
        }
    }

    pub fn clear(&self, vault_id: &str) {
        if let Some(path) = self.path(vault_id) {
            let _ = std::fs::remove_file(path);
        }
    }
}

fn write_private(path: &Path, bytes: &[u8]) -> std::io::Result<()> {
    use std::io::Write;

    let mut options = std::fs::OpenOptions::new();
    options.write(true).create(true).truncate(true);
    #[cfg(unix)]
    {
        use std::os::unix::fs::OpenOptionsExt;
        options.mode(0o600);
    }
    options.open(path)?.write_all(bytes)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_draft_comes_back_until_cleared() {
        let folder = std::env::temp_dir().join(format!("dt-draft-{}", std::process::id()));
        let drafts = Drafts::new(folder.clone());
        let draft = Draft { kind: "log".into(), text: "half a thought\nand more".into(), time: "14:52".into() };
        drafts.save("abc-1", &draft).expect("saved");
        assert_eq!(drafts.load("abc-1"), Some(draft.clone()));
        assert_eq!(drafts.load("other"), None);
        drafts.clear("abc-1");
        assert_eq!(drafts.load("abc-1"), None);
        drafts.save("../escape", &draft).expect("ignored");
        assert_eq!(drafts.load("../escape"), None);
        let _ = std::fs::remove_dir_all(folder);
    }
}
