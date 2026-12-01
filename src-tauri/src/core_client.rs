//! JSON-RPC 2.0 client for the Python core sidecar (newline-delimited JSON over stdio).
//!
//! One writer (mutex-protected stdin) and one reader thread that routes each
//! response to the caller waiting on its id. Calls block the calling thread
//! only, never the UI thread: commands and the tile:// handler run on worker
//! threads.

use serde_json::{json, Value};
use std::collections::HashMap;
use std::io::{BufRead, BufReader, Write};
use std::process::{Child, ChildStdin, Command, Stdio};
use std::sync::atomic::{AtomicU64, Ordering};
use std::sync::mpsc;
use std::sync::{Arc, Mutex};
use std::time::Duration;

type Reply = Result<Value, Value>;

pub struct Core {
    stdin: Mutex<ChildStdin>,
    pending: Arc<Mutex<HashMap<u64, mpsc::Sender<Reply>>>>,
    next_id: AtomicU64,
    child: Mutex<Child>,
}

/// Command line for the core. Packaged builds will use a PyInstaller sidecar
/// (architecture plan section 15); for the spike we run it from the repo with uv.
fn core_command() -> Command {
    if let Ok(cmd) = std::env::var("REGLYPH_CORE_CMD") {
        let mut parts = cmd.split_whitespace();
        let mut c = Command::new(parts.next().expect("empty REGLYPH_CORE_CMD"));
        c.args(parts);
        return c;
    }
    let core_dir = concat!(env!("CARGO_MANIFEST_DIR"), "/../core");
    let mut c = Command::new("uv");
    c.args(["run", "--project", core_dir, "python", "-m", "reglyph_core.rpc"]);
    c
}

impl Core {
    pub fn spawn() -> std::io::Result<Core> {
        let mut child = core_command()
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .stderr(Stdio::inherit())
            .spawn()?;
        let stdin = child.stdin.take().expect("stdin");
        let stdout = child.stdout.take().expect("stdout");
        let pending: Arc<Mutex<HashMap<u64, mpsc::Sender<Reply>>>> = Arc::default();
        let routes = pending.clone();
        std::thread::Builder::new()
            .name("core-reader".into())
            .spawn(move || {
                for line in BufReader::new(stdout).lines() {
                    let Ok(line) = line else { break };
                    let Ok(msg) = serde_json::from_str::<Value>(&line) else {
                        eprintln!("[core] non-JSON line: {line}");
                        continue;
                    };
                    if let Some(id) = msg.get("id").and_then(Value::as_u64) {
                        if let Some(tx) = routes.lock().unwrap().remove(&id) {
                            let reply = match msg.get("error") {
                                Some(err) => Err(err.clone()),
                                None => Ok(msg.get("result").cloned().unwrap_or(Value::Null)),
                            };
                            let _ = tx.send(reply);
                        }
                    } else if let Some(m) = msg.get("method") {
                        eprintln!("[core] notification {m}: {}", msg.get("params").unwrap_or(&Value::Null));
                    }
                }
                // Core exited: fail everything still waiting.
                for (_, tx) in routes.lock().unwrap().drain() {
                    let _ = tx.send(Err(json!({"code": -32099, "message": "core exited"})));
                }
            })?;
        Ok(Core { stdin: Mutex::new(stdin), pending, next_id: AtomicU64::new(1), child: Mutex::new(child) })
    }

    pub fn call(&self, method: &str, params: Value) -> Reply {
        let id = self.next_id.fetch_add(1, Ordering::Relaxed);
        let (tx, rx) = mpsc::channel();
        self.pending.lock().unwrap().insert(id, tx);
        let line = json!({"jsonrpc": "2.0", "id": id, "method": method, "params": params}).to_string();
        {
            let mut w = self.stdin.lock().unwrap();
            if writeln!(w, "{line}").and_then(|_| w.flush()).is_err() {
                self.pending.lock().unwrap().remove(&id);
                return Err(json!({"code": -32099, "message": "core not running"}));
            }
        }
        rx.recv_timeout(Duration::from_secs(120))
            .unwrap_or_else(|_| Err(json!({"code": -32098, "message": "core timeout"})))
    }
}

impl Core {
    /// Stop the sidecar now (app exit does not run destructors of managed state).
    pub fn shutdown(&self) {
        let mut child = self.child.lock().unwrap();
        let _ = child.kill();
        let _ = child.wait();
    }
}

impl Drop for Core {
    fn drop(&mut self) {
        self.shutdown();
    }
}
