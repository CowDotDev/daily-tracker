//! The editor (EDT, plan §11): one text field holding a note's Markdown.
//!
//! The frontmatter is kept apart from the field, so typing can't remove it, and is put back
//! in front of the text when the note is saved. Everything that reads or writes goes to
//! the controller, which asks `dt`; this module only holds the text and what is on screen.

pub mod commands;
pub mod paste;
pub mod style;
pub mod view;

use std::ops::Range;

use rune::{ClipboardContent, InputCause, InputPress, Key, KeyEvent, TextEdit, Tx};
use rune_kit::SelectState;

use crate::controller::{Msg, Outbox};
use crate::dt::Value;
use commands::{Change, eol};
use style::analyze;

/// The keys of the text field and of the part of the window that scrolls.
pub const FIELD: &str = "editor";
pub const SCROLL: &str = "editor-scroll";
/// How many tags the list offers.
const TAGS_SHOWN: usize = 6;
/// The language list's first row: no language.
pub const PLAIN_TEXT: &str = crate::capture::LANGUAGES[0];

/// A model a section can be written with, and about what it costs.
#[derive(Clone, Debug, Default, PartialEq)]
pub struct Price {
    pub model: String,
    pub label: String,
    pub usd: Option<f64>,
}

impl Price {
    pub fn from_reply(found: &Value) -> Option<Price> {
        let text = |name: &str| found[name].as_str().unwrap_or_default().to_owned();
        let model = found["model"].as_str()?.to_owned();
        Some(Price { model, label: text("label"), usd: found["usd"].as_f64() })
    }

    /// `≈ $0.03`, or nothing when no price is known.
    pub fn cost(&self) -> String {
        match self.usd {
            Some(usd) if usd < 0.01 => format!("≈ ${usd:.3}"),
            Some(usd) => format!("≈ ${usd:.2}"),
            None => String::new(),
        }
    }
}

#[derive(Clone, Debug, PartialEq)]
pub struct Property {
    pub key: String,
    pub value: String,
    /// Written by `dt`: shown, not edited.
    pub owned: bool,
}

impl Property {
    pub fn list(found: &Value) -> Vec<Property> {
        let text = |value: &Value| value.as_str().unwrap_or_default().to_owned();
        found
            .as_array()
            .into_iter()
            .flatten()
            .map(|p| Property {
                key: text(&p["key"]),
                value: text(&p["value"]),
                owned: p["owned"].as_bool().unwrap_or(true),
            })
            .collect()
    }
}

/// A heading of a section `dt` writes.
#[derive(Clone, Debug, PartialEq)]
pub struct Section {
    pub name: String,
    /// The `dt` command that writes it again, without the model.
    pub run: Vec<String>,
    /// The sections that command writes, this one among them.
    pub rewrites: Vec<String>,
    /// The models it can be written again with; empty when it can't be.
    pub regenerate: Vec<Price>,
}

/// What a failed step's buttons run.
#[derive(Clone, Debug, PartialEq)]
pub struct Issue {
    pub id: String,
    pub retry: Option<Price>,
    pub escalate: Option<Price>,
}

/// A note as `dt read` gave it.
#[derive(Clone, Debug, Default, PartialEq)]
pub struct Note {
    /// Relative to the vault, with `/`.
    pub path: String,
    pub base_hash: String,
    /// The byte order mark and frontmatter, as they are in the file.
    pub front: String,
    pub body: String,
    pub read_only: bool,
    /// `daily`, `note`, `snippet`, …; empty when the file says nothing.
    pub kind: String,
    pub vault: String,
    pub properties: Vec<Property>,
    pub generated: Vec<Section>,
    pub issues: Vec<Issue>,
    /// The vault's tags.
    pub tags: Vec<String>,
}

impl Note {
    pub fn from_reply(found: &Value) -> Option<Note> {
        let text = |value: &Value| value.as_str().unwrap_or_default().to_owned();
        let list = |value: &Value| value.as_array().cloned().unwrap_or_default();
        let content = found["content"].as_str()?;
        let start = found["body_start"].as_u64().unwrap_or(0) as usize;
        let (front, body) = content.split_at_checked(start.min(content.len()))?;
        Some(Note {
            path: found["path"].as_str()?.to_owned(),
            base_hash: found["base_hash"].as_str()?.to_owned(),
            front: front.to_owned(),
            body: body.to_owned(),
            read_only: found["read_only"].as_bool().unwrap_or(false),
            kind: text(&found["type"]),
            vault: text(&found["vault"]),
            properties: Property::list(&found["properties"]),
            generated: list(&found["generated"])
                .iter()
                .map(|s| Section {
                    name: text(&s["section"]),
                    run: list(&s["run"]).iter().map(&text).collect(),
                    rewrites: list(&s["rewrites"]).iter().map(&text).collect(),
                    regenerate: list(&s["regenerate"]).iter().filter_map(Price::from_reply).collect(),
                })
                .collect(),
            issues: list(&found["issues"])
                .iter()
                .map(|i| Issue {
                    id: text(&i["id"]),
                    retry: Price::from_reply(&i["retry"]),
                    escalate: Price::from_reply(&i["escalate"]),
                })
                .collect(),
            tags: list(&found["tags"]).iter().map(&text).collect(),
        })
    }

    pub fn content(&self) -> String {
        format!("{}{}", self.front, self.body)
    }

    /// The file's name, for the window title.
    pub fn name(&self) -> &str {
        self.path.rsplit('/').next().unwrap_or(&self.path)
    }

    pub fn title(&self) -> String {
        // A daily or weekly note is its date; a titled one is its title.
        let mut title = if matches!(self.kind.as_str(), "daily" | "weekly" | "") {
            self.name().to_owned()
        } else {
            let name = self.name().strip_suffix(".md").unwrap_or(self.name());
            without_date(name).to_owned()
        };
        if !self.vault.is_empty() {
            title = format!("{title} — {}", self.vault);
        }
        if self.read_only {
            title.push_str(" (read-only)");
        }
        title
    }
}

/// Text that is not in the vault.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Unsaved {
    pub front: String,
    pub body: String,
}

/// What the window asks the controller for. Events carry the text they are about.
#[derive(Debug, PartialEq)]
pub enum Event {
    /// The text changed: what there is to keep, or nothing when it is as saved.
    Changed(Option<Unsaved>),
    Save(String),
    /// Take the file's text, dropping what is unsaved.
    Reload,
    /// Stay with the window's text after the file changed underneath.
    KeepMine,
    Overwrite(String),
    SaveCopy(String),
    /// The watched file was written by someone.
    FileChanged,
    UpdateNow,
    OpenObsidian,
    /// Run `dt` with `args` to write a section again, saving `save` first.
    Run {
        args: Vec<String>,
        save: Option<String>,
    },
    /// Show the issue's own panel.
    Details(String),
    /// Run redaction over text that was just pasted at byte `at`.
    Redact {
        at: usize,
        text: String,
    },
    /// Change a property in the frontmatter `front`.
    SetProperty {
        key: String,
        value: String,
        front: String,
    },
    Closed,
}

/// The `#tag` list under the cursor.
#[derive(Clone, Debug, PartialEq)]
pub struct TagList {
    /// The typed `#…` in the text.
    pub typed: Range<usize>,
    pub found: Vec<String>,
    /// The typed name is not a tag yet.
    pub new: bool,
    pub selected: usize,
}

impl TagList {
    pub fn len(&self) -> usize {
        self.found.len() + usize::from(self.new)
    }

    pub fn is_empty(&self) -> bool {
        self.len() == 0
    }
}

/// A line of help under the text.
#[derive(Clone, Debug, PartialEq)]
pub enum Notice {
    /// The paste looks like code.
    Code { range: Range<usize> },
    /// Secrets were taken out of a paste; undo puts them back.
    Redacted { count: u64 },
}

/// A command of the keyboard, the toolbar or the menu.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Command {
    Save,
    Bold,
    Italic,
    Code,
    Strike,
    Link,
    Heading(u8),
    Checkbox,
    Fence,
    PastePlain,
}

/// The one keymap: each key with the platform's modifier (⌘ or Ctrl), and whether Shift.
pub const KEYMAP: &[(char, bool, Command)] = &[
    ('s', false, Command::Save),
    ('b', false, Command::Bold),
    ('i', false, Command::Italic),
    ('e', false, Command::Code),
    ('x', true, Command::Strike),
    ('k', false, Command::Link),
    ('1', false, Command::Heading(1)),
    ('2', false, Command::Heading(2)),
    ('3', false, Command::Heading(3)),
    ('l', false, Command::Checkbox),
    ('c', true, Command::Fence),
    ('v', true, Command::PastePlain),
];

/// Where a control drawn over the text goes, in the scrolled content's points.
#[derive(Clone, Debug, PartialEq)]
pub enum Spot {
    /// After a generated section's heading: the section's index and the line's top.
    Heading { section: usize, x: f32, y: f32, width: f32, height: f32 },
    /// On a failed step's empty line.
    Issue { id: String, x: f32, y: f32 },
}

#[derive(Default)]
pub struct Editor {
    pub out: Outbox,
    pub dark: Option<bool>,
    pub mac: bool,
    pub note: Note,
    /// The text below the frontmatter.
    pub text: TextEdit,
    /// The file as it was last read or written.
    saved: String,
    /// A save is with `dt`.
    pub saving: bool,
    /// When this window last saved, as `14:06`.
    pub saved_at: Option<String>,
    /// The file changed underneath: offer to reload.
    pub changed_on_disk: bool,
    /// A save was refused because the file had changed.
    pub conflict: bool,
    pub problem: Option<String>,
    /// A problem to show once the note has been read again.
    pub after_reload: Option<String>,
    pub properties_open: bool,
    /// The tags field in the open properties.
    pub tags_field: TextEdit,
    /// The snippet's language list.
    pub language: SelectState,
    /// The **⋯** menu is open.
    pub more: bool,
    /// The section whose Regenerate menu is open.
    pub menu: Option<usize>,
    /// A choice waiting for "this replaces your changes".
    pub confirm: Option<(usize, Option<String>)>,
    /// The section being written again. The note is read-only meanwhile.
    pub running: Option<String>,
    pub tag_list: Option<TagList>,
    /// Where a tag list was dismissed, so it stays away.
    dismissed: Option<usize>,
    pub notice: Option<Notice>,
    /// Esc was pressed: the next Tab leaves the text.
    tab_leaves: bool,
    /// Pastes `dt` has not looked through yet; a save waits for them.
    redacting: u32,
    save_waits: bool,
    pub spots: Vec<Spot>,
}

impl Editor {
    pub fn connected(out: std::sync::mpsc::Sender<Msg>) -> Self {
        Editor { out: Outbox::new(out), mac: cfg!(target_os = "macos"), ..Editor::default() }
    }

    fn send(&self, event: Event) {
        self.out.send(Msg::Editor(event));
    }

    fn send_changed(&self) {
        let unsaved = self.dirty().then(|| Unsaved { front: self.note.front.clone(), body: self.text.text.clone() });
        self.send(Event::Changed(unsaved));
    }

    /// Empties the window: nothing is open, or a note is on its way.
    pub fn close_note(&mut self) {
        *self = Editor { out: self.out.clone(), dark: self.dark, mac: self.mac, ..Editor::default() };
    }

    /// The note could not be read.
    pub fn failed(&mut self, message: String) {
        self.running = None;
        self.problem = Some(message);
    }

    /// The whole file as the window has it.
    pub fn content(&self) -> String {
        format!("{}{}", self.note.front, self.text.text)
    }

    pub fn dirty(&self) -> bool {
        self.content() != self.saved
    }

    pub fn read_only(&self) -> bool {
        self.note.read_only || self.running.is_some()
    }

    /// Shows a note just read from disk. `keep` leaves the cursor where it was.
    pub fn load(&mut self, note: Note, keep: bool) {
        let caret = if keep { self.text.focus.min(note.body.len()) } else { start_of_writing(&note) };
        let mut text = TextEdit::new(note.body.clone());
        text.focused = self.text.focused;
        text.set_caret(caret);
        self.text = text;
        self.saved = note.content();
        self.note = note;
        self.saving = false;
        self.changed_on_disk = false;
        self.conflict = false;
        self.problem = self.after_reload.take();
        self.running = None;
        self.menu = None;
        self.confirm = None;
        self.tag_list = None;
        self.dismissed = None;
        self.notice = None;
        self.redacting = 0;
        self.save_waits = false;
        self.spots.clear();
        if !keep {
            self.saved_at = None;
            self.properties_open = false;
            self.more = false;
        }
        self.fill_tags_field();
    }

    /// Restores text that was never saved. The file it came from is `self.note`.
    pub fn restore(&mut self, front: String, body: String) {
        self.note.front = front;
        self.text = TextEdit::new(body);
        self.text.set_caret(self.text.text.len());
    }

    /// The file was written with this content, and its hash is now `hash`.
    pub fn was_saved(&mut self, content: String, hash: String, at: String) {
        self.saved = content;
        self.note.base_hash = hash;
        self.saved_at = Some(at);
        self.saving = false;
        self.conflict = false;
        self.changed_on_disk = false;
        self.problem = None;
    }

    /// New frontmatter from `dt`, not yet saved.
    pub fn set_front(&mut self, front: String, properties: Vec<Property>) {
        self.note.front = front;
        self.note.properties = properties;
        self.fill_tags_field();
        self.send_changed();
    }

    fn fill_tags_field(&mut self) {
        let tags = self.note.properties.iter().find(|p| p.key == "tags");
        self.tags_field = TextEdit::new(tags.map_or(String::new(), |p| p.value.clone()));
    }

    pub fn save(&mut self) {
        if self.note.path.is_empty() || self.read_only() || self.saving {
            return;
        }
        if self.redacting > 0 {
            self.save_waits = true;
            return;
        }
        if self.dirty() {
            self.saving = true;
            self.problem = None;
            self.send(Event::Save(self.content()));
        }
    }

    /// Applies a command's change and tells the controller.
    fn apply(&mut self, change: Change, tx: &mut Tx) {
        change.apply(&mut self.text);
        self.changed(tx);
    }

    pub fn command(&mut self, command: Command, tx: &mut Tx) {
        self.more = false;
        if command == Command::Save {
            self.save();
            return;
        }
        if self.read_only() {
            return;
        }
        let (start, end) = self.text.range();
        let sel = start..end;
        let doc = &self.text.text;
        let change = match command {
            Command::Bold => commands::toggle_inline(doc, sel, "**"),
            Command::Italic => commands::toggle_inline(doc, sel, "*"),
            Command::Code => commands::toggle_inline(doc, sel, "`"),
            Command::Strike => commands::toggle_inline(doc, sel, "~~"),
            Command::Link => commands::link(doc, sel),
            Command::Heading(level) => commands::heading(doc, sel, level.into()),
            Command::Checkbox => commands::checkbox(doc, sel),
            Command::Fence => commands::code_fence(doc, sel, &analyze(doc)),
            Command::PastePlain => {
                tx.read_clipboard(|s: &mut Editor, content, tx| {
                    s.insert_paste(content.text(), None, true, tx);
                });
                return;
            }
            Command::Save => return,
        };
        // A button took the focus from the text: give it back.
        tx.focus(FIELD, false);
        self.apply(change, tx);
    }

    /// Keys of the text field, before the field acts on them.
    pub fn key(&mut self, event: &KeyEvent, tx: &mut Tx) -> bool {
        if self.tag_key(event, tx) {
            return true;
        }
        let tab_leaves = std::mem::take(&mut self.tab_leaves);
        if event.mods.cmd
            && !event.mods.alt
            && let Some(&(_, _, command)) =
                KEYMAP.iter().find(|(c, shift, _)| event.is_command(*c) && event.mods.shift == *shift)
        {
            self.command(command, tx);
            return true;
        }
        if self.read_only() {
            return false;
        }
        let (start, end) = self.text.range();
        match event.key {
            Key::Enter if !event.mods.cmd && !event.mods.alt => {
                let doc = &self.text.text;
                let change = if event.mods.shift {
                    commands::line_break(doc, start..end)
                } else {
                    commands::enter(doc, start..end, &analyze(doc))
                };
                self.apply(change, tx);
                true
            }
            Key::Tab if !tab_leaves && !event.mods.cmd && !event.mods.alt => {
                let doc = &self.text.text;
                let change = commands::indent(doc, start..end, event.mods.shift, &analyze(doc));
                if change.with != doc[change.at.clone()] {
                    self.apply(change, tx);
                }
                true
            }
            Key::Escape => {
                self.tab_leaves = true;
                self.menu = None;
                self.more = false;
                false
            }
            _ => false,
        }
    }

    fn tag_key(&mut self, event: &KeyEvent, tx: &mut Tx) -> bool {
        let Some(list) = &mut self.tag_list else { return false };
        if event.mods.cmd || event.mods.alt {
            return false;
        }
        match event.key {
            Key::Down => list.selected = (list.selected + 1) % list.len(),
            Key::Up => list.selected = (list.selected + list.len() - 1) % list.len(),
            Key::Enter | Key::Tab if !event.mods.shift => {
                let selected = list.selected;
                self.pick_tag(selected, tx);
            }
            Key::Escape => {
                self.dismissed = Some(list.typed.start);
                self.tag_list = None;
            }
            _ => return false,
        }
        true
    }

    /// Puts the list's `index`th row in the text; the last row keeps what was typed.
    pub fn pick_tag(&mut self, index: usize, tx: &mut Tx) {
        let Some(list) = self.tag_list.take() else { return };
        let typed = self.text.text.get(list.typed.clone()).unwrap_or("#").trim_start_matches('#').to_owned();
        let tag = list.found.get(index).cloned().unwrap_or(typed);
        let change = commands::complete_tag(&self.text.text, list.typed, &tag);
        self.dismissed = None;
        tx.focus(FIELD, false);
        self.apply(change, tx);
    }

    /// Opens, narrows or closes the tag list for the text at the cursor.
    fn update_tags(&mut self, typing: bool) {
        let (start, end) = self.text.range();
        let typed = (start == end && !self.read_only())
            .then(|| commands::typed_tag(&self.text.text, start, &analyze(&self.text.text)))
            .flatten();
        let Some(typed) = typed else {
            self.tag_list = None;
            self.dismissed = None;
            return;
        };
        // Only typing opens it: moving the cursor into an old tag does not.
        if self.dismissed == Some(typed.start) || (!typing && self.tag_list.is_none()) {
            self.tag_list = None;
            return;
        }
        let name = self.text.text[typed.start + 1..typed.end].to_lowercase();
        if name.is_empty() {
            // A lone `#` is more often a heading.
            self.tag_list = None;
            return;
        }
        let mut found: Vec<String> =
            self.note.tags.iter().filter(|t| t.to_lowercase().starts_with(&name)).cloned().collect();
        found.truncate(TAGS_SHOWN);
        let new = !self.note.tags.iter().any(|t| t.to_lowercase() == name);
        let selected = self.tag_list.as_ref().map_or(0, |l| l.selected);
        let mut list = TagList { typed, found, new, selected };
        list.selected = list.selected.min(list.len().saturating_sub(1));
        self.tag_list = (!list.is_empty()).then_some(list);
    }

    /// After the text changed, however it did.
    pub fn changed(&mut self, tx: &mut Tx) {
        let typing = matches!(tx.input_cause(), Some(InputCause::Typed | InputCause::Delete | InputCause::ImeCommit));
        if typing {
            self.notice = None;
        }
        self.problem = None;
        self.update_tags(typing);
        self.send_changed();
        self.place(tx);
    }

    /// After the cursor moved without the text changing.
    pub fn moved(&mut self, tx: &mut Tx) {
        self.tab_leaves = false;
        self.update_tags(false);
        self.place(tx);
    }

    pub fn paste(&mut self, content: &ClipboardContent, tx: &mut Tx) -> bool {
        if self.read_only() {
            return false;
        }
        self.insert_paste(content.text(), content.html(), false, tx)
    }

    /// Puts pasted text in, then has `dt` look for secrets in it.
    pub fn insert_paste(&mut self, text: &str, html: Option<&str>, plain: bool, tx: &mut Tx) -> bool {
        if self.read_only() || (text.is_empty() && html.is_none()) {
            return false;
        }
        let (start, end) = self.text.range();
        let doc = &self.text.text;
        let in_code = analyze(doc).blocks.iter().any(|b| b.code.start <= start && start <= b.code.end);
        let found = paste::convert(text, html, plain || in_code, eol(doc));
        let at = start;
        let caret = at + found.text.len();
        let change = Change { at: start..end, with: found.text.clone(), select: (caret, caret) };
        change.apply(&mut self.text);
        self.notice = found.code.then_some(Notice::Code { range: at..caret });
        self.tag_list = None;
        self.redacting += 1;
        self.send(Event::Redact { at, text: found.text });
        self.send_changed();
        self.place(tx);
        true
    }

    /// `dt` looked through a paste: `clean` replaces it when secrets were found.
    pub fn redacted(&mut self, at: usize, pasted: &str, clean: Option<(String, u64)>, failed: bool) {
        self.redacting = self.redacting.saturating_sub(1);
        if failed {
            self.problem = Some("Could not check the pasted text for secrets. Check it before saving.".into());
            self.save_waits = false;
            return;
        }
        if let Some((clean, count)) = clean
            && count > 0
        {
            // The text may have moved if you typed before it in the meantime.
            let found = if self.text.text.get(at..at + pasted.len()) == Some(pasted) {
                Some(at)
            } else {
                self.text.text.find(pasted)
            };
            let Some(at) = found else {
                self.problem = Some("The pasted text holds a secret. Check it before saving.".into());
                self.save_waits = false;
                return;
            };
            let end = at + pasted.len();
            let shift = |p: usize| {
                if p >= end { p - pasted.len() + clean.len() } else { p.min(at + clean.len()) }
            };
            let select = (shift(self.text.anchor), shift(self.text.focus));
            Change { at: at..end, with: clean, select }.apply(&mut self.text);
            self.notice = Some(Notice::Redacted { count });
            self.send_changed();
        }
        if self.redacting == 0 && std::mem::take(&mut self.save_waits) {
            self.save();
        }
    }

    /// Puts the last pasted text in a code block.
    pub fn paste_as_code(&mut self, tx: &mut Tx) {
        let Some(Notice::Code { range }) = self.notice.take() else { return };
        let Some(code) = self.text.text.get(range.clone()) else { return };
        let eol = eol(&self.text.text);
        let mut with = paste::fenced(code, eol);
        if range.start > 0 && !self.text.text[..range.start].ends_with('\n') {
            with = format!("{eol}{with}");
        }
        if !self.text.text[range.end..].starts_with(['\r', '\n']) {
            with.push_str(eol);
        }
        let caret = range.start + with.len();
        tx.focus(FIELD, false);
        self.apply(Change { at: range, with, select: (caret, caret) }, tx);
    }

    pub fn undo(&mut self, tx: &mut Tx) {
        self.notice = None;
        self.text.undo();
        tx.focus(FIELD, false);
        self.changed(tx);
    }

    /// A click on a checkbox ticks it, without moving the cursor.
    pub fn press(&mut self, press: &InputPress, tx: &mut Tx) -> bool {
        self.menu = None;
        self.more = false;
        let Some(at) = press.glyph_offset() else { return false };
        if self.read_only() || press.mods().shift {
            return false;
        }
        self.tick_box(at, tx)
    }

    /// Ticks the box drawn at byte `at`, if one is.
    fn tick_box(&mut self, at: usize, tx: &mut Tx) -> bool {
        let (start, end) = self.text.range();
        let found = analyze(&self.text.text).checkboxes.into_iter().find(|b| b.marker.contains(&at));
        // Next to the cursor it is shown as Markdown: a click there is an ordinary one.
        let shown = |b: &style::Checkbox| !(self.text.focused && start <= b.marker.end && end >= b.marker.start);
        let Some(found) = found.filter(shown) else { return false };
        let change = commands::toggle_box(&self.text.text, (self.text.anchor, self.text.focus), found.mark);
        self.apply(change, tx);
        true
    }

    /// The model menu of a section's **Regenerate**.
    pub fn regenerate(&mut self, section: usize, model: Option<String>) {
        self.menu = None;
        let Some(found) = self.note.generated.get(section) else { return };
        if self.read_only() || found.run.is_empty() {
            return;
        }
        // One command writes more than one section: a change to any of them is lost.
        let saved = self.saved_body();
        let edited = found
            .rewrites
            .iter()
            .chain([&found.name])
            .any(|name| section_text(&self.text.text, name) != section_text(&saved, name));
        if edited && self.confirm != Some((section, model.clone())) {
            self.confirm = Some((section, model));
            return;
        }
        self.confirm = None;
        let name = found.name.clone();
        let mut args = found.run.clone();
        args.extend(model.into_iter().flat_map(|m| ["--model".to_owned(), m]));
        self.run(name, args);
    }

    fn run(&mut self, name: String, args: Vec<String>) {
        let save = self.dirty().then(|| self.content());
        self.running = Some(name);
        self.tag_list = None;
        self.notice = None;
        self.send(Event::Run { args, save });
    }

    fn saved_body(&self) -> String {
        self.saved.strip_prefix(&self.note.front).unwrap_or(&self.saved).to_owned()
    }

    pub fn retry(&mut self, issue: &str, model: Option<String>) {
        if !self.read_only() {
            let mut args = vec!["issues".to_owned(), "retry".into(), issue.to_owned()];
            args.extend(model.into_iter().flat_map(|m| ["--model".to_owned(), m]));
            self.run(format!("issue {issue}"), args);
        }
    }

    pub fn details(&mut self, issue: &str) {
        self.send(Event::Details(issue.to_owned()));
    }

    /// A snippet's language: the property, and the fence that colours its code.
    pub fn choose_language(&mut self, chosen: &str, tx: &mut Tx) {
        if self.read_only() {
            return;
        }
        let lang = if chosen == PLAIN_TEXT { "" } else { chosen };
        let was = self.note.properties.iter().find(|p| p.key == "lang").map_or("", |p| p.value.as_str());
        let blocks = analyze(&self.text.text).blocks;
        let block = blocks.iter().find(|b| b.lang.eq_ignore_ascii_case(was) || b.lang.is_empty());
        let change =
            block.and_then(|b| commands::fence_language(&self.text.text, (self.text.anchor, self.text.focus), b, lang));
        self.set_property("lang", lang.to_owned());
        if let Some(change) = change {
            self.apply(change, tx);
        }
    }

    pub fn set_property(&mut self, key: &str, value: String) {
        if !self.read_only() {
            let front = self.note.front.clone();
            self.send(Event::SetProperty { key: key.to_owned(), value, front });
        }
    }

    /// Passes a button's event on.
    pub fn ask(&mut self, event: Event) {
        self.more = false;
        self.send(event);
    }

    /// Applies what the controller has to say, then does what only the window can:
    /// its title, where the keyboard is and where the drawn controls go.
    pub fn settle(&mut self, change: impl FnOnce(&mut Editor), tx: &mut Tx) {
        let (path, conflicted) = (self.note.path.clone(), self.conflict);
        change(self);
        if !self.note.path.is_empty() {
            tx.set_title(self.note.title());
        }
        if self.note.path != path {
            tx.focus(FIELD, false);
        }
        if self.conflict && !conflicted {
            tx.focus(view::CONFLICT, true);
        }
        self.place(tx);
    }

    /// Finds where the headings and failed steps are drawn, once the frame is laid out.
    pub fn place(&mut self, tx: &mut Tx) {
        let found = view::anchors(self);
        if found.is_empty() {
            self.spots.clear();
            return;
        }
        let keys: Vec<String> = found.iter().map(|a| a.key.clone()).collect();
        tx.read_highlights_after_layout(SCROLL, keys, move |s: &mut Editor, batch, tx| {
            let spots = view::spots(&found, &batch);
            if spots != s.spots {
                s.spots = spots;
            } else {
                tx.live_only();
            }
        });
    }
}

/// `2026-03-09 Retry wrapper` without the date it is filed under.
fn without_date(name: &str) -> &str {
    let dated = name.len() > 11
        && name.bytes().take(11).enumerate().all(|(i, b)| match i {
            4 | 7 => b == b'-',
            10 => b == b' ',
            _ => b.is_ascii_digit(),
        });
    if dated { &name[11..] } else { name }
}

/// Where the cursor starts: the first of your own sections that is empty, else the end.
fn start_of_writing(note: &Note) -> usize {
    let body = &note.body;
    let lines = style::lines(body);
    let analysis = analyze(body);
    let generated = |title: &str| note.generated.iter().any(|s| s.name.eq_ignore_ascii_case(title));
    for heading in analysis.headings.iter().filter(|h| h.level > 1 && !generated(&h.title)) {
        let n = style::line_at(&lines, heading.line.start);
        let mut after = lines[n + 1..].iter();
        let Some(first) = after.next() else { continue };
        let empty = first.text(body).trim().is_empty()
            && after.find(|l| !l.text(body).trim().is_empty()).is_none_or(|l| l.text(body).starts_with('#'));
        if empty {
            return first.start;
        }
    }
    body.len()
}

/// A section's lines: from its heading to the next heading of its level or above.
pub fn section_text<'a>(body: &'a str, name: &str) -> &'a str {
    let analysis = analyze(body);
    let Some(at) = analysis.headings.iter().position(|h| h.title.eq_ignore_ascii_case(name)) else { return "" };
    let heading = &analysis.headings[at];
    let end =
        analysis.headings[at + 1..].iter().find(|h| h.level <= heading.level).map_or(body.len(), |h| h.line.start);
    &body[heading.line.start..end]
}
