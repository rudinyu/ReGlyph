//! The app menu, in the UI's language (zh-TW, zh-CN, en-US).
//!
//! Quit is our own item: on macOS the stock Quit terminates the process
//! directly (no exit-requested event reaches the app), so unsaved edits would
//! be lost without a prompt.

use std::sync::Mutex;
use tauri::menu::{CheckMenuItem, Menu, MenuItem, PredefinedMenuItem, Submenu};
use tauri::{AppHandle, Manager, Wry};

pub const QUIT_ID: &str = "reglyph-quit";
pub const CHECK_UPDATES_ID: &str = "reglyph-check-updates";
pub const AUTO_UPDATES_ID: &str = "reglyph-auto-updates";

/// The "check automatically" item, kept so its tick follows the setting.
#[derive(Default)]
pub struct AutoItem(Mutex<Option<CheckMenuItem<Wry>>>);

pub struct Labels {
    pub quit: &'static str,
    #[cfg_attr(target_os = "macos", allow(dead_code))] // File and Help menus: Windows/Linux
    pub file: &'static str,
    pub edit: &'static str,
    pub window: &'static str,
    #[cfg_attr(target_os = "macos", allow(dead_code))]
    pub help: &'static str,
    pub undo: &'static str,
    pub redo: &'static str,
    pub cut: &'static str,
    pub copy: &'static str,
    pub paste: &'static str,
    pub select_all: &'static str,
    pub minimize: &'static str,
    pub zoom: &'static str,
    pub close_window: &'static str,
    pub about: &'static str,
    pub services: &'static str,
    pub hide: &'static str,
    pub hide_others: &'static str,
    pub show_all: &'static str,
    pub check_updates: &'static str,
    pub auto_updates: &'static str,
}

const EN: Labels = Labels {
    quit: "Quit ReGlyph", file: "File", edit: "Edit", window: "Window", help: "Help",
    undo: "Undo", redo: "Redo", cut: "Cut", copy: "Copy", paste: "Paste", select_all: "Select All",
    minimize: "Minimize", zoom: "Zoom", close_window: "Close Window", about: "About ReGlyph",
    services: "Services", hide: "Hide ReGlyph", hide_others: "Hide Others", show_all: "Show All",
    check_updates: "Check for Updates…", auto_updates: "Check for Updates Automatically",
};

const ZH_TW: Labels = Labels {
    quit: "結束 ReGlyph", file: "檔案", edit: "編輯", window: "視窗", help: "說明",
    undo: "還原", redo: "重做", cut: "剪下", copy: "拷貝", paste: "貼上", select_all: "全選",
    minimize: "縮到最小", zoom: "縮放", close_window: "關閉視窗", about: "關於 ReGlyph",
    services: "服務", hide: "隱藏 ReGlyph", hide_others: "隱藏其他", show_all: "顯示全部",
    check_updates: "檢查更新…", auto_updates: "自動檢查更新",
};

const ZH_CN: Labels = Labels {
    quit: "退出 ReGlyph", file: "文件", edit: "编辑", window: "窗口", help: "帮助",
    undo: "撤销", redo: "重做", cut: "剪切", copy: "拷贝", paste: "粘贴", select_all: "全选",
    minimize: "最小化", zoom: "缩放", close_window: "关闭窗口", about: "关于 ReGlyph",
    services: "服务", hide: "隐藏 ReGlyph", hide_others: "隐藏其他", show_all: "全部显示",
    check_updates: "检查更新…", auto_updates: "自动检查更新",
};

/// Same rules as the UI (ui/src/i18n): never fall back across scripts.
pub fn labels(locale: &str) -> &'static Labels {
    let l = locale.to_ascii_lowercase().replace('_', "-");
    if ["zh-hant", "zh-tw", "zh-hk", "zh-mo"].iter().any(|p| l.starts_with(p)) {
        &ZH_TW
    } else if l.starts_with("zh") {
        &ZH_CN
    } else {
        &EN
    }
}

pub fn build(app: &AppHandle, locale: &str, auto_updates: bool) -> tauri::Result<Menu<Wry>> {
    let l = labels(locale);
    let quit = MenuItem::with_id(app, QUIT_ID, l.quit, true, Some("CmdOrCtrl+Q"))?;
    let check = MenuItem::with_id(app, CHECK_UPDATES_ID, l.check_updates, true, None::<&str>)?;
    let auto = CheckMenuItem::with_id(app, AUTO_UPDATES_ID, l.auto_updates, true, auto_updates, None::<&str>)?;
    *app.state::<AutoItem>().0.lock().unwrap() = Some(auto.clone());
    let edit = Submenu::with_items(app, l.edit, true, &[
        &PredefinedMenuItem::undo(app, Some(l.undo))?,
        &PredefinedMenuItem::redo(app, Some(l.redo))?,
        &PredefinedMenuItem::separator(app)?,
        &PredefinedMenuItem::cut(app, Some(l.cut))?,
        &PredefinedMenuItem::copy(app, Some(l.copy))?,
        &PredefinedMenuItem::paste(app, Some(l.paste))?,
        &PredefinedMenuItem::select_all(app, Some(l.select_all))?,
    ])?;
    let window = Submenu::with_items(app, l.window, true, &[
        &PredefinedMenuItem::minimize(app, Some(l.minimize))?,
        &PredefinedMenuItem::maximize(app, Some(l.zoom))?,
        &PredefinedMenuItem::separator(app)?,
        &PredefinedMenuItem::close_window(app, Some(l.close_window))?,
    ])?;
    #[cfg(target_os = "macos")]
    {
        let app_menu = Submenu::with_items(app, "ReGlyph", true, &[
            &PredefinedMenuItem::about(app, Some(l.about), None)?,
            &check,
            &auto,
            &PredefinedMenuItem::separator(app)?,
            &PredefinedMenuItem::services(app, Some(l.services))?,
            &PredefinedMenuItem::separator(app)?,
            &PredefinedMenuItem::hide(app, Some(l.hide))?,
            &PredefinedMenuItem::hide_others(app, Some(l.hide_others))?,
            &PredefinedMenuItem::show_all(app, Some(l.show_all))?,
            &PredefinedMenuItem::separator(app)?,
            &quit,
        ])?;
        Menu::with_items(app, &[&app_menu, &edit, &window])
    }
    #[cfg(not(target_os = "macos"))]
    {
        let file = Submenu::with_items(app, l.file, true, &[
            &PredefinedMenuItem::close_window(app, Some(l.close_window))?,
            &quit,
        ])?;
        let help = Submenu::with_items(app, l.help, true, &[&check, &auto])?;
        Menu::with_items(app, &[&file, &edit, &window, &help])
    }
}

pub fn set_auto_checked(app: &AppHandle, on: bool) {
    if let Some(item) = app.state::<AutoItem>().0.lock().unwrap().as_ref() {
        let _ = item.set_checked(on);
    }
}

/// The UI tells us its language once it has started.
#[tauri::command]
pub fn set_menu_locale(app: AppHandle, locale: String) -> Result<(), String> {
    let auto = crate::updates::load_settings(&app).check_updates;
    let menu = build(&app, &locale, auto).map_err(|e| e.to_string())?;
    app.set_menu(menu).map_err(|e| e.to_string())?;
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn locale_never_falls_back_across_scripts() {
        assert_eq!(labels("zh-TW").quit, "結束 ReGlyph");
        assert_eq!(labels("zh_Hant_HK").quit, "結束 ReGlyph");
        assert_eq!(labels("zh-CN").quit, "退出 ReGlyph");
        assert_eq!(labels("zh-Hans-SG").quit, "退出 ReGlyph");
        assert_eq!(labels("en-GB").quit, "Quit ReGlyph");
        assert_eq!(labels("").quit, "Quit ReGlyph");
    }
}
