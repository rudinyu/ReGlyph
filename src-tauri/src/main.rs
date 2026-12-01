// ReGlyph desktop shell (Spike B): owns the Python core sidecar, forwards
// JSON-RPC calls from the UI, and serves page tiles over tile://.
#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

mod core_client;

use core_client::Core;
use serde_json::{json, Value};
use std::sync::Arc;
use tauri::http::{Response, StatusCode, Uri};
use tauri::AppHandle;

#[tauri::command]
async fn rpc(core: tauri::State<'_, Arc<Core>>, method: String, params: Value) -> Result<Value, Value> {
    let core = core.inner().clone();
    tauri::async_runtime::spawn_blocking(move || core.call(&method, params))
        .await
        .map_err(|e| json!({"code": -32603, "message": e.to_string()}))?
}

#[tauri::command]
fn launch_config() -> Value {
    json!({
        "open": std::env::var("REGLYPH_OPEN").ok(),
        "bench_out": std::env::var("REGLYPH_BENCH_OUT").ok(),
    })
}

#[tauri::command]
fn exit_app(app: AppHandle) {
    app.exit(0);
}

/// tile://localhost/{doc_id}/{page}/{scale_milli}/{tx}/{ty}?fmt=png|jpeg
fn serve_tile(core: &Core, uri: &Uri) -> Response<Vec<u8>> {
    let parts: Vec<&str> = uri.path().trim_matches('/').split('/').collect();
    let bad = |msg: &str| {
        Response::builder().status(StatusCode::BAD_REQUEST).body(msg.as_bytes().to_vec()).unwrap()
    };
    if parts.len() != 5 {
        return bad("expected /doc/page/scale_milli/tx/ty");
    }
    let (Ok(page), Ok(scale_milli), Ok(tx), Ok(ty)) =
        (parts[1].parse::<i64>(), parts[2].parse::<i64>(), parts[3].parse::<i64>(), parts[4].parse::<i64>())
    else {
        return bad("non-numeric tile coordinate");
    };
    let fmt = if uri.query().unwrap_or("").contains("fmt=jpeg") { "jpeg" } else { "png" };
    let params = json!({"doc_id": parts[0], "page": page, "scale": scale_milli as f64 / 1000.0,
                        "tx": tx, "ty": ty, "fmt": fmt});
    let no_store = |status: StatusCode, body: &str| {
        Response::builder().status(status).header("Cache-Control", "no-store")
            .body(body.as_bytes().to_vec()).unwrap()
    };
    match core.call("page.render_tile", params) {
        Ok(res) => {
            let path = res.get("file").and_then(Value::as_str).unwrap_or_default();
            match std::fs::read(path) {
                Ok(bytes) => Response::builder()
                    .status(StatusCode::OK)
                    .header("Content-Type", if fmt == "jpeg" { "image/jpeg" } else { "image/png" })
                    .header("Cache-Control", "max-age=31536000, immutable") // key includes edit version
                    .header("Access-Control-Allow-Origin", "*")
                    .body(bytes)
                    .unwrap(),
                Err(e) => no_store(StatusCode::INTERNAL_SERVER_ERROR, &e.to_string()),
            }
        }
        // -32001: tile scrolled out of view before it was rendered
        Err(e) if e.get("code").and_then(Value::as_i64) == Some(-32001) => no_store(StatusCode::GONE, "stale"),
        Err(e) => no_store(StatusCode::INTERNAL_SERVER_ERROR, &e.to_string()),
    }
}

fn main() {
    let core = Arc::new(Core::spawn().expect("failed to start the ReGlyph core sidecar"));
    let tile_core = core.clone();
    let exit_core = core.clone();
    tauri::Builder::default()
        .manage(core)
        .register_asynchronous_uri_scheme_protocol("tile", move |_ctx, request, responder| {
            let core = tile_core.clone();
            let uri = request.uri().clone();
            // Never block the WebView/UI thread on rendering.
            std::thread::spawn(move || responder.respond(serve_tile(&core, &uri)));
        })
        .invoke_handler(tauri::generate_handler![rpc, launch_config, exit_app])
        .build(tauri::generate_context!())
        .expect("error while building ReGlyph")
        .run(move |_app, event| {
            if let tauri::RunEvent::Exit = event {
                exit_core.shutdown();
            }
        });
}
