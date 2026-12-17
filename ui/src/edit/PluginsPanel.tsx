import { useEffect, useState } from "react";
import { call } from "../rpc/client";
import type { Plugin } from "../rpc/protocol.gen";
import { coreText, errorText, t } from "../i18n";

interface Props { onChange: (plugins: Plugin[]) => void; onClose: () => void; onError: (m: string) => void }

/** The optional parts that come with ReGlyph, each to be turned on or off. */
export function PluginsPanel({ onChange, onClose, onError }: Props) {
  const [plugins, setPlugins] = useState<Plugin[] | null>(null);
  useEffect(() => {
    call("plugins.list", {}).then((r) => setPlugins(r.plugins)).catch((e) => onError(errorText(e)));
  }, [onError]);
  const toggle = (name: string, enabled: boolean) =>
    call("plugins.set_enabled", { name, enabled }).then((r) => { setPlugins(r.plugins); onChange(r.plugins); })
      .catch((e) => onError(errorText(e)));
  return (
    <aside className="history" aria-label={t("plugins")}>
      <div className="history-head"><strong>{t("plugins")}</strong><span className="spacer" />
        <button onClick={onClose}>{t("close")}</button></div>
      {plugins?.map((p) => (
        <div key={p.name} className="plugin">
          <label><input type="checkbox" checked={p.enabled} onChange={(e) => void toggle(p.name, e.target.checked)} />{" "}
            <strong>{p.name === "formula" ? t("pluginFormula") : p.name}</strong></label>
          {p.name === "formula" && <p className="muted">{t("pluginFormulaHint")}</p>}
          {p.version && <p className="muted">{p.version} · {p.license}</p>}
          {p.reason && <p className="warn">{t("pluginBroken", { reason: coreText(p.reason) })}</p>}
        </div>
      ))}
      <p className="muted">{t("pluginsNote")}</p>
    </aside>
  );
}
