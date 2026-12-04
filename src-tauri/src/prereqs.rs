//! What the portable Windows folder needs, checked before the window opens: a
//! missing piece is named, with an offer to open Microsoft's download page,
//! instead of an app that stays blank or a core that never starts (ADR 0005).
//! Nothing is downloaded by ReGlyph itself.

use std::path::Path;

/// The Visual C++ runtime files PyMuPDF and ONNX Runtime load. They travel in
/// the core's folder; an installed redistributable serves as well.
pub const VC_DLLS: [&str; 4] = ["msvcp140.dll", "msvcp140_1.dll", "vcruntime140.dll", "vcruntime140_1.dll"];

pub const VC_URL: &str = "https://aka.ms/vs/17/release/vc_redist.x64.exe";
pub const WEBVIEW2_URL: &str = "https://developer.microsoft.com/microsoft-edge/webview2/";

#[derive(Debug, PartialEq, Clone, Copy)]
pub enum Missing {
    /// The core's folder is not beside the program (run from inside the zip,
    /// or only the .exe was copied).
    CoreFolder,
    VcRuntime,
    WebView2,
}

impl Missing {
    pub fn url(self) -> Option<&'static str> {
        match self {
            Missing::CoreFolder => None,
            Missing::VcRuntime => Some(VC_URL),
            Missing::WebView2 => Some(WEBVIEW2_URL),
        }
    }
}

/// `core_dir`: the core's folder, or None when the core comes from elsewhere
/// (a development run). `system_has`: whether Windows itself has a DLL.
pub fn missing(core_dir: Option<&Path>, system_has: impl Fn(&str) -> bool, has_webview2: bool) -> Vec<Missing> {
    let mut out = Vec::new();
    if let Some(dir) = core_dir {
        if !dir.join("reglyph-core.exe").is_file() {
            out.push(Missing::CoreFolder);
        } else if VC_DLLS.iter().any(|dll| !dir.join(dll).is_file() && !system_has(dll)) {
            out.push(Missing::VcRuntime);
        }
    }
    if !has_webview2 {
        out.push(Missing::WebView2);
    }
    out
}

struct Texts {
    core_folder: &'static str,
    vc_runtime: &'static str,
    webview2: &'static str,
    intro: &'static str,
    ask: &'static str,
}

const ZH_TW: Texts = Texts {
    core_folder: "找不到 reglyph-core 資料夾。請把下載的 zip 完整解壓縮，再執行資料夾裡的 reglyph.exe。",
    vc_runtime: "缺少 Microsoft Visual C++ 可轉散發套件（x64）。",
    webview2: "缺少 Microsoft Edge WebView2 執行階段。",
    intro: "ReGlyph 無法啟動：",
    ask: "要開啟微軟官方下載網頁嗎？安裝完成後請重新啟動 ReGlyph。",
};
const ZH_CN: Texts = Texts {
    core_folder: "找不到 reglyph-core 文件夹。请将下载的 zip 完整解压缩，再运行文件夹里的 reglyph.exe。",
    vc_runtime: "缺少 Microsoft Visual C++ 可再发行组件包（x64）。",
    webview2: "缺少 Microsoft Edge WebView2 运行时。",
    intro: "ReGlyph 无法启动：",
    ask: "要打开微软官方下载网页吗？安装完成后请重新启动 ReGlyph。",
};
const EN_US: Texts = Texts {
    core_folder: "The reglyph-core folder was not found. Unzip the whole download, then run reglyph.exe in that folder.",
    vc_runtime: "The Microsoft Visual C++ Redistributable (x64) is missing.",
    webview2: "The Microsoft Edge WebView2 Runtime is missing.",
    intro: "ReGlyph cannot start:",
    ask: "Open Microsoft's download page? Start ReGlyph again after installing.",
};

fn texts(locale: &str) -> &'static Texts {
    let l = locale.to_ascii_lowercase().replace('_', "-");
    if !l.starts_with("zh") {
        &EN_US
    } else if ["-cn", "-sg", "-hans"].iter().any(|s| l.contains(s)) && !l.contains("-hant") {
        &ZH_CN
    } else {
        &ZH_TW
    }
}

/// The message box's text, and the pages to open if the user agrees.
pub fn message(locale: &str, missing: &[Missing]) -> (String, Vec<&'static str>) {
    let t = texts(locale);
    let mut body = format!("{}\n\n", t.intro);
    for m in missing {
        let line = match m {
            Missing::CoreFolder => t.core_folder,
            Missing::VcRuntime => t.vc_runtime,
            Missing::WebView2 => t.webview2,
        };
        body.push_str(&format!("• {line}\n"));
    }
    let urls: Vec<&str> = missing.iter().filter_map(|m| m.url()).collect();
    if !urls.is_empty() {
        body.push_str(&format!("\n{}\n", t.ask));
        for u in &urls {
            body.push_str(&format!("\n{u}"));
        }
    }
    (body, urls)
}

#[cfg(windows)]
mod win {
    use std::ffi::c_void;

    const LOAD_LIBRARY_SEARCH_SYSTEM32: u32 = 0x0000_0800;
    const MB_OK: u32 = 0x0000_0000;
    const MB_YESNO: u32 = 0x0000_0004;
    const MB_ICONWARNING: u32 = 0x0000_0030;
    const IDYES: i32 = 6;
    const SW_SHOWNORMAL: i32 = 1;

    #[link(name = "kernel32")]
    extern "system" {
        fn LoadLibraryExW(name: *const u16, file: *mut c_void, flags: u32) -> *mut c_void;
        fn FreeLibrary(module: *mut c_void) -> i32;
        fn GetUserDefaultLocaleName(name: *mut u16, len: i32) -> i32;
    }
    #[link(name = "user32")]
    extern "system" {
        fn MessageBoxW(window: *mut c_void, text: *const u16, caption: *const u16, kind: u32) -> i32;
    }
    #[link(name = "shell32")]
    extern "system" {
        fn ShellExecuteW(window: *mut c_void, verb: *const u16, file: *const u16, params: *const u16,
                         dir: *const u16, show: i32) -> *mut c_void;
    }

    fn wide(s: &str) -> Vec<u16> {
        s.encode_utf16().chain(std::iter::once(0)).collect()
    }

    pub fn system_has(dll: &str) -> bool {
        // SAFETY: a NUL-terminated name; the handle is released at once.
        unsafe {
            let h = LoadLibraryExW(wide(dll).as_ptr(), std::ptr::null_mut(), LOAD_LIBRARY_SEARCH_SYSTEM32);
            if !h.is_null() {
                FreeLibrary(h);
            }
            !h.is_null()
        }
    }

    pub fn locale() -> String {
        let mut buf = [0u16; 85]; // LOCALE_NAME_MAX_LENGTH
        // SAFETY: the buffer and its length match.
        let n = unsafe { GetUserDefaultLocaleName(buf.as_mut_ptr(), buf.len() as i32) };
        String::from_utf16_lossy(&buf[..(n.max(1) - 1) as usize])
    }

    /// Show `body`; with `ask`, as a yes/no question. True for yes.
    pub fn show(body: &str, ask: bool) -> bool {
        let kind = MB_ICONWARNING | if ask { MB_YESNO } else { MB_OK };
        // SAFETY: NUL-terminated strings that outlive the call.
        unsafe { MessageBoxW(std::ptr::null_mut(), wide(body).as_ptr(), wide("ReGlyph").as_ptr(), kind) == IDYES }
    }

    pub fn open(url: &str) {
        // SAFETY: NUL-terminated strings; only the fixed addresses above are opened.
        unsafe {
            ShellExecuteW(std::ptr::null_mut(), wide("open").as_ptr(), wide(url).as_ptr(), std::ptr::null(),
                          std::ptr::null(), SW_SHOWNORMAL);
        }
    }
}

/// Check this PC; when something is missing, say so and return false.
#[cfg(windows)]
pub fn check() -> bool {
    // a development run takes its core from the source tree or REGLYPH_CORE_CMD
    let packaged = !cfg!(debug_assertions) && std::env::var_os("REGLYPH_CORE_CMD").is_none();
    let core_dir = packaged
        .then(|| std::env::current_exe().ok()?.parent().map(|d| d.join("reglyph-core")))
        .flatten();
    let found = missing(core_dir.as_deref(), win::system_has, tauri::webview_version().is_ok());
    if found.is_empty() {
        return true;
    }
    let (body, urls) = message(&win::locale(), &found);
    if win::show(&body, !urls.is_empty()) {
        urls.iter().for_each(|u| win::open(u));
    }
    false
}

#[cfg(test)]
mod tests {
    use super::*;

    fn core(files: &[&str]) -> std::path::PathBuf {
        use std::sync::atomic::{AtomicUsize, Ordering};
        static N: AtomicUsize = AtomicUsize::new(0);
        let dir = std::env::temp_dir()
            .join(format!("reglyph-prereqs-{}-{}", std::process::id(), N.fetch_add(1, Ordering::SeqCst)));
        std::fs::create_dir_all(&dir).unwrap();
        for f in files {
            std::fs::write(dir.join(f), b"").unwrap();
        }
        dir
    }

    #[test]
    fn nothing_is_missing_with_the_runtime_in_the_folder_or_in_windows() {
        let mut full = vec!["reglyph-core.exe"];
        full.extend(VC_DLLS);
        assert_eq!(missing(Some(&core(&full)), |_| false, true), vec![]);
        assert_eq!(missing(Some(&core(&["reglyph-core.exe"])), |_| true, true), vec![]);
    }

    #[test]
    fn names_what_is_missing() {
        let dir = core(&["reglyph-core.exe", "msvcp140.dll", "vcruntime140.dll", "vcruntime140_1.dll"]);
        assert_eq!(missing(Some(&dir), |_| false, true), vec![Missing::VcRuntime]);
        assert_eq!(missing(Some(&core(&[])), |_| true, false), vec![Missing::CoreFolder, Missing::WebView2]);
        assert_eq!(missing(None, |_| false, true), vec![]); // a development run
    }

    #[test]
    fn the_message_keeps_to_the_users_script_and_offers_only_real_pages() {
        let (tw, urls) = message("zh-TW", &[Missing::VcRuntime, Missing::WebView2]);
        assert!(tw.contains("缺少") && tw.contains("執行階段") && !tw.contains("运行"));
        assert_eq!(urls, vec![VC_URL, WEBVIEW2_URL]);
        assert!(message("zh-Hans-CN", &[Missing::WebView2]).0.contains("运行时"));
        assert!(message("zh-Hant-HK", &[Missing::WebView2]).0.contains("執行階段"));
        let (en, urls) = message("de-DE", &[Missing::CoreFolder]);
        assert!(en.contains("Unzip") && !en.contains("download page") && urls.is_empty());
    }
}
