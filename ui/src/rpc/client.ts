import { invoke } from "@tauri-apps/api/core";

// Hand-written for the spike; architecture plan section 10 generates these
// from the core's JSON Schema.
export interface PageSize { w: number; h: number }
export interface DocumentInfo { doc_id: string; page_count: number; pages: PageSize[]; is_signed: boolean }
export interface LaunchConfig { open: string | null; bench_out: string | null }

export class RpcError extends Error {
  constructor(public code: number, message: string) { super(message); }
}

export async function rpc<T>(method: string, params: Record<string, unknown> = {}): Promise<T> {
  try {
    return await invoke<T>("rpc", { method, params });
  } catch (e) {
    const err = e as { code?: number; message?: string };
    throw new RpcError(err.code ?? -1, err.message ?? String(e));
  }
}

export const core = {
  open: (path: string) => rpc<DocumentInfo>("session.open", { path }),
  setVisible: (doc_id: string, first: number, last: number) =>
    rpc<{ ok: boolean }>("view.set_visible", { doc_id, first, last }),
  stats: () => rpc<Record<string, number>>("core.stats"),
  writeBenchReport: (path: string, report: unknown) => rpc("bench.write_report", { path, report }),
};

export const launchConfig = () => invoke<LaunchConfig>("launch_config");
export const exitApp = () => invoke<void>("exit_app");
