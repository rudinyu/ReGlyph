// ReGlyph desktop shell: owns the Python core sidecar, forwards JSON-RPC
// calls from the UI, relays core notifications as events, and serves page
// tiles over tile://.
#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

mod core_client;
mod menu;
mod open_files;
#[cfg(any(windows, test))]
mod prereqs;
mod updates;

use core_client::{CoreCommand, CoreHost, HostEvent, ERR_CORE_EXITED, ERR_CORE_TIMEOUT};
use serde_json::{json, Value};
use std::collections::HashMap;
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, Mutex};
use tauri::http::{Response, StatusCode, Uri};
use tauri::{AppHandle, Emitter, Manager};

/// UI request tags <-> core request ids, so the UI can cancel a call and
/// match `rpc.progress` notifications to it.
#[derive(Default)]
struct Tags {
    by_tag: HashMap<String, u64>,
    by_id: HashMap<u64, String>,
}

type SharedTags = Arc<Mutex<Tags>>;

/// The glyph library tool (tauri.glyphs.conf.json): the same shell and core, its own
/// window (ui/glyphs.html), name and identifier; it opens no documents and has no updates.
pub const GLYPHS_IDENTIFIER: &str = "org.reglyph.glyphs";

pub fn is_glyph_tool(app: &AppHandle) -> bool {
    app.config().identifier == GLYPHS_IDENTIFIER
}

fn host(app: &AppHandle) -> Result<Arc<CoreHost>, Value> {
    app.try_state::<Arc<CoreHost>>()
        .map(|s| s.inner().clone())
        .ok_or_else(|| json!({"code": ERR_CORE_EXITED, "message": "core not started"}))
}

#[tauri::command]
async fn rpc(app: AppHandle, method: String, params: Value, tag: Option<String>) -> Result<Value, Value> {
    let host = host(&app)?;
    let tags = app.state::<SharedTags>().inner().clone();
    tauri::async_runtime::spawn_blocking(move || {
        let Some(core) = host.core() else {
            return Err(json!({"code": ERR_CORE_EXITED, "message": "core not running"}));
        };
        let mut used = None;
        let reply = core.call_with_id(&method, params, |id| {
            if let Some(t) = tag {
                let mut g = tags.lock().unwrap();
                g.by_tag.insert(t.clone(), id);
                g.by_id.insert(id, t);
                used = Some(id);
            }
        });
        if let Some(id) = used {
            let mut g = tags.lock().unwrap();
            if let Some(t) = g.by_id.remove(&id) {
                g.by_tag.remove(&t);
            }
        }
        reply
    })
    .await
    .map_err(|e| json!({"code": -32603, "message": e.to_string()}))?
}

#[tauri::command]
async fn rpc_cancel(app: AppHandle, tag: String) -> Result<Value, Value> {
    let host = host(&app)?;
    let id = app.state::<SharedTags>().lock().unwrap().by_tag.get(&tag).copied();
    let Some(id) = id else { return Ok(json!({"cancelled": false})) };
    tauri::async_runtime::spawn_blocking(move || host.call("rpc.cancel", json!({"id": id})))
        .await
        .map_err(|e| json!({"code": -32603, "message": e.to_string()}))?
}

#[tauri::command]
fn launch_config(app: AppHandle) -> Value {
    let log_dir = app.path().app_log_dir().ok();
    json!({
        "open": std::env::var("REGLYPH_OPEN").ok(),
        "bench_out": std::env::var("REGLYPH_BENCH_OUT").ok(),
        "log_dir": log_dir,
        "locale": std::env::var("LANG").ok(),
    })
}

/// Whether the UI has edits that are not saved; quitting then asks first.
#[derive(Default)]
struct Unsaved(AtomicBool);

#[tauri::command]
fn set_unsaved(state: tauri::State<'_, Unsaved>, unsaved: bool) {
    state.0.store(unsaved, Ordering::SeqCst);
}

/// Whether to ask before quitting. Only a window can ask: without one the app
/// would stay behind as a Dock icon that opens nothing.
fn must_ask(unsaved: bool, windows: usize) -> bool {
    unsaved && windows > 0
}

fn asks_first(app: &AppHandle) -> bool {
    must_ask(app.state::<Unsaved>().0.load(Ordering::SeqCst), app.webview_windows().len())
}

/// Quit, unless there are unsaved edits: then the UI asks first.
fn request_quit(app: &AppHandle) {
    if asks_first(app) {
        let _ = app.emit("app://quit-requested", ());
    } else {
        app.exit(0);
    }
}

/// Quit now (after the UI confirmed, or with nothing unsaved).
#[tauri::command]
fn exit_app(app: AppHandle, state: tauri::State<'_, Unsaved>) {
    state.0.store(false, Ordering::SeqCst);
    app.exit(0);
}

#[derive(Debug, PartialEq)]
struct TileReq {
    doc_id: String,
    page: i64,
    rev: i64,
    scale: f64,
    tx: i64,
    ty: i64,
    fmt: &'static str,
}

/// tile://localhost/{doc_id}/{page}/{rev}/{scale_milli}/{tx}/{ty}?fmt=png|jpeg
/// `rev` is the page revision (bumped by edits), so an edited page gets new URLs.
fn parse_tile(uri: &Uri) -> Result<TileReq, &'static str> {
    let parts: Vec<&str> = uri.path().trim_matches('/').split('/').collect();
    if parts.len() != 6 || parts[0].is_empty() {
        return Err("expected /doc/page/rev/scale_milli/tx/ty");
    }
    if !parts[0].chars().all(|c| c.is_ascii_alphanumeric() || c == '_') {
        return Err("bad document id");
    }
    let (Ok(page), Ok(rev), Ok(scale_milli), Ok(tx), Ok(ty)) = (
        parts[1].parse::<i64>(),
        parts[2].parse::<i64>(),
        parts[3].parse::<i64>(),
        parts[4].parse::<i64>(),
        parts[5].parse::<i64>(),
    ) else {
        return Err("non-numeric tile coordinate");
    };
    let fmt = if uri.query().unwrap_or("").split('&').any(|kv| kv == "fmt=jpeg") { "jpeg" } else { "png" };
    Ok(TileReq { doc_id: parts[0].into(), page, rev, scale: scale_milli as f64 / 1000.0, tx, ty, fmt })
}

/// tile://localhost/_preview/preview_<12 hex>.png -- an edit preview written by the core.
/// Only names of that exact form are served, and only from the core's preview folder.
fn preview_name(uri: &Uri) -> Option<&str> {
    let name = uri.path().strip_prefix("/_preview/")?;
    let hex = name.strip_prefix("preview_")?.strip_suffix(".png")?;
    (hex.len() == 12 && hex.chars().all(|c| c.is_ascii_hexdigit())).then_some(name)
}

fn serve_preview(host: &CoreHost, name: &str) -> Response<Vec<u8>> {
    let dir = host.call("core.paths", json!({})).ok().and_then(|v| v.get("preview_dir")?.as_str().map(String::from));
    let bytes = dir.and_then(|d| std::fs::read(std::path::Path::new(&d).join(name)).ok());
    match bytes {
        Some(b) => Response::builder()
            .status(StatusCode::OK)
            .header("Content-Type", "image/png")
            .header("Cache-Control", "max-age=31536000, immutable") // every preview has a new name
            .header("Access-Control-Allow-Origin", "*")
            .body(b)
            .unwrap(),
        None => Response::builder().status(StatusCode::NOT_FOUND).body(Vec::new()).unwrap(),
    }
}

fn serve_tile(host: &CoreHost, uri: &Uri) -> Response<Vec<u8>> {
    if let Some(name) = preview_name(uri) {
        return serve_preview(host, name);
    }
    let no_store = |status: StatusCode, body: &str| {
        Response::builder().status(status).header("Cache-Control", "no-store").body(body.as_bytes().to_vec()).unwrap()
    };
    let req = match parse_tile(uri) {
        Ok(r) => r,
        Err(msg) => return no_store(StatusCode::BAD_REQUEST, msg),
    };
    let params = json!({"doc_id": req.doc_id, "page": req.page, "rev": req.rev, "scale": req.scale,
                        "tx": req.tx, "ty": req.ty, "fmt": req.fmt});
    match host.call("page.render_tile", params) {
        Ok(res) => {
            let path = res.get("file").and_then(Value::as_str).unwrap_or_default();
            match std::fs::read(path) {
                Ok(bytes) => Response::builder()
                    .status(StatusCode::OK)
                    .header("Content-Type", if req.fmt == "jpeg" { "image/jpeg" } else { "image/png" })
                    .header("Cache-Control", "max-age=31536000, immutable") // key includes edit version
                    .header("Access-Control-Allow-Origin", "*")
                    .body(bytes)
                    .unwrap(),
                // evicted between the reply and the read: let the UI retry
                Err(_) => no_store(StatusCode::GONE, "evicted"),
            }
        }
        Err(e) => match e.get("code").and_then(Value::as_i64) {
            // stale (scrolled away), cancelled, or the core restarting: the UI retries while mounted
            // so is a tile that waited out a long save of a very large document
            Some(-32001) | Some(-32002) | Some(ERR_CORE_EXITED) | Some(ERR_CORE_TIMEOUT) => {
                no_store(StatusCode::GONE, "retry")
            }
            Some(-32003) => no_store(StatusCode::NOT_FOUND, "unknown document"),
            _ => no_store(StatusCode::INTERNAL_SERVER_ERROR, &e.to_string()),
        },
    }
}

fn forward(app: &AppHandle, tags: &SharedTags, ev: HostEvent) {
    match ev {
        HostEvent::Notification(mut msg) => {
            if msg.get("method").and_then(Value::as_str) == Some("rpc.progress") {
                let id = msg.pointer("/params/id").and_then(Value::as_u64);
                if let Some(tag) = id.and_then(|id| tags.lock().unwrap().by_id.get(&id).cloned()) {
                    msg["params"]["tag"] = json!(tag);
                }
            }
            let _ = app.emit("core://notification", msg);
        }
        HostEvent::Restarted { attempt } => {
            let _ = app.emit("core://restarted", json!({"attempt": attempt}));
        }
        HostEvent::Failed { reason } => {
            let _ = app.emit("core://failed", json!({"reason": reason}));
        }
    }
}

fn main() {
    // the portable Windows folder: say what is missing rather than start half an app
    #[cfg(windows)]
    if !prereqs::check() {
        std::process::exit(1);
    }
    let tags: SharedTags = Arc::default();
    let context = tauri::generate_context!();
    let can_update = updates::configured(context.config());
    let mut builder = tauri::Builder::default();
    // Windows/Linux: a second launch (double-click on another file) hands its
    // files to this instance instead of starting another app and core.
    #[cfg(not(target_os = "macos"))]
    {
        builder = builder.plugin(tauri_plugin_single_instance::init(|app, argv, cwd| {
            for p in open_files::paths_from_args(argv, std::path::Path::new(&cwd)) {
                open_files::request(app, p);
            }
        }));
    }
    builder = builder.plugin(tauri_plugin_dialog::init());
    if can_update {
        builder = builder.plugin(tauri_plugin_updater::Builder::new().build());
    }
    builder
        .manage(tags.clone())
        .manage(Unsaved::default())
        .manage(open_files::OpenQueue::default())
        .manage(updates::Pending::default())
        .manage(menu::AutoItem::default())
        .setup(move |app| {
            let handle = app.handle().clone();
            let cmd = CoreCommand::resolve(app.path().resource_dir().ok().as_deref())?;
            let log = app.path().app_log_dir().ok().map(|d| d.join("core.log"));
            let tags = tags.clone();
            let host = CoreHost::start(cmd, log, move |ev| forward(&handle, &tags, ev))?;
            app.manage(host);
            let locale = std::env::var("LANG").unwrap_or_default();
            let auto = updates::load_settings(app.handle()).check_updates;
            let m = menu::build(app.handle(), &locale, auto)?;
            app.set_menu(m)?;
            app.on_menu_event(|app, event| {
                let id = event.id().as_ref();
                if id == menu::QUIT_ID {
                    request_quit(app);
                } else if id == menu::CHECK_UPDATES_ID {
                    let _ = app.emit("app://check-updates", ());
                } else if id == menu::AUTO_UPDATES_ID {
                    let on = !updates::load_settings(app).check_updates;
                    updates::set_auto_update(app.clone(), on);
                }
            });
            // Windows/Linux pass the files to open on the command line.
            #[cfg(not(target_os = "macos"))]
            if is_glyph_tool(app.handle()) {
                // opens no documents
            } else if let Ok(cwd) = std::env::current_dir() {
                for p in open_files::paths_from_args(std::env::args(), &cwd) {
                    open_files::request(app.handle(), p);
                }
            }
            Ok(())
        })
        .register_asynchronous_uri_scheme_protocol("tile", move |ctx, request, responder| {
            let app = ctx.app_handle().clone();
            let uri = request.uri().clone();
            // Never block the WebView/UI thread on rendering.
            std::thread::spawn(move || {
                let resp = match host(&app) {
                    Ok(h) => serve_tile(&h, &uri),
                    Err(_) => Response::builder().status(StatusCode::GONE).body(b"core starting".to_vec()).unwrap(),
                };
                responder.respond(resp);
            });
        })
        .invoke_handler(tauri::generate_handler![
            rpc,
            rpc_cancel,
            launch_config,
            exit_app,
            set_unsaved,
            open_files::take_open_requests,
            menu::set_menu_locale,
            updates::update_status,
            updates::set_auto_update,
            updates::check_update,
            updates::install_update,
        ])
        .build(context)
        .expect("error while building ReGlyph")
        .run(|app, event| match event {
            // Cmd+Q, the app menu, AppleScript `quit`: keep unsaved edits unless the UI confirms.
            tauri::RunEvent::ExitRequested { api, code: None, .. } if asks_first(app) => {
                api.prevent_exit();
                let _ = app.emit("app://quit-requested", ());
            }
            // macOS: Finder double-click, "Open With", `open -a ReGlyph file.pdf`.
            #[cfg(target_os = "macos")]
            tauri::RunEvent::Opened { urls } => {
                for p in urls.iter().filter_map(|u| u.to_file_path().ok()).filter(|p| open_files::wanted(p)) {
                    open_files::request(app, p);
                }
            }
            tauri::RunEvent::Exit => {
                if let Some(h) = app.try_state::<Arc<CoreHost>>() {
                    h.shutdown();
                }
            }
            _ => {}
        });
}

#[cfg(test)]
mod tests {
    use super::*;

    fn uri(s: &str) -> Uri {
        s.parse().unwrap()
    }

    #[test]
    fn asks_about_unsaved_edits_only_while_a_window_can() {
        assert!(must_ask(true, 1));
        assert!(!must_ask(false, 1));
        assert!(!must_ask(true, 0)); // the last window is gone: quit, do not linger without one
    }

    #[test]
    fn parses_tile_urls() {
        assert_eq!(
            parse_tile(&uri("tile://localhost/ab12_v0/3/2/1250/0/-1?fmt=jpeg")).unwrap(),
            TileReq { doc_id: "ab12_v0".into(), page: 3, rev: 2, scale: 1.25, tx: 0, ty: -1, fmt: "jpeg" }
        );
        assert_eq!(parse_tile(&uri("http://tile.localhost/d/0/0/1000/-1/-1")).unwrap().fmt, "png");
        assert!(parse_tile(&uri("tile://localhost/d/0/1000/0/0")).is_err()); // no revision
        assert!(parse_tile(&uri("tile://localhost/d/x/0/1000/0/0")).is_err());
        assert!(parse_tile(&uri("tile://localhost/..%2Fetc/0/0/1000/0/0")).is_err());
        assert_eq!(parse_tile(&uri("tile://localhost/d/0/0/1000/0/0?fmt=jpegx")).unwrap().fmt, "png");
    }

    #[test]
    fn only_well_formed_preview_names_are_served() {
        assert_eq!(preview_name(&uri("tile://localhost/_preview/preview_0123456789ab.png")), Some("preview_0123456789ab.png"));
        assert_eq!(preview_name(&uri("tile://localhost/_preview/../work/x.pdf")), None);
        assert_eq!(preview_name(&uri("tile://localhost/_preview/preview_0123456789ab.png/..")), None);
        assert_eq!(preview_name(&uri("tile://localhost/_preview/preview_xyz.png")), None);
        assert_eq!(preview_name(&uri("tile://localhost/d/0/0/1000/0/0")), None);
    }
}
