import { useEffect, useMemo, useRef, useState, type KeyboardEvent, type PointerEvent } from "react";
import { ask } from "@tauri-apps/plugin-dialog";
import { call, ErrorCode, RpcError, type DocumentInfo } from "../rpc/client";
import type { Changes, Cover, PreviewResult, Selection, TextStyle } from "../rpc/protocol.gen";

type LayoutName = Selection["default_layout"];
import { previewUrl } from "../canvas/tiles";
import { t } from "../i18n";
import { useInView, userRectToCss } from "./geometry";
import { boxFromDrag, boxOnScreen, clampPercent, handles, isVertical, MAX_PERCENT, MIN_PERCENT, runsTo, textStyle, type Move, type Side } from "./textStyle";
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
  const moveFrom = useRef<{ x: number; y: number; move: Move; dragged: boolean } | null>(null);
  const dragFrom = useRef<{ x: number; y: number; length: number } | null>(null);
  const input = useRef<HTMLInputElement & HTMLTextAreaElement>(null);
  const [widthPct, setWidthPct] = useState("100");
  const [heightPct, setHeightPct] = useState("100");
  const end = runsTo(selection.direction, info.pages[selection.page].to_view);
  const column = isVertical(end);
  const oldLength = Math.abs(selection.direction[0]) > 0.5 ? selection.rect[2] - selection.rect[0]
                                                           : selection.rect[3] - selection.rect[1];
  const [boxWidth, setBoxWidth] = useState<number | null>(null); // pt; null: one line, no box
  const [move, setMove] = useState<Move>({ x: 0, y: 0 }); // dragged away from its place, pt on the screen
  const style = useMemo<TextStyle | null>(() => textStyle(widthPct, heightPct, boxWidth, move),
                                          [widthPct, heightPct, boxWidth, move]);
  const changed = text !== selection.text || style !== null;

  useEffect(() => { input.current?.focus({ preventScroll: true }); input.current?.select(); }, []);

  // Live preview, debounced; a newer keystroke cancels the older request.
  useEffect(() => {
    if (composing.current) return;
    if (!changed) { setCheck(null); return; }
    const abort = new AbortController();
    const timer = setTimeout(() => {
      call("edit.preview", { doc_id: info.doc_id, selection, text, layout, allow_overflow: allowOverflow, scale,
                             preferred_font: preferredFont, style: { ...style, push: true } },
           { signal: abort.signal })
        .then((r) => { if (!abort.signal.aborted) setCheck(r); })
        .catch((e) => {
          if (!(e instanceof RpcError && e.code === ErrorCode.CANCELLED)) setCheck(null);
        });
    }, PREVIEW_DELAY_MS);
    return () => { clearTimeout(timer); abort.abort(); };
  }, [text, layout, allowOverflow, preferredFont, selection, info.doc_id, scale, style, changed]);

  async function commit(acknowledge = false) {
    setBusy(true);
    try {
      const r = await call("edit.commit", { doc_id: info.doc_id, selection, text, layout,
                                            allow_overflow: allowOverflow, acknowledge_signature: acknowledge,
                                            preferred_font: preferredFont, style: { ...style, push: true } });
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

  const onKey = (e: KeyboardEvent<HTMLInputElement | HTMLTextAreaElement>) => {
    if (e.nativeEvent.isComposing) return; // Enter that confirms an IME candidate is not "apply"
    if (e.key === "Enter" && e.shiftKey && boxWidth !== null) return; // a line break in the text box
    if (e.key === "Enter") { e.preventDefault(); if (canApply) void commit(); }
    else if (e.key === "Escape") { e.preventDefault(); onClose(); }
  };

  const box = userRectToCss(info, selection.page, selection.rect, zoom);
  const prev = check?.file && check.rect ? userRectToCss(info, selection.page, check.rect, zoom) : null;
  const shownLength = boxWidth === null ? (column ? box.height : box.width) : boxWidth * zoom;
  const placed = boxOnScreen(layout, end, box, shownLength);
  const shown = { ...placed, left: placed.left + move.x * zoom, top: placed.top + move.y * zoom };
  // the box with its handle, taller text and further lines stay in sight: the popover goes around them
  const around = [shown, ...(prev && style ? [prev] : [])];
  const top = Math.min(...around.map((r) => r.top));
  const left = Math.min(...around.map((r) => r.left));
  const pop = useInView({ left: column ? left : box.left, top,
                          width: column ? Math.max(...around.map((r) => r.left + r.width)) - left : box.width,
                          height: Math.max(...around.map((r) => r.top + r.height)) - top + (column ? 6 : 0) }, column);
  const status = statusText(check, column);
  const canApply = !busy && changed && text !== "" && (!check || check.status === "ok" ||
                   (check.status === "overflow" && allowOverflow));


  // Dragging a side of the box sets its width (and turns wrapping on).
  const drag = (side: Side) => ({
    onPointerDown: (e: PointerEvent<HTMLDivElement>) => {
      e.preventDefault(); e.stopPropagation();
      e.currentTarget.setPointerCapture(e.pointerId);
      dragFrom.current = { x: e.clientX, y: e.clientY, length: shownLength };
    },
    onPointerMove: (e: PointerEvent<HTMLDivElement>) => {
      const from = dragFrom.current;
      if (from) setBoxWidth(boxFromDrag(from.length, e.clientX - from.x, e.clientY - from.y, side, layout, zoom));
    },
    onPointerUp: () => { if (dragFrom.current) swallowClick(); dragFrom.current = null; },
    onPointerCancel: () => { dragFrom.current = null; },
    onClick: (e: { stopPropagation: () => void }) => e.stopPropagation(),
  });
  // Dragging the box itself moves the text. A click without a drag goes to the
  // page: it selects the word, or the line at the third.
  const endMove = () => {
    if (moveFrom.current?.dragged) swallowClick();
    moveFrom.current = null;
  };
  const moveBox = {
    onPointerDown: (e: PointerEvent<HTMLDivElement>) => {
      if (e.button !== 0) return;
      e.preventDefault();
      e.currentTarget.setPointerCapture(e.pointerId);
      moveFrom.current = { x: e.clientX, y: e.clientY, move, dragged: false };
    },
    onPointerMove: (e: PointerEvent<HTMLDivElement>) => {
      const from = moveFrom.current;
      if (!from) return;
      const dx = e.clientX - from.x, dy = e.clientY - from.y;
      if (!from.dragged && Math.hypot(dx, dy) < 4) return;
      from.dragged = true;
      setMove({ x: from.move.x + dx / zoom, y: from.move.y + dy / zoom });
    },
    onPointerUp: endMove,
    onPointerCancel: () => { moveFrom.current = null; },
  };
  const field = {
    value: text, "aria-label": t("editTitle"), spellCheck: false, onKeyDown: onKey,
    onCompositionStart: () => { composing.current = true; },
  };

  return (
    <>
      {prev && check?.file && (
        <img className="edit-preview" src={previewUrl(check.file)} alt="" draggable={false}
          style={{ left: prev.left, top: prev.top, width: prev.width, height: prev.height }} />
      )}
      <CoverPreviewImage info={info} page={selection.page} preview={coverPreview} zoom={zoom} />
      <div className="edit-highlight movable" style={shown} title={t("dragMove")} {...moveBox}>
        {handles(layout, end).map((side) =>
          <div key={side} className={`edit-handle ${side}`} title={t("dragBox")} {...drag(side)} />)}
      </div>
      <div className="edit-popover" ref={pop.ref} style={pop.style}
        onClick={(e) => e.stopPropagation()} role="dialog" aria-label={t("editTitle")}>
        <div className="row">
          {boxWidth === null ? (
            <input ref={input} {...field} onChange={(e) => setText(e.target.value)}
              onCompositionEnd={(e) => { composing.current = false; setText(e.currentTarget.value); }} />
          ) : (
            <textarea ref={input} {...field} rows={3} title={t("lineBreakHint")}
              onChange={(e) => setText(e.target.value)}
              onCompositionEnd={(e) => { composing.current = false; setText(e.currentTarget.value); }} />
          )}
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
        <div className="row small sizes">
          <label>{t("textWidth")}{" "}
            <input type="number" min={MIN_PERCENT} max={MAX_PERCENT} step={5} value={widthPct}
              onChange={(e) => setWidthPct(e.target.value)} onBlur={() => setWidthPct(clampPercent(widthPct))} />%</label>
          <label>{t("textHeight")}{" "}
            <input type="number" min={MIN_PERCENT} max={MAX_PERCENT} step={5} value={heightPct}
              onChange={(e) => setHeightPct(e.target.value)} onBlur={() => setHeightPct(clampPercent(heightPct))} />%</label>
          <label>
            <input type="checkbox" checked={boxWidth !== null}
              onChange={(e) => {
                setBoxWidth(e.target.checked ? oldLength + Math.max(0, check?.room_pt ?? 0) : null);
                if (!e.target.checked) setText((v) => v.replace(/\s*\n\s*/g, " "));
              }} />
            {t(column ? "wrapColumns" : "wrapText")}
          </label>
          {boxWidth !== null && (
            <label>{t(column ? "boxLength" : "boxWidth")}{" "}
              <input type="number" min={1} step={5} value={Math.round(boxWidth)}
                onChange={(e) => { const v = Number(e.target.value); if (v > 0) setBoxWidth(v); }} /> pt</label>
          )}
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
        {check?.status === "ok" && check.pushed_pt > 0 && (
          <div className="row small muted">{t("pushesText", { pt: check.pushed_pt.toFixed(1) })}</div>
        )}
        {(move.x !== 0 || move.y !== 0) && (
          <div className="row small muted">{t("movedText")}{" "}
            <button onClick={() => setMove({ x: 0, y: 0 })}>{t("moveBack")}</button></div>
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

/** A drag ends with a click wherever the pointer is; the page would take it for
 *  a click beside the text and close the editor. */
function swallowClick() {
  const stop = (e: Event) => e.stopPropagation();
  window.addEventListener("click", stop, { capture: true, once: true });
  setTimeout(() => window.removeEventListener("click", stop, { capture: true }), 0);
}

function statusText(c: PreviewResult | null, column: boolean): string {
  if (!c) return "";
  switch (c.status) {
    case "ok": return "";
    case "missing_glyph": return t("statusMissing", { chars: c.missing.join(" "), detail: c.detail });
    case "overflow": return t(c.overflow_axis === "y" ? (column ? "statusOverflowColumns" : "statusOverflowY")
                                                          : column ? "statusOverflowLength" : "statusOverflow",
                                { pt: c.overflow_pt.toFixed(1) });
    case "conflict": return t("statusConflict");
    default: return t("statusUnsupported", { detail: c.detail });
  }
}
