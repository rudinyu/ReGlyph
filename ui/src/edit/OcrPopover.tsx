import { useEffect, useMemo, useRef, useState, type KeyboardEvent, type MouseEvent as ReactMouseEvent } from "react";
import { ask } from "../dialogs";
import { call, ErrorCode, RpcError, type DocumentInfo } from "../rpc/client";
import type { Changes, FontMatchResult, OcrCorrectResult, OcrLine, RasterPreviewResult, RenderFitResult } from "../rpc/protocol.gen";

import { previewUrl } from "../canvas/tiles";
import { coreText, errorText, t } from "../i18n";
import { useInView, userRectToCss } from "./geometry";
import { FallbackFontSelect } from "./FallbackFontSelect";
import { AlignControl, boxLength, GrowControl, type Align, type Grow } from "./GrowControl";
import { AllowOver, useAllowOver } from "./AllowOver";
import { BoxPicker } from "./BoxPicker";
import { MoveRow } from "./MoveRow";
import { TextObject, useOtherText } from "./TextObject";
import { clampPercent, MAX_PERCENT, MIN_PERCENT, lengthRatio, objectOnScreen, scaledPercent, textStyle, type Move } from "./textStyle";
import { canForce, describeRasterReason, describeReflow, isNoParagraph, rasterFailure, type Reason } from "./rasterErrors";
import { colourItems, ContextMenu, fieldItems, menuAt, type Menu, type MenuItem } from "./ContextMenu";
import { codePoints, colorRuns, hexColour, mapRange, paint, respliceColors, rgbColour, type CharColors } from "./colorRuns";

interface Props {
  info: DocumentInfo;
  page: number;
  line: OcrLine;
  script: string;
  zoom: number;
  onClose: () => void;
  /** An edit of this line was applied (phase 6). */
  /** note: the hidden text layer was not updated; doubtful: read again, the line does not say what it should */
  onCommitted?: (changes: Changes, note: string, doubtful: boolean) => void;
  onError?: (message: string) => void;
  /** Put a formula in place of the picture the line is in. */
  onFormula?: () => void;
  /** The line's reading was corrected (``ocr.correct``): show it with ``corrected``. */
  onCorrected?: (r: OcrCorrectResult) => void;
  /** The answer to the last correction of this line, for what it asks or offers. */
  corrected?: OcrCorrectResult;
  /** Opened from the page's right-click menu to correct the reading or add a word at once. */
  start?: "correct" | "lexicon";
}


function quadRect(q: number[][]): number[] {
  const xs = q.map((p) => p[0]), ys = q.map((p) => p[1]);
  return [Math.min(...xs), Math.min(...ys), Math.max(...xs), Math.max(...ys)];
}

const say = (r: Reason) =>
  t(r.key, r.vars && Object.fromEntries(Object.entries(r.vars).map(([k, v]) => [k, coreText(v)])));

/**
 * Recognised text of one line (plan section 5). Characters the model is not
 * sure about, or that belong to the other Chinese script, are marked and
 * their candidates listed; nothing is replaced automatically.
 */
export function OcrPopover({ info, page, line, script, zoom, onClose, onCommitted, onError, onFormula, onCorrected, corrected, start }: Props) {
  const [copied, setCopied] = useState(false);
  const [reading, setReading] = useState<string | null>(start === "correct" ? line.text : null);  // the corrected reading being written
  const [askRecord, setAskRecord] = useState(corrected?.ask_record ?? false);
  const [offered, setOffered] = useState(corrected?.suggestions ?? []);
  const [lexWord, setLexWord] = useState<string | null>(start === "lexicon" ? line.text.trim() : null);  // the word being added to the word list
  const [lexNote, setLexNote] = useState("");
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
  // Editing the line (phase 6): the first preview fits font, size and colour (a few seconds).
  const [text, setText] = useState(line.text);
  // text colour: one per character of the new text (null: its own), and the characters selected in the box
  const [colors, setColors] = useState<CharColors>(() => Array.from(line.text).map(() => null));
  const [sel, setSel] = useState<[number, number]>([0, 0]);
  const lastText = useRef(line.text);
  const changeText = (v: string) => {
    const before = lastText.current;
    lastText.current = v;
    setColors((c) => respliceColors(before, v, c));
    setText(v);
  };
  const runs = useMemo(() => colorRuns(colors), [colors]);
  const [menu, setMenu] = useState<Menu | null>(null);
  const editInput = useRef<HTMLInputElement>(null);
  const colourInput = useRef<HTMLInputElement>(null);
  // characters selected in the line as read above the box count too (people select them there)
  const readText = useRef<HTMLDivElement>(null);
  const typed = useRef(text);
  typed.current = text;
  // the characters selected in the line as read, as indexes into the box's text (null: none there)
  const readSel = (): [number, number] | null => {
    const s = window.getSelection(), box = readText.current;
    if (!s || !s.rangeCount || !box || s.isCollapsed) return null;
    const r = s.getRangeAt(0);
    if (!box.contains(r.startContainer) || !box.contains(r.endContainer)) return null;
    if (line.chars.length !== Array.from(line.text).length) return null;
    const at = (node: Node, offset: number) => {
      if (node === box) return offset;  // between the characters' spans
      const el = (node.nodeType === Node.TEXT_NODE ? node.parentElement : node as Element)?.closest("[data-i]");
      if (!el) return null;
      const i = Number(el.getAttribute("data-i"));
      return node.nodeType === Node.TEXT_NODE && offset >= (node.textContent ?? "").length ? i + 1 : i;
    };
    const lo = at(r.startContainer, r.startOffset), hi = at(r.endContainer, r.endOffset);
    return lo === null || hi === null ? null : mapRange(line.text, typed.current, lo, hi);
  };
  const readSelRef = useRef(readSel);
  readSelRef.current = readSel;
  useEffect(() => {
    const onChange = () => { const m = readSelRef.current(); if (m) setSel(m); };  // a click elsewhere keeps it
    document.addEventListener("selectionchange", onChange);
    return () => document.removeEventListener("selectionchange", onChange);
  }, []);
  const [grow, setGrow] = useState<Grow>(null); // which way the line gets longer; null: the side with room
  const [align, setAlign] = useState<Align>(null); // where a shorter text stands
  const [dragging, setDragging] = useState(false);
  // the paragraph the line is in: what no longer fits goes on to its next lines, or room left is filled
  // from them. Only when the user asks for it (ADR 0022)
  const [reflow, setReflow] = useState<"off" | "push" | "pull">("off");
  const [noParagraph, setNoParagraph] = useState(false);  // asked for, and the lines around do not make one
  const [ignoreStamp, setIgnoreStamp] = useState(false);  // the user judged there is no stamp here
  // "edit anyway": the user takes how it looks. For this line only. Never offered for a seal's own text or
  // a security pattern: LOCKED, see core/src/reglyph_core/render/locked.py
  const [force, setForce] = useState(false);
  // characters the line lacks: drawn with the font at once ("auto": from other lines only when the page was
  // read already), or cut from other lines after the whole page is read ("read", a minute on a slow computer)
  const [pageGlyphs, setPageGlyphs] = useState<"auto" | "read">("auto");
  // every changed character copied from the page into the line's cells, nothing drawn with a font:
  // for a fax's or typewriter's small print, whose letters no font matches
  const [copyGlyphs, setCopyGlyphs] = useState(false);
  const [cells, setCells] = useState<"auto" | "left" | "right">("auto");
  const [edit, setEdit] = useState<RasterPreviewResult | "busy" | "error" | null>(null);
  const over = useAllowOver(typeof edit === "object" ? edit : null);
  const allowOverflow = over.allowed;
  const [editError, setEditError] = useState<Reason | null>(null);  // why the last preview failed
  // Why this line can never be edited (the image it is in is refused, say a
  // picture used on other pages too): the box is then read-only, Copy still works.
  const vertical = line.orientation === 90;  // a column: it grows down, and is not moved or resized (ADR 0022)
  const [refusal, setRefusal] = useState<Reason | null>(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    // asked up front (quick: no font is fitted), so no edit is offered that can never be applied
    const abort = new AbortController();
    call("raster.check", { doc_id: info.doc_id, page, line }, { signal: abort.signal })
      .then((r) => { if (!r.editable) setRefusal(describeRasterReason(r.reason)); })
      .catch(() => {});  // the preview says why if it fails too
    return () => abort.abort();
  }, [info.doc_id, page, line]);
  // the user's own font for the new characters; for this line only (null: automatic)
  const [font, setFont] = useState<string | null>(null);
  // the line as an object: moved and resized with the pixels it has
  const [widthPct, setWidthPct] = useState("100");
  const [heightPct, setHeightPct] = useState("100");
  const [move, setMove] = useState<Move>({ x: 0, y: 0 });
  const style = useMemo(() => textStyle(widthPct, heightPct, null, move), [widthPct, heightPct, move]);
  const sizeAtDrag = useRef({ width: "100", height: "100" });
  const onScale = (factor: number, start: boolean) => {
    if (start) sizeAtDrag.current = { width: widthPct, height: heightPct };
    setWidthPct(scaledPercent(sizeAtDrag.current.width, factor));
    setHeightPct(scaledPercent(sizeAtDrag.current.height, factor));
  };
  const flow = style !== null || copyGlyphs ? "off" : reflow;
  const setFlow = (how: "off" | "push" | "pull") => { setEdit("busy"); setReflow(how); };
  const changed = text !== line.text || style !== null || runs.length > 0;
  // characters the new text has and the line does not: drawn with the font, unless the user frames one
  // on the page to be used instead (a fax's typewriter letters match no installed font)
  const missing = useMemo(() => [...new Set([...text].filter((c) => c.trim() && !line.text.includes(c)))],
    [text, line.text]);
  const [picked, setPicked] = useState<Record<string, number[]>>({});
  const [picking, setPicking] = useState<string | null>(null);
  const pickedGlyphs = useMemo(() => Object.entries(picked).filter(([c]) => missing.includes(c))
    .map(([char, rect]) => ({ char, rect })), [picked, missing]);
  const composing = useRef(false);
  const fontNames = typeof fonts === "object" ? fonts.candidates.slice(0, 3).map((c) => c.postscript_name) : [];
  useEffect(() => {
    if (composing.current || !changed || (!copyGlyphs && (typeof fonts !== "object" || !fonts.candidates.length))) {
      if (!changed) setEdit(null);
      return;
    }
    // A quick draft first, then (if the text stays the same) the full-quality
    // preview, which is also what committing reuses. Each keystroke cancels
    // whatever is still running; the core stops it part-way.
    const abort = new AbortController();
    let full: ReturnType<typeof setTimeout> | undefined;
    const preview = (draft: boolean) =>
      call("raster.preview", { doc_id: info.doc_id, page, line, text, grow, align, allow_overflow: allowOverflow,
                               ignore_stamp: ignoreStamp, force, fonts: fontNames, font: font ?? "", style, draft,
                               page_glyphs: pageGlyphs, picked_glyphs: pickedGlyphs, copy_glyphs: copyGlyphs, cells,
                               colors: runs, reflow: flow },
           { signal: abort.signal });
    const failed = (e: unknown) => {
      const f = rasterFailure(e);
      if (!f) return;  // cancelled
      if (isNoParagraph(e)) {  // the edit of the line alone is still there
        setNoParagraph(true);
        setReflow("off");
        return;
      }
      setEdit("error");
      setEditError(f.reason);
      if (f.final) setRefusal(f.reason);
    };
    const timer = setTimeout(() => {
      setEdit((e) => (e === null || e === "error" ? "busy" : e));
      preview(true)
        .then((r) => {
          if (abort.signal.aborted) return;
          setEdit(r);
          if (r.status !== "ok") return; // a refusal does not change with quality
          full = setTimeout(() => {
            preview(false).then((f) => { if (!abort.signal.aborted) setEdit(f); }).catch(failed);
          }, 400);
        })
        .catch(failed);
    }, 250);
    return () => { clearTimeout(timer); clearTimeout(full); abort.abort(); };
  }, [text, grow, align, allowOverflow, ignoreStamp, force, fonts, font, style, pageGlyphs, pickedGlyphs, copyGlyphs, cells, runs, flow]); // eslint-disable-line react-hooks/exhaustive-deps

  async function apply(acknowledge = false) {
    setBusy(true);
    try {
      const r = await call("raster.commit", { doc_id: info.doc_id, page, line, text, grow, align,
                                              allow_overflow: allowOverflow, ignore_stamp: ignoreStamp, force,
                                              fonts: fontNames, font: font ?? "", style,
                                              // exactly what the preview shown did
                                              page_glyphs: typeof edit === "object" && edit
                                                ? (edit.page_glyphs === "used" ? "read" : "off") : pageGlyphs,
                                              picked_glyphs: pickedGlyphs, copy_glyphs: copyGlyphs, cells,
                                              colors: runs, reflow: flow, acknowledge_signature: acknowledge });
      if (r.status === "ok") onCommitted?.(r.changes, r.detail, r.doubtful);
      else setEdit({ status: r.status as RasterPreviewResult["status"], detail: r.detail, overflow_px: r.overflow_px,
                     in_cell: typeof edit === "object" && !!edit?.in_cell,
                     layout: null, banked: 0, library: "", doubtful: false, file: null, rect: null, w: null, h: null, page_glyphs: "none",
                     can_push: false, can_pull: false });
    } catch (e) {
      if (e instanceof RpcError && e.code === ErrorCode.SIGNATURE_NOT_ACKNOWLEDGED) {
        if (await ask(t("signedConfirm"), { title: t("signedConfirmTitle"), kind: "warning" })) {
          setBusy(false);
          return apply(true);
        }
      } else {
        const f = rasterFailure(e);
        if (f?.final) setRefusal(f.reason);
        else if (f) onError?.(say(f.reason));
      }
    } finally {
      setBusy(false);
    }
  }
  const onKey = (e: KeyboardEvent<HTMLInputElement>) => {
    if (e.nativeEvent.isComposing) return;
    if (e.key === "Enter" && canApply) { e.preventDefault(); void apply(); }
    else if (e.key === "Escape") { e.preventDefault(); onClose(); }
  };
  const editOk = typeof edit === "object" && edit !== null && edit.status === "ok";
  const canApply = !busy && !refusal && changed && (  // empty: the line is erased
    editOk ||
    (typeof edit === "object" && edit !== null && edit.status === "overflow" && allowOverflow && flow === "off"));
  const editBox = typeof edit === "object" && edit?.file && edit.rect ? userRectToCss(info, page, edit.rect, zoom) : null;

  const box = userRectToCss(info, page, quadRect(line.quad), zoom);
  const last = typeof edit === "object" && edit?.layout ? edit.layout : null;
  const used = last ?? (grow === "left" ? "align_right" : "align_left");
  const ratio = flow === "off" ? lengthRatio(line.text, text) : 1;  // pushed on: the line keeps its edge
  const grown = vertical ? 1 : used === "align_left" || used === "align_right" ? boxLength(1, ratio) : 1;  // the frame follows
  const others = useOtherText(info, page, quadRect(line.quad), zoom);
  const shift = used === "align_right" ? box.width * (1 - grown) : 0;  // it grows to the left
  const shown = objectOnScreen("align_left", "right", { ...box, left: box.left + shift, width: box.width * grown,
    height: vertical && text ? box.height * ratio : box.height }, widthPct, heightPct, null, move, zoom);
  const low = Math.max(shown.top + shown.height, style && editBox ? editBox.top + editBox.height : 0);
  const pop = useInView({ ...box, top: shown.top, height: low - shown.top }, vertical);
  const flagged = line.chars.filter((c) => c.flags.some((f) => f !== "corrected"));
  const isCorrected = line.chars.some((c) => c.flags.includes("corrected"));
  const correct = async () => {
    if (reading === null || !reading.trim()) return;
    try {
      const r = await call("ocr.correct", { doc_id: info.doc_id, page, line, text: reading });
      setReading(null);
      onCorrected?.(r);
    } catch (e) { onError?.(errorText(e)); }
  };
  const keepRecord = async (on: boolean) => {
    try { await call("corrections.set", { enabled: on }); setAskRecord(false); } catch (e) { onError?.(errorText(e)); }
  };
  const addOffered = async (word: string) => {
    try {
      const r = await call("lexicon.add", { word });
      setOffered((o) => o.filter((s) => s.line !== word));
      setLexNote(t(r.added ? "lexiconAdded" : "lexiconThere"));
    } catch (e) { onError?.(errorText(e)); }
  };
  const cross = line.chars.filter((c) => c.flags.includes("cross_script"));
  const listed = line.chars.filter((c) => c.flags.includes("lexicon") && !c.flags.includes("cross_script"));
  const chosen = line.chars.filter((c) => c.flags.includes("other_reading") && !c.flags.includes("lexicon"));
  const startWord = () => {
    const sel = window.getSelection()?.toString().trim() ?? "";
    setLexWord(sel.length >= 2 && line.text.includes(sel) ? sel : line.text.trim());
    setLexNote("");
  };
  const addWord = async () => {
    if (!lexWord || lexWord.trim().length < 2) return;
    try {
      const r = await call("lexicon.add", { word: lexWord.trim() });
      setLexNote(t(r.added ? "lexiconAdded" : "lexiconThere"));
      setLexWord(null);
    } catch (e) { onError?.(errorText(e)); }
  };
  const copy = async () => {
    try { await navigator.clipboard.writeText(line.text); setCopied(true); } catch { setCopied(false); }
  };
  const fitBox = typeof fit === "object" && fit ? userRectToCss(info, page, fit.rect, zoom) : null;
  const fitColour = typeof fit === "object" && fit ? rgbColour(fit.color) : null;
  const selColour = sel[0] === sel[1] ? colors.find((c) => c) ?? null : colors[Math.min(...sel)] ?? null;

  // right-click: colours for the characters selected (or the whole line), the box's own editing, the reading
  const canColour = !refusal && !!onCommitted && style === null;
  const openMenu = (e: ReactMouseEvent) => {
    const target = e.target as HTMLElement;
    const field = target.closest("input, select, textarea");
    if (field && field !== editInput.current) { e.stopPropagation(); return; }  // the system's own menu
    const fromBox = field === editInput.current && !refusal;
    // the right-click may have just selected a word (macOS): what is selected now, not at the last event
    const box = editInput.current;
    const now: [number, number] = fromBox && box
      ? [codePoints(box.value, box.selectionStart ?? 0), codePoints(box.value, box.selectionEnd ?? 0)]
      : readSel() ?? sel;
    setSel(now);
    const [lo, hi] = [Math.min(...now), Math.max(...now)];
    const selected = lo === hi ? "" : Array.from(text).slice(lo, hi).join("");
    const items: MenuItem[] = [];
    if (canColour) {
      items.push(...colourItems((rgb) => setColors((c) => paint(c, lo, hi, rgb)), () => colourInput.current?.click(),
                                runs.length > 0), "-");
    }
    items.push(...(fromBox && box ? fieldItems(box, changeText, onError)
      : [selected
        ? { label: t("menuCopyChars"), onSelect: () => void navigator.clipboard.writeText(selected) }
        : { label: t("copy"), onSelect: () => void copy() }]));
    items.push("-",
      { label: t("menuCorrect"), onSelect: () => setReading(line.text) },
      { label: t("menuLexicon"), onSelect: () => {
        setLexWord(selected.trim().length >= 2 ? selected.trim() : line.text.trim());
        setLexNote("");
      } });
    setMenu(menuAt(e, items, lo === hi ? t("menuLine") : t("rasterColorChars", { n: hi - lo })));
  };
  return (
    <>
      {picking && <BoxPicker info={info} page={page} zoom={zoom} hint={t("glyphPickHint", { char: picking })}
        onPick={(rect) => { setPicked((m) => ({ ...m, [picking]: rect })); setPicking(null); }}
        onCancel={() => setPicking(null)} />}
      {editBox && typeof edit === "object" && edit?.file && (
        <img className="edit-preview" src={previewUrl(edit.file)} alt="" draggable={false} style={editBox} />
      )}
      {!editBox && fitBox && showFit && typeof fit === "object" && fit && (
        <img className="edit-preview" src={previewUrl(fit.file)} alt="" draggable={false} style={fitBox} />
      )}
      {style !== null && <div className="ocr-line" style={box} />}
      {vertical ? <div className="ocr-line" style={shown} /> : <TextObject shown={shown} layout="align_left" end="right" zoom={zoom} move={move} onMove={setMove} onScale={onScale}
        others={others} onDragging={setDragging} disabled={refusal !== null || !onCommitted} />}
      {flagged.map((c, i) => (
        <div key={i} className={`ocr-flag ${c.flags.includes("cross_script") ? "cross" : ""}`}
          style={userRectToCss(info, page, quadRect(c.quad), zoom)} title={c.alternatives.join(" ")} />
      ))}
      <div className={`edit-popover ${dragging ? "aside" : ""} ${vertical ? "beside" : ""}`} ref={pop.ref} style={pop.style}
        onClick={(e) => e.stopPropagation()} onContextMenu={openMenu} role="dialog" aria-label={t("ocrTitle")}>
        <div className="row small meta-row">
          <strong>{t("ocrTitle")}</strong>
          {onFormula && <button onClick={onFormula} title={t("toFormulaHint")}>{t("toFormula")}</button>}
          <span className="meta">{t("ocrConfidence", { pct: Math.round(line.confidence * 100) })}
            {script !== "und" && <> · {t(script === "zh-Hant" ? "scriptHant" : "scriptHans")}</>}</span>
        </div>
        <div className="ocr-text" ref={readText} lang={script === "und" ? undefined : script}>
          {line.chars.map((c, i) => (
            <span key={i} data-i={i} className={c.flags.includes("cross_script") ? "cross" : c.flags.length ? "low" : ""}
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
        {listed.length > 0 && (
          <div className="row small muted">
            {t("ocrLexicon", { chars: listed.map((c) => `${c.alternatives[0] ?? ""}→${c.char}`).join("、") })}
          </div>
        )}
        {chosen.length > 0 && (
          <div className="row small muted">
            {t("ocrOtherReading", { chars: chosen.map((c) => `${c.alternatives[0] ?? ""}→${c.char}`).join("、") })}
          </div>
        )}
        {flagged.length > cross.length + listed.length + chosen.length && <div className="row small muted">{t("ocrLowConfidence")}</div>}
        {isCorrected && <div className="row small muted">{t("ocrCorrected")}{corrected?.recorded && <> · {t("ocrRecorded")}</>}</div>}
        {askRecord && (
          <div className="row small status">
            <span>{t("recordAsk")}</span>
            <button className="primary" onClick={() => void keepRecord(true)}>{t("recordKeep")}</button>
            <button onClick={() => void keepRecord(false)}>{t("recordNo")}</button>
          </div>
        )}
        {offered.map((s) => (
          <div key={s.line} className="row small status">
            <span>{t("lexiconOffer", { wrong: s.wrong, right: s.right, count: s.count })}</span>
            <button className="primary" onClick={() => void addOffered(s.line)}>{t("lexiconAddOk")}</button>
            <button onClick={() => setOffered((o) => o.filter((x) => x !== s))}>{t("no")}</button>
          </div>
        ))}
        {reading !== null && (
          <div className="row small">
            <input value={reading} onChange={(e) => setReading(e.target.value)} aria-label={t("ocrCorrectLabel")} spellCheck={false}
              lang={script === "und" ? undefined : script}
              onKeyDown={(e) => {
                if (e.nativeEvent.isComposing) return;
                if (e.key === "Enter") void correct();
                if (e.key === "Escape") { e.stopPropagation(); setReading(null); }
              }} autoFocus />
            <button className="primary" disabled={!reading.trim() || reading === line.text} onClick={() => void correct()}>{t("ocrCorrectOk")}</button>
            <button onClick={() => setReading(null)}>{t("cancel")}</button>
          </div>
        )}
        {lexWord === null ? (
          <div className="row small">
            {reading === null && onCorrected && (
              <button onClick={() => setReading(line.text)} title={t("ocrCorrectHint")}>{t("ocrCorrect")}</button>
            )}
            <button onClick={startWord} title={t("lexiconAddHint")}>{t("lexiconAdd")}</button>
            {lexNote && <span className="muted">{lexNote}</span>}
          </div>
        ) : (
          <div className="row small">
            <input value={lexWord} onChange={(e) => setLexWord(e.target.value)} aria-label={t("lexiconWord")} spellCheck={false}
              onKeyDown={(e) => { if (e.key === "Enter") void addWord(); if (e.key === "Escape") setLexWord(null); }} autoFocus />
            <button className="primary" disabled={lexWord.trim().length < 2} onClick={() => void addWord()}>{t("lexiconAddOk")}</button>
            <button onClick={() => setLexWord(null)}>{t("cancel")}</button>
          </div>
        )}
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
        <div className="ocr-edit">
          <div className="row">
            <input ref={editInput} value={refusal ? line.text : text} aria-label={t("editTitle")} spellCheck={false}
              readOnly={refusal !== null} title={refusal ? say(refusal) : undefined}
              onChange={(e) => changeText(e.target.value)} onKeyDown={onKey}
              onSelect={(e) => {
                const el = e.currentTarget;
                setSel([codePoints(el.value, el.selectionStart ?? 0), codePoints(el.value, el.selectionEnd ?? 0)]);
              }}
              onCompositionStart={() => { composing.current = true; }}
              onCompositionEnd={(e) => { composing.current = false; changeText(e.currentTarget.value); }} />
            <button className="primary" disabled={!canApply} onClick={() => void apply()}>{t("apply")}</button>
          </div>
          {/* what the check says, right under the text: at the end it would be below the window */}
          {refusal && <div className="row small status overflow" role="status">{say(refusal)}</div>}
          {typeof edit === "object" && edit && edit.status === "complex_background" &&
            <div className="row small status overflow">{t("rasterComplex")}</div>}
          {typeof edit === "object" && edit && edit.status === "security_pattern" &&
            <div className="row small status overflow">{t("rasterPattern")}</div>}
          {typeof edit === "object" && edit && edit.status === "vertical" &&
            <div className="row small status overflow">{t("rasterVertical")}</div>}
          {typeof edit === "object" && edit && edit.status === "unread" &&
            <div className="row small status overflow">{t("rasterUnread")}</div>}
          {typeof edit === "object" && edit && edit.status === "no_change" &&
            <div className="row small status overflow">{t("rasterNoChange")}</div>}
          {!refusal && !force && typeof edit === "object" && edit && canForce(edit.status) &&
            <div className="row small"><button title={t("editAnywayHint")} onClick={() => setForce(true)}>{t("editAnyway")}</button></div>}
          {force && <div className="row small muted">{t("editedAnyway")}</div>}
          {typeof edit === "object" && edit && edit.status === "seal_text" &&
            <div className="row small status overflow">{t("ocrSeal")}</div>}
          {typeof edit === "object" && edit && edit.status === "stamp" && (<>
            <div className="row small status overflow">{t("rasterStamp")}</div>
            {!ignoreStamp && <div className="row small"><button onClick={() => setIgnoreStamp(true)}>{t("notAStamp")}</button></div>}
            <div className="row small muted">{t("stampLiftHint")}</div>
          </>)}
          {ignoreStamp && <div className="row small muted">{t("stampIgnored")}</div>}
          {typeof edit === "object" && edit && flow !== "off" && (edit.status === "overflow" || edit.status === "paragraph") &&
            <div className="row small status overflow" role="status">{say(describeReflow(edit.detail))}</div>}
          {editOk && typeof edit === "object" && edit?.doubtful &&
            <div className="row small status doubtful" role="status">{t("rasterDoubtful")}</div>}
          {typeof edit === "object" && edit && edit.status === "ok" && flow === "off" && edit.can_push && !noParagraph &&
            <div className="row small muted">{t("pastEdge")}</div>}
          {typeof edit === "object" && edit && edit.status === "overflow" && flow === "off" &&
            <div className="row small status overflow" role="status">{t(edit.in_cell ? "rasterOverCell" : "rasterOverflow", { px: Math.round(edit.overflow_px) })}</div>}
          {!refusal && flow === "off" && <AllowOver {...over} />}
          {!refusal && !noParagraph && (flow !== "off" || (typeof edit === "object" && edit && edit.can_push)) && flow !== "pull" &&
            <label className="row small"><input type="checkbox" checked={flow === "push"}
              onChange={(e) => setFlow(e.target.checked ? "push" : "off")} />{t("pushToNext")}</label>}
          {!refusal && !noParagraph && (flow === "pull" || (flow === "off" && typeof edit === "object" && edit && edit.can_pull)) &&
            <label className="row small"><input type="checkbox" checked={flow === "pull"}
              onChange={(e) => setFlow(e.target.checked ? "pull" : "off")} />{t("pullFromNext")}</label>}
          {noParagraph && <div className="row small muted" role="status">{t("rasterNoParagraph")}</div>}
          {edit === "error" && !refusal && (
            <div className="row small muted">{editError ? say(editError) : t("reproduceFailed")}</div>)}
          {!refusal && onCommitted && !vertical && (
            <div className="row small">
              <label title={t("copyGlyphsHint")}>
                <input type="checkbox" checked={copyGlyphs} onChange={(e) => setCopyGlyphs(e.target.checked)} /> {t("copyGlyphs")}
              </label>
              {copyGlyphs && (["auto", "left", "right"] as const).map((c) => (
                <button key={c} aria-pressed={cells === c} onClick={() => setCells(c)}>
                  {t(c === "auto" ? "cellsAuto" : c === "left" ? "cellsLeft" : "cellsRight")}</button>
              ))}
            </div>
          )}
          {!refusal && onCommitted && (
            <div className="row small">
              <label title={style !== null ? t("rasterColorMoved") : t("rasterColorHint")}>{t("textColor")}{" "}
                <input ref={colourInput} type="color" disabled={style !== null} value={hexColour(selColour ?? fitColour ?? [0, 0, 0])}
                  onChange={(e) => setColors((c) => paint(c, sel[0], sel[1], rgbColour(e.target.value)))} /></label>
              <span className="muted">{sel[0] === sel[1] ? t("rasterColorLine")
                : t("rasterColorChars", { n: Math.abs(sel[1] - sel[0]) })}</span>
              {runs.length > 0 && (
                <button onClick={() => setColors((c) => paint(c, sel[0], sel[1], null))}>{t("textColorBack")}</button>)}
            </div>
          )}
          {!refusal && onCommitted && missing.length > 0 && (
            <div className="row small picked-glyphs">
              <span className="muted" title={t("glyphsMissingHint")}>{t("glyphsMissing")}</span>
              {missing.map((c) => (
                <span key={c}>
                  <code>{c}</code>{" "}
                  {picked[c] ? (<>
                    <span className="muted">{t("glyphPicked")}</span>{" "}
                    <button onClick={() => setPicking(c)}>{t("glyphRepick")}</button>
                    <button title={t("glyphDrop")} onClick={() => setPicked(({ [c]: _gone, ...rest }) => rest)}>×</button>
                  </>) : <button onClick={() => setPicking(c)}>{t("glyphPick")}</button>}
                </span>
              ))}
            </div>
          )}
          {!refusal && onCommitted && (
            <div className="row small">
              {text === ""
                ? <span className="muted">{t("deleteLineHint")}</span>
                : <button title={t("deleteLineTitle")} onClick={() => setText("")}>{t("deleteLine")}</button>}
            </div>
          )}
          <div className="row small wrap">
            {!vertical && flow === "off" && <GrowControl value={grow} used={ratio > 1 ? last : null} disabled={refusal !== null} onChange={setGrow} />}
            {!vertical && flow === "off" && <AlignControl value={align} disabled={refusal !== null} onChange={setAlign} />}
            {edit === "busy" && <span className="muted">{t("rasterFitting")}</span>}
            {editOk && typeof edit === "object" && edit && edit.banked > 0 &&
              <span className="muted">{t("rasterBanked", { n: edit.banked })}</span>}
            {editOk && typeof edit === "object" && edit && edit.library &&
              <span className="muted" title={t("rasterLibraryHint")}>{t("rasterLibrary", { chars: edit.library })}</span>}
            {edit === "busy" && pageGlyphs === "read" && <span className="muted">{t("pageGlyphsReading")}</span>}
            {editOk && typeof edit === "object" && edit && edit.page_glyphs === "available" && pageGlyphs === "auto" &&
              <button title={t("pageGlyphsHint")} onClick={() => setPageGlyphs("read")}>{t("pageGlyphsRead")}</button>}
          </div>
          {!refusal && !vertical && (
            <div className="row small sizes">
              <label>{t("textWidth")}{" "}
                <input type="number" min={MIN_PERCENT} max={MAX_PERCENT} step={5} value={widthPct}
                  onChange={(e) => setWidthPct(e.target.value)} onBlur={() => setWidthPct(clampPercent(widthPct))} />%</label>
              <label>{t("textHeight")}{" "}
                <input type="number" min={MIN_PERCENT} max={MAX_PERCENT} step={5} value={heightPct}
                  onChange={(e) => setHeightPct(e.target.value)} onBlur={() => setHeightPct(clampPercent(heightPct))} />%</label>
            </div>
          )}
          {(move.x !== 0 || move.y !== 0) && <MoveRow move={move} onMove={setMove} />}
          <FallbackFontSelect text={text} preferredFont={font} onChange={setFont} disabled={busy || refusal !== null}
            label={t("rasterFont")} />
        </div>
        <div className="row small">
          <span className="spacer" />
          <button onClick={() => void copy()}>{copied ? t("copied") : t("copy")}</button>
          <button onClick={onClose}>{t("close")}</button>
        </div>
      </div>
      <ContextMenu menu={menu} onClose={() => setMenu(null)} />
    </>
  );
}
