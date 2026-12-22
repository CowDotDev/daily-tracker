//! Widgets read colours from the `Kit`; only this crate may name one (plan §12.7).

use std::path::{Path, PathBuf};

const RAW: [&str; 8] =
    ["hex(\"", "Color::rgb", "Color::from_", "Color::WHITE", "Color::BLACK", "rgba(", "oklch(", "oklcha("];

fn rust_files(dir: &Path, found: &mut Vec<PathBuf>) {
    for entry in std::fs::read_dir(dir).expect("a readable directory").flatten() {
        let path = entry.path();
        if path.is_dir() {
            rust_files(&path, found);
        } else if path.extension().is_some_and(|e| e == "rs") {
            found.push(path);
        }
    }
}

#[test]
fn the_app_names_no_raw_colours() {
    let mut files = Vec::new();
    rust_files(&Path::new(env!("CARGO_MANIFEST_DIR")).join("../../app"), &mut files);
    assert!(!files.is_empty(), "found no app sources to check");
    let mut hits = Vec::new();
    for file in files {
        let source = std::fs::read_to_string(&file).expect("a UTF-8 source file");
        for (line, text) in source.lines().enumerate() {
            // `TrayIcon::rgba` takes pixels, not a colour.
            let code = text.replace("TrayIcon::rgba(", "");
            if RAW.iter().any(|raw| code.contains(raw)) {
                hits.push(format!("{}:{}: {}", file.display(), line + 1, text.trim()));
            }
        }
    }
    assert!(hits.is_empty(), "raw colours outside the theme crate:\n{}", hits.join("\n"));
}
