//! Quick capture (CAP): what was typed, which tab, and how it is drawn.
//!
//! Handlers change this state and tell the controller what was asked for; only the
//! controller talks to `dt`.

use std::sync::mpsc::Sender;

use daily_tracker_theme::{space, window};
use rune::{El, Key, KeyEvent, TextEdit, Tx, col, row};
use rune_kit::{
    Callout, SegmentedControl, Select, SelectAppearance, SelectState, State as Look, TextArea, TextInput, Toast,
};

use crate::controller::{Msg, Outbox};
use crate::dt::Value;
use crate::ui::{Press, Ui, keeps_keys};

const WIDTH: f32 = window::CAPTURE.0;
const PREVIEW_LINES: usize = 4;
/// The panel's motion runs at this share of the usual speed, so a tab change can be followed.
const PACE: f32 = 0.65;
/// How far a focus outline reaches past its control.
const RING: f32 = 4.0;
const DUE: [&str; 3] = ["none", "today", "tomorrow"];
pub(crate) const LANGUAGES: [&str; 14] = [
    "plain text",
    "bash",
    "c",
    "cpp",
    "csharp",
    "go",
    "javascript",
    "python",
    "rust",
    "sql",
    "typescript",
    "yaml",
    "json",
    "powershell",
];
/// The key of the text field, for focus.
pub const ENTRY: &str = "capture-entry";

/// One tab, taken from the vault's note-type registry.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Kind {
    pub name: String,
    pub label: String,
    /// The typed shortcut, such as `t:`.
    pub prefix: Option<String>,
    /// A note of its own with a title; otherwise a line in a section.
    pub is_note: bool,
    /// The body is code, taken from the clipboard.
    pub code: bool,
    /// Note types: where they go and what they are linked from.
    pub folder: String,
    pub linked_in: Option<String>,
    pub headings: Vec<String>,
}

impl Kind {
    pub fn new(name: &str, prefix: Option<&str>, is_note: bool) -> Self {
        let mut label = name.to_owned();
        if let Some(first) = label.get_mut(0..1) {
            first.make_ascii_uppercase();
        }
        Kind {
            name: name.into(),
            label,
            prefix: prefix.map(str::to_owned),
            is_note,
            code: false,
            folder: String::new(),
            linked_in: None,
            headings: Vec::new(),
        }
    }
}

/// The default registry, used until `dt registry` answers.
pub fn builtin_kinds() -> Vec<Kind> {
    let mut snippet = Kind::new("snippet", Some("s:"), true);
    snippet.code = true;
    vec![
        Kind::new("log", None, false),
        Kind::new("todo", Some("t:"), false),
        Kind::new("thought", Some("th:"), false),
        Kind::new("meeting", Some("m:"), true),
        snippet,
        Kind::new("note", Some("n:"), true),
    ]
}

/// The tabs for `dt registry --json`: the usual six in their usual order, then any others.
pub fn kinds_from(registry: &Value) -> Vec<Kind> {
    const ORDER: [&str; 6] = ["log", "todo", "thought", "meeting", "snippet", "note"];
    let mut found = Vec::new();
    let text = |value: &Value| value.as_str().map(str::to_owned);
    if let Some(entries) = registry["entry_kinds"].as_object() {
        for (name, entry) in entries {
            found.push(Kind::new(name, entry["prefix"].as_str(), false));
        }
    }
    if let Some(notes) = registry["note_types"].as_object() {
        for (name, note) in notes {
            // Only titled notes are captured; the daily and weekly notes make themselves.
            if !note["filename"].as_str().is_some_and(|f| f.contains("{title}")) {
                continue;
            }
            let mut kind = Kind::new(name, note["prefix"].as_str(), true);
            kind.code = note["body"].as_str() == Some("code");
            kind.folder = text(&note["folder"]).unwrap_or_default();
            kind.linked_in = text(&note["link_from"]["section"]);
            kind.headings = note["headings"].as_array().into_iter().flatten().filter_map(text).collect();
            found.push(kind);
        }
    }
    found.sort_by_key(|k| (ORDER.iter().position(|n| *n == k.name).unwrap_or(ORDER.len()), k.name.clone()));
    if found.is_empty() { builtin_kinds() } else { found }
}

/// `t: buy milk` gives the todo tab's index, the prefix as typed and the rest.
pub fn split_prefix(kinds: &[Kind], text: &str) -> Option<(usize, String, String)> {
    let mut best: Option<(usize, usize)> = None;
    for (index, kind) in kinds.iter().enumerate() {
        let Some(prefix) = &kind.prefix else { continue };
        let head = text.get(..prefix.len());
        let after = text.get(prefix.len()..).and_then(|rest| rest.chars().next());
        if head.is_some_and(|h| h.eq_ignore_ascii_case(prefix))
            && after.is_some_and(char::is_whitespace)
            && best.is_none_or(|(_, length)| prefix.len() > length)
        {
            best = Some((index, prefix.len()));
        }
    }
    best.map(|(index, length)| (index, text[..length].to_owned(), text[length..].trim_start().to_owned()))
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub enum Phase {
    Editing,
    /// `slow` once the save has taken long enough to say so.
    Saving {
        slow: bool,
    },
    Saved(Saved),
    Error(String),
}

#[derive(Clone, Debug, Default, PartialEq, Eq)]
pub struct Saved {
    pub line: String,
    pub quote: Option<String>,
    pub path: String,
    pub notes: Vec<String>,
}

/// What a save asks `dt` to do.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Request {
    pub args: Vec<String>,
    pub stdin: Option<String>,
    pub kind: Kind,
    /// The entry or title as typed.
    pub text: String,
    pub keep_open: bool,
}

/// What the panel asks of the controller.
#[derive(Clone, Debug, PartialEq, Eq)]
pub enum Event {
    Save(Box<Request>),
    Close,
    /// The text or tab changed: keep the draft.
    Changed {
        kind: String,
        text: String,
    },
    ClearDraft,
    ReadClipboard,
    OpenNote(String),
    /// `Mod+,`.
    Settings,
    /// On a read-only device.
    UpdateNow,
}

pub struct Capture {
    pub kinds: Vec<Kind>,
    pub tab: usize,
    pub vault: String,
    pub stamp: String,
    pub year: String,
    pub text: TextEdit,
    pub source: TextEdit,
    pub due: usize,
    pub language: String,
    /// `None` until the clipboard has been read.
    pub clipboard: Option<String>,
    pub phase: Phase,
    /// The prefix that chose this tab, so Backspace can give it back.
    pub typed_prefix: Option<String>,
    pub draft_from: Option<String>,
    pub read_only: bool,
    /// On a read-only device, the captures waiting for an update (§16.8).
    pub queued: Option<usize>,
    pub toast: Option<String>,
    /// Where meetings open: `app`, `obsidian` or `none`.
    pub open_meetings_in: String,
    pub mac: bool,
    /// The appearance setting; `None` follows the system.
    pub dark: Option<bool>,
    /// Renders only: draw the field focused without a live caret.
    pub still: bool,
    pub due_select: SelectState,
    pub language_select: SelectState,
    /// Set in the main window when there is no tray: it shows this instead.
    pub fallback: Option<crate::fallback::Fallback>,
    /// The stand-in window's **Regenerate** menu is open.
    pub fallback_more: bool,
    pub out: Outbox,
}

impl Default for Capture {
    fn default() -> Self {
        Capture {
            kinds: builtin_kinds(),
            tab: 0,
            vault: String::new(),
            stamp: String::new(),
            year: String::new(),
            text: TextEdit::new(""),
            source: TextEdit::new(""),
            due: 0,
            language: LANGUAGES[0].into(),
            clipboard: None,
            phase: Phase::Editing,
            typed_prefix: None,
            draft_from: None,
            read_only: false,
            queued: None,
            toast: None,
            open_meetings_in: "app".into(),
            mac: cfg!(target_os = "macos"),
            dark: None,
            still: false,
            due_select: SelectState::default(),
            language_select: SelectState::default(),
            fallback: None,
            fallback_more: false,
            out: Outbox::default(),
        }
    }
}

impl Capture {
    pub fn connected(tx: Sender<Msg>) -> Self {
        Capture { out: Outbox::new(tx), ..Capture::default() }
    }

    pub fn kind(&self) -> &Kind {
        &self.kinds[self.tab.min(self.kinds.len() - 1)]
    }

    pub fn tab_named(&self, name: &str) -> Option<usize> {
        self.kinds.iter().position(|k| k.name == name)
    }

    fn ask(&self, event: Event) {
        self.out.send(Msg::Capture(event));
    }

    pub fn list_open(&self) -> bool {
        self.due_select.is_open() || self.language_select.is_open()
    }

    /// Empties the panel for the next entry, keeping the vault and the tabs.
    pub fn reset(&mut self) {
        self.text = self.replaced("");
        self.source = TextEdit::new("");
        self.tab = 0;
        self.due = 0;
        self.language = LANGUAGES[0].into();
        self.clipboard = None;
        self.phase = Phase::Editing;
        self.typed_prefix = None;
        self.draft_from = None;
        self.toast = None;
    }

    /// A new text for the field that keeps the keys if it has them. A plain new model
    /// would drop focus, and with it whatever is typed next.
    fn replaced(&self, text: impl Into<String>) -> TextEdit {
        let mut edit = TextEdit::new(text);
        edit.focused = self.text.focused;
        edit
    }

    pub fn set_tab(&mut self, tab: usize) {
        if tab >= self.kinds.len() || matches!(self.phase, Phase::Saving { .. }) {
            return;
        }
        // What was just saved is done with: another tab starts a new entry.
        if matches!(self.phase, Phase::Saved(_)) {
            self.text = self.replaced("");
            self.source = TextEdit::new("");
            self.due = 0;
        }
        self.tab = tab;
        self.typed_prefix = None;
        self.phase = Phase::Editing;
        if self.kind().code {
            self.ask(Event::ReadClipboard);
        }
        self.changed();
    }

    fn changed(&self) {
        let prefix = self.typed_prefix.as_deref().unwrap_or_default();
        let kind = if prefix.is_empty() { self.kind().name.clone() } else { self.kinds[0].name.clone() };
        // A draft keeps the prefix, so restoring it picks the same tab again.
        let text = if prefix.is_empty() { self.text.text.clone() } else { format!("{prefix} {}", self.text.text) };
        let text = if self.text.text.is_empty() { String::new() } else { text };
        self.ask(Event::Changed { kind, text });
    }

    /// Runs after every edit: a typed prefix picks its tab, and an error is over.
    pub fn edited(&mut self) {
        self.toast = None;
        if !matches!(self.phase, Phase::Saving { .. }) {
            self.phase = Phase::Editing;
        }
        if self.tab == 0
            && let Some((tab, prefix, rest)) = split_prefix(&self.kinds, &self.text.text)
        {
            self.text = self.replaced(rest);
            self.tab = tab;
            self.typed_prefix = Some(prefix);
            if self.kind().code {
                self.ask(Event::ReadClipboard);
            }
        }
        self.changed();
    }

    /// Backspace at the start undoes a prefix. Returns whether it did.
    fn undo_prefix(&mut self) -> bool {
        if self.text.anchor != 0 || self.text.focus != 0 {
            return false;
        }
        let Some(prefix) = self.typed_prefix.take() else { return false };
        let mut text = self.replaced(format!("{prefix}{}", self.text.text));
        text.set_selection(prefix.len(), prefix.len());
        self.text = text;
        self.tab = 0;
        true
    }

    /// The `dt` command for what is in the panel, or `None` if there is nothing to save.
    pub fn request(&self, keep_open: bool, editor: bool) -> Option<Request> {
        let kind = self.kind().clone();
        let text = self.text.text.trim().to_owned();
        if text.is_empty() {
            return None;
        }
        let mut args: Vec<String> = Vec::new();
        let mut stdin = None;
        let mut push = |parts: &[&str]| args.extend(parts.iter().map(|p| (*p).to_owned()));
        if !kind.is_note {
            match kind.name.as_str() {
                "log" | "thought" | "todo" => push(&[&kind.name, "--stdin"]),
                other => push(&["add", other, "--stdin"]),
            }
            if kind.name == "todo" && self.due > 0 {
                push(&["--due", DUE[self.due]]);
            }
            push(&["--via", "app"]);
            stdin = Some(text.clone());
        } else {
            match kind.name.as_str() {
                "meeting" => {
                    push(&["meeting", "--via", "app", "--open", &self.open_meetings_in]);
                }
                "note" => push(&["note", "--via", "app"]),
                "snippet" => {
                    push(&["snip", "--via", "app"]);
                    if self.language != LANGUAGES[0] {
                        push(&["--lang", &self.language]);
                    }
                    let source = self.source.text.trim();
                    if !source.is_empty() {
                        push(&["--source", source]);
                    }
                    // The code the panel shows. The editor can also start empty.
                    stdin = self.clipboard.clone().filter(|c| !c.trim().is_empty());
                    if !editor && stdin.is_none() {
                        return None;
                    }
                }
                other => push(&["add", other]),
            }
            if editor && matches!(kind.name.as_str(), "note" | "snippet") {
                push(&["--editor"]);
            }
            push(&["--", &text]);
        }
        Some(Request { args, stdin, kind, text, keep_open })
    }

    fn submit(&mut self, request: Option<Request>) {
        // A saved entry is still in the panel until it closes; it is not saved twice.
        // A read-only device saves only where `dt` queues for it.
        if (self.read_only && self.queued.is_none()) || matches!(self.phase, Phase::Saving { .. } | Phase::Saved(_)) {
            return;
        }
        let Some(request) = request else { return };
        // The field is read-only from now, so nothing typed meanwhile can be lost.
        self.phase = Phase::Saving { slow: false };
        self.toast = None;
        self.ask(Event::Save(Box::new(request)));
    }

    /// Enter. A note is made and opened, since writing it is the point.
    pub fn save(&mut self, keep_open: bool) {
        let request = self.request(keep_open, self.kind().name == "note" && !keep_open);
        self.submit(request);
    }

    /// Enter on a tab or a list saves, as it does in a text field. With nothing to save
    /// it goes to the field.
    fn enter_from_a_control(&mut self, event: &KeyEvent, tx: &mut Tx) -> bool {
        let mods = event.mods;
        if event.key != Key::Enter || mods.shift || mods.alt || mods.cmd || self.list_open() {
            return false;
        }
        if self.text.text.trim().is_empty() {
            tx.focus(ENTRY, true);
        } else {
            self.save(false);
        }
        true
    }

    /// Titled notes can be opened to write in; entries stay in the panel until Phase 12.
    fn expand(&mut self) {
        if self.kind().is_note {
            let request = self.request(false, true);
            self.submit(request);
        }
    }

    /// Keys the panel takes before the text field does.
    pub fn key(&mut self, event: &KeyEvent, tx: &mut Tx) -> bool {
        let mods = event.mods;
        match &event.key {
            Key::Escape if self.list_open() => false,
            Key::Escape => {
                self.ask(Event::Close);
                true
            }
            _ if mods.cmd && !mods.shift && event.is_command(',') => {
                self.ask(Event::Settings);
                true
            }
            Key::Enter if mods.cmd => {
                self.save(true);
                true
            }
            Key::Backspace if !mods.cmd && !mods.alt => self.undo_prefix(),
            _ if mods.cmd && mods.shift && event.is_command('e') => {
                self.expand();
                true
            }
            _ if mods.cmd && !mods.shift => {
                let digit = (1..=self.kinds.len().min(9)).find(|n| event.is_command((b'0' + *n as u8) as char));
                if let Some(n) = digit {
                    self.set_tab(n - 1);
                    tx.focus(ENTRY, true);
                }
                digit.is_some()
            }
            _ => false,
        }
    }
}

/// The words that differ between tabs (the "every tab × state" table).
struct Words {
    placeholder: String,
    failed: &'static str,
    saving: &'static str,
    action: &'static str,
}

fn words(kind: &Kind) -> Words {
    let placeholder = match kind.name.as_str() {
        "log" => "What did you just do?".to_owned(),
        "todo" => "What needs doing?".to_owned(),
        "thought" => "What's on your mind?".to_owned(),
        _ if kind.is_note => format!("{} title", kind.label),
        _ => kind.label.clone(),
    };
    Words {
        placeholder,
        failed: if kind.name == "meeting" { "Couldn't create." } else { "Couldn't save." },
        saving: if matches!(kind.name.as_str(), "meeting" | "note") { "Creating…" } else { "Saving…" },
        action: match kind.name.as_str() {
            "meeting" => "Create",
            "note" => "Write…",
            _ => "Save",
        },
    }
}

/// The confirmation line for what `dt` says it wrote.
pub fn saved(request: &Request, reply: &Value) -> Saved {
    let time = reply["time"].as_str().unwrap_or_default();
    let section = reply["section"].as_str();
    let path = reply["path"].as_str().unwrap_or_default().to_owned();
    let linked = reply["linked_in"].as_str().is_some();
    let link = request.kind.linked_in.as_deref().unwrap_or("Log");
    let and_linked = if linked { format!(", linked in {link}") } else { String::new() };
    let waiting = reply["queued"].as_u64().unwrap_or(0) > 0;
    let mut line = match (section, request.kind.name.as_str(), reply["kind"].as_str()) {
        _ if waiting => "Queued · written after you update".to_owned(),
        (Some(section), ..) => format!("Saved to {section} · {time}"),
        // A long entry becomes a note of its own.
        (None, _, Some("note")) if !request.kind.is_note => format!("Saved note{and_linked}"),
        (None, "meeting", _) => format!("Created {} · {time}", request.text),
        _ => format!("Saved {}{and_linked}", request.kind.name),
    };
    let redacted: u64 = reply["redactions"].as_array().into_iter().flatten().filter_map(|r| r["count"].as_u64()).sum();
    match redacted {
        0 => {}
        1 => line.push_str(" · 1 secret redacted"),
        n => line.push_str(&format!(" · {n} secrets redacted")),
    }
    let quote = (request.kind.name == "log" && section.is_some() && redacted == 0)
        .then(|| format!("\"{}\"", request.text.lines().next().unwrap_or_default()));
    let notes = reply["warnings"].as_array().into_iter().flatten().filter_map(|w| w.as_str().map(str::to_owned));
    Saved { line, quote, path, notes: notes.collect() }
}

fn header(ui: &Ui, s: &Capture) -> El {
    ui.split(ui.caption(s.vault.clone()), ui.caption(s.stamp.clone()))
}

fn tabs(ui: &Ui, s: &Capture) -> El {
    let labels: Vec<&str> = s.kinds.iter().map(|k| k.label.as_str()).collect();
    SegmentedControl::new(&labels, Some(s.tab))
        .label("Note type")
        .fit()
        .on_pick(|s: &mut Capture, tab, tx| {
            s.set_tab(tab);
            // Picked with the keyboard: stay on the tabs, so the arrows keep working.
            if !tx.focus_visible() {
                tx.focus(ENTRY, true);
            }
        })
        .build(&ui.k)
}

/// A control that Enter saves from.
fn saves_on_enter(control: El) -> El {
    col().child(control).on_key_preview(|s: &mut Capture, event, tx| s.enter_from_a_control(event, tx))
}

fn field(ui: &Ui, s: &Capture, focused: bool) -> El {
    let w = words(s.kind());
    let width = Ui::inner(WIDTH);
    let read_only = matches!(s.phase, Phase::Saving { .. });
    // Titles are one line; entries grow.
    if s.kind().is_note {
        let mut field = TextInput::new(&s.text)
            .label(w.placeholder.as_str())
            .placeholder(w.placeholder.clone())
            .width(Some(width))
            .read_only(read_only)
            .on_edit(|s: &mut Capture| &mut s.text)
            .on_change(|s: &mut Capture, _| s.edited())
            .on_submit(|s: &mut Capture, _| s.save(false));
        if focused && s.still {
            field = field.state(Look::Focus);
        }
        rune::col().key(ENTRY).child(field.build(&ui.k))
    } else {
        let mut field = TextArea::new(&s.text)
            .label("Entry")
            .placeholder(w.placeholder)
            .width(Some(width))
            .auto_grow(1, 8)
            .read_only(read_only)
            .on_edit(|s: &mut Capture| &mut s.text)
            .on_change(|s: &mut Capture, _| s.edited())
            .on_submit(|s: &mut Capture, _| s.save(false));
        if focused && s.still {
            field = field.state(Look::Focus);
        }
        rune::col().key(ENTRY).child(field.build(&ui.k))
    }
}

/// A labelled line of the snippet tab.
fn labelled(ui: &Ui, label: &str, control: El) -> El {
    row().gap(space::MD).center_y().child(col().w(64.0).child(ui.caption(label))).child(control)
}

fn snippet_details(ui: &mut Ui, s: &Capture, out: &mut Vec<El>) {
    let language = Select::new("language", &LANGUAGES)
        .current(Some(&s.language))
        .appearance(SelectAppearance::Field)
        .max_height(160.0)
        .open_state(&s.language_select, |s: &mut Capture| &mut s.language_select)
        .on_choose(|s: &mut Capture, choice, _| s.language = choice.into())
        .build(&ui.k, &mut ui.layer)
        .label("Language");
    let source = TextInput::new(&s.source)
        .label("Source")
        .placeholder("optional")
        .width(Some(280.0))
        .on_edit(|s: &mut Capture| &mut s.source)
        .on_submit(|s: &mut Capture, _| s.save(false))
        .build(&ui.k);
    out.push(labelled(ui, "Language", saves_on_enter(language).w(280.0)));
    out.push(labelled(ui, "Source", source));

    let Some(code) = s.clipboard.as_deref() else { return };
    let replace = ui.button("Replace from clipboard", Press::Neutral).on_press(|s: &mut Capture| {
        s.ask(Event::ReadClipboard);
    });
    if code.trim().is_empty() {
        out.push(ui.muted("Clipboard is empty. Copy some code, or expand to type it."));
        out.push(ui.buttons([replace]));
        return;
    }
    let total = code.trim_end().lines().count();
    let plural = if total == 1 { "line" } else { "lines" };
    out.push(ui.split(ui.caption(format!("From clipboard · {total} {plural}")), replace));
    let shown: Vec<&str> = code.lines().take(PREVIEW_LINES).collect();
    let mut preview =
        col().w_full().padding(space::SM).radius(ui.k.radius.md).fill(ui.k.c.layer_01).child(ui.mono(shown.join("\n")));
    if total > PREVIEW_LINES {
        preview = preview.child(ui.caption(format!("… {} more lines", total - PREVIEW_LINES)));
    }
    out.push(preview);
}

/// The fields under the text field that belong to one tab.
fn details(ui: &mut Ui, s: &Capture) -> Vec<El> {
    let mut out = Vec::new();
    let kind = s.kind();
    let typed = !s.text.text.is_empty() && s.typed_prefix.is_none();
    match kind.name.as_str() {
        "todo" => {
            let due = Select::new("due", &DUE)
                .current(Some(DUE[s.due]))
                .appearance(SelectAppearance::Field)
                .open_state(&s.due_select, |s: &mut Capture| &mut s.due_select)
                .on_choose(|s: &mut Capture, choice, _| s.due = DUE.iter().position(|d| *d == choice).unwrap_or(0))
                .build(&ui.k, &mut ui.layer)
                .label("Due");
            let hint = match &s.typed_prefix {
                Some(prefix) => format!("from \"{prefix}\" · Backspace to undo"),
                None => String::new(),
            };
            out.push(ui.split(
                row().gap(space::SM).center_y().child(ui.caption("Due")).child(saves_on_enter(due).w(160.0)),
                ui.caption(hint),
            ));
        }
        "meeting" if typed && !kind.headings.is_empty() => {
            out.push(ui.muted(format!("Template: meeting · {}", kind.headings.join(", "))));
        }
        "note" if typed && !kind.folder.is_empty() => {
            let folder = kind.folder.replace("{yyyy}", &s.year);
            let linked = kind.linked_in.as_ref().map(|l| format!(" and linked in today's {l}")).unwrap_or_default();
            out.push(ui.muted(format!("Saved to {folder}{linked}")));
        }
        _ if kind.code => snippet_details(ui, s, &mut out),
        _ => {}
    }
    out
}

fn footer_hint(ui: &Ui, s: &Capture) -> String {
    let enter = ui.keys("Enter");
    match s.kind().name.as_str() {
        "meeting" => format!("{enter} create and edit · {} expand", ui.keys("Mod+Shift+E")),
        "note" => format!("{enter} write it · {} expand", ui.keys("Mod+Shift+E")),
        "snippet" => format!("{enter} save · {} edit code", ui.keys("Mod+Shift+E")),
        "todo" => format!("{enter} save · Esc close"),
        _ => format!("{enter} save · {} new line · Esc close", ui.keys("Shift+Enter")),
    }
}

/// The panel. The design gallery draws exactly this.
pub fn panel(ui: &mut Ui, s: &Capture) -> El {
    layout(ui, s, true)
}

/// Quick capture as the whole of a native window, where there are no overlays. The window
/// is as tall as what this lays out, so nothing here may stretch to fill it.
pub fn window(mut ui: Ui, s: &Capture) -> El {
    let content = layout(&mut ui, s, false);
    let mut page = col().w_full().fill(ui.k.c.bg_base).child(keeps_keys::<Capture>(content));
    if s.list_open() {
        // A list is drawn over the window and can't reach past it, so make room. A click
        // anywhere in that room closes it.
        page = page.min_h(window::CAPTURE_MAX_HEIGHT).hit();
    }
    // Not `rune_kit::root`, which fills the window.
    rune::el().w_full().child(page).children(ui.layer)
}

/// `floating` draws the card over other windows; otherwise it is the window itself.
fn layout(ui: &mut Ui, s: &Capture, floating: bool) -> El {
    let w = words(s.kind());
    let mut body = col().w_full().gap(space::SM);
    let picker = (!s.read_only).then(|| saves_on_enter(tabs(ui, s)).animated_changes());
    let footer = match &s.phase {
        Phase::Saved(done) => {
            body = body.child(ui.ok(done.line.clone()));
            if let Some(quote) = &done.quote {
                body = body.child(ui.muted(quote.clone()));
            }
            for note in &done.notes {
                body = body.child(ui.muted(note.clone()));
            }
            let path = done.path.clone();
            ui.split(
                ui.caption(format!("{} would have kept this open", ui.keys("Mod+Enter"))),
                ui.button("Open note", Press::Neutral).on_press(move |s: &mut Capture| {
                    s.ask(Event::OpenNote(path.clone()));
                }),
            )
        }
        Phase::Saving { slow: true } => {
            body = body.child(field(ui, s, false));
            ui.split(ui.busy(w.saving), ui.disabled(w.action, Press::Primary))
        }
        Phase::Error(reason) => {
            body = body.child(field(ui, s, false)).child(
                Callout::danger()
                    .title(format!("{} Your text is still here.", w.failed))
                    .description(reason.clone())
                    .build(&ui.k),
            );
            let text = s.text.text.clone();
            ui.split(
                ui.caption("Esc keeps it as a draft"),
                ui.buttons([
                    ui.button("Copy text", Press::Neutral)
                        .on_press(move |_: &mut Capture, tx: &mut Tx| tx.copy(text.clone())),
                    ui.button("Try again", Press::Primary).on_press(|s: &mut Capture| s.save(false)),
                ]),
            )
        }
        _ if s.read_only => {
            let after = if s.queued.is_some() {
                "Entries are queued here and written after you update."
            } else {
                "Your text is kept here; save it after you update."
            };
            body = body
                .child(tabs(ui, s))
                .child(
                    Callout::warning()
                        .title("Read-only. Your vault was upgraded on another device.")
                        .description(after)
                        .build(&ui.k),
                )
                .child(field(ui, s, true));
            match s.queued {
                Some(queued) => ui.split(
                    ui.caption(if queued == 1 { "1 entry queued".into() } else { format!("{queued} entries queued") }),
                    ui.buttons([
                        ui.button("Update now", Press::Neutral).on_press(|s: &mut Capture| s.ask(Event::UpdateNow)),
                        ui.button("Queue", Press::Primary).on_press(|s: &mut Capture| s.save(false)),
                    ]),
                ),
                None => ui.split(ui.caption("Esc close"), ui.disabled(w.action, Press::Primary)),
            }
        }
        _ => {
            body = body.child(field(ui, s, true));
            for part in details(ui, s) {
                body = body.child(part);
            }
            if let Some(time) = &s.draft_from {
                let clear = ui.button("Clear", Press::Ghost).on_press(|s: &mut Capture, tx: &mut Tx| {
                    s.text = TextEdit::new("");
                    s.draft_from = None;
                    s.ask(Event::ClearDraft);
                    tx.focus(ENTRY, true);
                });
                body = body.child(ui.split(ui.muted(format!("Draft restored from {time}")), clear));
            }
            let save = ui.button(w.action, Press::Primary).on_press(|s: &mut Capture| s.save(false));
            ui.split(ui.caption(footer_hint(ui, s)), save)
        }
    };
    // New fields are there at once, so one tab's never morph into the next one's. What
    // moves is the panel's height, which uncovers them.
    // The clip has a little room above and below, for focus outlines.
    let rest = col().w_full().py(RING).my(-RING).clip_y().child(body.instant_changes());
    let mut body = col().w_full().gap(space::SM);
    if let Some(picker) = picker {
        body = body.child(picker);
    }
    let body = body.child(rest);
    let footer = col().w_full().child(footer.instant_changes());
    let head = Some(header(ui, s));
    let panel =
        if floating { ui.panel(WIDTH, head, body, Some(footer)) } else { ui.sheet(WIDTH, head, body, Some(footer)) };
    let panel = panel.hit().time_scale(PACE).on_key_preview(|s: &mut Capture, event, tx| s.key(event, tx));
    let mut out = col().gap(space::MD).child(panel);
    if let Some(toast) = &s.toast {
        let toast = Toast::new("saved", toast.clone()).build(&ui.k).hit();
        // A window has no margin around the card for the toast to sit in.
        out = out.child(if floating { toast } else { col().padding(space::MD).pt(0.0).child(toast) });
    }
    keeps_keys::<Capture>(out)
}
