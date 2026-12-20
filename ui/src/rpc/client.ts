import { invoke } from "@tauri-apps/api/core";
import { listen, type UnlistenFn } from "@tauri-apps/api/event";
import { ErrorCode, type Methods, type Notifications, type Progress } from "./protocol.gen";

// Types come from protocol.gen.ts, generated from the core's Pydantic models
// (architecture plan section 10). Do not declare RPC shapes by hand here.
export type { DocumentInfo, PageSize, CoreStats } from "./protocol.gen";
export { ErrorCode };

/** Error codes added by the shell (src-tauri/src/core_client.rs). */
export const ShellError = { CORE_EXITED: -32099, CORE_TIMEOUT: -32098 } as const;

export interface LaunchConfig {
  open: string | null;
  bench_out: string | null;
  log_dir: string | null;
  locale: string | null;
}

export class RpcError extends Error {
  constructor(public code: number, message: string, public data?: unknown) { super(message); }
}

export interface CallOptions {
  /** Progress notifications for this request. */
  onProgress?: (p: Progress) => void;
  /** Abort: sends rpc.cancel; the call then rejects with ErrorCode.CANCELLED. */
  signal?: AbortSignal;
}

let tagSeq = 0;

export async function call<M extends keyof Methods>(
  method: M,
  params: Methods[M]["params"],
  opts: CallOptions = {},
): Promise<Methods[M]["result"]> {
  const tag = opts.onProgress || opts.signal ? `t${++tagSeq}` : undefined;
  let unlisten: UnlistenFn | undefined;
  const onAbort = () => { if (tag) void invoke("rpc_cancel", { tag }); };
  try {
    if (tag && opts.onProgress) {
      const cb = opts.onProgress;
      unlisten = await onNotification("rpc.progress", (p) => { if ((p as Progress & { tag?: string }).tag === tag) cb(p); });
    }
    opts.signal?.addEventListener("abort", onAbort, { once: true });
    return await invoke<Methods[M]["result"]>("rpc", { method, params, tag });
  } catch (e) {
    const err = e as { code?: number; message?: string; data?: unknown };
    throw new RpcError(err.code ?? -1, err.message ?? String(e), err.data);
  } finally {
    opts.signal?.removeEventListener("abort", onAbort);
    unlisten?.();
  }
}

export function onNotification<N extends keyof Notifications>(
  name: N,
  cb: (params: Notifications[N]) => void,
): Promise<UnlistenFn> {
  return listen<{ method: string; params: Notifications[N] }>("core://notification", (ev) => {
    if (ev.payload.method === name) cb(ev.payload.params);
  });
}

export const onCoreRestarted = (cb: (attempt: number) => void) =>
  listen<{ attempt: number }>("core://restarted", (ev) => cb(ev.payload.attempt));
export const onCoreFailed = (cb: (reason: string) => void) =>
  listen<{ reason: string }>("core://failed", (ev) => cb(ev.payload.reason));

export const core = {
  open: (path: string, opts?: CallOptions, password?: string) =>
    call("session.open", password === undefined ? { path } : { path, password }, opts),
  close: (doc_id: string) => call("session.close", { doc_id }),
  setVisible: (doc_id: string, first: number, last: number) => call("view.set_visible", { doc_id, first, last }),
  stats: () => call("core.stats", {}),
  log: (message: string, level: "debug" | "info" | "warn" | "error" = "info") => call("ui.log", { message, level }),
  writeBenchReport: (path: string, report: Record<string, unknown>) => call("bench.write_report", { path, report }),
};

export const launchConfig = () => invoke<LaunchConfig>("launch_config");
export const exitApp = () => invoke<void>("exit_app");
export const setUnsaved = (unsaved: boolean) => invoke<void>("set_unsaved", { unsaved });

/** Files the OS asked us to open before the UI was listening (later ones arrive as `app://open-file`). */
export const takeOpenRequests = () => invoke<string[]>("take_open_requests");
export const setMenuLocale = (locale: string) => invoke<void>("set_menu_locale", { locale });

export interface UpdateStatus { configured: boolean; auto: boolean; auto_due: boolean; current_version: string }
export interface UpdateCheck { configured: boolean; available: boolean; version?: string; notes?: string | null }
export const updates = {
  status: () => invoke<UpdateStatus>("update_status"),
  setAuto: (enabled: boolean) => invoke<void>("set_auto_update", { enabled }),
  check: () => invoke<UpdateCheck>("check_update"),
  install: () => invoke<void>("install_update"),
};
