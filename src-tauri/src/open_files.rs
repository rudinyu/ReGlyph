//! Files the OS asks us to open: double-click / "Open With" in Finder or
//! Explorer, `open -a ReGlyph file.pdf`, a second launch on Windows/Linux.
//!
//! Requests can arrive before the UI is listening (macOS delivers the file of a
//! cold start right after launch), so they wait in a queue until the UI asks
//! for them once with `take_open_requests`; after that each one is sent as an
//! `app://open-file` event.

use std::path::{Path, PathBuf};
use std::sync::Mutex;
use tauri::{AppHandle, Emitter, Manager};

#[derive(Default)]
pub struct OpenQueue(Mutex<(bool, Vec<String>)>);

/// File extensions the app opens (documents, images and projects).
pub const EXTENSIONS: &[&str] = &["pdf", "png", "jpg", "jpeg", "tif", "tiff", "webp", "bmp", "reglyph"];

pub fn wanted(p: &Path) -> bool {
    p.extension()
        .and_then(|e| e.to_str())
        .is_some_and(|e| EXTENSIONS.contains(&e.to_ascii_lowercase().as_str()))
}

/// Paths in a command line (program name first), relative ones resolved
/// against `cwd`; only existing files with an extension we open.
#[cfg_attr(target_os = "macos", allow(dead_code))] // macOS delivers files as RunEvent::Opened
pub fn paths_from_args<I: IntoIterator<Item = String>>(args: I, cwd: &Path) -> Vec<PathBuf> {
    args.into_iter()
        .skip(1)
        .filter(|a| !a.starts_with('-'))
        .map(|a| {
            let p = PathBuf::from(&a);
            if p.is_absolute() { p } else { cwd.join(p) }
        })
        .filter(|p| p.is_file() && wanted(p))
        .collect()
}

pub fn request(app: &AppHandle, path: PathBuf) {
    let path = path.to_string_lossy().into_owned();
    let q = app.state::<OpenQueue>();
    let mut g = q.0.lock().unwrap();
    if g.0 {
        drop(g);
        let _ = app.emit("app://open-file", path);
        if let Some(w) = app.get_webview_window("main") {
            let _ = w.unminimize();
            let _ = w.set_focus();
        }
    } else {
        g.1.push(path);
    }
}

/// The UI is ready: hand over what arrived so far; later requests come as events.
#[tauri::command]
pub fn take_open_requests(q: tauri::State<'_, OpenQueue>) -> Vec<String> {
    let mut g = q.0.lock().unwrap();
    g.0 = true;
    std::mem::take(&mut g.1)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn picks_existing_documents_from_the_command_line() {
        let dir = std::env::temp_dir().join(format!("reglyph-open-{}", std::process::id()));
        std::fs::create_dir_all(&dir).unwrap();
        std::fs::write(dir.join("a.PDF"), b"x").unwrap();
        std::fs::write(dir.join("notes.txt"), b"x").unwrap();
        let args = ["reglyph", "-psn_0_123", "a.PDF", "notes.txt", "missing.pdf"].map(String::from);
        assert_eq!(paths_from_args(args, &dir), vec![dir.join("a.PDF")]);
        std::fs::remove_dir_all(&dir).unwrap();
    }
}
