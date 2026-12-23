//! Tells the editor when its file is written by someone: Obsidian, Sync, or `dt`.

use std::ffi::OsStr;
use std::path::Path;

use rune_fs_watch::{RecommendedWatcher, RecursiveMode, WatchEvent, recommended_watcher};

/// Watching stops when this is dropped.
pub struct Watch(#[expect(dead_code, reason = "held for its drop")] RecommendedWatcher);

fn about(event: &WatchEvent, name: &OsStr) -> bool {
    event.rescan || event.paths.iter().any(|p| p.file_name() == Some(name))
}

/// Calls `changed`, on the watcher's thread, when `file` is written, replaced or removed.
/// The folder is watched, because a safe save puts a new file in the old one's place.
pub fn watch(file: &Path, changed: impl Fn() + Send + 'static) -> Result<Watch, String> {
    let (Some(folder), Some(name)) = (file.parent(), file.file_name()) else {
        return Err("not a file".into());
    };
    let name = name.to_owned();
    let mut watcher = recommended_watcher(move |event: rune_fs_watch::Result<WatchEvent>| {
        if event.is_ok_and(|e| about(&e, &name)) {
            changed();
        }
    })
    .map_err(|e| e.to_string())?;
    watcher.watch(folder, RecursiveMode::NonRecursive).map_err(|e| e.to_string())?;
    Ok(Watch(watcher))
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::sync::mpsc;
    use std::time::Duration;

    #[test]
    fn a_replaced_file_is_noticed_and_its_neighbours_are_not() {
        let _alone = crate::one_at_a_time();
        let folder = std::env::temp_dir().join(format!("dt-watch-{}", std::process::id()));
        std::fs::create_dir_all(&folder).expect("a folder");
        let file = folder.join("note.md");
        std::fs::write(&file, "one").expect("written");
        let (tx, rx) = mpsc::channel();
        let held = watch(&file, move || {
            tx.send(()).ok();
        })
        .expect("watching");
        std::fs::write(folder.join("other.md"), "no").expect("written");
        assert!(rx.recv_timeout(Duration::from_millis(300)).is_err());
        std::fs::write(folder.join(".tmp"), "two").expect("written");
        std::fs::rename(folder.join(".tmp"), &file).expect("replaced");
        rx.recv_timeout(Duration::from_secs(5)).expect("noticed");
        drop(held);
        let _ = std::fs::remove_dir_all(folder);
    }
}
