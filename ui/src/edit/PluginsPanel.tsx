import { open as openDialog } from "@tauri-apps/plugin-dialog";
import { useEffect, useState } from "react";
import { call } from "../rpc/client";
import type { Plugin } from "../rpc/protocol.gen";
import { coreText, errorText, pluginText, t } from "../i18n";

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
    </aside>
  );
}
