import { useCallback, useEffect, useRef, useState } from "react";
import { call } from "../rpc/client";
import type { DocFontsResult, DocumentInfo } from "../rpc/protocol.gen";
import { t } from "../i18n";

interface Props {
  info: DocumentInfo;
  /** Bumps when edits change the file, so the list is read again. */
  revision: number;
  onGoTo: (page: number) => void;
  onClose: () => void;
}

/** The fonts the document uses and which of them this computer does not have.
 *  Nothing here goes online: a missing font is named so the person can look it
 *  up, and any stand-in is called a similar font, never the original. */
export function FontsPanel({ info, revision, onGoTo, onClose }: Props) {
  const [result, setResult] = useState<DocFontsResult | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [copied, setCopied] = useState("");

  // Only the newest request may fill the list: a slow answer for an earlier
  // request (or for the document that was open before) must not overwrite it.
  const latest = useRef(0);

  const load = useCallback(async (rescan: boolean) => {
    const mine = ++latest.current;
    setBusy(true);
    setError("");
    try {
      if (rescan) await call("fonts.rebuild", {});
      const res = await call("fonts.document", { doc_id: info.doc_id });
      if (mine === latest.current) setResult(res);
    } catch (e) {
      if (mine === latest.current) setError(e instanceof Error ? e.message : String(e));
    } finally {
      if (mine === latest.current) setBusy(false);
    }
  }, [info.doc_id]);

  // another document: drop the previous document's list at once
  useEffect(() => { setResult(null); setError(""); setCopied(""); }, [info.doc_id]);
  useEffect(() => { void load(false); }, [load, revision]);

  const copy = (name: string) => {
    void navigator.clipboard?.writeText(name).then(() => setCopied(name), () => undefined);
  };
  const missing = result?.fonts.filter((f) => f.status === "missing") ?? [];

  return (
    <aside className="history fonts-panel" aria-label={t("docFonts")}>
      <div className="history-head">
        <strong>{t("docFonts")}</strong>
        <span className="spacer" />
        <button onClick={() => void load(true)} disabled={busy}>{t("fontsRescan")}</button>
        <button className="link" onClick={onClose} aria-label={t("close")}>×</button>
      </div>
      {error && <p className="muted" role="alert">{t("error", { msg: error })}</p>}
      {result?.scanned && <p className="muted">{t("fontsImageNote")}</p>}
      {result && !result.scanned && (
        <p className={missing.length ? "notice" : "muted"} role="status">
          {missing.length ? t("fontsMissingCount", { n: missing.length }) : t("fontsAllHere")}
        </p>
      )}
      <ul className="font-list">
        {result?.fonts.map((f) => (
          <li key={`${f.name}_${f.kind}`} className={`font-${f.status}`}>
            <div className="font-name">
              <strong>{f.name}</strong>
              <span className={`badge${f.status === "missing" ? " warn" : ""}`}>{t(`fontStatus_${f.status}`)}</span>
            </div>
            <div className="muted">
              {f.pages.slice(0, 6).map((p) => (
                <button key={p} className="link" onClick={() => onGoTo(p)}>{t("pageN", { n: p + 1 })}</button>
              ))}
              {f.pages.length > 6 && <span> …</span>}
            </div>
            {f.status === "missing" && (
              <>
                <p>{f.embedded ? t("fontMissingEmbedded") : t("fontMissingNotEmbedded")}</p>
                <p>{t("fontGet")} {f.free ? t("fontFree") : t("fontSourceUnknown")}</p>
                {f.stand_in && <p>{t("fontStandIn", { font: f.stand_in })}</p>}
                <button onClick={() => copy(f.name)}>{copied === f.name ? t("fontCopied") : t("fontCopyName")}</button>
              </>
            )}
            {f.status === "installed" && !f.embeddable && <p>{t("fontNotEmbeddable")}</p>}
          </li>
        ))}
      </ul>
    </aside>
  );
}
