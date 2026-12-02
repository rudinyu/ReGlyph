import { useEffect, useState } from "react";
import { call, ErrorCode, RpcError, type DocumentInfo } from "../rpc/client";
import type { FontMatchResult, OcrLine, RenderFitResult } from "../rpc/protocol.gen";
import { previewUrl } from "../canvas/tiles";
import { t } from "../i18n";
import { userRectToCss } from "./geometry";

interface Props {
  info: DocumentInfo;
  page: number;
  line: OcrLine;
  script: string;
  zoom: number;
  onClose: () => void;
}

function quadRect(q: number[][]): number[] {
  const xs = q.map((p) => p[0]), ys = q.map((p) => p[1]);
  return [Math.min(...xs), Math.min(...ys), Math.max(...xs), Math.max(...ys)];
}

/**
 * Recognised text of one line (plan section 5). Characters the model is not
 * sure about, or that belong to the other Chinese script, are marked and
 * their candidates listed; nothing is replaced automatically.
 */
export function OcrPopover({ info, page, line, script, zoom, onClose }: Props) {
  const [copied, setCopied] = useState(false);
  const [fonts, setFonts] = useState<FontMatchResult | "busy" | "error">("busy");
  const [fit, setFit] = useState<RenderFitResult | "busy" | "error" | null>(null);
  const [showFit, setShowFit] = useState(true);
  const fitAbort = useState(() => new AbortController())[0];
  useEffect(() => () => fitAbort.abort(), [fitAbort]);

  // Inverse rendering (plan section 7): reproduce the line with the best fonts and lay it over the scan.
  const reproduce = () => {
    if (typeof fonts !== "object" || !fonts.candidates.length) return;
    setFit("busy");
    call("render.fit", { doc_id: info.doc_id, page, line, fonts: fonts.candidates.slice(0, 3).map((c) => c.postscript_name) },
         { signal: fitAbort.signal })
      .then((r) => { setFit(r); setShowFit(true); })
      .catch((e) => { if (!(e instanceof RpcError && e.code === ErrorCode.CANCELLED)) setFit("error"); });
  };

  // Similar installed fonts (plan section 6), found in the background; closing cancels it.
  useEffect(() => {
    const abort = new AbortController();
    call("fonts.match", { doc_id: info.doc_id, page, line }, { signal: abort.signal })
      .then(setFonts)
      .catch((e) => { if (!(e instanceof RpcError && e.code === ErrorCode.CANCELLED)) setFonts("error"); });
    return () => abort.abort();
  }, [info.doc_id, page, line]);
  const box = userRectToCss(info, page, quadRect(line.quad), zoom);
  const flagged = line.chars.filter((c) => c.flags.length);
  const cross = line.chars.filter((c) => c.flags.includes("cross_script"));
  const copy = async () => {
    try { await navigator.clipboard.writeText(line.text); setCopied(true); } catch { setCopied(false); }
  };
  const fitBox = typeof fit === "object" && fit ? userRectToCss(info, page, fit.rect, zoom) : null;
  return (
    <>
      {fitBox && showFit && typeof fit === "object" && fit && (
        <img className="edit-preview" src={previewUrl(fit.file)} alt="" draggable={false} style={fitBox} />
      )}
      <div className="ocr-line" style={box} />
      {flagged.map((c, i) => (
        <div key={i} className={`ocr-flag ${c.flags.includes("cross_script") ? "cross" : ""}`}
          style={userRectToCss(info, page, quadRect(c.quad), zoom)} title={c.alternatives.join(" ")} />
      ))}
      <div className="edit-popover" style={{ left: Math.max(0, box.left), top: box.top + box.height + 6 }}
        onClick={(e) => e.stopPropagation()} role="dialog" aria-label={t("ocrTitle")}>
        <div className="row small meta-row">
          <strong>{t("ocrTitle")}</strong>
          <span className="meta">{t("ocrConfidence", { pct: Math.round(line.confidence * 100) })}
            {script !== "und" && <> · {t(script === "zh-Hant" ? "scriptHant" : "scriptHans")}</>}</span>
        </div>
        <div className="ocr-text" lang={script === "und" ? undefined : script}>
          {line.chars.map((c, i) => (
            <span key={i} className={c.flags.includes("cross_script") ? "cross" : c.flags.length ? "low" : ""}
              title={c.alternatives.length ? t("ocrAlternatives", { alts: c.alternatives.join(" ") }) : undefined}>
              {c.char}
            </span>
          ))}
        </div>
        {cross.length > 0 && (
          <div className="row small status overflow">
            {t("ocrCrossScript", { chars: cross.map((c) => `${c.char}→${c.alternatives.join("/")}`).join("、") })}
          </div>
        )}
        {flagged.length > cross.length && <div className="row small muted">{t("ocrLowConfidence")}</div>}
        <div className="fonts small">
          <strong>{t("fontsTitle")}</strong>
          {fonts === "busy" && <span className="muted"> {t("fontsMatching")}</span>}
          {fonts === "error" && <span className="muted"> {t("fontsNone")}</span>}
          {typeof fonts === "object" && (fonts.candidates.length === 0
            ? <span className="muted"> {t("fontsNone")}</span>
            : <>
                <ol>
                  {fonts.candidates.map((c) => (
                    <li key={c.postscript_name} title={c.postscript_name}>
                      {c.family} {c.style !== "Regular" ? c.style : ""}
                      <span className="muted"> {Math.round(c.score * 100)}</span>
                      {!c.embeddable && <span className="badge warn" title={t("notEmbeddable")}>!</span>}
                    </li>
                  ))}
                </ol>
                <div className="muted">{t("fontsSize", { pt: fonts.size_pt.toFixed(1) })}
                  {fonts.close && <> · {t("fontsClose")}</>}</div>
              </>)}
        </div>
        {typeof fonts === "object" && fonts.candidates.length > 0 && (
          <div className="fonts small">
            {fit === null && <button onClick={reproduce}>{t("reproduce")}</button>}
            {fit === "busy" && <span className="muted">{t("reproducing")}</span>}
            {fit === "error" && <span className="muted">{t("reproduceFailed")}</span>}
            {typeof fit === "object" && fit && (
              <>
                <div>
                  <strong>{t("reproduced", { quality: t(`fit_${fit.quality}` as const) })}</strong>
                  <label className="inline"><input type="checkbox" checked={showFit}
                    onChange={(e) => setShowFit(e.target.checked)} /> {t("showReproduction")}</label>
                </div>
                <div className="muted">
                  {fit.font} · {fit.size_pt.toFixed(1)} pt · {t("hScale")} {Math.round(fit.h_scale * 100)}%
                  {Math.abs(fit.tracking_pt) >= 0.05 && <> · {t("tracking")} {fit.tracking_pt.toFixed(2)} pt</>}
                  {Math.abs(fit.rotation_deg) >= 0.1 && <> · {fit.rotation_deg.toFixed(1)}°</>}
                  {" · "}<span className="swatch" style={{ background: fit.color }} /> {fit.color}
                </div>
              </>
            )}
          </div>
        )}
        <div className="row small">
          <span className="muted">{t("ocrEditLater")}</span>
          <span className="spacer" />
          <button onClick={() => void copy()}>{copied ? t("copied") : t("copy")}</button>
          <button onClick={onClose}>{t("close")}</button>
        </div>
      </div>
    </>
  );
}
