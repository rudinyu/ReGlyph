import { useEffect, useMemo, useRef, useState, type KeyboardEvent, type MouseEvent as ReactMouseEvent } from "react";
import { ask } from "../dialogs";
import { call, ErrorCode, RpcError, type DocumentInfo } from "../rpc/client";
import type { Changes, Cover, PreviewResult, Selection, TextStyle } from "../rpc/protocol.gen";

import { previewUrl } from "../canvas/tiles";
import { coreText, errorText, t } from "../i18n";
import { useInView, userRectToCss } from "./geometry";
import { clampPercent, isVertical, MAX_PERCENT, MIN_PERCENT, objectOnScreen, runsTo, scaledPercent, textStyle, type Move } from "./textStyle";
import { AlignControl, boxAlign, boxLength, GrowControl, type Align, type Grow } from "./GrowControl";
import { MoveRow } from "./MoveRow";
import { TextObject, useOtherText } from "./TextObject";
import { FallbackFontSelect } from "./FallbackFontSelect";
import { setPreferredFallbackFont, usePreferredFallbackFont } from "./fallbackFontPreference";
import { CoverPreviewImage, CoverRows } from "./CoverRows";
import { colourItems, ContextMenu, fieldItems, menuAt, type Menu, type MenuItem } from "./ContextMenu";

interface Props {
  info: DocumentInfo;
  selection: Selection;
  covers?: Cover[]; // drawings hiding this text (an image or an opaque shape drawn after it)
  zoom: number;
  scale: number; // device px per pt, for a sharp preview
  onCommitted: (changes: Changes) => void;
  onClose: () => void;
  /** Select the whole piece of text instead of one word of it; none when it is. */
  onWhole?: () => void;
  onError: (message: string) => void;
}

const PREVIEW_DELAY_MS = 120;

/**
 * Inline editor for one selection. The typed text lives in a normal input
 * (the OS handles IME composition); what the page will look like is always
 * the core's rendered preview, never browser-rendered text (plan section 2).
 */
const hexColour = (c: number[]) => "#" + c.map((v) => Math.round(v * 255).toString(16).padStart(2, "0")).join("");
const rgbColour = (h: string) => [1, 3, 5].map((i) => Math.round(parseInt(h.slice(i, i + 2), 16) / 255 * 1000) / 1000);

export function EditPopover({ info, selection, covers = [], zoom, scale, onWhole, onCommitted, onClose, onError }: Props) {
  const [text, setText] = useState(selection.text);
  const [grow, setGrow] = useState<Grow>(null); // which way the box gets longer; null: the side with room
  const [align, setAlign] = useState<Align>(null); // where the text stands in a box wider than it
  const [dragging, setDragging] = useState(false);
  const [allowOverflow, setAllowOverflow] = useState(false);
  const [check, setCheck] = useState<PreviewResult | null>(null);
  const [busy, setBusy] = useState(false);
  const [coverPreview, setCoverPreview] = useState<Parameters<typeof CoverRows>[0]["preview"]>(null);
  const preferredFont = usePreferredFallbackFont();
  const composing = useRef(false);
  const sizeAtDrag = useRef({ width: "100", height: "100" });
  const input = useRef<HTMLInputElement & HTMLTextAreaElement>(null);
  const [widthPct, setWidthPct] = useState("100");
  const [heightPct, setHeightPct] = useState("100");
  const end = runsTo(selection.direction, info.pages[selection.page].to_view);
  const column = isVertical(end);
  const oldLength = Math.abs(selection.direction[0]) > 0.5 ? selection.rect[2] - selection.rect[0]
                                                           : selection.rect[3] - selection.rect[1];
  const [boxWidth, setBoxWidth] = useState<number | null>(null); // pt; null: one line, no box
  const [move, setMove] = useState<Move>({ x: 0, y: 0 }); // dragged away from its place, pt on the screen
  const [color, setColor] = useState<number[] | null>(null); // another colour; null: the old text's
  const style = useMemo<TextStyle | null>(() => {
    const s = textStyle(widthPct, heightPct, boxWidth, move, color);
    return s && boxWidth !== null ? { ...s, align: boxAlign(align) } : s;
  }, [widthPct, heightPct, boxWidth, move, align, color]);
  const onScale = (factor: number, start: boolean) => {
    if (start) sizeAtDrag.current = { width: widthPct, height: heightPct };
    setWidthPct(scaledPercent(sizeAtDrag.current.width, factor));
    setHeightPct(scaledPercent(sizeAtDrag.current.height, factor));
  };
  const changed = text !== selection.text || style !== null;

  useEffect(() => { input.current?.focus({ preventScroll: true }); input.current?.select(); }, []);

  // Live preview, debounced; a newer keystroke cancels the older request.
  useEffect(() => {
    if (composing.current) return;
    if (!changed) { setCheck(null); return; }
    const abort = new AbortController();
    const timer = setTimeout(() => {
      call("edit.preview", { doc_id: info.doc_id, selection, text, grow, align, allow_overflow: allowOverflow, scale,
                             preferred_font: preferredFont, style: { ...style, push: true } },
           { signal: abort.signal })
        .then((r) => { if (!abort.signal.aborted) setCheck(r); })
        .catch((e) => {
          if (!(e instanceof RpcError && e.code === ErrorCode.CANCELLED)) setCheck(null);
        });
    }, PREVIEW_DELAY_MS);
    return () => { clearTimeout(timer); abort.abort(); };
  }, [text, grow, align, allowOverflow, preferredFont, selection, info.doc_id, scale, style, changed]);

  async function commit(acknowledge = false) {
    setBusy(true);
    try {
      const r = await call("edit.commit", { doc_id: info.doc_id, selection, text, grow, align,
                                            allow_overflow: allowOverflow, acknowledge_signature: acknowledge,
                                            preferred_font: preferredFont, style: { ...style, push: true } });
      if (r.status === "ok") onCommitted(r.changes);
      else setCheck({ ...r, file: null, rect: null, w: null, h: null });
    } catch (e) {
      if (e instanceof RpcError && e.code === ErrorCode.SIGNATURE_NOT_ACKNOWLEDGED) {
        const yes = await ask(t("signedConfirm"), { title: t("signedConfirmTitle"), kind: "warning" });
        if (yes) { setBusy(false); return commit(true); }
      } else {
        onError(errorText(e));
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
  const used = check?.layout ?? (grow === "left" ? "align_right" : "align_left");
  const others = useOtherText(info, selection.page, selection.rect, zoom);
  // the frame follows the new text: its length is known from the last check
  const now = oldLength * Number(clampPercent(column ? heightPct : widthPct)) / 100;
  // (while it is resized the frame follows the pointer, not the check that comes after)
  const newLength = check?.status === "ok" && now === oldLength ? boxLength(oldLength, oldLength + check.width_delta_pt) : now;
  const longer = check !== null && check.width_delta_pt > 0.05;
  const shown = objectOnScreen(used, end, box, widthPct, heightPct, (boxWidth ?? newLength) * zoom, move, zoom);
  // the box with its handle, taller text and further lines stay in sight: the popover goes around them
  const around = [shown, ...(prev && style ? [prev] : [])];
  const top = Math.min(...around.map((r) => r.top));
  const left = Math.min(...around.map((r) => r.left));
  const pop = useInView({ left: column ? left : box.left, top,
                          width: column ? Math.max(...around.map((r) => r.left + r.width)) - left : box.width,
                          height: Math.max(...around.map((r) => r.top + r.height)) - top + (column ? 6 : 0) }, column);
  const status = statusText(check, column);
  const canApply = !busy && changed && (  // empty: the line is deleted
    !check || check.status === "ok" ||
                   (check.status === "overflow" && allowOverflow));


  // right-click: a colour for the text, the box's own editing, and the panel's main buttons
  const [menu, setMenu] = useState<Menu | null>(null);
  const colourInput = useRef<HTMLInputElement>(null);
  const openMenu = (e: ReactMouseEvent) => {
    const f = (e.target as HTMLElement).closest("input, select, textarea");
    if (f && f !== input.current) { e.stopPropagation(); return; }  // the system's own menu
    const items: MenuItem[] = [
      ...colourItems(setColor, () => colourInput.current?.click(), color !== null), "-",
      ...(f && input.current ? fieldItems(input.current, setText, onError)
        : [{ label: t("copy"), onSelect: () => void navigator.clipboard.writeText(text || selection.text) }]),
      "-",
      { label: t("deleteLine"), disabled: text === "", onSelect: () => { setText(""); input.current?.focus(); } },
    ];
    if (onWhole) items.push({ label: t("wholeText"), onSelect: onWhole });
    items.push("-",
      { label: t("apply"), keys: "Enter", disabled: !canApply, onSelect: () => void commit() },
      { label: t("cancel"), keys: "Esc", onSelect: onClose });
    setMenu(menuAt(e, items));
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
      <TextObject shown={shown} layout={used} end={end} zoom={zoom} move={move} onMove={setMove} onScale={onScale}
        onBox={setBoxWidth} others={others} onDragging={setDragging} />
      <div className={`edit-popover ${dragging ? "aside" : ""}`} ref={pop.ref} style={pop.style}
        onClick={(e) => e.stopPropagation()} onContextMenu={openMenu} role="dialog" aria-label={t("editTitle")}>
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
          {text === ""
            ? <span className="muted">{t("deleteLineHint")}</span>
            : <button title={t("deleteLineTitle")} onClick={() => { setText(""); input.current?.focus(); }}>{t("deleteLine")}</button>}
        </div>
        <div className="row small">
          <GrowControl value={grow} used={longer ? check?.layout ?? null : null} column={column} onChange={setGrow} />
        </div>
        <div className="row small">
          <AlignControl value={align} boxed={boxWidth !== null} onChange={setAlign} />
        </div>
        <div className="row small">
          {onWhole && <button className="nowrap" onClick={onWhole} title={t("wholeTextHint")}>{t("wholeText")}</button>}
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
        <div className="row small sizes">
          <label title={t("textColorHint")}>{t("textColor")}{" "}
            <input ref={colourInput} type="color" value={hexColour(color ?? selection.color ?? [0, 0, 0])}
              onChange={(e) => setColor(rgbColour(e.target.value))} /></label>
          {color && <button onClick={() => setColor(null)}>{t("textColorBack")}</button>}
        </div>
        {check?.suggested && check.text === text && (
          <div className="row small">
            <span>{t("numberHint", { text: check.suggested })}</span>
            <button className="nowrap" onClick={() => { setText(check.suggested ?? ""); input.current?.focus(); }}>
              {t("numberHintUse")}</button>
          </div>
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
        {check?.status === "ok" && check.pushed_pt !== 0 && (
          <div className="row small muted">
            {t(check.pushed_pt > 0 ? "pushesText" : "pushesTextBefore", { pt: Math.abs(check.pushed_pt).toFixed(1) })}
          </div>
        )}
        {(move.x !== 0 || move.y !== 0) && (
          <MoveRow move={move} onMove={setMove} />
        )}
        {status && <div className={`row small status ${check?.status}`}>{status}</div>}
        {check?.status === "overflow" && (
          <label className="row small">
            <input type="checkbox" checked={allowOverflow} onChange={(e) => setAllowOverflow(e.target.checked)} />
            {t(check.in_cell ? "allowOverCell" : "allowOverflow")}
          </label>
        )}
        {covers.length > 0 && (
          <CoverRows info={info} page={selection.page} covers={covers} scale={scale} preview={coverPreview}
            onPreview={setCoverPreview} onCommitted={onCommitted} onError={onError} />
        )}
      </div>
      <ContextMenu menu={menu} onClose={() => setMenu(null)} />
    </>
  );
}

function statusText(c: PreviewResult | null, column: boolean): string {
  if (!c) return "";
  switch (c.status) {
    case "ok": return "";
    case "missing_glyph": return t("statusMissing", { chars: c.missing.join(" "), detail: coreText(c.detail) });
    case "overflow": return c.in_cell ? t("statusOverCell", { pt: c.overflow_pt.toFixed(1) }) : t(c.overflow_axis === "y" ? (column ? "statusOverflowColumns" : "statusOverflowY")
                                                          : column ? "statusOverflowLength" : "statusOverflow",
                                { pt: c.overflow_pt.toFixed(1) });
    case "conflict": return t("statusConflict");
    default: return t("statusUnsupported", { detail: coreText(c.detail) });
  }
}
