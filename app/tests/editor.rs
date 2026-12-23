//! The real editor window in a headless runtime, driven by keys, clicks and pastes.

use std::path::Path;
use std::sync::mpsc::{self, Receiver};

use daily_tracker_app::controller::Msg;
use daily_tracker_app::editor::{self, Editor, Event, Note};
use daily_tracker_app::ui::Ui;
use daily_tracker_theme::kit;
use rune::{ClipboardContent, Cx, El, Env, Key, KeyEvent, Mods, Runtime};
use serde_json::{Value, json};

const FRONT: &str = "---\ntype: daily\ndate: 2026-03-09\ntags: [daily]\n---\n";

fn view(s: &Editor, cx: &mut Cx<Editor>) -> El {
    let mut ui = Ui { k: kit(false), mac: false, layer: Vec::new(), compact: false };
    let content = editor::view::body(&mut ui, s, cx);
    rune_kit::root(content, ui.layer)
}

/// What `dt read --json` would say about a note with this text.
fn reply(front: &str, body: &str) -> Value {
    json!({
        "path": "Daily/2026/2026-03-09.md",
        "content": format!("{front}{body}"),
        "body_start": front.len(),
        "base_hash": "h1",
        "read_only": false,
        "type": "daily",
        "vault": "Sample",
        "properties": [
            {"key": "type", "value": "daily", "owned": true},
            {"key": "tags", "value": "daily", "owned": false},
        ],
        "generated": [],
        "issues": [],
        "tags": ["release", "retry", "auth"],
    })
}

struct Window {
    rt: Runtime<Editor>,
    rx: Receiver<Msg>,
}

impl Window {
    fn open(reply: &Value) -> Window {
        let (tx, rx) = mpsc::channel();
        let rt = Runtime::new(Editor::connected(tx), view, (760.0, 640.0), Env::new(false, 1.0));
        let mut window = Window { rt, rx };
        let note = Note::from_reply(reply).expect("a note");
        window.draw();
        window.rt.update(move |s: &mut Editor, tx| s.settle(|s| s.load(note, false), tx));
        window.draw();
        window
    }

    /// A note with `body`, the cursor where `|` is, or at the end.
    fn with(body: &str) -> Window {
        let caret = body.find('|');
        let body = body.replacen('|', "", 1);
        let mut window = Window::open(&reply(FRONT, &body));
        window.select(caret.unwrap_or(body.len()), caret.unwrap_or(body.len()));
        window
    }

    fn draw(&mut self) {
        for _ in 0..3 {
            self.rt.frame(1.0 / 60.0);
            self.rt.settle_all();
        }
    }

    fn select(&mut self, anchor: usize, focus: usize) {
        self.rt.update(move |s: &mut Editor, tx| {
            s.text.set_selection(anchor, focus);
            tx.focus(editor::FIELD, true);
            s.moved(tx);
        });
        self.draw();
        self.sent();
    }

    fn press(&mut self, key: Key, mods: Mods) {
        self.rt.key(KeyEvent { key, mods });
        self.draw();
    }

    fn key(&mut self, key: Key) {
        self.press(key, Mods::default());
    }

    fn command(&mut self, c: char) {
        self.press(Key::Command(c), Mods { cmd: true, ..Mods::default() });
    }

    fn shift_command(&mut self, c: char) {
        self.press(Key::Command(c), Mods { cmd: true, shift: true, ..Mods::default() });
    }

    fn type_text(&mut self, text: &str) {
        for c in text.chars() {
            self.key(Key::Text(c.to_string()));
        }
    }

    fn paste(&mut self, content: ClipboardContent) {
        self.rt.paste_content(content);
        self.draw();
    }

    fn click(&mut self, role: &str, name: &str) {
        self.rt.click_by_role(role, name);
        self.draw();
    }

    fn has(&self, role: &str, name: &str) -> bool {
        !self.rt.find_all_by_role(role, name).is_empty()
    }

    fn text(&self) -> String {
        self.rt.state.text.text.clone()
    }

    /// The text with `|` at the cursor.
    fn marked(&self) -> String {
        let mut text = self.text();
        text.insert(self.rt.state.text.focus, '|');
        text
    }

    /// What the window asked the controller for since the last time.
    fn sent(&mut self) -> Vec<Event> {
        self.rx.try_iter().filter_map(|m| if let Msg::Editor(e) = m { Some(e) } else { None }).collect()
    }

    /// The same without the notes that the text changed.
    fn asked(&mut self) -> Vec<Event> {
        self.sent().into_iter().filter(|e| !matches!(e, Event::Changed(_))).collect()
    }
}

/// Where `dt` would split a note: after a closed frontmatter block, or else after the
/// byte order mark.
fn body_start(whole: &str) -> usize {
    let mark = whole.len() - whole.trim_start_matches('\u{feff}').len();
    let rule = |line: &str| line.trim_end() == "---";
    let mut lines = whole[mark..].split_inclusive('\n');
    let Some(first) = lines.next().filter(|line| rule(line)) else { return mark };
    let mut end = mark + first.len();
    for line in lines {
        end += line.len();
        if rule(line) && line.ends_with('\n') {
            return end;
        }
    }
    mark
}

#[test]
fn every_fixture_file_comes_back_byte_for_byte() {
    let folder = Path::new(env!("CARGO_MANIFEST_DIR")).join("tests/fixtures/editor");
    let mut files: Vec<_> = std::fs::read_dir(folder)
        .expect("the fixtures")
        .map(|entry| entry.expect("a fixture").path())
        .filter(|path| path.extension().is_some_and(|e| e == "md"))
        .collect();
    files.sort();
    assert!(files.len() >= 10, "{files:?}");
    for file in files {
        let name = file.display();
        let whole = String::from_utf8(std::fs::read(&file).expect("a fixture")).expect("UTF-8");
        let (front, body) = whole.split_at(body_start(&whole));
        let end = body.len();
        let mut window = Window::open(&reply(front, body));
        assert_eq!(window.rt.state.content(), whole, "{name}");
        assert!(!window.rt.state.dirty(), "{name}");
        // Drawing it, moving through it and an edit taken back change nothing.
        window.select(end, end);
        window.type_text("x");
        window.key(Key::Backspace);
        window.select(0, 0);
        for _ in 0..12 {
            window.key(Key::Down);
        }
        assert_eq!(window.rt.state.content(), whole, "{name}");
        assert!(!window.rt.state.dirty(), "{name}");
        // A save after typing writes every other byte as it was.
        window.select(end, end);
        window.type_text("x");
        window.command('s');
        assert_eq!(window.asked(), [Event::Save(format!("{whole}x"))], "{name}");
    }
}

#[test]
fn typing_is_saved_with_the_frontmatter_in_front() {
    let mut window = Window::with("## Log\n\n|");
    window.type_text("hello");
    assert!(window.sent().iter().any(|e| matches!(e, Event::Changed(Some(u)) if u.body == "## Log\n\nhello")));
    assert!(editor::view::state_line(&window.rt.state).ends_with("Not saved"));
    window.command('s');
    assert_eq!(window.asked(), [Event::Save(format!("{FRONT}## Log\n\nhello"))]);
    // A second Ctrl+S while the first is with `dt` does nothing.
    window.command('s');
    assert_eq!(window.asked(), []);
    let content = window.rt.state.content();
    window.rt.update(move |s: &mut Editor, _| s.was_saved(content, "h2".into(), "14:06".into()));
    window.draw();
    // The line in the file, frontmatter included.
    assert_eq!(editor::view::state_line(&window.rt.state), "Ln 8 · Saved 14:06");
    assert_eq!(window.rt.state.note.title(), "2026-03-09.md — Sample");
}

#[test]
fn each_formatting_key_changes_the_selection() {
    for (keys, shift, wanted) in [
        ('b', false, "**word**"),
        ('i', false, "*word*"),
        ('e', false, "`word`"),
        ('x', true, "~~word~~"),
        ('k', false, "[word]()"),
        ('1', false, "# word"),
        ('2', false, "## word"),
        ('3', false, "### word"),
        ('l', false, "- [ ] word"),
        ('c', true, "```\nword\n```"),
    ] {
        let mut window = Window::with("word");
        window.select(0, 4);
        if shift {
            window.shift_command(keys);
        } else {
            window.command(keys);
        }
        assert_eq!(window.text(), wanted, "Mod+{keys}");
        window.command('z');
        assert_eq!(window.text(), "word", "undo after Mod+{keys}");
    }
}

#[test]
fn undo_and_redo_are_the_fields_own() {
    let mut window = Window::with("");
    window.type_text("ab");
    window.command('b');
    let bold = window.text();
    window.command('z');
    assert_eq!(window.text(), "ab");
    window.shift_command('z');
    assert_eq!(window.text(), bold);
}

#[test]
fn enter_continues_a_list_and_shift_enter_does_not() {
    let mut window = Window::with("- [x] one|");
    window.key(Key::Enter);
    assert_eq!(window.marked(), "- [x] one\n- [ ] |");
    window.key(Key::Enter);
    assert_eq!(window.marked(), "- [x] one\n|");
    let mut window = Window::with("- one|");
    window.press(Key::Enter, Mods { shift: true, ..Mods::default() });
    assert!(window.marked().starts_with("- one\n") && !window.text().contains("\n- "));
}

#[test]
fn a_crlf_file_stays_one() {
    let mut window = Window::with("- one|\r\ntwo\r\n");
    window.key(Key::Enter);
    assert_eq!(window.marked(), "- one\r\n- |\r\ntwo\r\n");
    let mut window = Window::with("one\r\n|two");
    window.key(Key::Backspace);
    assert_eq!(window.marked(), "one|two");
    let mut window = Window::with("one|\r\ntwo");
    window.key(Key::Delete);
    assert_eq!(window.marked(), "one|two");
}

#[test]
fn tab_indents_until_esc_lets_it_leave() {
    let mut window = Window::with("- a\n- b|");
    window.key(Key::Tab);
    assert_eq!(window.text(), "- a\n\t- b");
    window.press(Key::Tab, Mods { shift: true, ..Mods::default() });
    assert_eq!(window.text(), "- a\n- b");
    window.key(Key::Escape);
    window.key(Key::Tab);
    assert_eq!(window.text(), "- a\n- b");
}

#[test]
fn the_toolbar_and_its_menu_do_what_the_keys_do() {
    for (name, wanted) in [
        ("Bold", "**word**"),
        ("Italic", "*word*"),
        ("Inline code", "`word`"),
        ("Link", "[word]()"),
        ("Checkbox", "- [ ] word"),
        ("Code block", "```\nword\n```"),
    ] {
        let mut window = Window::with("word");
        window.select(0, 4);
        window.click("button", name);
        assert_eq!(window.text(), wanted, "{name}");
        assert!(window.rt.state.text.focused, "{name}");
    }
    let mut window = Window::with("word");
    window.click("button", "More");
    window.click("menuitem", "Heading 2");
    assert_eq!(window.text(), "## word");
    window.click("button", "More");
    window.click("menuitem", "Open in Obsidian");
    assert_eq!(window.asked(), [Event::OpenObsidian]);
}

/// Clicks the first glyph of the text.
fn click_start(window: &mut Window) {
    let field = window.rt.elements().into_iter().find(|e| e.key.as_deref() == Some(editor::FIELD)).expect("the text");
    let (x, y) = (field.rect[0] + field.inset[0] + 3.0, field.rect[1] + field.inset[1] + 8.0);
    assert_eq!(window.rt.text_offset_at(editor::FIELD, x, y), Some(0));
    window.rt.pointer_move(x, y);
    window.rt.pointer_down(x, y);
    window.rt.pointer_up(x, y);
    window.draw();
}

#[test]
fn a_checkbox_is_ticked_by_a_click() {
    let body = "- [ ] one\n\nelsewhere";
    let mut window = Window::with(body);
    click_start(&mut window);
    assert_eq!(window.text(), "- [x] one\n\nelsewhere");
    // The cursor did not go to the box.
    assert_eq!(window.rt.state.text.focus, body.len());
}

#[test]
fn pasted_html_becomes_markdown_and_is_checked_for_secrets() {
    let mut window = Window::with("");
    window.paste(ClipboardContent::new("bold link").with_html("<p><b>bold</b> <a href=\"https://x.dev\">link</a></p>"));
    let text = window.text();
    assert_eq!(text, "**bold** [link](https://x.dev)");
    assert_eq!(window.asked(), [Event::Redact { at: 0, text }]);
}

#[test]
fn a_secret_is_replaced_and_a_save_waits_for_the_check() {
    let mut window = Window::with("key: ");
    window.paste(ClipboardContent::new("s3cret"));
    window.command('s');
    assert_eq!(window.asked(), [Event::Redact { at: 5, text: "s3cret".into() }]);
    window.rt.update(|s: &mut Editor, _| s.redacted(5, "s3cret", Some(("[REDACTED]".into(), 1)), false));
    window.draw();
    assert_eq!(window.marked(), "key: [REDACTED]|");
    assert_eq!(window.asked(), [Event::Save(format!("{FRONT}key: [REDACTED]"))]);
    // Undo puts back what was pasted.
    window.click("button", "Undo");
    assert_eq!(window.text(), "key: s3cret");
}

#[test]
fn a_paste_that_could_not_be_checked_is_not_saved_by_itself() {
    let mut window = Window::with("");
    window.paste(ClipboardContent::new("text"));
    window.command('s');
    window.asked();
    window.rt.update(|s: &mut Editor, _| s.redacted(0, "text", None, true));
    window.draw();
    assert_eq!(window.asked(), []);
    assert!(window.rt.state.problem.is_some());
}

#[test]
fn code_is_offered_a_block() {
    let code = "def f(x):\n    return x\n";
    let mut window = Window::with("see\n");
    window.paste(ClipboardContent::new(code));
    window.click("button", "Paste as code block");
    assert_eq!(window.text(), "see\n```\ndef f(x):\n    return x\n```\n");
}

#[test]
fn paste_in_a_block_and_mod_shift_v_stay_plain() {
    let html = "<b>x</b>";
    let mut window = Window::with("```\n|\n```\n");
    window.paste(ClipboardContent::new("<b>x</b>").with_html(html));
    assert_eq!(window.text(), "```\n<b>x</b>\n```\n");
    assert!(window.rt.state.notice.is_none());

    let mut window = Window::with("");
    let clipboard = rune::clipboard::memory();
    clipboard.set_content(ClipboardContent::new("plain").with_html(html));
    window.rt.use_clipboard(&clipboard);
    window.shift_command('v');
    assert_eq!(window.text(), "plain");
}

#[test]
fn typing_a_tag_offers_the_vaults_tags() {
    let mut window = Window::with("Fixed ");
    window.type_text("#re");
    let list = window.rt.state.tag_list.clone().expect("a list");
    assert_eq!(list.found, ["release", "retry"]);
    assert!(list.new);
    window.key(Key::Down);
    window.key(Key::Enter);
    assert_eq!(window.text(), "Fixed #retry ");
    assert!(window.rt.state.tag_list.is_none());

    let mut window = Window::with("");
    window.type_text("a #au");
    window.key(Key::Escape);
    assert!(window.rt.state.tag_list.is_none());
    window.type_text("t");
    assert!(window.rt.state.tag_list.is_none(), "dismissed stays dismissed");

    let mut window = Window::with("");
    window.type_text("a #re");
    window.click("button", "retry");
    assert_eq!(window.text(), "a #retry ");
    assert!(window.rt.state.text.focused);
}

#[test]
fn a_vault_from_a_newer_version_is_only_read() {
    let mut found = reply(FRONT, "text");
    found["read_only"] = json!(true);
    let mut window = Window::open(&found);
    window.select(0, 0);
    window.type_text("x");
    window.command('b');
    window.paste(ClipboardContent::new("y"));
    window.command('s');
    assert_eq!(window.text(), "text");
    assert_eq!(window.asked(), []);
    assert!(!window.has("button", "Bold"));
    assert_eq!(editor::view::state_line(&window.rt.state), "Read-only");
    assert!(window.rt.state.note.title().ends_with("(read-only)"));
    window.click("button", "Update now");
    assert_eq!(window.asked(), [Event::UpdateNow]);
}

#[test]
fn enter_on_a_refused_save_keeps_both() {
    let mut window = Window::with("mine");
    window.rt.update(|s: &mut Editor, tx| s.settle(|s| s.conflict = true, tx));
    window.draw();
    window.key(Key::Enter);
    assert_eq!(window.asked(), [Event::SaveCopy(format!("{FRONT}mine"))]);
}

#[test]
fn a_titled_note_is_named_by_its_title() {
    for (path, kind, wanted) in [
        ("Meetings/2026/2026-03-09 Sprint planning.md", "meeting", "Sprint planning — Sample"),
        ("Notes/plan.md", "note", "plan — Sample"),
        ("Daily/2026/2026-03-09.md", "daily", "2026-03-09.md — Sample"),
    ] {
        let mut found = reply("", "x");
        found["path"] = json!(path);
        found["type"] = json!(kind);
        assert_eq!(Note::from_reply(&found).expect("a note").title(), wanted);
    }
}

#[test]
fn a_refused_save_offers_three_ways_out() {
    for (button, wanted) in [
        ("Save as copy", Event::SaveCopy(format!("{FRONT}mine"))),
        ("Reload", Event::Reload),
        ("Overwrite", Event::Overwrite(format!("{FRONT}mine"))),
    ] {
        let mut window = Window::with("mine");
        window.rt.update(|s: &mut Editor, tx| s.settle(|s| s.conflict = true, tx));
        window.draw();
        window.click("button", button);
        assert_eq!(window.asked(), [wanted], "{button}");
    }
}

#[test]
fn a_change_underneath_offers_a_reload() {
    for (button, wanted) in [("Reload", Event::Reload), ("Keep mine", Event::KeepMine)] {
        let mut window = Window::with("text");
        window.rt.update(|s: &mut Editor, tx| s.settle(|s| s.changed_on_disk = true, tx));
        window.draw();
        window.click("button", button);
        assert_eq!(window.asked(), [wanted], "{button}");
    }
    let mut window = Window::with("text");
    window.type_text("x");
    window.rt.update(|s: &mut Editor, tx| s.settle(|s| s.changed_on_disk = true, tx));
    window.draw();
    assert!(window.has("button", "Reload, discard mine"));
}

fn generated() -> Value {
    let mut found = reply(FRONT, "## Standup\n\nmade\n\n## Log\n\n");
    found["generated"] = json!([{
        "section": "Standup",
        "run": ["plan", "--headless", "--refresh", "--date", "2026-03-09"],
        "rewrites": ["Morning Briefing", "Standup"],
        "regenerate": [{"model": "claude-haiku-5.5", "label": "Haiku 5.5", "usd": 0.001}],
    }]);
    found
}

fn run(args: &str, save: Option<String>) -> Event {
    Event::Run { args: args.split(' ').map(str::to_owned).collect(), save }
}

const PLAN: &str = "plan --headless --refresh --date 2026-03-09 --model claude-haiku-5.5";

#[test]
fn a_generated_section_is_written_again_by_dt() {
    let mut window = Window::open(&generated());
    window.click("button", "↻ Regenerate ▾");
    window.click("menuitem", "With Haiku 5.5");
    assert_eq!(window.asked(), [run(PLAN, None)]);
    // Nothing can be typed while the section is being written.
    window.select(0, 0);
    window.type_text("x");
    assert!(!window.text().starts_with('x'));
    assert!(editor::view::state_line(&window.rt.state).ends_with("Regenerating…"));
}

#[test]
fn writing_again_over_your_changes_is_asked_first() {
    let mut window = Window::open(&generated());
    let at = window.text().find("made").expect("there") + 4;
    window.select(at, at);
    window.type_text("!");
    window.sent();
    window.click("button", "↻ Regenerate ▾");
    window.click("menuitem", "With Haiku 5.5");
    assert_eq!(window.asked(), []);
    window.click("button", "Regenerate");
    let content = window.rt.state.content();
    assert_eq!(window.asked(), [run(PLAN, Some(content))]);
}

#[test]
fn a_failed_step_is_retried_from_its_block() {
    let body = "## Wrap-Up\n\n> [!warning] Wrap-up needs attention\n> Summary was short.\n> Run `dt issues retry \
                2026-03-09-wrapup-ab12`, or `dt issues dismiss 2026-03-09-wrapup-ab12` to write it yourself.\n\
                <!-- dt:issue id=2026-03-09-wrapup-ab12 flow=wrapup class=quality step=wrapup attempts=2 \
                device=x cost=0.002600 input=4000 model=claude-haiku-5.5 -->\n\n## Log\n\n";
    let mut found = reply(FRONT, body);
    found["issues"] = json!([{
        "id": "2026-03-09-wrapup-ab12",
        "retry": {"model": "claude-haiku-5.5", "label": "Haiku 5.5", "usd": 0.001},
        "escalate": {"model": "claude-sonnet-5.5", "label": "Sonnet 5.5", "usd": 0.03},
    }]);
    let retry = |model: &str| run(&format!("issues retry 2026-03-09-wrapup-ab12 --model {model}"), None);
    for (button, wanted) in [
        ("Retry", retry("claude-haiku-5.5")),
        ("Retry with Sonnet 5.5 ≈ $0.03", retry("claude-sonnet-5.5")),
        ("Details", Event::Details("2026-03-09-wrapup-ab12".into())),
    ] {
        let mut window = Window::open(&found);
        window.click("button", button);
        assert_eq!(window.asked(), [wanted], "{button}");
    }
}

#[test]
fn properties_open_and_tags_are_yours_to_change() {
    let mut window = Window::with("text");
    window.click("button", "Properties");
    window.click("textbox", "Tags");
    window.type_text(" release");
    window.key(Key::Enter);
    assert_eq!(
        window.asked(),
        [Event::SetProperty { key: "tags".into(), value: "daily release".into(), front: FRONT.into() }]
    );
    let front = FRONT.replace("[daily]", "[daily, release]");
    let new = front.clone();
    window.rt.update(move |s: &mut Editor, tx| {
        s.settle(|s| s.set_front(new, s.note.properties.clone()), tx);
    });
    window.draw();
    assert!(window.rt.state.dirty());
    window.command('s');
    assert_eq!(window.asked(), [Event::Save(format!("{front}text"))]);
}

#[test]
fn mod_s_saves_wherever_you_are_in_the_window() {
    let mut window = Window::with("text");
    window.type_text("!");
    window.click("button", "Properties");
    window.sent();
    window.command('s');
    assert_eq!(window.asked(), [Event::Save(format!("{FRONT}text!"))]);
}

#[test]
fn a_snippets_language_colours_its_block_too() {
    let mut found = reply("---\ntype: snippet\nlang: python\n---\n", "## Code\n\n```python\nx\n```\n");
    found["type"] = json!("snippet");
    found["properties"] = json!([{"key": "lang", "value": "python", "owned": false}]);
    let mut window = Window::open(&found);
    assert!(!window.has("button", "Bold"));
    window.rt.update(|s: &mut Editor, tx| s.choose_language("bash", tx));
    window.draw();
    assert_eq!(window.text(), "## Code\n\n```bash\nx\n```\n");
    assert!(window.asked().iter().any(|e| matches!(e, Event::SetProperty { value, .. } if value == "bash")));
}

/// Typing on a 2,000-line note stays inside a frame (plan §11). Debug builds only run
/// it; the bound is checked with `cargo test --release`.
#[test]
fn typing_on_2000_lines_is_smooth() {
    let note: String = (0..2000)
        .map(|i| match i % 8 {
            0 => format!("## Section {i}\n"),
            1 => "```python\n".to_string(),
            2 => "def retry(fn, attempts=3):  # again\n".to_string(),
            3 => "```\n".to_string(),
            4 => format!("- [ ] task {i} with **bold** and a [[Notes/x|link]] #auth\n"),
            _ => format!("- 14:{:02} entry {i} with *italics*, `code` and @alex #flaky-tests\n", i % 60),
        })
        .collect();
    let mut window = Window::with("");
    let found = reply(FRONT, &note);
    window.rt.update(move |s: &mut Editor, tx| {
        s.settle(|s| s.load(Note::from_reply(&found).expect("a note"), false), tx);
    });
    window.draw();
    let middle = note.len() / 2;
    let middle = note[..middle].rfind('\n').map_or(0, |n| n + 1);
    window.select(middle, middle);
    let mut costs: Vec<_> = (0..60)
        .map(|i| {
            let started = std::time::Instant::now();
            window.rt.key(KeyEvent { key: Key::Text("x".into()), mods: Mods::default() });
            window.rt.frame(f64::from(i).mul_add(1.0 / 60.0, 10.0));
            started.elapsed()
        })
        .collect();
    costs.sort();
    println!("key + frame: median {:?}, p95 {:?}, max {:?}", costs[30], costs[57], costs[59]);
    assert_eq!(window.text().len(), note.len() + 60);
    if !cfg!(debug_assertions) {
        assert!(costs[57] < std::time::Duration::from_millis(16), "p95 {:?}", costs[57]);
    }
}
