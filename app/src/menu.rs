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
    /// There is a vault this device can write a briefing into.
    pub can_plan: bool,
    pub update: UpdateItem,
    /// `(issue id, "Wrap-up · Mon 9 Mar")` for every summary that needs attention.
    pub attention: Vec<(String, String)>,
}

/// What the menu says about updates (TRAY-03).
#[derive(Clone, Debug, Default, PartialEq, Eq)]
pub enum UpdateItem {
    #[default]
    None,
    Available {
        version: String,
    },
    /// A checkout: how far behind it is.
    Checkout {
        label: String,
        commits: u64,
        blocked: bool,
    },
    Running,
    /// Until "What's new" has been opened.
    Updated {
        version: String,
    },
    /// The vault or `dt` is newer than this app (§16.8).
    Required {
        by: Option<String>,
        mismatch: bool,
    },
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
    if let UpdateItem::Required { by, mismatch } = &model.update {
        let why = match (mismatch, by) {
            (true, _) => "Update required".to_owned(),
            (false, by) => {
                format!("Update required: your vault was upgraded by {}", by.as_deref().unwrap_or("another device"))
            }
        };
        items.push(off(why));
        items.push(item("update:apply", "Update now"));
    }
    if let Some(paused) = &model.paused {
        items.push(off(paused.clone()));
        items.push(item("resume", "Resume check-ins"));
    }
    items.push(TrayItem::Separator);
    if !model.attention.is_empty() {
        let found = model.attention.iter().map(|(id, title)| item(&format!("issue:{id}"), title.clone())).collect();
        items.extend([submenu(format!("Needs attention ({})", model.attention.len()), found), TrayItem::Separator]);
    }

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

    let plan = if model.can_plan { item("plan", "Plan my day") } else { off("Plan my day") };
    let wrap = if model.can_plan { item("wrapup", "Wrap up") } else { off("Wrap up") };
    let again = if model.can_plan {
        vec![
            item("regen:plan", "Briefing"),
            // One call writes both.
            item("regen:plan", "Standup"),
            item("regen:chat_summary", "Agent Chat Summary"),
            item("regen:wrapup", "Wrap-Up"),
            item("regen:weekly", "Weekly"),
        ]
    } else {
        Vec::new()
    };
    items.extend([TrayItem::Separator, plan, wrap, submenu("Regenerate", again)]);
    if model.paused.is_none() {
        items.push(submenu(
            "Pause check-ins",
            vec![item("pause:1h", "For 1 hour"), item("pause:today", "For the rest of today")],
        ));
    }
    let update = match &model.update {
        UpdateItem::None | UpdateItem::Required { .. } => None,
        UpdateItem::Available { version } => Some(submenu(
            format!("Update available: v{version}"),
            vec![
                item("update:open", "What's new…"),
                item("update:apply", "Update now"),
                TrayItem::Separator,
                item("update:skip", "Skip this version"),
                item("update:tomorrow", "Remind me tomorrow"),
            ],
        )),
        UpdateItem::Checkout { label, commits, blocked } if *commits > 0 => Some(submenu(
            label.clone(),
            vec![
                off(label.clone()),
                TrayItem::Separator,
                // Greyed where a pull would be refused; the log says what there is.
                if *blocked { off("Update") } else { item("update:apply", "Update") },
                item("update:log", "View log"),
                item("update:reload", "Reload from checkout"),
            ],
        )),
        UpdateItem::Checkout { .. } => Some(item("update:reload", "Reload from checkout")),
        UpdateItem::Running => Some(item("update:progress", "Updating…")),
        UpdateItem::Updated { version } => {
            // A release is a number; a checkout names a branch and commit.
            let v = if version.starts_with(|c: char| c.is_ascii_digit()) && version.contains('.') { "v" } else { "" };
            Some(item("update:done", format!("Updated to {v}{version}  ·  What's new")))
        }
    };
    if let Some(update) = update {
        items.extend([TrayItem::Separator, update]);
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
            can_plan: true,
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
                "Plan my day",
                "Wrap up",
                "Regenerate >",
                "Pause check-ins >",
                "-",
                "(Today: 7 entries)",
                "Settings…",
                "Quit",
            ]
        );
    }

    #[test]
    fn what_needs_attention_sits_under_the_vault_name() {
        let attention = vec![
            ("2026-03-09-wrapup-3f2a".to_owned(), "Wrap-up · Mon 9 Mar".to_owned()),
            ("2026-03-06-wrapup-9c01".to_owned(), "Agent Chat Summary · Fri 6 Mar".to_owned()),
        ];
        let model = TrayModel { vault: "Sample".into(), attention, ..TrayModel::default() };
        let items = menu(&model);
        assert_eq!(labels(&items)[..5], ["(Sample)", "-", "Needs attention (2) >", "-", "Quick capture"]);
        let TrayItem::Submenu { items: found, .. } = &items[2] else { panic!("a submenu") };
        assert_eq!(labels(found), ["Wrap-up · Mon 9 Mar", "Agent Chat Summary · Fri 6 Mar"]);
        assert!(matches!(&found[0], TrayItem::Action { id, .. } if id == "issue:2026-03-09-wrapup-3f2a"));
    }

    #[test]
    fn an_update_sits_above_today() {
        let with = |update| labels(&menu(&TrayModel { update, ..TrayModel::default() }));
        let found = with(UpdateItem::Available { version: "0.5.0".into() });
        let at = found.iter().position(|l| l == "Update available: v0.5.0 >").expect("the item");
        assert_eq!(
            (found[at - 1].as_str(), found[at + 1].as_str(), found[at + 2].as_str()),
            ("-", "-", "(Today: 0 entries)")
        );
        assert!(!with(UpdateItem::None).iter().any(|l| l.contains("pdat")));
        let required = with(UpdateItem::Required { by: Some("Laptop B".into()), mismatch: false });
        assert_eq!(required[1..3], ["(Update required: your vault was upgraded by Laptop B)", "Update now"]);
        let dev = UpdateItem::Checkout { label: "3 new commits on main".into(), commits: 3, blocked: true };
        assert!(with(dev).contains(&"3 new commits on main >".to_owned()));
        assert!(
            with(UpdateItem::Updated { version: "0.5.0".into() })
                .contains(&"Updated to v0.5.0  ·  What's new".to_owned())
        );
        assert!(
            with(UpdateItem::Updated { version: "main at 4d3412d".into() })
                .contains(&"Updated to main at 4d3412d  ·  What's new".to_owned())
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
