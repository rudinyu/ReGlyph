import { useCallback, useEffect, useRef, useState } from "react";
import { open as openDialog } from "@tauri-apps/plugin-dialog";
import { getCurrentWebview } from "@tauri-apps/api/webview";
import { DocumentView, type DocumentViewHandle } from "./canvas/DocumentView";
import { stepZoom, type ZoomMode } from "./canvas/zoom";
import {
  core, ErrorCode, exitApp, launchConfig, onCoreFailed, onCoreRestarted, RpcError, type DocumentInfo,
} from "./rpc/client";
import { runBench } from "./bench";
import { t } from "./i18n";

const EXTENSIONS = ["pdf", "png", "jpg", "jpeg", "tif", "tiff", "webp", "bmp"];
const isMac = navigator.userAgent.includes("Mac");
const MOD = isMac ? "⌘" : "Ctrl+";

type Banner = { kind: "info" | "error"; text: string } | null;
type Opening = { name: string; pct: number | null; abort: AbortController } | null;

const baseName = (p: string) => p.split(/[\\/]/).pop() || p;

function describe(e: unknown, name: string): string {
  if (e instanceof RpcError) {
    if (e.code === ErrorCode.NOT_FOUND) return t("errNotFound", { name });
    if (e.code === ErrorCode.UNSUPPORTED) return t("errUnsupported", { name });
    if (e.code === ErrorCode.NEEDS_PASSWORD) return t("errPassword", { name });
    return t("error", { msg: e.message });
  }
  return t("error", { msg: String(e) });
}

export function App() {
  const [info, setInfo] = useState<DocumentInfo | null>(null);
  const [path, setPath] = useState<string | null>(null);
  const [opening, setOpening] = useState<Opening>(null);
  const [banner, setBanner] = useState<Banner>(null);
  const [mode, setMode] = useState<ZoomMode>({ kind: "fit-width" });
  const [zoom, setZoom] = useState(1);
  const [page, setPage] = useState(0);
  const [pageInput, setPageInput] = useState("1");
  const [epoch, setEpoch] = useState(0);
  const [dragging, setDragging] = useState(false);
  const [benchOut, setBenchOut] = useState<string | null>(null);
  const view = useRef<DocumentViewHandle>(null);
  const current = useRef<{ info: DocumentInfo | null; path: string | null }>({ info: null, path: null });
  current.current = { info, path };

  const openPath = useCallback(async (p: string, quiet = false) => {
    const name = baseName(p);
    const abort = new AbortController();
    setOpening((prev) => { prev?.abort.abort(); return { name, pct: null, abort }; });
    try {
      const d = await core.open(p, {
        signal: abort.signal,
        onProgress: (pr) => setOpening((o) => (o && o.abort === abort
          ? { ...o, pct: Math.round((100 * pr.done) / Math.max(1, pr.total)) } : o)),
      });
      const prev = current.current.info;
      if (prev && prev.doc_id !== d.doc_id) void core.close(prev.doc_id).catch(() => undefined);
      setInfo(d);
      setPath(p);
      if (!quiet) { setBanner(null); setPage(0); setPageInput("1"); setMode({ kind: "fit-width" }); }
    } catch (e) {
      if (!(e instanceof RpcError && e.code === ErrorCode.CANCELLED)) setBanner({ kind: "error", text: describe(e, name) });
    } finally {
      setOpening((o) => (o && o.abort === abort ? null : o));
    }
  }, []);

  const pickFile = useCallback(async () => {
    const p = await openDialog({ title: t("openTitle"), multiple: false, directory: false,
                                 filters: [{ name: t("fileFilter"), extensions: EXTENSIONS }] });
    if (typeof p === "string") void openPath(p);
  }, [openPath]);

  // Launch options (also used by the scroll benchmark).
  useEffect(() => {
    launchConfig().then((cfg) => {
      setBenchOut(cfg.bench_out);
      if (cfg.open) void openPath(cfg.open);
    });
  }, [openPath]);

  // Core supervision: reopen the document after a restart and re-request tiles.
  useEffect(() => {
    const subs = [
      onCoreRestarted(() => {
        setBanner({ kind: "info", text: t("coreRestarted") });
        const p = current.current.path;
        if (p) void openPath(p, true).then(() => setEpoch((n) => n + 1));
      }),
      onCoreFailed((reason) => setBanner({ kind: "error", text: t("coreFailed", { reason }) })),
    ];
    return () => { subs.forEach((s) => void s.then((u) => u())); };
  }, [openPath]);

  // Drag and drop a file onto the window.
  useEffect(() => {
    const sub = getCurrentWebview().onDragDropEvent((ev) => {
      const p = ev.payload;
      if (p.type === "over" || p.type === "enter") setDragging(true);
      else if (p.type === "leave") setDragging(false);
      else if (p.type === "drop") {
        setDragging(false);
        const file = p.paths.find((f) => EXTENSIONS.includes(f.split(".").pop()?.toLowerCase() ?? ""));
        if (file) void openPath(file);
        else if (p.paths[0]) setBanner({ kind: "error", text: t("errUnsupported", { name: baseName(p.paths[0]) }) });
      }
    });
    return () => { void sub.then((u) => u()); };
  }, [openPath]);

  const zoomBy = useCallback((dir: 1 | -1) => setMode({ kind: "fixed", zoom: stepZoom(zoom, dir) }), [zoom]);

  // Keyboard shortcuts.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const mod = isMac ? e.metaKey : e.ctrlKey;
      if (!mod) return;
      const k = e.key.toLowerCase();
      if (k === "o") { e.preventDefault(); void pickFile(); }
      else if (k === "=" || k === "+") { e.preventDefault(); zoomBy(1); }
      else if (k === "-") { e.preventDefault(); zoomBy(-1); }
      else if (k === "0") { e.preventDefault(); setMode({ kind: "fit-width" }); }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [pickFile, zoomBy]);

  const onPageChange = useCallback((p: number) => { setPage(p); setPageInput(String(p + 1)); }, []);
  const goToPage = () => {
    const n = parseInt(pageInput, 10);
    if (info && Number.isFinite(n)) view.current?.scrollToPage(n - 1);
    else setPageInput(String(page + 1));
  };

  // Scroll benchmark (REGLYPH_BENCH_OUT): runs once, writes a report, exits.
  useEffect(() => {
    if (!info || !benchOut) return;
    (async () => {
      await new Promise((r) => setTimeout(r, 300)); // let DocumentView mount and measure
      try {
        const report = await runBench(view.current!, info.page_count, (m) => void core.log(m));
        await core.writeBenchReport(benchOut, report as unknown as Record<string, unknown>);
      } catch (e) {
        await core.log(`bench failed: ${(e as Error).stack ?? e}`, "error");
      }
      await exitApp();
    })();
  }, [info, benchOut]);

  return (
    <div className="app">
      <div className="toolbar" role="toolbar">
        <button onClick={pickFile} title={`${t("open")} (${MOD}O)`}>{t("open")}</button>
        <span className="sep" />
        <button onClick={() => zoomBy(-1)} disabled={!info} title={`${t("zoomOut")} (${MOD}-)`} aria-label={t("zoomOut")}>−</button>
        <span className="zoom">{info ? `${Math.round(zoom * 100)}%` : ""}</span>
        <button onClick={() => zoomBy(1)} disabled={!info} title={`${t("zoomIn")} (${MOD}+)`} aria-label={t("zoomIn")}>+</button>
        <button onClick={() => setMode({ kind: "fit-width" })} disabled={!info} aria-pressed={mode.kind === "fit-width"}
          title={`${t("fitWidth")} (${MOD}0)`}>{t("fitWidth")}</button>
        {info && (
          <span className="pager">
            {t("page")}
            <input value={pageInput} inputMode="numeric" aria-label={t("page")}
              onChange={(e) => setPageInput(e.target.value)} onBlur={goToPage}
              onKeyDown={(e) => e.key === "Enter" && goToPage()} />
            {t("pageOf", { total: info.page_count })}
          </span>
        )}
        <span className="status">
          {opening
            ? <>{opening.pct === null ? t("loading", { name: opening.name }) : t("hashing", { name: opening.name, pct: opening.pct })}
                <button className="link" onClick={() => opening.abort.abort()}>{t("cancel")}</button></>
            : info ? `${info.name} · ${t("pages", { n: info.page_count })}` : ""}
        </span>
      </div>
      {banner && (
        <div className={`banner ${banner.kind}`} role={banner.kind === "error" ? "alert" : "status"}>
          <span>{banner.text}</span>
          <button className="link" onClick={() => setBanner(null)}>{t("dismiss")}</button>
        </div>
      )}
      {info?.is_signed && <div className="banner warn" role="status">{t("signedWarning")}</div>}
      {info
        ? <DocumentView key={info.doc_id} ref={view} info={info} mode={mode} epoch={epoch}
            onPageChange={onPageChange} onZoom={setZoom} />
        : <div className="empty">{t("emptyHint", { key: `${MOD}O` })}</div>}
      {dragging && <div className="drop-overlay">{t("dropHere")}</div>}
    </div>
  );
}
