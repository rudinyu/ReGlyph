//! Signed updates (architecture plan section 15, item 5).
//!
//! * Only builds made by the release script carry an updater configuration
//!   (public key + endpoint); other builds say so and point to the releases page.
//! * A check downloads one small JSON file from GitHub Releases; nothing about
//!   the user or their documents is sent (the request carries no parameters).
//! * Automatic checks are off until the user turns them on (the app works
//!   fully offline); "Check for Updates…" always works on demand.
//! * Packages are verified against the public key before installing.

use serde::{Deserialize, Serialize};
use serde_json::{json, Value};
use std::path::PathBuf;
use std::sync::Mutex;
use std::time::{SystemTime, UNIX_EPOCH};
use tauri::{AppHandle, Emitter, Manager};

#[derive(Default, Serialize, Deserialize, Clone)]
pub struct Settings {
    #[serde(default)]
    pub check_updates: bool,
    #[serde(default)]
    pub last_update_check: u64, // unix seconds
}

fn settings_path(app: &AppHandle) -> Option<PathBuf> {
    app.path().app_config_dir().ok().map(|d| d.join("settings.json"))
}

pub fn load_settings(app: &AppHandle) -> Settings {
    settings_path(app)
        .and_then(|p| std::fs::read(p).ok())
        .and_then(|b| serde_json::from_slice(&b).ok())
        .unwrap_or_default()
}

fn save_settings(app: &AppHandle, s: &Settings) {
    if let Some(p) = settings_path(app) {
        if let Some(d) = p.parent() {
            let _ = std::fs::create_dir_all(d);
        }
        let tmp = p.with_extension("json.tmp");
        if std::fs::write(&tmp, serde_json::to_vec_pretty(s).unwrap_or_default()).is_ok() {
            let _ = std::fs::rename(tmp, p);
        }
    }
}

/// Whether this build can update itself (the release script adds the configuration).
pub fn configured(config: &tauri::Config) -> bool {
    config.plugins.0.get("updater").and_then(|u| u.get("pubkey")).and_then(Value::as_str).is_some_and(|k| !k.is_empty())
}

/// The update found by the last check, kept for `install_update`.
#[derive(Default)]
pub struct Pending(Mutex<Option<tauri_plugin_updater::Update>>);

fn now() -> u64 {
    SystemTime::now().duration_since(UNIX_EPOCH).map(|d| d.as_secs()).unwrap_or(0)
}

/// Due for an automatic check (enabled, and the last one is a day old).
pub fn auto_check_due(s: &Settings, now: u64) -> bool {
    s.check_updates && now.saturating_sub(s.last_update_check) >= 24 * 3600
}

#[tauri::command]
pub fn update_status(app: AppHandle) -> Value {
    let s = load_settings(&app);
    json!({
        "configured": configured(app.config()),
        "auto": s.check_updates,
        "auto_due": configured(app.config()) && auto_check_due(&s, now()),
        "current_version": app.package_info().version.to_string(),
    })
}

#[tauri::command]
pub fn set_auto_update(app: AppHandle, enabled: bool) {
    let mut s = load_settings(&app);
    s.check_updates = enabled;
    save_settings(&app, &s);
    crate::menu::set_auto_checked(&app, enabled);
}

#[tauri::command]
pub async fn check_update(app: AppHandle) -> Result<Value, String> {
    use tauri_plugin_updater::UpdaterExt;

    if !configured(app.config()) {
        return Ok(json!({"configured": false, "available": false}));
    }
    let found = app
        .updater_builder()
        .timeout(std::time::Duration::from_secs(20))
        .build()
        .map_err(|e| e.to_string())?
        .check()
        .await
        .map_err(|e| e.to_string())?;
    let mut s = load_settings(&app);
    s.last_update_check = now();
    save_settings(&app, &s);
    let out = match &found {
        Some(u) => json!({"configured": true, "available": true, "version": u.version, "notes": u.body}),
        None => json!({"configured": true, "available": false}),
    };
    *app.state::<Pending>().0.lock().unwrap() = found;
    Ok(out)
}

/// Download, verify and install the update found by the last check, then restart.
/// The UI has already made sure nothing is unsaved.
#[tauri::command]
pub async fn install_update(app: AppHandle) -> Result<(), String> {
    let update = app.state::<Pending>().0.lock().unwrap().take().ok_or("no update to install")?;
    let progress = app.clone();
    let mut done = 0usize;
    update
        .download_and_install(
            move |chunk, total| {
                done += chunk;
                let _ = progress.emit("app://update-progress", json!({"done": done, "total": total}));
            },
            || {},
        )
        .await
        .map_err(|e| e.to_string())?;
    if let Some(h) = app.try_state::<std::sync::Arc<crate::core_client::CoreHost>>() {
        h.shutdown();
    }
    app.restart();
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn only_builds_with_a_public_key_can_update() {
        let base: tauri::Config = serde_json::from_value(json!({"identifier": "org.reglyph.app"})).unwrap();
        assert!(!configured(&base));
        let empty: tauri::Config =
            serde_json::from_value(json!({"identifier": "x", "plugins": {"updater": {"pubkey": ""}}})).unwrap();
        assert!(!configured(&empty));
        let release: tauri::Config = serde_json::from_value(json!({"identifier": "x", "plugins": {"updater": {
            "pubkey": "dW50cnVzdGVkIGNvbW1lbnQ6IG1pbmlzaWdu", "endpoints": ["https://example.org/latest.json"]}}}))
        .unwrap();
        assert!(configured(&release));
    }

    #[test]
    fn automatic_checks_are_opt_in_and_daily() {
        let off = Settings { check_updates: false, last_update_check: 0 };
        assert!(!auto_check_due(&off, 10_000_000));
        let on = Settings { check_updates: true, last_update_check: 10_000_000 };
        assert!(!auto_check_due(&on, 10_000_000 + 3600));
        assert!(auto_check_due(&on, 10_000_000 + 24 * 3600));
        let old: Settings = serde_json::from_str("{}").unwrap(); // settings from an older version
        assert!(!old.check_updates);
    }
}
