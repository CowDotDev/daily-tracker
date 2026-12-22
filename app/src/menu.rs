//! The tray menu (TRAY-01 and TRAY-04). The OS draws it; only items, order and words
//! are ours.

use rune::TrayItem;

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Todo {
    pub id: String,
    pub text: String,
    /// `due today`, `overdue` and the like.
    pub note: String,
}

#[derive(Clone, Debug, Default, PartialEq, Eq)]
pub struct TrayModel {
    /// Empty before `dt init`, or when `dt` cannot be run.
    pub vault: String,
    /// Said under the vault name when something is wrong.
    pub problem: Option<String>,
    /// Shown only where the app registered it.
    pub hotkey: Option<String>,
    /// `Paused for today` or `Check-ins paused until 15:10`.
    pub paused: Option<String>,
    pub todos: Vec<Todo>,
    pub entries: u64,
}

const TODOS_SHOWN: usize = 10;

fn item(id: &str, label: impl Into<String>) -> TrayItem {
    TrayItem::Action { id: id.into(), label: label.into(), enabled: true }
}

fn off(label: impl Into<String>) -> TrayItem {
    TrayItem::Action { id: String::new(), label: label.into(), enabled: false }
}

fn submenu(label: impl Into<String>, items: Vec<TrayItem>) -> TrayItem {
    let enabled = !items.is_empty();
    TrayItem::Submenu { label: label.into(), enabled, items }
}

/// Windows draws what follows a tab on the right; elsewhere it sits after a dot.
fn noted(label: &str, note: &str) -> String {
    match note {
        "" => label.to_owned(),
        note if cfg!(windows) => format!("{label}\t{note}"),
        note => format!("{label}  ·  {note}"),
    }
}

/// Items for later phases are listed and greyed out, so the order never moves.
pub fn menu(model: &TrayModel) -> Vec<TrayItem> {
    let vault = if model.vault.is_empty() { "daily-tracker" } else { &model.vault };
    let mut items = vec![off(vault)];
    if let Some(problem) = &model.problem {
        items.push(off(problem.clone()));
    }
    if let Some(paused) = &model.paused {
        items.push(off(paused.clone()));
        items.push(item("resume", "Resume check-ins"));
    }
    items.push(TrayItem::Separator);

    let hotkey = model.hotkey.as_deref().unwrap_or_default();
    let quick = if cfg!(windows) { noted("Quick capture", hotkey) } else { "Quick capture".into() };
    items.extend([
        item("capture", quick),
        item("capture:note", "New note…"),
        item("capture:snippet", "New snippet…"),
        item("capture:meeting", "New meeting…"),
        TrayItem::Separator,
        item("edit", "Edit today's note"),
        item("obsidian", "Open today in Obsidian"),
    ]);

    let mut todos: Vec<TrayItem> = model
        .todos
        .iter()
        .take(TODOS_SHOWN)
        .map(|t| item(&format!("todo:{}", t.id), noted(&t.text, &t.note)))
        .collect();
    if !todos.is_empty() {
        todos.extend([TrayItem::Separator, item("edit", "Edit today's note")]);
    }
    items.push(submenu(format!("Open todos ({})", model.todos.len()), todos));

    items.extend([TrayItem::Separator, off("Plan my day"), off("Wrap up"), submenu("Regenerate", Vec::new())]);
    if model.paused.is_none() {
        items.push(submenu(
            "Pause check-ins",
            vec![item("pause:1h", "For 1 hour"), item("pause:today", "For the rest of today")],
        ));
    }
    items.extend([
        TrayItem::Separator,
        off(format!("Today: {} {}", model.entries, if model.entries == 1 { "entry" } else { "entries" })),
        item("settings", "Settings…"),
        item("quit", "Quit"),
    ]);
    items
}

#[cfg(test)]
mod tests {
    use super::*;

    fn labels(items: &[TrayItem]) -> Vec<String> {
        items
            .iter()
            .map(|i| match i {
                TrayItem::Action { label, enabled: true, .. } => label.clone(),
                TrayItem::Action { label, .. } => format!("({label})"),
                TrayItem::Submenu { label, enabled: true, .. } => format!("{label} >"),
                TrayItem::Submenu { label, .. } => format!("({label} >)"),
                _ => "-".into(),
            })
            .collect()
    }

    #[test]
    fn the_normal_menu_follows_the_design() {
        let model = TrayModel {
            vault: "Sample".into(),
            todos: vec![Todo { id: "a1".into(), text: "Review PR #412".into(), note: "due today".into() }],
            entries: 7,
            ..TrayModel::default()
        };
        assert_eq!(
            labels(&menu(&model)),
            [
                "(Sample)",
                "-",
                "Quick capture",
                "New note…",
                "New snippet…",
                "New meeting…",
                "-",
                "Edit today's note",
                "Open today in Obsidian",
                "Open todos (1) >",
                "-",
                "(Plan my day)",
                "(Wrap up)",
                "(Regenerate >)",
                "Pause check-ins >",
                "-",
                "(Today: 7 entries)",
                "Settings…",
                "Quit",
            ]
        );
    }

    #[test]
    fn a_pause_moves_resume_to_the_top() {
        let model = TrayModel {
            vault: "Sample".into(),
            paused: Some("Check-ins paused until 15:10".into()),
            ..TrayModel::default()
        };
        let found = labels(&menu(&model));
        assert_eq!(&found[..3], ["(Sample)", "(Check-ins paused until 15:10)", "Resume check-ins"]);
        assert!(!found.iter().any(|l| l.starts_with("Pause")));
        assert!(found.contains(&"(Open todos (0) >)".to_owned()));
    }
}
