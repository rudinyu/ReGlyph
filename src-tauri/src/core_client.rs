//! JSON-RPC 2.0 client for the Python core sidecar (newline-delimited JSON over stdio).
//!
//! `Core` is one running sidecar process: one writer (mutex-protected stdin)
//! and one reader thread that routes each response to the caller waiting on
//! its id and hands notifications to a callback. Calls block the calling
//! thread only, never the UI thread: commands and the tile:// handler run on
//! worker threads.
//!
//! `CoreHost` supervises it (architecture plan section 2): when the sidecar
//! dies unexpectedly it is restarted, at most `MAX_RESTARTS` times per
//! `RESTART_WINDOW`, and the UI is told so it can reopen its documents.

use serde_json::{json, Value};
use std::collections::{HashMap, VecDeque};
use std::fs::{File, OpenOptions};
use std::io::{BufRead, BufReader, Write};
use std::path::{Path, PathBuf};
use std::process::{Child, ChildStdin, Command, Stdio};
use std::sync::atomic::{AtomicBool, AtomicU64, Ordering};
use std::sync::mpsc;
use std::sync::{Arc, Mutex, RwLock};
use std::time::{Duration, Instant};

pub type Reply = Result<Value, Value>;

pub const ERR_CORE_EXITED: i64 = -32099;
pub const ERR_CORE_TIMEOUT: i64 = -32098;
/// How long the shell waits for a reply that should come quickly (tiles, state).
const CALL_TIMEOUT: Duration = Duration::from_secs(120);
/// Work on a document takes as long as the document is big: saving, replacing
/// or searching a very large file must not be reported as a dead core. The limit
/// only ends a call a core that is still running will never answer; a core that
/// exits fails its calls at once.
const DOCUMENT_TIMEOUT: Duration = Duration::from_secs(300);

fn timeout_for(method: &str) -> Duration {
    // session.close waits for the work still running on the document
    const DOCUMENT: [&str; 7] = ["session.", "edit.", "project.", "raster.", "render.", "ocr.", "fonts."];
    if DOCUMENT.iter().any(|p| method.starts_with(p)) {
        DOCUMENT_TIMEOUT
    } else {
        CALL_TIMEOUT
    }
}
const MAX_RESTARTS: usize = 3;
const RESTART_WINDOW: Duration = Duration::from_secs(60);
const LOG_ROTATE_BYTES: u64 = 5 * 1024 * 1024;
/// How long a core gets to exit on its own after stdin closes.
const GRACEFUL_EXIT: Duration = Duration::from_secs(2);

/// How to start the core.
#[derive(Clone, Debug)]
pub struct CoreCommand {
    pub program: PathBuf,
    pub args: Vec<String>,
}

impl CoreCommand {
    /// Resolution order: `REGLYPH_CORE_CMD` (debug builds only), the packaged core
    /// (py2bin, ADR 0005, ADR 0006) in the app's resources, and (debug builds only)
    /// `uv run` from the repo.
    ///
    /// A release build never reads `REGLYPH_CORE_CMD`: whoever can set an environment
    /// variable for the user's apps (`launchctl setenv`, a login item, a shell profile)
    /// would otherwise have ReGlyph run any program they name, with the access the
    /// user gave ReGlyph, at every start.
    pub fn resolve(resource_dir: Option<&Path>) -> Result<CoreCommand, String> {
        let from_env = if cfg!(debug_assertions) { std::env::var("REGLYPH_CORE_CMD").ok() } else { None };
        Self::resolve_with(from_env, resource_dir)
    }

    fn resolve_with(env_cmd: Option<String>, resource_dir: Option<&Path>) -> Result<CoreCommand, String> {
        if let Some(cmd) = env_cmd {
            let mut parts = cmd.split_whitespace().map(String::from);
            let program = parts.next().ok_or("REGLYPH_CORE_CMD is empty")?;
            return Ok(CoreCommand { program: program.into(), args: parts.collect() });
        }
        if let Some(dir) = resource_dir {
            let exe = dir.join("reglyph-core").join(if cfg!(windows) { "reglyph-core.exe" } else { "reglyph-core" });
            if exe.is_file() {
                return Ok(CoreCommand { program: exe, args: vec![] });
            }
        }
        if cfg!(debug_assertions) {
            let core_dir = concat!(env!("CARGO_MANIFEST_DIR"), "/../core");
            return Ok(CoreCommand {
                program: "uv".into(),
                args: ["run", "--project", core_dir, "python", "-m", "reglyph_core.rpc"]
                    .map(String::from)
                    .to_vec(),
            });
        }
        Err("ReGlyph core sidecar not found in the application resources".into())
    }
}

pub struct Core {
    stdin: Mutex<Option<ChildStdin>>,
    pending: Arc<Mutex<HashMap<u64, mpsc::Sender<Reply>>>>,
    next_id: AtomicU64,
    child: Mutex<Child>,
    stopping: Arc<AtomicBool>,
}

impl Core {
    /// Start the sidecar. `on_notify` receives every notification;
    /// `on_exit` runs once if the process ends without `shutdown()`.
    pub fn spawn(
        cmd: &CoreCommand,
        log: Option<Arc<Mutex<File>>>,
        on_notify: impl Fn(Value) + Send + 'static,
        on_exit: impl FnOnce() + Send + 'static,
    ) -> std::io::Result<Core> {
        let mut command = Command::new(&cmd.program);
        command.args(&cmd.args).stdin(Stdio::piped()).stdout(Stdio::piped()).stderr(Stdio::piped());
        // the core is a console program: no console window for it or its workers
        #[cfg(windows)]
        {
            use std::os::windows::process::CommandExt;
            const CREATE_NO_WINDOW: u32 = 0x0800_0000;
            command.creation_flags(CREATE_NO_WINDOW);
        }
        let mut child = command.spawn()?;
        let stdin = child.stdin.take().expect("stdin");
        let stdout = child.stdout.take().expect("stdout");
        let stderr = child.stderr.take().expect("stderr");
        let pending: Arc<Mutex<HashMap<u64, mpsc::Sender<Reply>>>> = Arc::default();
        let stopping = Arc::new(AtomicBool::new(false));

        std::thread::Builder::new().name("core-stderr".into()).spawn(move || {
            for line in BufReader::new(stderr).lines() {
                let Ok(line) = line else { break };
                if cfg!(debug_assertions) {
                    eprintln!("[core] {line}");
                }
                if let Some(f) = &log {
                    let _ = writeln!(f.lock().unwrap(), "{line}");
                }
            }
        })?;

        let routes = pending.clone();
        let stop = stopping.clone();
        std::thread::Builder::new().name("core-reader".into()).spawn(move || {
            for line in BufReader::new(stdout).lines() {
                let Ok(line) = line else { break };
                let Ok(msg) = serde_json::from_str::<Value>(&line) else {
                    eprintln!("[core] non-JSON line on stdout: {line}");
                    continue;
                };
                match route(&msg) {
                    Routed::Reply(id, reply) => {
                        if let Some(tx) = routes.lock().unwrap().remove(&id) {
                            let _ = tx.send(reply);
                        }
                    }
                    Routed::Notification => on_notify(msg),
                    Routed::Ignore => {}
                }
            }
            // Core exited: fail everything still waiting.
            for (_, tx) in routes.lock().unwrap().drain() {
                let _ = tx.send(Err(json!({"code": ERR_CORE_EXITED, "message": "core exited"})));
            }
            if !stop.load(Ordering::SeqCst) {
                on_exit();
            }
        })?;
        Ok(Core { stdin: Mutex::new(Some(stdin)), pending, next_id: AtomicU64::new(1), child: Mutex::new(child), stopping })
    }

    pub fn call(&self, method: &str, params: Value) -> Reply {
        self.call_with_id(method, params, |_| ())
    }

    /// Like `call`, but reports the request id first (for `rpc.cancel`).
    pub fn call_with_id(&self, method: &str, params: Value, on_id: impl FnOnce(u64)) -> Reply {
        let id = self.next_id.fetch_add(1, Ordering::Relaxed);
        on_id(id);
        let (tx, rx) = mpsc::channel();
        self.pending.lock().unwrap().insert(id, tx);
        let line = json!({"jsonrpc": "2.0", "id": id, "method": method, "params": params}).to_string();
        {
            let mut guard = self.stdin.lock().unwrap();
            let sent = match guard.as_mut() {
                Some(w) => writeln!(w, "{line}").and_then(|_| w.flush()).is_ok(),
                None => false,
            };
            if !sent {
                self.pending.lock().unwrap().remove(&id);
                return Err(json!({"code": ERR_CORE_EXITED, "message": "core not running"}));
            }
        }
        rx.recv_timeout(timeout_for(method)).unwrap_or_else(|_| {
            self.pending.lock().unwrap().remove(&id);
            Err(json!({"code": ERR_CORE_TIMEOUT, "message": "core timeout"}))
        })
    }

    /// Stop the sidecar (app exit does not run destructors of managed state).
    ///
    /// Closing stdin lets the core shut down its worker pool and exit; only a
    /// core that does not exit within `GRACEFUL_EXIT` is killed. Killing first
    /// would orphan the core's render workers.
    pub fn shutdown(&self) {
        if self.stopping.swap(true, Ordering::SeqCst) {
            return;
        }
        self.stdin.lock().unwrap().take(); // EOF on the core's stdin
        let mut child = self.child.lock().unwrap();
        let deadline = Instant::now() + GRACEFUL_EXIT;
        while Instant::now() < deadline {
            if let Ok(Some(_)) = child.try_wait() {
                return;
            }
            std::thread::sleep(Duration::from_millis(20));
        }
        let _ = child.kill();
        let _ = child.wait();
    }
}

impl Drop for Core {
    fn drop(&mut self) {
        self.shutdown();
    }
}

#[derive(Debug, PartialEq)]
pub enum Routed {
    Reply(u64, Reply),
    Notification,
    Ignore,
}

/// Classify one message from the core.
pub fn route(msg: &Value) -> Routed {
    if let Some(id) = msg.get("id").and_then(Value::as_u64) {
        let reply = match msg.get("error") {
            Some(err) => Err(err.clone()),
            None => Ok(msg.get("result").cloned().unwrap_or(Value::Null)),
        };
        return Routed::Reply(id, reply);
    }
    if msg.get("method").and_then(Value::as_str).is_some() {
        return Routed::Notification;
    }
    Routed::Ignore // e.g. a parse error reply with id null
}

/// Events the host reports to the UI.
pub enum HostEvent {
    Notification(Value),
    Restarted { attempt: usize },
    Failed { reason: String },
}

/// Supervises the sidecar and restarts it after a crash.
pub struct CoreHost {
    cmd: CoreCommand,
    log: Option<Arc<Mutex<File>>>,
    current: RwLock<Option<Arc<Core>>>,
    restarts: Mutex<VecDeque<Instant>>,
    events: Arc<dyn Fn(HostEvent) + Send + Sync>,
    stopped: AtomicBool,
}

impl CoreHost {
    pub fn start(
        cmd: CoreCommand,
        log_path: Option<PathBuf>,
        events: impl Fn(HostEvent) + Send + Sync + 'static,
    ) -> Result<Arc<CoreHost>, String> {
        let log = log_path.and_then(|p| open_log(&p).ok()).map(|f| Arc::new(Mutex::new(f)));
        let host = Arc::new(CoreHost {
            cmd,
            log,
            current: RwLock::new(None),
            restarts: Mutex::new(VecDeque::new()),
            events: Arc::new(events),
            stopped: AtomicBool::new(false),
        });
        host.spawn_core().map_err(|e| format!("failed to start the ReGlyph core: {e}"))?;
        Ok(host)
    }

    fn spawn_core(self: &Arc<Self>) -> std::io::Result<()> {
        let events = self.events.clone();
        let weak = Arc::downgrade(self);
        let core = Core::spawn(
            &self.cmd,
            self.log.clone(),
            move |msg| events(HostEvent::Notification(msg)),
            move || {
                if let Some(host) = weak.upgrade() {
                    std::thread::spawn(move || host.on_core_exit());
                }
            },
        )?;
        *self.current.write().unwrap() = Some(Arc::new(core));
        Ok(())
    }

    fn on_core_exit(self: Arc<Self>) {
        if self.stopped.load(Ordering::SeqCst) {
            return;
        }
        let attempt = {
            let mut r = self.restarts.lock().unwrap();
            let now = Instant::now();
            while r.front().is_some_and(|t| now.duration_since(*t) > RESTART_WINDOW) {
                r.pop_front();
            }
            if r.len() >= MAX_RESTARTS {
                None
            } else {
                r.push_back(now);
                Some(r.len())
            }
        };
        let Some(attempt) = attempt else {
            *self.current.write().unwrap() = None;
            (self.events)(HostEvent::Failed { reason: format!("core crashed {MAX_RESTARTS} times within a minute") });
            return;
        };
        std::thread::sleep(Duration::from_millis(200 * attempt as u64));
        match self.spawn_core() {
            Ok(()) => (self.events)(HostEvent::Restarted { attempt }),
            Err(e) => {
                *self.current.write().unwrap() = None;
                (self.events)(HostEvent::Failed { reason: e.to_string() });
            }
        }
    }

    pub fn core(&self) -> Option<Arc<Core>> {
        self.current.read().unwrap().clone()
    }

    pub fn call(&self, method: &str, params: Value) -> Reply {
        match self.core() {
            Some(c) => c.call(method, params),
            None => Err(json!({"code": ERR_CORE_EXITED, "message": "core not running"})),
        }
    }

    pub fn shutdown(&self) {
        self.stopped.store(true, Ordering::SeqCst);
        if let Some(c) = self.current.write().unwrap().take() {
            c.shutdown();
        }
    }
}

fn open_log(path: &Path) -> std::io::Result<File> {
    if let Some(dir) = path.parent() {
        std::fs::create_dir_all(dir)?;
    }
    if std::fs::metadata(path).map(|m| m.len() > LOG_ROTATE_BYTES).unwrap_or(false) {
        let _ = std::fs::rename(path, path.with_extension("log.1"));
    }
    OpenOptions::new().create(true).append(true).open(path)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn routes_replies_errors_and_notifications() {
        assert_eq!(route(&json!({"jsonrpc": "2.0", "id": 7, "result": {"a": 1}})), Routed::Reply(7, Ok(json!({"a": 1}))));
        assert_eq!(
            route(&json!({"jsonrpc": "2.0", "id": 8, "error": {"code": -32001}})),
            Routed::Reply(8, Err(json!({"code": -32001})))
        );
        assert_eq!(route(&json!({"jsonrpc": "2.0", "method": "rpc.progress", "params": {}})), Routed::Notification);
        assert_eq!(route(&json!({"jsonrpc": "2.0", "id": null, "error": {"code": -32700}})), Routed::Ignore);
    }

    #[test]
    fn document_work_may_take_long_and_the_rest_may_not() {
        for m in ["session.open", "session.save_as", "session.close", "edit.replace_all", "edit.find",
                  "edit.commit", "edit.undo", "project.recover", "raster.commit", "ocr.page", "fonts.match"] {
            assert_eq!(timeout_for(m), DOCUMENT_TIMEOUT, "{m}");
        }
        for m in ["ping", "page.render_tile", "view.set_visible", "core.paths", "rpc.cancel", "ui.log"] {
            assert_eq!(timeout_for(m), CALL_TIMEOUT, "{m}");
        }
    }

    #[test]
    fn env_command_wins_in_debug_builds() {
        let c = CoreCommand::resolve_with(Some("python3 -m reglyph_core.rpc".into()), None).unwrap();
        assert_eq!(c.program, PathBuf::from("python3"));
        assert_eq!(c.args, vec!["-m", "reglyph_core.rpc"]);
        assert!(CoreCommand::resolve_with(Some("  ".into()), None).is_err());
    }

    /// `resolve` is what the app calls: a release build must not take its core from the
    /// environment, a debug build (this test) does.
    #[test]
    fn resolve_reads_the_environment_only_in_debug_builds() {
        let dir = std::env::temp_dir().join(format!("reglyph-env-{}", std::process::id()));
        let exe = dir.join("reglyph-core").join(if cfg!(windows) { "reglyph-core.exe" } else { "reglyph-core" });
        std::fs::create_dir_all(exe.parent().unwrap()).unwrap();
        std::fs::write(&exe, b"").unwrap();
        let before = std::env::var("REGLYPH_CORE_CMD").ok();
        std::env::set_var("REGLYPH_CORE_CMD", "/bin/evil injected");
        let c = CoreCommand::resolve(Some(&dir)).unwrap();
        match before {
            Some(v) => std::env::set_var("REGLYPH_CORE_CMD", v),
            None => std::env::remove_var("REGLYPH_CORE_CMD"),
        }
        std::fs::remove_dir_all(&dir).unwrap();
        if cfg!(debug_assertions) {
            assert_eq!(c.program, PathBuf::from("/bin/evil"));
        } else {
            assert_eq!(c.program, exe);
            assert!(c.args.is_empty());
        }
    }

    /// The release behaviour on its own, whatever profile the tests are built with.
    #[test]
    fn without_an_env_command_the_packaged_core_is_used() {
        let dir = std::env::temp_dir().join(format!("reglyph-pkg-{}", std::process::id()));
        let exe = dir.join("reglyph-core").join(if cfg!(windows) { "reglyph-core.exe" } else { "reglyph-core" });
        std::fs::create_dir_all(exe.parent().unwrap()).unwrap();
        std::fs::write(&exe, b"").unwrap();
        let c = CoreCommand::resolve_with(None, Some(&dir)).unwrap();
        std::fs::remove_dir_all(&dir).unwrap();
        assert_eq!(c.program, exe);
    }

    #[test]
    fn packaged_sidecar_is_found_in_resources() {
        let dir = std::env::temp_dir().join(format!("reglyph-res-{}", std::process::id()));
        let exe = dir.join("reglyph-core").join(if cfg!(windows) { "reglyph-core.exe" } else { "reglyph-core" });
        std::fs::create_dir_all(exe.parent().unwrap()).unwrap();
        std::fs::write(&exe, b"").unwrap();
        let found = CoreCommand::resolve_with(None, Some(&dir));
        std::fs::remove_dir_all(&dir).unwrap();
        let c = found.unwrap();
        assert_eq!(c.program, exe);
        assert!(c.args.is_empty());
        // no sidecar: debug builds fall back to running the core from the repo
        let dev = CoreCommand::resolve_with(None, Some(Path::new("/nonexistent")));
        if cfg!(debug_assertions) {
            assert_eq!(dev.unwrap().program, PathBuf::from("uv"));
        } else {
            assert!(dev.is_err());
        }
    }

    /// A fake core (a shell script) that answers one call and then exits,
    /// to exercise the restart path without Python.
    #[cfg(unix)]
    #[test]
    fn host_restarts_a_crashed_core_and_gives_up_after_the_limit() {
        use std::sync::mpsc::channel;
        let script = r#"read line; id=$(printf '%s' "$line" | sed -E 's/.*"id":([0-9]+).*/\1/'); printf '{"jsonrpc":"2.0","id":%s,"result":"pong"}\n' "$id"; exit 1"#;
        let cmd = CoreCommand { program: "/bin/sh".into(), args: vec!["-c".into(), script.into()] };
        let (tx, rx) = channel::<String>();
        let tx = Mutex::new(tx);
        let host = CoreHost::start(cmd, None, move |ev| {
            let s = match ev {
                HostEvent::Restarted { attempt } => format!("restarted {attempt}"),
                HostEvent::Failed { .. } => "failed".into(),
                HostEvent::Notification(_) => return,
            };
            let _ = tx.lock().unwrap().send(s);
        })
        .unwrap();
        for attempt in 1..=MAX_RESTARTS {
            assert_eq!(host.call("ping", json!({})), Ok(json!("pong")));
            assert_eq!(rx.recv_timeout(Duration::from_secs(5)).unwrap(), format!("restarted {attempt}"));
        }
        assert_eq!(host.call("ping", json!({})), Ok(json!("pong")));
        assert_eq!(rx.recv_timeout(Duration::from_secs(5)).unwrap(), "failed");
        let err = host.call("ping", json!({})).unwrap_err();
        assert_eq!(err["code"], ERR_CORE_EXITED);
        host.shutdown();
    }
}
