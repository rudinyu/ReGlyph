import { useEffect, useRef, useState, type KeyboardEvent } from "react";
import { ask } from "@tauri-apps/plugin-dialog";
import { call, ErrorCode, RpcError, type DocumentInfo } from "../rpc/client";
import type { Changes, Cover, PreviewResult, Selection } from "../rpc/protocol.gen";

type LayoutName = Selection["default_layout"];
import { previewUrl } from "../canvas/tiles";
import { t } from "../i18n";
import { useInView, userRectToCss } from "./geometry";
import { FallbackFontSelect } from "./FallbackFontSelect";
import { setPreferredFallbackFont, usePreferredFallbackFont } from "./fallbackFontPreference";
import { CoverPreviewImage, CoverRows } from "./CoverRows";

interface Props {
  info: DocumentInfo;
  selection: Selection;
  covers?: Cover[]; // drawings hiding this text (an image or an opaque shape drawn after it)
  zoom: number;
  scale: number; // device px per pt, for a sharp preview
  onCommitted: (changes: Changes) => void;
  onClose: () => void;
  onError: (message: string) => void;
}

const LAYOUTS: LayoutName[] = ["align_left", "align_right", "align_center", "align_decimal", "fit_box"];
const PREVIEW_DELAY_MS = 120;

/**
 * Inline editor for one selection. The typed text lives in a normal input
 * (the OS handles IME composition); what the page will look like is always
 * the core's rendered preview, never browser-rendered text (plan section 2).
 */
export function EditPopover({ info, selection, covers = [], zoom, scale, onCommitted, onClose, onError }: Props) {
  const [text, setText] = useState(selection.text);
  const [layout, setLayout] = useState<LayoutName>(selection.default_layout);
  const [allowOverflow, setAllowOverflow] = useState(false);
  const [check, setCheck] = useState<PreviewResult | null>(null);
  const [busy, setBusy] = useState(false);
  const [coverPreview, setCoverPreview] = useState<Parameters<typeof CoverRows>[0]["preview"]>(null);
  const preferredFont = usePreferredFallbackFont();
  const composing = useRef(false);
  const input = useRef<HTMLInputElement>(null);

  useEffect(() => { input.current?.focus(); input.current?.select(); }, []);

  // Live preview, debounced; a newer keystroke cancels the older request.
  useEffect(() => {
    if (composing.current) return;
    if (text === selection.text) { setCheck(null); return; }
    const abort = new AbortController();
    const timer = setTimeout(() => {
      call("edit.preview", { doc_id: info.doc_id, selection, text, layout, allow_overflow: allowOverflow, scale,
                             preferred_font: preferredFont },
           { signal: abort.signal })
        .then((r) => { if (!abort.signal.aborted) setCheck(r); })
        .catch((e) => {
          if (!(e instanceof RpcError && e.code === ErrorCode.CANCELLED)) setCheck(null);
        });
    }, PREVIEW_DELAY_MS);
    return () => { clearTimeout(timer); abort.abort(); };
  }, [text, layout, allowOverflow, preferredFont, selection, info.doc_id, scale]);

  async function commit(acknowledge = false) {
    setBusy(true);
    try {
      const r = await call("edit.commit", { doc_id: info.doc_id, selection, text, layout,
                                            allow_overflow: allowOverflow, acknowledge_signature: acknowledge,
                                            preferred_font: preferredFont });
      if (r.status === "ok") onCommitted(r.changes);
      else setCheck({ ...r, file: null, rect: null, w: null, h: null });
    } catch (e) {
      if (e instanceof RpcError && e.code === ErrorCode.SIGNATURE_NOT_ACKNOWLEDGED) {
        const yes = await ask(t("signedConfirm"), { title: t("signedConfirmTitle"), kind: "warning" });
        if (yes) { setBusy(false); return commit(true); }
      } else {
        onError(e instanceof Error ? e.message : String(e));
      }
    } finally {
      setBusy(false);
    }
  }

  const onKey = (e: KeyboardEvent<HTMLInputElement>) => {
    if (e.nativeEvent.isComposing) return; // Enter that confirms an IME candidate is not "apply"
    if (e.key === "Enter") { e.preventDefault(); if (text !== selection.text && !busy) void commit(); }
    else if (e.key === "Escape") { e.preventDefault(); onClose(); }
  };

  const box = userRectToCss(info, selection.page, selection.rect, zoom);
  const pop = useInView(box);
  const prev = check?.file && check.rect ? userRectToCss(info, selection.page, check.rect, zoom) : null;
  const status = statusText(check);
  const canApply = !busy && text !== selection.text && (!check || check.status === "ok" ||
                   (check.status === "overflow" && allowOverflow));

  return (
    <>
      {prev && check?.file && (
        <img className="edit-preview" src={previewUrl(check.file)} alt="" draggable={false}
          style={{ left: prev.left, top: prev.top, width: prev.width, height: prev.height }} />
      )}
      <CoverPreviewImage info={info} page={selection.page} preview={coverPreview} zoom={zoom} />
      <div className="edit-highlight" style={box} />
      <div className="edit-popover" ref={pop.ref} style={pop.style}
        onClick={(e) => e.stopPropagation()} role="dialog" aria-label={t("editTitle")}>
        <div className="row">
          <input ref={input} value={text} aria-label={t("editTitle")} spellCheck={false}
            onChange={(e) => setText(e.target.value)} onKeyDown={onKey}
            onCompositionStart={() => { composing.current = true; }}
            onCompositionEnd={(e) => { composing.current = false; setText(e.currentTarget.value); }} />
          <button className="primary" disabled={!canApply} onClick={() => void commit()}>{t("apply")}</button>
          <button onClick={onClose}>{t("cancel")}</button>
        </div>
        <div className="row small">
          <label>
            {t("layout")}{" "}
            <select value={layout} onChange={(e) => setLayout(e.target.value as LayoutName)}>
              {LAYOUTS.map((l) => <option key={l} value={l}>{t(`layout_${l}` as const)}</option>)}
            </select>
          </label>
          <span className="meta">{selection.font} · {Math.round(selection.font_size * 10) / 10} pt
            {selection.kind === "number" && <> · {t("numberMode")}</>}</span>
        </div>
        {check && check.text !== text && check.status === "ok" && (
          <div className="row small">{t("willWrite", { text: check.text })}</div>
        )}
        {check?.status === "ok" && check.fallback_font && (
          <div className="row small muted">
            {t(check.substituted ? "fallbackSubstitute" : "fallbackFont", { font: check.fallback_font })}
          </div>
        )}
        {check && (check.fallback_font || check.missing.length > 0) && (
          <FallbackFontSelect text={check.text} preferredFont={preferredFont}
            onChange={setPreferredFallbackFont} disabled={busy} />
        )}
        {status && <div className={`row small status ${check?.status}`}>{status}</div>}
        {check?.status === "overflow" && (
          <label className="row small">
            <input type="checkbox" checked={allowOverflow} onChange={(e) => setAllowOverflow(e.target.checked)} />
            {t("allowOverflow")}
          </label>
        )}
        {covers.length > 0 && (
          <CoverRows info={info} page={selection.page} covers={covers} scale={scale} preview={coverPreview}
            onPreview={setCoverPreview} onCommitted={onCommitted} onError={onError} />
        )}
      </div>
    </>
  );
}

function statusText(c: PreviewResult | null): string {
  if (!c) return "";
  switch (c.status) {
    case "ok": return "";
    case "missing_glyph": return t("statusMissing", { chars: c.missing.join(" "), detail: c.detail });
    case "overflow": return t("statusOverflow", { pt: c.overflow_pt.toFixed(1) });
    case "conflict": return t("statusConflict");
    default: return t("statusUnsupported", { detail: c.detail });
  }
}
