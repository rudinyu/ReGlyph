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

/// The app's name in the menu; `{app}` in the labels below.
pub struct Names {
    pub reglyph: &'static str,
    pub glyphs: &'static str,
}

pub struct Labels {
    pub names: Names,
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
    names: Names { reglyph: "ReGlyph", glyphs: "ReGlyph Glyph Library" },
    quit: "Quit {app}", file: "File", edit: "Edit", window: "Window", help: "Help",
    undo: "Undo", redo: "Redo", cut: "Cut", copy: "Copy", paste: "Paste", select_all: "Select All",
    minimize: "Minimize", zoom: "Zoom", close_window: "Close Window", about: "About {app}",
    services: "Services", hide: "Hide {app}", hide_others: "Hide Others", show_all: "Show All",
    check_updates: "Check for Updates…", auto_updates: "Check for Updates Automatically",
};

const ZH_TW: Labels = Labels {
    names: Names { reglyph: "ReGlyph", glyphs: "ReGlyph 字形庫" },
    quit: "結束 {app}", file: "檔案", edit: "編輯", window: "視窗", help: "說明",
    undo: "還原", redo: "重做", cut: "剪下", copy: "拷貝", paste: "貼上", select_all: "全選",
    minimize: "縮到最小", zoom: "縮放", close_window: "關閉視窗", about: "關於 {app}",
    services: "服務", hide: "隱藏 {app}", hide_others: "隱藏其他", show_all: "顯示全部",
    check_updates: "檢查更新…", auto_updates: "自動檢查更新",
};

const ZH_CN: Labels = Labels {
    names: Names { reglyph: "ReGlyph", glyphs: "ReGlyph 字形库" },
    quit: "退出 {app}", file: "文件", edit: "编辑", window: "窗口", help: "帮助",
    undo: "撤销", redo: "重做", cut: "剪切", copy: "拷贝", paste: "粘贴", select_all: "全选",
    minimize: "最小化", zoom: "缩放", close_window: "关闭窗口", about: "关于 {app}",
    services: "服务", hide: "隐藏 {app}", hide_others: "隐藏其他", show_all: "全部显示",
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

/// A label with the app's name put in.
pub fn named(label: &str, l: &Labels, glyphs: bool) -> String {
    label.replace("{app}", if glyphs { l.names.glyphs } else { l.names.reglyph })
}

/// The menu. `glyphs`: the glyph library tool (no updates; its own name).
pub fn build(app: &AppHandle, locale: &str, auto_updates: bool) -> tauri::Result<Menu<Wry>> {
    let l = labels(locale);
    let glyphs = crate::is_glyph_tool(app);
    let n = |s: &str| named(s, l, glyphs);
    let quit = MenuItem::with_id(app, QUIT_ID, n(l.quit), true, Some("CmdOrCtrl+Q"))?;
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
        let about = PredefinedMenuItem::about(app, Some(&n(l.about)), None)?;
        let sep = [PredefinedMenuItem::separator(app)?, PredefinedMenuItem::separator(app)?, PredefinedMenuItem::separator(app)?];
        let services = PredefinedMenuItem::services(app, Some(l.services))?;
        let hide = PredefinedMenuItem::hide(app, Some(&n(l.hide)))?;
        let hide_others = PredefinedMenuItem::hide_others(app, Some(l.hide_others))?;
        let show_all = PredefinedMenuItem::show_all(app, Some(l.show_all))?;
        let mut items: Vec<&dyn tauri::menu::IsMenuItem<Wry>> = vec![&about];
        if !glyphs {
            items.extend([&check as &dyn tauri::menu::IsMenuItem<Wry>, &auto]);
        }
        items.extend([&sep[0] as &dyn tauri::menu::IsMenuItem<Wry>, &services, &sep[1], &hide, &hide_others, &show_all,
                      &sep[2], &quit]);
        let app_menu = Submenu::with_items(app, if glyphs { l.names.glyphs } else { l.names.reglyph }, true, &items)?;
        Menu::with_items(app, &[&app_menu, &edit, &window])
    }
    #[cfg(not(target_os = "macos"))]
    {
        let file = Submenu::with_items(app, l.file, true, &[
            &PredefinedMenuItem::close_window(app, Some(l.close_window))?,
            &quit,
        ])?;
        if glyphs {
            return Menu::with_items(app, &[&file, &edit, &window]);
        }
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
        let quit = |loc: &str, glyphs: bool| named(labels(loc).quit, labels(loc), glyphs);
        assert_eq!(quit("zh-TW", false), "結束 ReGlyph");
        assert_eq!(quit("zh_Hant_HK", false), "結束 ReGlyph");
        assert_eq!(quit("zh-CN", false), "退出 ReGlyph");
        assert_eq!(quit("zh-Hans-SG", false), "退出 ReGlyph");
        assert_eq!(quit("en-GB", false), "Quit ReGlyph");
        assert_eq!(quit("", false), "Quit ReGlyph");
    }

    #[test]
    fn the_glyph_tool_has_its_own_name() {
        assert_eq!(named(labels("zh-TW").quit, labels("zh-TW"), true), "結束 ReGlyph 字形庫");
        assert_eq!(named(labels("zh-CN").about, labels("zh-CN"), true), "关于 ReGlyph 字形库");
        assert_eq!(named(labels("en-US").hide, labels("en-US"), true), "Hide ReGlyph Glyph Library");
    }
}
