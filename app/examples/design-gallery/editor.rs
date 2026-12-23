//! The editor (EDT): the app's own window in each state of the design, with made-up notes.
//! It has its own state type, so the gallery runs it as a second app for these scenes.

use daily_tracker_app::editor::{self, Editor, Note, Notice, TagList};
use daily_tracker_app::ui::Ui;
use daily_tracker_theme::{kit, window};
use rune::{Cx, El};
use serde_json::{Value, json};

const DAILY: &str = "# Monday, Mar 9 2026

## Plan
Finish DEMO-142, then release notes.

## Todos
- [x] Review PR #412
- [ ] Write rollback notes for web-shop

## Log
- 09:40 Reproduced the retry bug #flaky-tests
- 11:05 Paired with **@alex** on the fix
- 14:05 Merged the retry wrapper, see [[Snippets/2026/retry|Retry wrapper]]
";

const SNIPPET: &str = "# Retry wrapper

```python
def retry(fn, attempts=3):
    for i in range(attempts):
        try:
            return fn()
        except TimeoutError:
            if i == attempts - 1:
                raise
```

## Notes
";

const MEETING: &str = "# Sprint planning
## Agenda

## Notes

## Decisions

## Action Items
- [ ]
";

const ELEMENTS: &str = "# Elements

Some *italic*, **bold**, ~~struck~~, ==marked== and `code`, with a [link](https://example.com).

> A quoted line
> [!note] A callout

- [ ] open
  - [x] done, with ![[diagram.png]] #tag

```rust
fn main() {
    println!(\"{}\", 42); // a comment
}
```

%% hidden from the reader %%
";

const WRAP: &str = "## Wrap-Up

### Accomplishments
- Retry wrapper merged (payments-api)
### In progress
- Release notes for web-shop

## Log
- 14:05 Merged the retry wrapper
";

const ISSUE: &str = "## Wrap-Up

> [!warning] Wrap-up needs attention
> Summary was missing \"Accomplishments\" after a repair retry (Haiku 5.5). Cost so far: $0.0026.
> Run `dt issues retry 2026-03-09-wrapup-ab12`, or `dt issues dismiss 2026-03-09-wrapup-ab12` to write it yourself.
<!-- dt:issue id=2026-03-09-wrapup-ab12 flow=wrapup class=quality step=wrapup attempts=2 device=x cost=0.002600 input=4000 model=claude-haiku-5.5 -->
";

const DAILY_PATH: &str = "Daily/2026/2026-03-09.md";

fn property(key: &str, value: &str) -> Value {
    json!({"key": key, "value": value, "owned": !matches!(key, "tags" | "lang")})
}

/// A note as `dt read` would give it, with the frontmatter that makes `front_lines`.
fn note(path: &str, body: &str, properties: &[(&str, &str)], extra: Value) -> Note {
    let front: String = std::iter::once("---\n".to_owned())
        .chain(properties.iter().map(|(k, v)| format!("{k}: {v}\n")))
        .chain(["---\n".to_owned()])
        .collect();
    let mut found = json!({
        "path": path, "content": format!("{front}{body}"), "body_start": front.len(),
        "base_hash": "h", "vault": "Sample", "type": properties.first().map_or("", |p| p.1),
        "properties": properties.iter().map(|(k, v)| property(k, v)).collect::<Vec<_>>(),
        "tags": ["performance", "release", "auth"],
    });
    for (key, value) in extra.as_object().into_iter().flatten() {
        found[key] = value.clone();
    }
    Note::from_reply(&found).expect("a note")
}

fn daily(body: &str, extra: Value) -> Note {
    let properties = [("type", "daily"), ("date", "2026-03-09"), ("tags", "auth release")];
    note(DAILY_PATH, body, &properties, extra)
}

/// Shows `note` with the cursor at the end of the line holding `line`.
fn show(s: &mut Editor, note: Note, line: Option<&str>) {
    s.load(note, false);
    if let Some(line) = line {
        let body = &s.note.body;
        let at = body.find(line).unwrap_or(0);
        let end = body[at..].find('\n').map_or(body.len(), |n| at + n);
        s.text.set_caret(end);
    }
}

fn generated() -> Value {
    json!({"generated": [{
        "section": "Wrap-Up",
        "run": ["wrap"],
        "rewrites": ["Wrap-Up"],
        "regenerate": [
            {"model": "claude-haiku-5.5", "label": "Haiku 5.5", "usd": 0.001},
            {"model": "claude-sonnet-5.5", "label": "Sonnet 5.5", "usd": 0.03},
        ],
    }]})
}

fn edt_01(s: &mut Editor) {
    show(s, daily(DAILY, json!({})), Some("- 11:05"));
    s.saved_at = Some("14:06".into());
}

fn edt_02(s: &mut Editor) {
    let properties = [("type", "snippet"), ("lang", "python"), ("repo", "payments-api"), ("source", "from clipboard")];
    show(s, note("Snippets/2026/2026-03-09 Retry wrapper.md", SNIPPET, &properties, json!({})), Some("raise"));
    s.text.insert(" ");
}

fn edt_03(s: &mut Editor) {
    let properties = [("type", "meeting"), ("date", "2026-03-09 14:00")];
    show(s, note("Meetings/2026/2026-03-09 Sprint planning.md", MEETING, &properties, json!({})), None);
    let at = s.note.body.find("## Agenda\n").map_or(0, |i| i + "## Agenda\n".len());
    s.text.set_caret(at);
    s.saved_at = Some("14:00".into());
}

fn edt_04(s: &mut Editor) {
    show(s, daily(WRAP, generated()), None);
    s.menu = Some(0);
    s.saved_at = Some("17:04".into());
}

fn edt_05(s: &mut Editor) {
    let mut extra = generated();
    extra["issues"] = json!([{
        "id": "2026-03-09-wrapup-ab12",
        "retry": {"model": "claude-haiku-5.5", "label": "Haiku 5.5", "usd": 0.001},
        "escalate": {"model": "claude-sonnet-5.5", "label": "Sonnet 5.5", "usd": 0.03},
    }]);
    show(s, daily(ISSUE, extra), None);
    s.saved_at = Some("17:04".into());
}

fn edt_06(s: &mut Editor) {
    show(s, daily(DAILY, json!({})), Some("- 14:05"));
    s.text.insert("!");
    s.conflict = true;
}

fn edt_07(s: &mut Editor) {
    show(s, daily(DAILY, json!({})), Some("- 14:05"));
    s.changed_on_disk = true;
    s.saved_at = Some("14:06".into());
}

fn edt_08(s: &mut Editor) {
    show(s, daily(DAILY, json!({"read_only": true})), None);
}

fn edt_09(s: &mut Editor) {
    let body = "## Log\n- 14:05 Merged the retry wrapper\n- 15:10 Tuned the cache #per\n";
    show(s, daily(body, json!({})), Some("- 15:10"));
    s.text.insert(" ");
    let at = s.text.focus - 1;
    s.text.set_caret(at);
    let typed = body.find("#per").unwrap_or(0);
    s.tag_list = Some(TagList { typed: typed..typed + 4, found: vec!["performance".into()], new: true, selected: 0 });
    s.notice = Some(Notice::Code { range: 0..0 });
}

/// Not a frame of the design: properties open, and every kind of Markdown the editor
/// styles. `app/tests/snapshots/editor.sh` keeps its picture.
fn elements(s: &mut Editor) {
    show(s, daily(ELEMENTS, json!({})), None);
    s.properties_open = true;
}

pub fn view(s: &Editor, cx: &mut Cx<Editor>) -> El {
    let mut ui = Ui { k: kit(cx.system_dark()), mac: s.mac, layer: Vec::new(), compact: false };
    let title = s.note.title();
    let content = editor::view::body(&mut ui, s, cx);
    let page = ui.window(&title, window::EDITOR, content);
    rune_kit::root(page, ui.layer)
}

type Scene = (&'static str, fn(&mut Editor));

/// Each frame, and its `-mac` twin.
macro_rules! scenes {
    ($(($id:literal, $set:ident)),* $(,)?) => {
        pub const SCENES: &[Scene] = &[
            ("elements", elements),
            $(
                ($id, $set),
                (concat!($id, "-mac"), |s: &mut Editor| {
                    s.mac = true;
                    $set(s);
                }),
            )*
        ];
    };
}

scenes![
    ("edt-01", edt_01),
    ("edt-02", edt_02),
    ("edt-03", edt_03),
    ("edt-04", edt_04),
    ("edt-05", edt_05),
    ("edt-06", edt_06),
    ("edt-07", edt_07),
    ("edt-08", edt_08),
    ("edt-09", edt_09),
];
