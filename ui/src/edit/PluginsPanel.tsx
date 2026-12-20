import { open as openDialog, save as saveDialog } from "@tauri-apps/plugin-dialog";
import { useEffect, useRef, useState } from "react";
import { ask } from "../dialogs";
import { call, ErrorCode, RpcError } from "../rpc/client";
import type { CorrectionsInfo, GlyphsFindResult, GlyphsInfo, LexiconInfo, Plugin } from "../rpc/protocol.gen";
import { coreText, errorText, pluginText, t } from "../i18n";
import { PersonalFonts } from "../glyphtool/PersonalFonts";

export const PLUGIN_EXT = "rgplugin";
export const DOWNLOADS = "https://github.com/rudinyu/ReGlyph/releases";

interface Props {
  plugins: Plugin[];
  onChange: (plugins: Plugin[]) => void;
  onInstall: (path: string) => Promise<void>;
  onClose: () => void;
  onError: (m: string) => void;
}

/** Whether version a comes after version b (both like 1.2.3). */
export function newer(a: string, b: string): boolean {
  const x = a.split(".").map(Number), y = b.split(".").map(Number);
  for (let i = 0; i < Math.max(x.length, y.length); i++) if ((x[i] ?? 0) !== (y[i] ?? 0)) return (x[i] ?? 0) > (y[i] ?? 0);
  return false;
}

/** The optional parts of ReGlyph: how to get, install, use and remove them. */
export function PluginsPanel({ plugins, onChange, onInstall, onClose, onError }: Props) {
  const [busy, setBusy] = useState(false);
  const [copied, setCopied] = useState(false);
  useEffect(() => {
    call("plugins.list", {}).then((r) => onChange(r.plugins)).catch((e) => onError(errorText(e)));
  }, [onChange, onError]);
  const run = async (f: () => Promise<unknown>) => {
    setBusy(true);
    try { await f(); } catch (e) { onError(errorText(e)); } finally { setBusy(false); }
  };
  const install = () => run(async () => {
    const f = await openDialog({ title: t("pluginInstall"), multiple: false, filters: [{ name: t("pluginFile"), extensions: [PLUGIN_EXT] }] });
    if (typeof f === "string") await onInstall(f);
  });
  return (
    <aside className="history plugins" aria-label={t("plugins")}>
      <div className="history-head"><strong>{t("plugins")}</strong><span className="spacer" />
        <button onClick={onClose}>{t("close")}</button></div>
      {plugins.map((p) => (
        <section key={p.name} className="plugin">
          <strong>{t(p.name === "layout" ? "pluginLayout" : "pluginFormula")}</strong>{" "}
          {(p.version || p.latest) && <span className="muted">{t("pluginVersion", { version: p.version || p.latest })}</span>}{" "}
          <span className={`badge ${p.built_in || (p.installed && p.enabled && p.available) ? "ok" : "warn"}`}>
            {t(p.built_in ? "pluginBuiltIn" : !p.installed ? "pluginNotInstalled" : p.enabled ? "pluginOn" : "pluginOff")}</span>
          <p>{t(p.name === "layout" ? (p.built_in ? "pluginLayoutBuiltInHint" : "pluginLayoutHint") : "pluginFormulaHint")}</p>
          {p.built_in ? (
            p.license && <p className="muted">{p.license}</p>
          ) : !p.installed ? (
            <>
              <ol>
                <li>{t("pluginStep1", { file: p.file })}
                  <div className="row"><code>{DOWNLOADS}</code>
                    <button onClick={() => void navigator.clipboard.writeText(DOWNLOADS).then(() => setCopied(true))}>
                      {t(copied ? "copied" : "copy")}</button></div></li>
                <li>{t("pluginStep2")}
                  <div className="row"><button className="primary" disabled={busy} onClick={() => void install()}>{t("pluginInstall")}</button></div></li>
                <li>{t("pluginStep3")}</li>
              </ol>
            </>
          ) : (
            <>
              {p.version && p.latest && newer(p.latest, p.version) && <p className="warn">{t("pluginNewer", { latest: p.latest, file: p.file })}</p>}
              {p.reason && <p className="warn">{t("pluginBroken", { reason: coreText(p.reason) })}</p>}
              <div className="row">
                <label><input type="checkbox" checked={p.enabled} disabled={busy}
                  onChange={(e) => { const enabled = e.target.checked; void run(async () => onChange((await call("plugins.set_enabled", { name: p.name, enabled })).plugins)); }} />{" "}
                  {t("pluginUse")}</label>
                <span className="spacer" />
                <button disabled={busy} onClick={() => void install()}>{t("pluginUpdate")}</button>
                <button disabled={busy} onClick={() => void run(async () => onChange((await call("plugins.remove", { name: p.name })).plugins))}>
                  {t("pluginRemove")}</button>
              </div>
              {p.license && <p className="muted">{p.license}</p>}
            </>
          )}
          {p.ui && (
            <details open>
              <summary>{t("pluginHowTo")}</summary>
              <ol>{p.ui.usage.map((k) => <li key={k}>{pluginText(p.name, k)}</li>)}</ol>
              {p.ui.examples.length > 0 && <table>
                <tbody>{p.ui.examples.map(({ notation, text, result }) => (
                  <tr key={text}><td className="muted">{pluginText(p.name, notation)}</td>
                    <td><code>{text === "{words}" ? pluginText(p.name, "words") : text}</code>
                      {result && <div className="muted">{result}</div>}</td></tr>))}
                </tbody>
              </table>}
              {p.ui.after && <p>{pluginText(p.name, p.ui.after)}</p>}
            </details>
          )}
        </section>
      ))}
      <p className="muted">{t("pluginsNote")}</p>
      <WordList onError={onError} />
      <CorrectionRecord onError={onError} />
      <GlyphLibrary onError={onError} />
    </aside>
  );
}

/** The user's word list: a text file that fixes OCR misreadings (ocr/user_lexicon.py). */
function WordList({ onError }: { onError: (m: string) => void }) {
  const [info, setInfo] = useState<LexiconInfo | null>(null);
  const load = () => call("lexicon.info", {}).then(setInfo).catch((e) => onError(errorText(e)));
  useEffect(() => { void load(); }, []);  // eslint-disable-line react-hooks/exhaustive-deps
  const open = () => call("lexicon.open", {}).then(setInfo).catch((e) => onError(errorText(e)));
  return (
    <section className="plugin">
      <strong>{t("lexiconTitle")}</strong>{" "}
      {info && <span className={`badge ${info.words + info.pairs > 0 ? "ok" : "warn"}`}>
        {t("lexiconCount", { words: info.words, pairs: info.pairs })}</span>}
      <p>{t("lexiconHint")}</p>
      {info && <div className="row"><code>{info.path}</code></div>}
      {info?.error && <p className="warn">{info.error}</p>}
      {info && info.skipped.length > 0 && <p className="warn">{t("lexiconSkipped", { lines: info.skipped.slice(0, 5).join("、") })}</p>}
      <div className="row">
        <button className="primary" onClick={() => void open()}>{t("lexiconOpen")}</button>
        <button onClick={() => void load()}>{t("lexiconReload")}</button>
      </div>
    </section>
  );
}

const mb = (n: number) => (n / (1 << 20)).toFixed(n < 10 << 20 ? 1 : 0);

/** Corrected readings, and the record of corrected lines kept for testing and training (ocr/corrections.py). */
function CorrectionRecord({ onError }: { onError: (m: string) => void }) {
  const [info, setInfo] = useState<CorrectionsInfo | null>(null);
  const [note, setNote] = useState("");
  useEffect(() => { call("corrections.info", {}).then(setInfo).catch((e) => onError(errorText(e))); }, []);  // eslint-disable-line react-hooks/exhaustive-deps
  const toggle = (on: boolean) => call("corrections.set", { enabled: on }).then(setInfo).catch((e) => onError(errorText(e)));
  const clear = async () => {
    if (!info || !(await ask(t("recordClearAsk", { lines: info.lines, readings: info.readings }), { title: t("recordTitle"), kind: "warning" }))) return;
    call("corrections.clear", {}).then((i) => { setInfo(i); setNote(""); }).catch((e) => onError(errorText(e)));
  };
  const exportZip = async () => {
    const out = await saveDialog({ title: t("recordExport"), defaultPath: "reglyph-corrections.zip",
      filters: [{ name: "zip", extensions: ["zip"] }] });
    if (!out) return;
    call("corrections.export", { path: out }).then((r) => setNote(t("recordExported", { lines: r.lines })))
      .catch((e) => onError(errorText(e)));
  };
  return (
    <section className="plugin">
      <strong>{t("recordTitle")}</strong>{" "}
      {info && <span className={`badge ${info.enabled ? "ok" : "warn"}`}>{t(info.enabled ? "pluginOn" : "recordOff")}</span>}
      <p>{t("recordHint")}</p>
      {info && (
        <>
          <label className="row"><input type="checkbox" checked={info.enabled} onChange={(e) => void toggle(e.target.checked)} />
            {t("recordEnable")}</label>
          <p className="muted">{t("recordCount", { lines: info.lines, mb: mb(info.bytes), limit: mb(info.limit_bytes), readings: info.readings })}</p>
          <div className="row"><code>{info.folder}</code></div>
          <div className="row">
            <button disabled={info.lines === 0} onClick={() => void exportZip()}>{t("recordExport")}</button>
            <button disabled={info.lines === 0 && info.readings === 0} onClick={() => void clear()}>{t("recordClear")}</button>
            {note && <span className="muted">{note}</span>}
          </div>
        </>
      )}
    </section>
  );
}

/** Letters of the user's scanned pages, for characters a page lacks when its own letters are copied (render/glyph_library.py). */
function GlyphLibrary({ onError }: { onError: (m: string) => void }) {
  const [info, setInfo] = useState<GlyphsInfo | null>(null);
  const [note, setNote] = useState("");
  const load = () => call("glyphs.info", {}).then(setInfo).catch((e) => onError(errorText(e)));
  useEffect(() => { void load(); }, []);  // eslint-disable-line react-hooks/exhaustive-deps
  const toggle = (on: boolean) => call("glyphs.set", { enabled: on }).then(setInfo).catch((e) => onError(errorText(e)));
  const clear = async () => {
    if (!info || !(await ask(t("glyphsClearAsk", { samples: info.samples, groups: info.groups }), { title: t("glyphsTitle"), kind: "warning" }))) return;
    call("glyphs.clear", {}).then((i) => { setInfo(i); setNote(""); }).catch((e) => onError(errorText(e)));
  };
  const merge = async () => {
    const f = await openDialog({ title: t("glyphsMerge"), directory: true, multiple: false });
    if (typeof f !== "string") return;
    const before = info?.samples ?? 0;
    call("glyphs.merge", { folder: f }).then((i) => { setInfo(i); setNote(t("glyphsMerged", { n: i.samples - before })); })
      .catch((e) => onError(errorText(e)));
  };
  return (
    <section className="plugin">
      <strong>{t("glyphsTitle")}</strong>{" "}
      {info && <span className={`badge ${info.enabled ? "ok" : "warn"}`}>{t(info.enabled ? "pluginOn" : "recordOff")}</span>}
      <p>{t("glyphsHint")}</p>
      {info && (
        <>
          <label className="row"><input type="checkbox" checked={info.enabled} onChange={(e) => void toggle(e.target.checked)} />
            {t("glyphsEnable")}</label>
          <p className="muted">{t("glyphsCount", { groups: info.groups, chars: info.chars, samples: info.samples, pages: info.pages,
            mb: mb(info.bytes), limit: mb(info.limit_bytes) })}</p>
          <div className="row"><code>{info.folder}</code></div>
          <div className="row">
            <button onClick={() => void merge()}>{t("glyphsMerge")}</button>
            <button onClick={() => void load()}>{t("lexiconReload")}</button>
            <button disabled={info.samples === 0} onClick={() => void clear()}>{t("recordClear")}</button>
            {note && <span className="muted">{note}</span>}
          </div>
          <GlyphFolders info={info} onInfo={setInfo} onError={onError} />
          <PersonalFonts tool={false} reload={info.samples} onNote={(kind, text) => (kind === "error" ? onError(text) : setNote(text))} />
        </>
      )}
    </section>
  );
}

const baseName = (p: string) => p.split(/[\\/]/).filter(Boolean).pop() ?? p;
const SKIPS = ["native", "locked", "small", "unreadable"] as const;

/** Old documents read into the glyph library: the folders (kept in the library's
 * settings, which the batch tool reads too), the files found in them, and reading
 * them with progress and a stop. */
function GlyphFolders({ info, onInfo, onError }: { info: GlyphsInfo; onInfo: (i: GlyphsInfo) => void; onError: (m: string) => void }) {
  const [found, setFound] = useState<GlyphsFindResult | null>(null);
  const [busy, setBusy] = useState<{ stage: "find" | "scan"; done: number; total: number } | null>(null);
  const [note, setNote] = useState("");
  const abort = useRef<AbortController | null>(null);
  useEffect(() => () => abort.current?.abort(), []);
  const folders = info.folders;
  const save = (list: string[]) => {
    setFound(null); setNote("");
    return call("glyphs.set", { folders: list }).then(onInfo).catch((e) => onError(errorText(e)));
  };
  const add = async () => {
    const f = await openDialog({ title: t("glyphsFolderAdd"), directory: true, multiple: true });
    const picked = typeof f === "string" ? [f] : Array.isArray(f) ? f : [];
    if (picked.length) await save([...folders, ...picked.filter((p) => !folders.includes(p))]);
  };
  async function run<R>(stage: "find" | "scan", work: (o: { signal: AbortSignal; onProgress: (p: { done: number; total: number }) => void }) => Promise<R>): Promise<R | null> {
    const mine = new AbortController();
    abort.current = mine;
    setBusy({ stage, done: 0, total: 0 }); setNote("");
    try {
      return await work({ signal: mine.signal, onProgress: (p) => setBusy({ stage, done: p.done, total: p.total }) });
    } catch (e) {
      if (mine.signal.aborted || (e instanceof RpcError && e.code === ErrorCode.CANCELLED)) setNote(t("glyphsStopped"));
      else onError(errorText(e));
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
  const scan = async () => {
    const files = found?.files.filter((f) => f.new > 0).map((f) => f.path) ?? [];
    if (!files.length) return;
    const r = await run("scan", (o) => call("glyphs.scan", { files }, o));
    if (r) {
      onInfo(r.info);
      setNote(t("glyphsScanned", { pages: r.pages, kept: r.kept }) + (r.failed ? t("glyphsScanFailed", { n: r.failed }) : ""));
    } else void call("glyphs.info", {}).then(onInfo).catch(() => undefined);  // what was kept before the stop
    void call("glyphs.find", { folders }).then(setFound).catch(() => setFound(null));
  };
  const newPages = found?.files.reduce((n, f) => n + f.new, 0) ?? 0;
  const skipped = found ? SKIPS.filter((k) => found.skipped[k] > 0) : [];
  return (
    <div className="glyph-folders">
      <p><strong>{t("glyphsFolders")}</strong></p>
      <p className="muted">{t("glyphsFoldersHint")}</p>
      {folders.length > 0 && (
        <ul>
          {folders.map((f) => (
            <li key={f} className="row">
              <code title={f}>{f}</code>
              <button className="link" disabled={!!busy} onClick={() => void save(folders.filter((x) => x !== f))}>{t("glyphsFolderRemove")}</button>
            </li>
          ))}
        </ul>
      )}
      <div className="row">
        <button disabled={!!busy} onClick={() => void add()}>{t("glyphsFolderAdd")}</button>
        <button disabled={!!busy || folders.length === 0} onClick={() => void find()}>{t("glyphsFind")}</button>
        <button className="primary" disabled={!!busy || newPages === 0} onClick={() => void scan()}>
          {t("glyphsScan", { pages: newPages })}</button>
      </div>
      {busy && (
        <div className="row" role="status">
          <progress max={busy.total || 1} value={busy.total ? busy.done : 0} />
          <span className="muted">{busy.total
            ? t(busy.stage === "find" ? "glyphsFinding" : "glyphsReading",
              { n: busy.stage === "find" ? busy.done : Math.min(busy.done + 1, busy.total), total: busy.total })
            : t("glyphsStarting")}</span>
          <button className="link" onClick={() => abort.current?.abort()}>{t("glyphsStop")}</button>
        </div>
      )}
      {found && !busy && (
        <>
          <p className="muted">{t("glyphsFound", { files: found.files.length, pages: newPages })}
            {skipped.length > 0 && t("glyphsSkipped", { list: skipped.map((k) => t(`glyphsSkip_${k}`, { n: found.skipped[k] })).join(t("glyphsListSep")) })}</p>
          {found.files.length > 0 && (
            <details>
              <summary>{t("glyphsFiles", { n: found.files.length })}</summary>
              <table><tbody>
                {found.files.map((f) => (
                  <tr key={f.path} title={f.path}>
                    <td>{baseName(f.path)}</td>
                    <td className="muted">{f.new ? t("glyphsFileNew", { n: f.new, pages: f.pages }) : t("glyphsFileDone")}</td>
                  </tr>
                ))}
              </tbody></table>
            </details>
          )}
        </>
      )}
      {note && <p className="muted">{note}</p>}
      {!info.enabled && info.samples > 0 && <p className="muted">{t("glyphsOffNote")}</p>}
    </div>
  );
}

