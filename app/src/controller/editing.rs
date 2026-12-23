//! The editor's reads and writes. The window holds the text; this asks `dt` to read it,
//! save it and check it, keeps unsaved text on this device, and watches the file.

use std::path::PathBuf;
use std::time::{Duration, Instant};

use super::{Controller, Done, Shell, told};
use crate::draft::NoteDraft;
use crate::dt::{Dt, DtError, Value};
use crate::editor::{Event, Note, Property, Unsaved};

/// How long after the last change the draft is written.
const KEEP_AFTER: Duration = Duration::from_millis(800);

#[derive(Default)]
pub(super) struct Editing {
    /// The vault-relative path the window shows or is opening; empty when closed.
    path: String,
    vault_id: String,
    /// The hash `dt write` is checked against.
    base_hash: String,
    /// What the disk held when last looked at, if that is not what the text came from
    /// and you chose to keep your own.
    ignored: String,
    /// Text that is not in the vault.
    unsaved: Option<Unsaved>,
    /// When to write that to the draft.
    keep_at: Option<Instant>,
    /// `dt` is writing the note, so a change on disk may be ours.
    writing: bool,
    /// The file changed while `dt` was writing.
    recheck: bool,
}

/// Why a note was read.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Why {
    Open,
    Reload,
    /// The file changed underneath.
    Check,
}

/// What `dt` answered about the note in the editor.
#[derive(Debug)]
pub enum Reply {
    Read(String, Why, Result<Value, DtError>),
    /// The note's path, what was written, and the answer.
    Written(String, String, Result<Value, DtError>),
    Copied(String, Result<Value, DtError>),
    Front(String, Result<Value, DtError>),
    Redacted {
        path: String,
        at: usize,
        pasted: String,
        result: Result<Value, DtError>,
    },
    /// A section was written again or a failed step retried: what was saved first, then
    /// the run.
    Ran {
        path: String,
        saved: Option<(String, String)>,
        result: Result<Value, DtError>,
    },
}

fn done(reply: Reply) -> Done {
    Done::Editor(Box::new(reply))
}

fn write(dt: &dyn Dt, path: &str, hash: &str, content: &str) -> Result<Value, DtError> {
    dt.call(&["write", "--path", path, "--base-hash", hash, "--stdin"], Some(content))
}

impl<S: Shell> Controller<S> {
    /// Shows `path` in the editor. The window opens at once and fills when `dt` answers.
    pub(super) fn open_editor(&mut self, path: String) {
        if path == self.editing.path {
            self.shell.show_editor();
            self.read_note(Why::Check);
            return;
        }
        self.keep_note_draft();
        let dark = self.dark();
        self.editing = Editing { path, ..Editing::default() };
        self.shell.watch(None);
        self.shell.editor(Box::new(move |s| {
            s.close_note();
            s.dark = dark;
        }));
        self.shell.show_editor();
        self.read_note(Why::Open);
    }

    fn read_note(&self, why: Why) {
        let path = self.editing.path.clone();
        if path.is_empty() {
            return;
        }
        self.background(move |dt| {
            let result = dt.call(&["read", "--path", &path], None);
            done(Reply::Read(path, why, result))
        });
    }

    /// Writes unsaved text to the draft now.
    pub(super) fn keep_note_draft(&mut self) {
        self.editing.keep_at = None;
        let Some(unsaved) = &self.editing.unsaved else { return };
        let draft = NoteDraft {
            base_hash: self.editing.base_hash.clone(),
            front: unsaved.front.clone(),
            body: unsaved.body.clone(),
        };
        if let Err(error) = self.drafts.save_note(&self.editing.vault_id, &self.editing.path, &draft) {
            eprintln!("draft: {error}");
        }
    }

    fn drop_note_draft(&mut self) {
        self.editing.unsaved = None;
        self.editing.keep_at = None;
        self.drafts.clear_note(&self.editing.vault_id, &self.editing.path);
    }

    pub(super) fn tick_editor(&mut self, now: Instant) {
        if self.editing.keep_at.is_some_and(|at| now >= at) {
            self.keep_note_draft();
        }
    }

    /// Why an update should not restart the app now.
    pub(super) fn editor_busy(&self) -> Option<&'static str> {
        (self.editing.writing || self.editing.unsaved.is_some()).then_some("a note has unsaved changes")
    }

    pub(super) fn on_editor(&mut self, event: Event) {
        let path = self.editing.path.clone();
        if path.is_empty() {
            return;
        }
        match event {
            Event::Changed(unsaved) => match unsaved {
                Some(unsaved) => {
                    self.editing.unsaved = Some(unsaved);
                    self.editing.keep_at.get_or_insert(self.now + KEEP_AFTER);
                }
                // Undone back to what is on disk.
                None => self.drop_note_draft(),
            },
            Event::Save(content) => {
                let hash = self.editing.base_hash.clone();
                self.editing.writing = true;
                self.keep_note_draft();
                self.background(move |dt| {
                    let result = write(dt, &path, &hash, &content);
                    done(Reply::Written(path, content, result))
                });
            }
            Event::Overwrite(content) => {
                self.editing.writing = true;
                self.background(move |dt| {
                    // The hash of what is there now: you have said to replace it.
                    let result = dt
                        .call(&["read", "--path", &path], None)
                        .and_then(|found| write(dt, &path, found["base_hash"].as_str().unwrap_or_default(), &content));
                    done(Reply::Written(path, content, result))
                });
            }
            Event::SaveCopy(content) => {
                self.editing.writing = true;
                self.background(move |dt| {
                    let result = dt.call(&["write", "--path", &path, "--copy", "--stdin"], Some(&content));
                    done(Reply::Copied(path, result))
                });
            }
            Event::Reload => {
                self.drop_note_draft();
                self.read_note(Why::Reload);
            }
            Event::KeepMine => self.editing.ignored = "next".into(),
            Event::FileChanged => {
                if self.editing.writing {
                    self.editing.recheck = true;
                } else {
                    self.read_note(Why::Check);
                }
            }
            Event::UpdateNow => self.apply_update("manual"),
            Event::OpenObsidian => {
                self.action(None, ["edit", "--open", "obsidian", "--", &path].map(str::to_owned).into());
            }
            Event::Run { args, save } => {
                let hash = self.editing.base_hash.clone();
                self.editing.writing = true;
                self.background(move |dt| {
                    let mut saved = None;
                    // The step rewrites the file, so what you typed goes in first.
                    if let Some(content) = save {
                        match write(dt, &path, &hash, &content) {
                            Ok(reply) => {
                                let hash = reply["base_hash"].as_str().unwrap_or_default().to_owned();
                                saved = Some((content, hash));
                            }
                            Err(error) => return done(Reply::Written(path, content, Err(error))),
                        }
                    }
                    let args: Vec<&str> = args.iter().map(String::as_str).collect();
                    let result = dt.call_long(&args);
                    done(Reply::Ran { path, saved, result })
                });
            }
            Event::Details(issue) => self.open_issue(issue),
            Event::Redact { at, text } => {
                self.background(move |dt| {
                    let result = dt.call(&["redact", "--stdin"], Some(&text));
                    done(Reply::Redacted { path, at, pasted: text, result })
                });
            }
            Event::SetProperty { key, value, front } => {
                self.background(move |dt| {
                    let set = format!("{key}={value}");
                    let result = dt.call(&["frontmatter", "--set", &set, "--stdin"], Some(&front));
                    done(Reply::Front(path, result))
                });
            }
            Event::Closed => {
                self.keep_note_draft();
                self.editing = Editing::default();
                self.shell.watch(None);
                self.shell.editor(Box::new(|s| s.close_note()));
                self.shell.hide_editor();
            }
        }
    }

    pub(super) fn editor_replied(&mut self, reply: Reply) {
        let path = match &reply {
            Reply::Read(path, ..)
            | Reply::Written(path, ..)
            | Reply::Copied(path, _)
            | Reply::Front(path, _)
            | Reply::Redacted { path, .. }
            | Reply::Ran { path, .. } => path,
        };
        // Answers about a note that is no longer in the window are dropped. A save that
        // failed still has its draft.
        if *path != self.editing.path {
            if let Reply::Written(path, _, Err(error)) = &reply {
                let body = format!("Your text is kept as a draft. {}", told(error));
                self.notify(&format!("Couldn't save {path}"), &body);
            }
            return;
        }
        match reply {
            Reply::Read(_, Why::Check, result) => self.note_checked(result),
            Reply::Read(_, why, result) => self.note_read(why, result),
            Reply::Written(_, content, result) => self.note_written(content, result),
            Reply::Copied(_, result) => match result {
                Ok(reply) => {
                    self.editing.writing = false;
                    self.drop_note_draft();
                    let copy = reply["path"].as_str().unwrap_or_default().to_owned();
                    if !copy.is_empty() {
                        self.open_editor(copy);
                    }
                }
                Err(error) => self.write_failed(error),
            },
            Reply::Front(_, result) => match result {
                Ok(found) => {
                    let front = found["front"].as_str().unwrap_or_default().to_owned();
                    let properties = Property::list(&found["properties"]);
                    self.shell.editor(Box::new(move |s| s.set_front(front, properties)));
                }
                Err(error) => {
                    let message = told(&error);
                    self.shell.editor(Box::new(move |s| s.problem = Some(message)));
                }
            },
            Reply::Redacted { at, pasted, result, .. } => {
                let found = result.ok().and_then(|r| {
                    let clean = r["text"].as_str()?.to_owned();
                    let count = r["redactions"].as_object().map_or(0, |o| o.values().filter_map(Value::as_u64).sum());
                    Some((clean, count))
                });
                self.shell.editor(Box::new(move |s| {
                    let failed = found.is_none();
                    s.redacted(at, &pasted, found, failed);
                }));
            }
            Reply::Ran { saved, result, .. } => self.note_ran(saved, result),
        }
    }

    fn note_read(&mut self, why: Why, result: Result<Value, DtError>) {
        let found = result.and_then(|reply| {
            let note = Note::from_reply(&reply).ok_or_else(|| DtError::new("failed", "dt's answer made no sense"))?;
            Ok((note, reply))
        });
        let (mut note, reply) = match found {
            Ok(found) => found,
            Err(error) => {
                let message = told(&error);
                self.shell.editor(Box::new(move |s| s.failed(message)));
                return;
            }
        };
        self.editing.vault_id = reply["vault_id"].as_str().unwrap_or_default().to_owned();
        self.editing.base_hash = note.base_hash.clone();
        self.editing.ignored.clear();
        let file = reply["file"].as_str().map(PathBuf::from);
        let keep = why == Why::Reload;
        let mut restored = None;
        let mut stale = false;
        if why == Why::Open
            && let Some(draft) = self.drafts.load_note(&self.editing.vault_id, &self.editing.path)
        {
            if format!("{}{}", draft.front, draft.body) == note.content() {
                self.drafts.clear_note(&self.editing.vault_id, &self.editing.path);
            } else {
                // Saving is checked against what the draft was typed over.
                stale = draft.base_hash != note.base_hash;
                self.editing.base_hash = draft.base_hash.clone();
                self.editing.unsaved = Some(Unsaved { front: draft.front.clone(), body: draft.body.clone() });
                restored = Some(draft);
            }
        }
        note.base_hash = self.editing.base_hash.clone();
        self.shell.editor(Box::new(move |s| {
            s.load(note, keep);
            if let Some(draft) = restored {
                s.restore(draft.front, draft.body);
                s.changed_on_disk = stale;
            }
        }));
        self.shell.watch(file);
    }

    /// The file changed: say so, unless it is as the window knows it.
    fn note_checked(&mut self, result: Result<Value, DtError>) {
        match result {
            Ok(reply) => {
                let hash = reply["base_hash"].as_str().unwrap_or_default().to_owned();
                if self.editing.ignored == "next" {
                    self.editing.ignored = hash.clone();
                }
                let changed = hash != self.editing.base_hash && hash != self.editing.ignored;
                self.shell.editor(Box::new(move |s| s.changed_on_disk = changed));
            }
            Err(error) if error.code == "no_such_note" => {
                self.shell.editor(Box::new(|s| {
                    s.problem = Some("This note was deleted or moved. Your text is still here.".into());
                }));
            }
            // The next change asks again.
            Err(error) => eprintln!("editor: {}", error.message),
        }
    }

    fn note_written(&mut self, content: String, result: Result<Value, DtError>) {
        let reply = match result {
            Ok(reply) => reply,
            Err(error) => return self.write_failed(error),
        };
        let hash = reply["base_hash"].as_str().unwrap_or_default().to_owned();
        self.editing.writing = false;
        self.editing.base_hash = hash.clone();
        self.editing.ignored.clear();
        // Typed while saving: that part is still only here.
        let typed = self.editing.unsaved.as_ref().is_some_and(|u| format!("{}{}", u.front, u.body) != content);
        if typed {
            self.keep_note_draft();
        } else {
            self.drop_note_draft();
        }
        let at = self.time();
        self.shell.editor(Box::new(move |s| s.was_saved(content, hash, at)));
        if std::mem::take(&mut self.editing.recheck) {
            self.read_note(Why::Check);
        }
        self.poll(false);
    }

    fn write_failed(&mut self, error: DtError) {
        self.editing.writing = false;
        self.editing.recheck = false;
        self.keep_note_draft();
        let conflict = error.code == "conflict";
        let read_only = matches!(error.code.as_str(), "read_only" | "schema_too_new");
        let message = told(&error);
        self.shell.editor(Box::new(move |s| {
            s.saving = false;
            s.running = None;
            s.note.read_only |= read_only;
            if conflict {
                s.conflict = true;
            } else {
                s.problem = Some(message);
            }
        }));
    }

    fn note_ran(&mut self, saved: Option<(String, String)>, result: Result<Value, DtError>) {
        self.editing.writing = false;
        self.editing.recheck = false;
        if let Some((_, hash)) = saved {
            self.editing.base_hash = hash;
            self.drop_note_draft();
        }
        let problem = match &result {
            Ok(reply) => match reply["status"].as_str() {
                // An issue is written into the note, so the reload shows it.
                Some("ran" | "issue") | None => None,
                _ => reply["message"].as_str().map(str::to_owned),
            },
            Err(error) => Some(told(error)),
        };
        // What the step wrote is now the note; the cursor stays.
        let path = self.editing.path.clone();
        self.background(move |dt| {
            let result = dt.call(&["read", "--path", &path], None);
            done(Reply::Read(path, Why::Reload, result))
        });
        self.shell.editor(Box::new(move |s| {
            s.running = None;
            s.after_reload = problem;
        }));
        self.poll(false);
    }
}
