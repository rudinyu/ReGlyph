import { useState } from "react";
import type { DocumentInfo } from "../rpc/client";
import type { OcrLine } from "../rpc/protocol.gen";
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
  const box = userRectToCss(info, page, quadRect(line.quad), zoom);
  const flagged = line.chars.filter((c) => c.flags.length);
  const cross = line.chars.filter((c) => c.flags.includes("cross_script"));
  const copy = async () => {
    try { await navigator.clipboard.writeText(line.text); setCopied(true); } catch { setCopied(false); }
  };
  return (
    <>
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
