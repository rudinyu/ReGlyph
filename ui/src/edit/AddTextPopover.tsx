import { useCallback, useEffect, useImperativeHandle, useRef, useState, type KeyboardEvent, type PointerEvent, type Ref } from "react";
import { previewUrl } from "../canvas/tiles";
import { call, ErrorCode, RpcError, type DocumentInfo } from "../rpc/client";
import type { AddedBox, AddedText, Changes, InsertPreviewResult, PluginNotation } from "../rpc/protocol.gen";
import { coreText, errorText, pluginText, t } from "../i18n";
import { ask } from "../dialogs";
import { FormulaKeys, typeKey } from "./FormulaKeys";
import { FallbackFontSelect } from "./FallbackFontSelect";
import { useInView, userRectToCss } from "./geometry";

/** A text to add at a point (PDF user space), or an added one to change. */
export interface Adding {
  key: number; page: number; x: number; y: number; existing?: AddedText;
  /** a formula drafted from a picture, which it will stand in place of */
  draft?: { text: string; box: AddedBox; rect: number[] };
}

export interface AddTextHandle {
  /** Adds what was typed, if anything; false when it could not be. */
  finish: () => Promise<boolean>;
  empty: () => boolean;
}

interface Props {
  info: DocumentInfo;
  adding: Adding;
  zoom: number;
  scale: number;
  formulas: boolean;  // the formula plugin can be used
  notations: PluginNotation[];  // the ways to write a formula, none without the plugin
  onGetFormulas: () => void;  // ... how to get it, when it cannot
  handle: Ref<AddTextHandle>;
  onCommitted: (changes: Changes) => void;
  onNext: (from: { x: number; y: number }, back: boolean) => void;
  onClose: () => void;
  onError: (message: string) => void;
}

const PREVIEW_DELAY_MS = 120;
const hex = (c: number[]) => "#" + c.map((v) => Math.round(v * 255).toString(16).padStart(2, "0")).join("");
const rgb = (h: string) => [1, 3, 5].map((i) => parseInt(h.slice(i, i + 2), 16) / 255);

/**
 * Text added where the page has none (ADR 0009). It starts as the text beside it
 * looks, in the blank it was clicked in; what the page will show is always the
 * core's preview. Enter adds it, Tab adds it and goes to the next blank.
 */
export function AddTextPopover({ info, adding, zoom, scale, formulas, notations, onGetFormulas, handle, onCommitted, onNext, onClose, onError }: Props) {
  const { page, existing, draft } = adding;
  const given = existing ?? draft;  // it has its place already
  const [text, setText] = useState(given?.text ?? "");
  const [box, setBox] = useState<AddedBox>(given?.box ??
    { x: adding.x, y: adding.y, size: 12, font: "", color: [0, 0, 0], width: null, formula: "", hide: null });
  const [field, setField] = useState<number[] | null>(null);
  const [seal, setSeal] = useState(false);
  const [check, setCheck] = useState<InsertPreviewResult | null>(null);
  const [busy, setBusy] = useState(false);
  // a rebuilt page (ADR 0012): the font chosen here for all its lines at once
  const [wholePage, setWholePage] = useState(false);
  const [sizeText, setSizeText] = useState(String(box.size));
  const touched = useRef({ place: !!given, size: !!given, font: !!given, color: !!given });
  const composing = useRef(false);
  const [composed, setComposed] = useState(0);  // the end of an IME composition asks for the preview it held back
  const input = useRef<HTMLTextAreaElement>(null);

  useEffect(() => { input.current?.focus({ preventScroll: true }); if (existing) input.current?.select(); }, [existing]);

  // How it should look: at once from the layout of the page, then from the letters beside it.
  useEffect(() => {
    if (given) return;
    const abort = new AbortController();
    const at = { doc_id: info.doc_id, page, x: adding.x, y: adding.y };
    const take = (look: boolean) => call("insert.suggest", { ...at, look }, { signal: abort.signal }).then((r) => {
      if (abort.signal.aborted) return;
      const keep = touched.current;
      setSeal(r.seal);
      setField(r.field);
      setBox((b) => ({ ...b, ...(keep.place ? {} : { x: r.box.x, y: r.box.y }), ...(keep.size ? {} : { size: r.box.size }),
                       ...(keep.font ? {} : { font: r.box.font }), ...(keep.color ? {} : { color: r.box.color }) }));
      if (!keep.size) setSizeText(String(r.box.size));
    });
    take(false).then(() => (abort.signal.aborted ? undefined : take(true))).catch((e) => {
      // without a suggestion the text stands where it was clicked
      if (!abort.signal.aborted && !(e instanceof RpcError && e.code === ErrorCode.CANCELLED)) setField(null);
    });
    return () => abort.abort();
  }, [info.doc_id, page, adding.x, adding.y, given]);

  const written = text.trim() !== "";
  const now = JSON.stringify([text, box]);
  const [seen, setSeen] = useState("");  // what the preview on screen shows
  useEffect(() => {
    if (composing.current) return;
    if (!written) { setCheck(null); return; }
    const abort = new AbortController();
    const timer = setTimeout(() => {
      call("insert.preview", { doc_id: info.doc_id, page, box, text, scale, edit_id: existing?.edit_id ?? null },
           { signal: abort.signal })
        .then((r) => { if (!abort.signal.aborted) { setCheck(r); setSeen(JSON.stringify([text, box])); } })
        .catch((e) => {
          if (abort.signal.aborted || (e instanceof RpcError && e.code === ErrorCode.CANCELLED)) return;
          setCheck(null);
          onError(errorText(e));
        });
    }, PREVIEW_DELAY_MS);
    return () => { clearTimeout(timer); abort.abort(); };
  }, [text, written, box, scale, info.doc_id, page, existing, onError, composed]);

  // (the line's font may be the one to give the whole page: ticking the box is a change too)
  const changed = written && (!existing || wholePage || text !== existing.text || JSON.stringify(box) !== JSON.stringify(existing.box));
  // a formula has to have been seen before it can be applied
  const canApply = changed && !busy && !seal && (box.formula === "" ? !check || check.status === "ok"
                                                                    : check?.status === "ok" && seen === now);

  const commit = useCallback(async (acknowledge = false): Promise<boolean> => {
    setBusy(true);
    try {
      const r = await call("insert.commit", { doc_id: info.doc_id, page, box, text, edit_id: existing?.edit_id ?? null,
                                              acknowledge_signature: acknowledge, whole_page: !!existing && wholePage });
      if (r.status === "ok") { onCommitted(r.changes); return true; }
      if (r.status === "seal") setSeal(true);
      setCheck({ ...r, file: null, rect: null, w: null, h: null, text_rect: null, off_page: false, formula_file: null });
    } catch (e) {
      if (e instanceof RpcError && e.code === ErrorCode.SIGNATURE_NOT_ACKNOWLEDGED) {
        if (await ask(t("signedConfirm"), { title: t("signedConfirmTitle"), kind: "warning" })) return await commit(true);
      } else {
        onError(errorText(e));
      }
    } finally {
      setBusy(false);
    }
    return false;
  }, [info.doc_id, page, box, text, existing, wholePage, onCommitted, onError]);

  useImperativeHandle(handle, () => ({
    // a formula is applied only when the user says so, after looking at it
    finish: async () => (!changed || (box.formula === "" && canApply && await commit())),
    empty: () => !changed,
  }), [canApply, changed, commit, box.formula]);

  const notation = box.formula;
  const writtenIn = notations.find((n) => n.id === notation);
  // From the simple way to LaTeX the formula goes along, as it was turned into it; the other
  // notations do not read each other.
  const setKind = (k: AddedBox["formula"]) => {
    if (k === "math" && notation !== "" && check?.latex) setText(check.latex);
    setCheck(null);
    setBox((b) => ({ ...b, formula: k }));
  };
  const type = (types: string) => {
    const el = input.current;
    if (!el) return;
    const r = typeKey(text, el.selectionStart, el.selectionEnd, types);
    setText(r.text);
    requestAnimationFrame(() => { el.focus({ preventScroll: true }); el.setSelectionRange(r.caret, r.caret); });
  };

  async function remove() {
    if (!existing) return;
    setBusy(true);
    try {
      onCommitted(await call("edit.set_enabled", { doc_id: info.doc_id, edit_id: existing.edit_id, enabled: false }));
      onClose();
    } catch (e) {
      onError(errorText(e));
      setBusy(false);
    }
  }

  const onKey = (e: KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.nativeEvent.isComposing) return; // Enter that confirms an IME candidate is not "apply"
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      if (canApply) void commit().then((ok) => { if (ok) onClose(); });
    } else if (e.key === "Tab") {
      e.preventDefault();
      const back = e.shiftKey;
      if (!changed) onNext(box, back);
      else if (canApply) void commit().then((ok) => { if (ok) onNext(box, back); });
    } else if (e.key === "Escape") { e.preventDefault(); onClose(); }
  };

  // Dragged: screen pixels -> points as the page is seen -> PDF user space.
  const [drag, setDrag] = useState<{ x: number; y: number } | null>(null);
  const from = useRef({ x: 0, y: 0 });
  const onDown = (e: PointerEvent<HTMLDivElement>) => {
    e.preventDefault();
    e.currentTarget.setPointerCapture(e.pointerId);
    from.current = { x: e.clientX, y: e.clientY };
    setDrag({ x: 0, y: 0 });
  };
  const onMove = (e: PointerEvent<HTMLDivElement>) => {
    if (drag) setDrag({ x: e.clientX - from.current.x, y: e.clientY - from.current.y });
  };
  const onUp = () => {
    if (drag && (drag.x || drag.y)) {
      const [a, b, c, d] = info.pages[page].to_user;
      const [dx, dy] = [drag.x / zoom, drag.y / zoom];
      touched.current.place = true;
      setField(null);
      setBox((v) => ({ ...v, x: v.x + a * dx + c * dy, y: v.y + b * dx + d * dy }));
    }
    setDrag(null);
  };

  const shown = check?.text_rect ?? given?.rect ?? field ??
    [box.x, box.y - box.size * 0.24, box.x + box.size, box.y + box.size * 0.88];
  const at = userRectToCss(info, page, shown, zoom);
  const prev = check?.file && check.rect ? userRectToCss(info, page, check.rect, zoom) : null;
  const pop = useInView(at);
  const tooLong = !!(field && check?.text_rect) && userRectToCss(info, page, check!.text_rect!, 1).width >
    userRectToCss(info, page, field!, 1).width;
  const moved = drag ? { transform: `translate(${drag.x}px, ${drag.y}px)` } : undefined;

  return (
    <>
      {prev && check?.file && (
        <img className="edit-preview" src={previewUrl(check.file)} alt="" draggable={false}
          style={{ left: prev.left, top: prev.top, width: prev.width, height: prev.height, ...moved }} />
      )}
      <div className="add-text-frame" title={t("addTextDrag")} style={{ ...at, ...moved }}
        onPointerDown={onDown} onPointerMove={onMove} onPointerUp={onUp} onPointerCancel={() => setDrag(null)}
        onClick={(e) => e.stopPropagation()} />
      <div className={`edit-popover ${drag ? "aside" : ""}`} ref={pop.ref} style={pop.style}
        onClick={(e) => e.stopPropagation()} role="dialog" aria-label={t("addText")}>
        <div className="row">
          <textarea ref={input} rows={text.includes("\n") ? 3 : notation !== "" ? 2 : 1} value={text} aria-label={t("addText")} spellCheck={false}
            placeholder={writtenIn ? pluginText("formula", `${notation}Placeholder`) : t("addTextPlaceholder")} title={t("addTextKeys")} disabled={seal} onKeyDown={onKey}
            onChange={(e) => setText(e.target.value)}
            onCompositionStart={() => { composing.current = true; }}
            onCompositionEnd={(e) => { composing.current = false; setText(e.currentTarget.value); setComposed((n) => n + 1); }} />
          <button className="primary" disabled={!canApply}
            onClick={() => void commit().then((ok) => { if (ok) onClose(); })}>{t("apply")}</button>
          <button onClick={onClose}>{t("cancel")}</button>
        </div>
        {notations.length > 0 && (formulas || notation !== "") && (
          <div className="row small">
            <span className="segments" role="group" aria-label={t("formulaKind")}>
              {["", ...notations.map((n) => n.id)].map((k) => (
                <button key={k} aria-pressed={notation === k} disabled={k === "" && box.hide !== null}
                  onMouseDown={(e) => e.preventDefault()} onClick={() => setKind(k as AddedBox["formula"])}>
                  {k === "" ? t("formulaNone") : pluginText("formula", k)}</button>))}
            </span>
          </div>
        )}
        {!formulas && notation === "" && (
          <div className="row small"><button className="link" onClick={onGetFormulas}>{t("formulaGet")}</button></div>
        )}
        {notation !== "" && check?.status === "ok" && check.formula_file && (
          <div className="formula-preview">
            <img src={previewUrl(check.formula_file)} alt={check.latex} draggable={false} />
          </div>
        )}
        {notation !== "" && check?.status === "ok" && check.latex && (
          <div className="row small formula-latex"><span className="muted">LaTeX</span> <code>{check.latex}</code>
            <button onClick={() => void navigator.clipboard.writeText(check.latex)}>{t("copy")}</button></div>
        )}
        {writtenIn && <FormulaKeys notation={writtenIn} onKey={type} />}
        {box.hide !== null && !existing && <div className="row small muted">{t("formulaFromPicture")}</div>}
        <div className="row small sizes">
          <label>{t("addTextSize")}{" "}
            <input type="number" min={4} max={200} step={0.5} value={sizeText}
              onChange={(e) => {
                setSizeText(e.target.value);
                const v = Number(e.target.value);
                if (v >= 1 && v <= 1000) { touched.current.size = true; setBox((b) => ({ ...b, size: v })); }
              }} onBlur={() => setSizeText(String(box.size))} /> pt</label>
          <label>{t("addTextColor")}{" "}
            <input type="color" value={hex(box.color)}
              onChange={(e) => { touched.current.color = true; setBox((b) => ({ ...b, color: rgb(e.target.value) })); }} /></label>
          {existing && <><span className="spacer" /><button disabled={busy} onClick={() => void remove()}>{t("addTextDelete")}</button></>}
        </div>
        {written && notation === "" && (
          <FallbackFontSelect text={text} preferredFont={box.font || null} disabled={busy} label={t("addTextFont")}
            onChange={(f) => { touched.current.font = true; setBox((b) => ({ ...b, font: f ?? "" })); }} />
        )}
        {written && notation === "" && existing && (
          <label className="row small" title={t("addTextFontPageHint")}>
            <input type="checkbox" checked={wholePage} disabled={busy} onChange={(e) => setWholePage(e.target.checked)} />
            {" "}{t("addTextFontPage")}</label>
        )}
        {check?.status === "ok" && notation === "" && box.font !== "" && check.font !== box.font && (
          <div className="row small muted">{t("addTextSubstitute", { font: check.font })}</div>
        )}
        {tooLong && <div className="row small muted">{t("addTextLong")}</div>}
        {check?.off_page && <div className="row small status conflict">{t("addTextOffPage")}</div>}
        {seal && <div className="row small status conflict">{t("addTextSeal")}</div>}
        {check?.status === "missing_glyph" && (
          <div className="row small status missing_glyph">{t("statusMissing", { chars: check.missing.join(" "), detail: coreText(check.detail) })}</div>
        )}
        {check && (check.status === "formula" || check.status === "no_plugin") && (
          <div className="row small status conflict">{t("formulaError", { reason: coreText(check.detail) })}</div>
        )}
        <div className="row small muted">{t(notation === "" ? "addTextKeys" : "formulaKeysHint")}</div>
      </div>
    </>
  );
}
