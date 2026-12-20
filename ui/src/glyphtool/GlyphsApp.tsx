// The glyph library tool's window (tauri.glyphs.conf.json, ui/glyphs.html): the same
// core as ReGlyph, laid out as a tool of its own: what the library holds, the folders
// to read, the files found in them, collecting with progress, and the library itself.
import { open as openDialog } from "@tauri-apps/plugin-dialog";
import { useEffect, useRef, useState } from "react";
import { ask } from "../dialogs";
import { call, ErrorCode, onCoreFailed, onCoreRestarted, RpcError, setMenuLocale } from "../rpc/client";
import type { GlyphsFindResult, GlyphsInfo } from "../rpc/protocol.gen";
import { coreText, errorText, getLocale, LANGUAGES, setLanguage, t, useLanguage, type Language } from "../i18n";
import { PersonalFonts } from "./PersonalFonts";
import "./glyphs.css";

const SKIPS = ["native", "locked", "small", "unreadable"] as const;
const mb = (b: number) => { const v = b / (1 << 20); return v >= 10 && Number.isInteger(Math.round(v * 10) / 10) ? String(Math.round(v)) : v.toFixed(1); };
const parts = (path: string) => {
  const p = path.replace(/[\\/]+$/, "");
  const i = Math.max(p.lastIndexOf("/"), p.lastIndexOf("\\"));
  return i < 0 ? { name: p, dir: "" } : { name: p.slice(i + 1), dir: p.slice(0, i) };
};

type Busy = { stage: "find" | "scan"; done: number; total: number; started: number };

function FolderIcon() {
  return (
    <svg className="gt-icon" viewBox="0 0 20 20" aria-hidden="true">
      <path d="M2.5 5.5a1.5 1.5 0 0 1 1.5-1.5h3.6l1.6 1.8h6.8a1.5 1.5 0 0 1 1.5 1.5v7.7a1.5 1.5 0 0 1-1.5 1.5H4a1.5 1.5 0 0 1-1.5-1.5z" />
    </svg>
  );
}

function Stat({ label, value, sub }: { label: string; value: string | number; sub?: string }) {
  return (
    <div className="gt-stat">
      <div className="gt-stat-value">{value}</div>
      <div className="gt-stat-label">{label}</div>
      {sub && <div className="gt-stat-sub">{sub}</div>}
    </div>
  );
}

function remaining(b: Busy): string {
  if (b.stage !== "scan" || b.done < 1 || b.total <= b.done) return "";
  const per = (Date.now() - b.started) / b.done;
  const min = Math.round((per * (b.total - b.done)) / 60000);
  return min < 1 ? t("gtLessThanMinute") : t("gtMinutesLeft", { n: min });
}

export function GlyphsApp() {
  const language = useLanguage();
  const [info, setInfo] = useState<GlyphsInfo | null>(null);
  const [found, setFound] = useState<GlyphsFindResult | null>(null);
  const [busy, setBusy] = useState<Busy | null>(null);
  const [note, setNote] = useState<{ kind: "ok" | "info" | "error"; text: string } | null>(null);
  const abort = useRef<AbortController | null>(null);
  const [, tick] = useState(0);

  useEffect(() => {
    document.title = t("glyphsToolTitle");
    void setMenuLocale(getLocale()).catch(() => undefined);
  }, [language]);
  useEffect(() => {
    void call("glyphs.info", {}).then(setInfo).catch((e) => setNote({ kind: "error", text: errorText(e) }));
    const subs = [
      onCoreRestarted(() => setNote({ kind: "info", text: t("coreRestarted") })),
      onCoreFailed((reason) => setNote({ kind: "error", text: t("glyphsToolCoreFailed", { reason: coreText(reason) }) })),
    ];
    return () => { abort.current?.abort(); subs.forEach((s) => void s.then((off) => off())); };
  }, []);
  useEffect(() => {  // the time left moves on between progress reports
    if (!busy) return;
    const id = window.setInterval(() => tick((n) => n + 1), 5000);
    return () => window.clearInterval(id);
  }, [busy]);

  const fail = (e: unknown) => setNote({ kind: "error", text: errorText(e) });
  const folders = info?.folders ?? [];
  const saveFolders = (list: string[]) => {
    setFound(null); setNote(null);
    return call("glyphs.set", { folders: list }).then(setInfo).catch(fail);
  };
  const addFolders = async () => {
    const f = await openDialog({ title: t("gtAddFolder"), directory: true, multiple: true });
    const picked = typeof f === "string" ? [f] : Array.isArray(f) ? f : [];
    if (picked.length) await saveFolders([...folders, ...picked.filter((p) => !folders.includes(p))]);
  };
  async function run<R>(stage: Busy["stage"], work: (o: { signal: AbortSignal; onProgress: (p: { done: number; total: number }) => void }) => Promise<R>): Promise<R | null> {
    const mine = new AbortController();
    abort.current = mine;
    const started = Date.now();
    setBusy({ stage, done: 0, total: 0, started }); setNote(null);
    try {
      return await work({ signal: mine.signal, onProgress: (p) => setBusy({ stage, done: p.done, total: p.total, started }) });
    } catch (e) {
      if (mine.signal.aborted || (e instanceof RpcError && e.code === ErrorCode.CANCELLED)) setNote({ kind: "info", text: t("glyphsStopped") });
      else fail(e);
      return null;
    } finally {
      if (abort.current === mine) abort.current = null;
      setBusy(null);
    }
  }
  const find = async () => {
    const r = await run("find", (o) => call("glyphs.find", { folders }, o));
    if (r) setFound(r);
  };
  const collect = async () => {
    const files = found?.files.filter((f) => f.new > 0).map((f) => f.path) ?? [];
    if (!files.length) return;
    const r = await run("scan", (o) => call("glyphs.scan", { files }, o));
    if (r) {
      setInfo(r.info);
      setNote({ kind: "ok", text: t("glyphsScanned", { pages: r.pages, kept: r.kept }) + (r.failed ? t("glyphsScanFailed", { n: r.failed }) : "") });
    } else void call("glyphs.info", {}).then(setInfo).catch(() => undefined);
    void call("glyphs.find", { folders }).then(setFound).catch(() => setFound(null));
  };
  const toggle = (on: boolean) => call("glyphs.set", { enabled: on }).then(setInfo).catch(fail);
  const merge = async () => {
    const f = await openDialog({ title: t("glyphsMerge"), directory: true, multiple: false });
    if (typeof f !== "string") return;
    const before = info?.samples ?? 0;
    call("glyphs.merge", { folder: f }).then((i) => { setInfo(i); setNote({ kind: "ok", text: t("glyphsMerged", { n: i.samples - before }) }); }).catch(fail);
  };
  const clear = async () => {
    if (!info || !(await ask(t("glyphsClearAsk", { samples: info.samples, groups: info.groups }), { title: t("glyphsToolTitle"), kind: "warning" }))) return;
    call("glyphs.clear", {}).then((i) => { setInfo(i); setFound(null); setNote(null); }).catch(fail);
  };

  const newPages = found?.files.reduce((n, f) => n + f.new, 0) ?? 0;
  const skippedTotal = found ? SKIPS.reduce((n, k) => n + found.skipped[k], 0) : 0;
  const pct = busy && busy.total ? Math.round((busy.done / busy.total) * 100) : 0;
  const used = info ? Math.min(100, (info.bytes / Math.max(1, info.limit_bytes)) * 100) : 0;

  return (
    <div className="gt">
      <header className="gt-top">
        <div className="gt-brand">
          <div className="gt-logo" aria-hidden="true">字</div>
          <div>
            <h1>{t("glyphsToolTitle")}</h1>
            <p>{t("gtSubtitle")}</p>
          </div>
        </div>
        <select className="gt-lang" value={language} aria-label={t("language")} title={t("language")}
          onChange={(e) => setLanguage(e.target.value as Language)}>
          <option value="auto">{t("languageAuto")}</option>
          {LANGUAGES.map((l) => <option key={l.value} value={l.value} lang={l.value}>{l.name}</option>)}
        </select>
      </header>

      <main className="gt-main">
        <section className="gt-stats" aria-label={t("gtLibrary")}>
          <Stat label={t("gtStatStyles")} value={info?.groups ?? "–"} />
          <Stat label={t("gtStatChars")} value={info?.chars ?? "–"} />
          <Stat label={t("gtStatGlyphs")} value={info?.samples ?? "–"} />
          <Stat label={t("gtStatPages")} value={info?.pages ?? "–"} />
          <div className="gt-stat">
            <div className="gt-stat-value">{info ? mb(info.bytes) : "–"}<span className="gt-unit"> / {info ? mb(info.limit_bytes) : "–"} MB</span></div>
            <div className="gt-stat-label">{t("gtStatSize")}</div>
            <div className="gt-meter"><div style={{ width: `${used}%` }} /></div>
          </div>
        </section>

        {note && <div className={`gt-note ${note.kind}`} role="status">{note.text}</div>}

        <section className="gt-card">
          <div className="gt-card-head">
            <div>
              <h2>{t("gtSources")}</h2>
              <p>{t("gtSourcesHint")}</p>
            </div>
            <button className="gt-btn" disabled={!!busy} onClick={() => void addFolders()}>{t("gtAddFolder")}</button>
          </div>
          {folders.length === 0 ? (
            <button className="gt-empty" disabled={!!busy} onClick={() => void addFolders()}>
              <FolderIcon />
              <span>{t("gtSourcesEmpty")}</span>
            </button>
          ) : (
            <ul className="gt-folders">
              {folders.map((f) => {
                const p = parts(f);
                return (
                  <li key={f}>
                    <FolderIcon />
                    <div className="gt-folder-text" title={f}>
                      <span className="gt-folder-name">{p.name}</span>
                      <span className="gt-folder-path"><bdi>{p.dir}</bdi></span>
                    </div>
                    <button className="gt-icon-btn" disabled={!!busy} aria-label={t("gtRemove", { name: p.name })} title={t("gtRemove", { name: p.name })}
                      onClick={() => void saveFolders(folders.filter((x) => x !== f))}>×</button>
                  </li>
                );
              })}
            </ul>
          )}
          <div className="gt-actions">
            <button className="gt-btn" disabled={!!busy || folders.length === 0} onClick={() => void find()}>{t("gtFind")}</button>
            <button className="gt-btn primary" disabled={!!busy || newPages === 0} onClick={() => void collect()}>
              {newPages ? t("glyphsScan", { pages: newPages }) : t("gtCollect")}</button>
          </div>

          {busy && (
            <div className="gt-progress" role="status">
              <div className="gt-progress-row">
                <strong>{busy.total
                  ? t(busy.stage === "find" ? "glyphsFinding" : "glyphsReading",
                    { n: busy.stage === "find" ? busy.done : Math.min(busy.done + 1, busy.total), total: busy.total })
                  : t("glyphsStarting")}</strong>
                <span className="gt-muted">{busy.total ? `${pct}%` : ""}{remaining(busy) && ` · ${remaining(busy)}`}</span>
                <button className="gt-btn small" onClick={() => abort.current?.abort()}>{t("glyphsStop")}</button>
              </div>
              <div className={`gt-bar${busy.total ? "" : " indeterminate"}`}><div style={{ width: `${busy.total ? pct : 30}%` }} /></div>
              {busy.stage === "scan" && <p className="gt-muted">{t("gtCloseStops")}</p>}
            </div>
          )}

          {found && !busy && (
            <div className="gt-results">
              <div className="gt-chips">
                <span className="gt-chip"><b>{found.files.length}</b> {t("gtFilesWithScans", { n: found.files.length })}</span>
                <span className={`gt-chip${newPages ? " accent" : ""}`}><b>{newPages}</b> {t("gtNewPages", { n: newPages })}</span>
                {skippedTotal > 0 && (
                  <span className="gt-chip" title={SKIPS.filter((k) => found.skipped[k] > 0).map((k) => t(`glyphsSkip_${k}`, { n: found.skipped[k] })).join(t("glyphsListSep"))}>
                    <b>{skippedTotal}</b> {t("gtSkipped", { n: skippedTotal })}</span>
                )}
              </div>
              {skippedTotal > 0 && (
                <p className="gt-muted">{t("glyphsSkipped", { list: SKIPS.filter((k) => found.skipped[k] > 0).map((k) => t(`glyphsSkip_${k}`, { n: found.skipped[k] })).join(t("glyphsListSep")) }).trim()}</p>
              )}
              {found.files.length === 0 ? <p className="gt-muted">{t("gtNoFiles")}</p> : (
                <div className="gt-table-wrap">
                  <table className="gt-table">
                    <thead><tr><th>{t("gtColFile")}</th><th>{t("gtColFolder")}</th><th className="num">{t("gtColPages")}</th><th>{t("gtColState")}</th></tr></thead>
                    <tbody>
                      {found.files.map((f) => {
                        const p = parts(f.path);
                        return (
                          <tr key={f.path} title={f.path}>
                            <td className="gt-file">{p.name}</td>
                            <td className="gt-muted gt-dir"><bdi>{p.dir}</bdi></td>
                            <td className="num">{f.pages}</td>
                            <td>{f.new
                              ? <span className="gt-badge new">{t("gtStateNew", { n: f.new })}</span>
                              : <span className="gt-badge">{t("gtStateDone")}</span>}</td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
              )}
            </div>
          )}
        </section>

        <section className="gt-card">
          <div className="gt-card-head">
            <div>
              <h2>{t("gtLibrary")}</h2>
              <p>{t("gtLibraryHint")}</p>
            </div>
          </div>
          {info && (
            <>
              <label className="gt-switch-row">
                <span className="gt-switch">
                  <input type="checkbox" role="switch" checked={info.enabled} onChange={(e) => void toggle(e.target.checked)} />
                  <span aria-hidden="true" />
                </span>
                <span>
                  <span className="gt-switch-label">{t("gtUse")}</span>
                  <span className="gt-muted gt-block">{t("gtUseHint")}</span>
                </span>
              </label>
              <div className="gt-field">
                <span className="gt-field-label">{t("gtLocation")}</span>
                <code className="gt-path">{info.folder}</code>
              </div>
              <div className="gt-actions start">
                <button className="gt-btn" disabled={!!busy} onClick={() => void merge()}>{t("glyphsMerge")}</button>
                <button className="gt-btn danger" disabled={!!busy || info.samples === 0} onClick={() => void clear()}>{t("gtDeleteAll")}</button>
              </div>
              <p className="gt-muted">{t("glyphsToolMove")}</p>
            </>
          )}
        </section>

        <PersonalFonts tool reload={info?.samples} disabled={!!busy} onNote={(kind, text) => setNote({ kind, text })} />
      </main>

      <footer className="gt-foot">{t("gtPrivacy")}</footer>
    </div>
  );
}
