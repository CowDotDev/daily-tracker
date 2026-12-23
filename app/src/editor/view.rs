//! What the editor's window draws: toolbar, banner, properties, text and status line,
//! as the EDT frames have them.

use std::ops::Range;

use daily_tracker_theme::{editor_text, space};
use rune::{Color, Cx, El, HighlightLayoutBatch, ScrollSpec, TextHighlight, Tx, col, el, icon, row, text, text_input};
use rune_kit::{Badge, BadgeVariant, Menu, MenuItem, Popover, Select, SelectAppearance, TextInput, glyphs};

use super::style::analyze;
use super::{Command, Editor, Event, FIELD, Notice, PLAIN_TEXT, SCROLL, Spot, section_text};
use crate::capture::LANGUAGES;
use crate::controller::Msg;
use crate::ui::{Press, Ui, keeps_keys};

/// Keys that take the keyboard when something opens.
pub const CONFLICT: &str = "conflict-copy";
pub const CONFIRM: &str = "confirm-regenerate";
const SAVE_STATE: &str = "save-state";

/// Something in the text that a control is drawn beside.
pub struct Anchor {
    pub key: String,
    pub at: Range<usize>,
    target: Target,
}

enum Target {
    /// The index of a generated section.
    Section(usize),
    Issue(String),
}

/// The headings of generated sections and the lines kept for a failed step's buttons.
pub fn anchors(s: &Editor) -> Vec<Anchor> {
    if s.note.generated.is_empty() && s.note.issues.is_empty() {
        return Vec::new();
    }
    let analysis = analyze(&s.text.text);
    let (start, end) = s.text.range();
    let mut found = Vec::new();
    for (i, section) in s.note.generated.iter().enumerate() {
        let heading = analysis.headings.iter().find(|h| h.title.eq_ignore_ascii_case(&section.name));
        if let Some(heading) = heading {
            found.push(Anchor { key: format!("section-{i}"), at: heading.line.clone(), target: Target::Section(i) });
        }
    }
    for block in &analysis.issues {
        let shown = s.text.focused && start <= block.scope.end && end >= block.scope.start;
        if shown || !s.note.issues.iter().any(|i| i.id == block.id) {
            continue;
        }
        let line_end = s.text.text[block.actions..].find(['\r', '\n']).map_or(s.text.text.len(), |n| block.actions + n);
        let key = format!("issue-{}", block.id);
        found.push(Anchor { key, at: block.actions..line_end, target: Target::Issue(block.id.clone()) });
    }
    found
}

/// Where those are drawn, from the frame just laid out.
pub fn spots(anchors: &[Anchor], batch: &HighlightLayoutBatch) -> Vec<Spot> {
    let Some(viewport) = batch.viewport_rect else { return Vec::new() };
    let [dx, dy] = batch.scroll_offset;
    anchors
        .iter()
        .zip(&batch.highlights)
        .filter_map(|(anchor, found)| {
            let found = found.as_ref()?;
            let [x, y, w, h] = *found.lines.first()?;
            Some(match &anchor.target {
                Target::Section(section) => Spot::Heading {
                    section: *section,
                    x: (x + w + dx + space::SM).round(),
                    y: (y + dy).round(),
                    width: (viewport[2] - space::XL - (x + w + dx + space::SM)).max(0.0).round(),
                    height: h.round(),
                },
                Target::Issue(id) => Spot::Issue { id: id.clone(), x: (x + dx).round(), y: (y + dy).round() },
            })
        })
        .collect()
}

fn command(ui: &Ui, label: &str, name: &str, command: Command) -> El {
    ui.button(label, Press::Ghost).label(name.to_owned()).on_press(move |s: &mut Editor, tx: &mut Tx| {
        s.command(command, tx);
    })
}

fn more(ui: &mut Ui, s: &Editor) -> El {
    let button = ui.button("⋯", Press::Ghost).label("More").on_press(|s: &mut Editor| s.more = !s.more);
    let item = |ui: &Ui, label: &str, keys: &str, command: Command| {
        let item = MenuItem::new(label).on_select_tx(move |s: &mut Editor, tx| s.command(command, tx));
        if keys.is_empty() { item } else { item.shortcut(ui.keys(keys)) }
    };
    let mut menu = Menu::new("more").label("More").trigger(button);
    if !s.note.read_only {
        menu = menu
            .item(item(ui, "Strikethrough", "Mod+Shift+X", Command::Strike))
            .item(item(ui, "Heading 1", "Mod+1", Command::Heading(1)))
            .item(item(ui, "Heading 2", "Mod+2", Command::Heading(2)))
            .item(item(ui, "Heading 3", "Mod+3", Command::Heading(3)))
            .item(item(ui, "Paste as plain text", "Mod+Shift+V", Command::PastePlain))
            .item(item(ui, "Save", "Mod+S", Command::Save))
            .separator();
    }
    menu.item(MenuItem::new("Open in Obsidian").on_select(|s: &mut Editor| s.ask(Event::OpenObsidian)))
        .open(s.more)
        .on_close(|s: &mut Editor| s.more = false)
        .build(&ui.k, &mut ui.layer)
}

/// Formatting buttons; a snippet has its language instead.
fn toolbar(ui: &mut Ui, s: &Editor) -> El {
    let more = more(ui, s);
    let bar = if s.note.kind == "snippet" {
        let lang = s
            .note
            .properties
            .iter()
            .find(|p| p.key == "lang")
            .map(|p| if p.value.is_empty() { PLAIN_TEXT } else { p.value.as_str() });
        let language = Select::new("language", &LANGUAGES)
            .current(lang)
            .appearance(SelectAppearance::Field)
            .max_height(200.0)
            .open_state(&s.language, |s: &mut Editor| &mut s.language)
            .on_choose(|s: &mut Editor, choice, tx| s.choose_language(choice, tx))
            .build(&ui.k, &mut ui.layer)
            .label("Language");
        let left = row().gap(space::SM).center_y().child(ui.caption("Language")).child(col().w(160.0).child(language));
        ui.split(left, more)
    } else {
        let left = row()
            .gap(space::XXS)
            .center_y()
            .child(command(ui, "B", "Bold", Command::Bold))
            .child(command(ui, "I", "Italic", Command::Italic))
            .child(command(ui, "<>", "Inline code", Command::Code))
            .child(command(ui, "Link", "Link", Command::Link))
            .child(command(ui, "☐", "Checkbox", Command::Checkbox))
            .child(command(ui, "Code block", "Code block", Command::Fence));
        ui.split(left, more)
    };
    // A click on a button leaves the cursor in the text.
    keeps_keys::<Editor>(row().w_full().px(space::MD).py(space::XS).child(bar))
}

fn banner(ui: &Ui, s: &Editor) -> Option<El> {
    if s.note.read_only {
        let update = ui.button("Update now", Press::Primary).on_press(|s: &mut Editor| s.ask(Event::UpdateNow));
        return Some(ui.split(ui.warn("Read-only. Your vault was upgraded on another device."), update));
    }
    if s.changed_on_disk {
        let keep = ui.button("Keep mine", Press::Neutral).on_press(|s: &mut Editor| {
            s.changed_on_disk = false;
            s.ask(Event::KeepMine);
        });
        let label = if s.dirty() { "Reload, discard mine" } else { "Reload" };
        let reload = ui.button(label, Press::Primary).on_press(|s: &mut Editor| s.ask(Event::Reload));
        return Some(ui.split(ui.warn("Changed on disk by Obsidian or sync."), ui.buttons([keep, reload])));
    }
    // Not `ui.warn`: a long reason from `dt` has to wrap.
    s.problem.as_ref().map(|problem| {
        let mark = ui.icon(&glyphs::WARNING, ui.k.c.warning.fg);
        let said = ui.text(problem.clone()).wrap().grow(1.0).shrink();
        row().w_full().gap(space::SM).child(mark).child(said)
    })
}

/// `daily · 2026-03-09 · #auth #release`.
fn summary(s: &Editor) -> String {
    let mut parts = Vec::new();
    for key in ["type", "date", "project", "repo", "lang", "source", "tags"] {
        let Some(found) = s.note.properties.iter().find(|p| p.key == key && !p.value.is_empty()) else { continue };
        parts.push(if key == "tags" {
            found
                .value
                .split([' ', ','])
                .filter(|t| !t.is_empty())
                .map(|t| format!("#{t}"))
                .collect::<Vec<_>>()
                .join(" ")
        } else {
            found.value.clone()
        });
    }
    parts.join(" · ")
}

fn properties(ui: &Ui, s: &Editor) -> Option<El> {
    if s.note.properties.is_empty() {
        return None;
    }
    let mark = if s.properties_open { "▾ Properties" } else { "▸ Properties" };
    let toggle =
        row().child(ui.caption(mark)).focusable(true).label("Properties").on_press(|s: &mut Editor, tx: &mut Tx| {
            s.properties_open = !s.properties_open;
            s.place(tx);
        });
    let mut head = row().gap(space::MD).center_y().child(toggle);
    if !s.properties_open {
        head = head.child(ui.caption(summary(s)));
    }
    let mut out = col().w_full().gap(space::XS).child(head);
    if !s.properties_open {
        return Some(out);
    }
    for property in &s.note.properties {
        let name = col().w(120.0).child(ui.caption(property.key.clone()));
        let value = if property.key == "tags" && !property.owned && !s.read_only() {
            let field = TextInput::new(&s.tags_field)
                .label("Tags")
                .placeholder("none")
                .width(Some(360.0))
                .on_edit(|s: &mut Editor| &mut s.tags_field)
                .on_submit(|s: &mut Editor, tx| {
                    let tags = s.tags_field.text.clone();
                    s.set_property("tags", tags);
                    // Back to the text, where Ctrl+S and the rest are.
                    tx.focus(FIELD, false);
                })
                .build(&ui.k);
            row().child(field)
        } else {
            let mut value = row().gap(space::SM).center_y().child(ui.muted(property.value.clone()));
            if property.owned {
                value = value.child(icon(&glyphs::LOCK, 12.0).color(ui.k.c.text_muted).label("Read-only"));
            }
            value
        };
        out = out.child(row().w_full().gap(space::MD).center_y().child(name).child(value));
    }
    Some(out)
}

fn field(ui: &Ui, s: &Editor) -> El {
    let k = &ui.k;
    let (start, end) = s.text.range();
    let shown = analyze(&s.text.text).decorate(k, s.text.focused.then_some(start..end));
    let marks: Vec<TextHighlight> =
        anchors(s).into_iter().map(|a| TextHighlight::new(a.at, Color::TRANSPARENT).key(a.key)).collect();
    let field = text_input(&s.text, editor_text::BODY)
        .key(FIELD)
        .label("Note")
        .color(k.c.text_base)
        .w_full()
        .grow(1.0)
        .return_inserts_newline(true)
        .indent_with_tab(false)
        .read_only(s.read_only())
        .on_edit(|s: &mut Editor| &mut s.text)
        .on_input_key(|s: &mut Editor, event, tx| s.key(event, tx))
        .on_input_paste(|s: &mut Editor, content, tx| s.paste(content, tx))
        .on_input_press(|s: &mut Editor, press, tx| s.press(press, tx))
        .on_input_change(|s: &mut Editor, tx| s.changed(tx))
        .on_input_selection(|s: &mut Editor, tx| s.moved(tx))
        .caret_color(k.c.bg_accent)
        .on_layout_tx(|s: &mut Editor, _, tx| s.place(tx))
        .text_highlights(marks);
    shown.apply(field)
}

fn has_issue(s: &Editor, section: &str) -> bool {
    let body = section_text(&s.text.text, section);
    s.note.issues.iter().any(|i| body.contains(&format!("id={} ", i.id)))
}

/// The badge and **↻ Regenerate** beside a generated heading.
fn section_controls(ui: &mut Ui, s: &Editor, index: usize, width: f32) -> Option<El> {
    let section = s.note.generated.get(index)?;
    let badge = Badge::new("generated").variant(BadgeVariant::Neutral).build(&ui.k);
    let action = if s.running.as_deref() == Some(section.name.as_str()) {
        ui.busy("Regenerating…")
    } else if section.regenerate.is_empty() || s.read_only() || has_issue(s, &section.name) {
        el()
    } else {
        let button = ui.button("↻ Regenerate ▾", Press::Neutral).on_press(move |s: &mut Editor| {
            s.confirm = None;
            s.menu = if s.menu == Some(index) { None } else { Some(index) };
        });
        let mut menu = Menu::new(format!("regenerate-{index}")).label("Regenerate").trigger(button);
        for price in &section.regenerate {
            let model = price.model.clone();
            let mut item = MenuItem::new(format!("With {}", price.label)).on_select_tx(move |s: &mut Editor, tx| {
                s.regenerate(index, Some(model.clone()));
                if s.confirm.is_some() {
                    tx.focus(CONFIRM, true);
                }
            });
            let cost = price.cost();
            if !cost.is_empty() {
                item = item.shortcut(cost);
            }
            menu = menu.item(item);
        }
        let menu =
            menu.open(s.menu == Some(index)).on_close(|s: &mut Editor| s.menu = None).build(&ui.k, &mut ui.layer);
        match &s.confirm {
            Some((at, model)) if *at == index => {
                let model = model.clone();
                let go = ui.button("Regenerate", Press::Primary).on_press(move |s: &mut Editor| {
                    s.regenerate(index, model.clone());
                });
                let cancel = ui.button("Cancel", Press::Neutral).on_press(|s: &mut Editor| s.confirm = None);
                Popover::new("confirm")
                    .title("Regenerating will replace your changes.")
                    .width(300.0)
                    .anchor_key(format!("regenerate-{index}-slot"))
                    .child(ui.buttons([go.key(CONFIRM), cancel]))
                    .open(true)
                    .on_close(|s: &mut Editor| s.confirm = None)
                    .build(&ui.k, &mut ui.layer);
                col().key(format!("regenerate-{index}-slot")).child(menu)
            }
            _ => menu,
        }
    };
    Some(ui.split(badge, action).w(width))
}

fn issue_controls(ui: &Ui, s: &Editor, id: &str) -> Option<El> {
    let issue = s.note.issues.iter().find(|i| i.id == id)?;
    let mut buttons = Vec::new();
    if !s.read_only() {
        let id = issue.id.clone();
        let model = issue.retry.as_ref().map(|p| p.model.clone());
        buttons.push(ui.button("Retry", Press::Primary).on_press(move |s: &mut Editor| s.retry(&id, model.clone())));
        if let Some(price) = &issue.escalate {
            let label = format!("Retry with {} {}", price.label, price.cost());
            let (id, model) = (issue.id.clone(), price.model.clone());
            buttons.push(ui.button(label.trim_end(), Press::Neutral).on_press(move |s: &mut Editor| {
                s.retry(&id, Some(model.clone()));
            }));
        }
    }
    let id = issue.id.clone();
    buttons.push(ui.button("Details", Press::Ghost).on_press(move |s: &mut Editor| s.details(&id)));
    Some(ui.buttons(buttons))
}

/// The controls drawn over the text.
fn overlays(ui: &mut Ui, s: &Editor) -> Vec<El> {
    let compact = ui.compact;
    ui.compact = true;
    let found = s
        .spots
        .iter()
        .filter_map(|spot| match spot {
            Spot::Heading { section, x, y, width, height } => {
                let controls = section_controls(ui, s, *section, *width)?;
                Some(row().h(*height).center_y().child(controls).absolute(*x, *y))
            }
            Spot::Issue { id, x, y } => Some(issue_controls(ui, s, id)?.absolute(*x, *y + space::XXS)),
        })
        .map(keeps_keys::<Editor>)
        .collect();
    ui.compact = compact;
    found
}

fn notice(ui: &Ui, s: &Editor) -> Option<El> {
    let found = match s.notice.as_ref()? {
        Notice::Code { .. } => {
            let block = ui.button("Paste as code block", Press::Neutral).on_press(|s: &mut Editor, tx: &mut Tx| {
                s.paste_as_code(tx);
            });
            let close = ui.button("×", Press::Ghost).label("Dismiss").on_press(|s: &mut Editor| s.notice = None);
            ui.split(ui.muted("Looks like code."), ui.buttons([block, close]))
        }
        Notice::Redacted { count } => {
            let what = if *count == 1 { "secret was" } else { "secrets were" };
            let undo = ui.button("Undo", Press::Neutral).on_press(|s: &mut Editor, tx: &mut Tx| s.undo(tx));
            ui.split(ui.muted(format!("{count} {what} redacted from what you pasted.")), undo)
        }
    };
    Some(keeps_keys::<Editor>(found))
}

/// The status line's right side: `Ln 16 · Saved 14:06`.
pub fn state_line(s: &Editor) -> String {
    if s.note.read_only {
        return "Read-only".into();
    }
    let line = s.text.text[..s.text.range().1].matches('\n').count() + 1;
    // The line in the file, frontmatter included, as other editors count it.
    let line = line + s.note.front.matches('\n').count();
    let state = if s.running.is_some() {
        "Regenerating…".to_string()
    } else if s.saving {
        "Saving…".into()
    } else if s.dirty() {
        "Not saved".into()
    } else {
        s.saved_at.as_ref().map_or("Saved".into(), |at| format!("Saved {at}"))
    };
    format!("Ln {line} · {state}")
}

fn status(ui: &Ui, s: &Editor) -> El {
    let path = text(s.note.path.clone()).font(ui.k.ty.mono).color(ui.k.c.text_muted).shrink();
    row()
        .w_full()
        .px(space::LG)
        .py(space::XS)
        .gap(space::MD)
        .justify_between()
        .child(path)
        .child(col().key(SAVE_STATE).child(ui.caption(state_line(s))))
}

fn conflict(ui: &mut Ui, s: &Editor) {
    if !s.conflict {
        return;
    }
    let choice = |ui: &Ui, button: El, what: &str| {
        row().gap(space::MD).center_y().child(col().w(120.0).child(button)).child(ui.caption(what))
    };
    let copy = ui.button("Save as copy", Press::Primary).on_press(|s: &mut Editor| {
        let content = s.content();
        s.ask(Event::SaveCopy(content));
    });
    let reload = ui.button("Reload", Press::Neutral).on_press(|s: &mut Editor| {
        s.conflict = false;
        s.ask(Event::Reload);
    });
    let over = ui.button("Overwrite", Press::Danger).on_press(|s: &mut Editor| {
        let content = s.content();
        s.ask(Event::Overwrite(content));
    });
    let rows = col()
        .gap(space::SM)
        .child(choice(ui, copy.key(CONFLICT), "recommended: keeps both"))
        .child(choice(ui, reload, "discard my changes"))
        .child(choice(ui, over, "discard the changes on disk"));
    Popover::new("conflict")
        .title("This note changed on disk while you were editing.")
        .description("Nothing has been written yet.")
        .width(420.0)
        .anchor_key(SAVE_STATE)
        .child(rows)
        .open(true)
        .close_on_escape(true)
        .on_close(|s: &mut Editor| s.conflict = false)
        .build(&ui.k, &mut ui.layer);
}

fn tag_list(ui: &mut Ui, s: &Editor, cx: &mut Cx<Editor>) {
    let Some(list) = &s.tag_list else { return };
    let Some([x, y, _, h]) = cx.caret(FIELD) else { return };
    let rows = list.found.iter().cloned().chain(list.new.then(|| "+ new tag".to_string()));
    let mut menu = col().w(220.0).padding(space::XXS).radius(ui.k.radius.md).fill(ui.k.c.bg_base).label("Tags");
    for (i, name) in rows.enumerate() {
        let mut item = row()
            .w_full()
            .px(space::SM)
            .py(space::XS)
            .radius(ui.k.radius.sm)
            .child(text(name).font(ui.k.ty.ui).color(ui.k.c.text_base))
            .on_press(move |s: &mut Editor, tx: &mut Tx| s.pick_tag(i, tx));
        if i == list.selected {
            item = item.fill(ui.k.c.layer_02);
        }
        menu = menu.child(item);
    }
    let menu = ui.k.elevate(menu, &ui.k.elevation.overlay);
    ui.layer.push(keeps_keys::<Editor>(menu).absolute(x, y + h));
}

/// The window's content.
pub fn body(ui: &mut Ui, s: &Editor, cx: &mut Cx<Editor>) -> El {
    // Enter presses buttons here, as Space does.
    cx.press_on_return();
    let mut page = col().w_full().h_full().fill(ui.k.c.bg_base);
    if s.note.path.is_empty() {
        return page.child(col().padding(space::LG).child(match &s.problem {
            Some(problem) => ui.warn(problem.clone()),
            None => ui.muted("Opening…"),
        }));
    }
    if !s.note.read_only {
        page = page.child(toolbar(ui, s)).child(ui.divider());
    }
    if let Some(banner) = banner(ui, s) {
        page = page.child(row().w_full().px(space::LG).py(space::SM).child(banner)).child(ui.divider());
    }
    let text_area = col()
        .key(SCROLL)
        .w_full()
        .grow(1.0)
        .shrink()
        .px(space::XL)
        .py(space::LG)
        .gap(space::MD)
        .scroll(ScrollSpec { stick_bottom: false })
        .children(properties(ui, s))
        .child(field(ui, s))
        .children(overlays(ui, s))
        .instant_changes();
    page = page.child(text_area);
    if let Some(notice) = notice(ui, s) {
        page = page.child(row().w_full().px(space::XL).py(space::SM).child(notice));
    }
    page = page.child(ui.divider()).child(status(ui, s));
    conflict(ui, s);
    tag_list(ui, s, cx);
    // These work wherever in the window the keyboard is.
    page.on_key_preview(|s: &mut Editor, event, _| {
        if event.mods.cmd && !event.mods.alt && !event.mods.shift && event.is_command('s') {
            s.save();
            return true;
        }
        if event.mods.cmd && event.is_command(',') {
            s.out.send(Msg::OpenSettings);
            return true;
        }
        false
    })
}
