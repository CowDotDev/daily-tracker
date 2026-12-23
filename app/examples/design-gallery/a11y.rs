//! What each screen tells assistive technology, as a golden tree per frame (the approach of
//! `rune-kit`'s own tests). Run with `cargo test -p daily-tracker-app`; accept an intended
//! change with `DT_BLESS=1` and review the diff.

use std::path::PathBuf;

use rune::rune_json::{Value, to_string_pretty};
use rune::{Cx, El, Env, Runtime};

use crate::{FRAMES, SCENES, editor, view};

/// The settled tree of one frame.
fn tree(id: &str, width: u32, height: u32) -> Value {
    let size = (width as f32, if height == 0 { 900.0 } else { height as f32 });
    match editor::SCENES.iter().find(|(name, _)| *name == id) {
        Some((_, set)) => settled(*set, editor::view, size),
        None => {
            let (_, set) = SCENES.iter().find(|(name, _)| *name == id).expect("a scene per frame");
            settled(*set, view, size)
        }
    }
}

fn settled<S: Default + 'static>(set: fn(&mut S), view: fn(&S, &mut Cx<S>) -> El, size: (f32, f32)) -> Value {
    let mut state = S::default();
    set(&mut state);
    let mut rt = Runtime::new(state, view, size, Env::new(false, 1.0));
    rt.frame(0.0);
    rt.settle_all();
    rt.frame(1.0 / 60.0);
    rt.frame(2.0 / 60.0);
    rt.accessibility_json()
}

/// Positions belong to the renders; the golden is about names, roles and states.
fn without_bounds(node: &Value) -> Value {
    let mut node = node.clone();
    strip(&mut node);
    node
}

fn strip(node: &mut Value) {
    if let Some(map) = node.as_object_mut() {
        map.retain(|(key, _)| key.as_str() != "bounds");
    }
    if let Some(children) = node.get_mut("children").and_then(Value::as_array_mut) {
        children.iter_mut().for_each(strip);
    }
}

/// Controls a screen reader can act on but cannot name.
fn unnamed(node: &Value, found: &mut Vec<String>) {
    let acts = node["actions"].as_array().is_some_and(|a| a.iter().any(|a| a == "click" || a == "focus"));
    if acts && node["name"].as_str().is_none_or(|n| n.trim().is_empty()) {
        found.push(format!("{} {}", node["role"].as_str().unwrap_or("?"), node["key"].as_str().unwrap_or("?")));
    }
    for child in node["children"].as_array().into_iter().flatten() {
        unnamed(child, found);
    }
}

#[test]
fn every_screen_matches_its_accessibility_golden() {
    let dir = PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("tests/golden/a11y");
    let bless = std::env::var_os("DT_BLESS").is_some();
    if bless {
        std::fs::create_dir_all(&dir).expect("the golden directory");
    }
    let mut failures = Vec::new();
    for &(id, _, _, width, height) in FRAMES {
        let tree = tree(id, width, height);
        let mut nameless = Vec::new();
        unnamed(&tree, &mut nameless);
        if !nameless.is_empty() {
            failures.push(format!("{id}: controls without a name: {}", nameless.join(", ")));
        }
        let actual = to_string_pretty(&without_bounds(&tree)).expect("a JSON tree") + "\n";
        let path = dir.join(format!("{id}.json"));
        if bless {
            std::fs::write(&path, &actual).expect("write a golden");
        } else if std::fs::read_to_string(&path).unwrap_or_default().replace("\r\n", "\n") != actual {
            failures.push(format!("{id}: the tree differs from {}", path.display()));
        }
    }
    assert!(failures.is_empty(), "{}", failures.join("\n"));
}
