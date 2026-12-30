import { useCallback, useEffect, useRef, useState } from "react";
import { open as openDialog, save as saveDialog } from "@tauri-apps/plugin-dialog";
import { getCurrentWebview } from "@tauri-apps/api/webview";
import { getCurrentWindow } from "@tauri-apps/api/window";
import { listen } from "@tauri-apps/api/event";
import { DocumentView, type DocumentViewHandle } from "./canvas/DocumentView";
import { stepZoom, type ZoomMode } from "./canvas/zoom";
import type { PickMode } from "./canvas/PageView";
import { quantiseScale, userRectToView } from "./canvas/tiles";
import {
  call, core, ErrorCode, exitApp, launchConfig, onCoreFailed, onCoreRestarted, RpcError, setMenuLocale, setUnsaved,
  takeOpenRequests, updates, type DocumentInfo,
} from "./rpc/client";
import type { AddedText, Changes, Plugin, Cover, FindMatch, History, OcrCorrectResult, OcrFindMatch, OcrLine, Selection, SplitObject } from "./rpc/protocol.gen";
import { CoverPopover } from "./edit/CoverRows";
import { TextBoxes } from "./edit/TextBoxes";
import { AddTextPopover, type Adding, type AddTextHandle } from "./edit/AddTextPopover";
import { EditPopover } from "./edit/EditPopover";
import { ObjectTool } from "./edit/ObjectTool";
import { FontsPanel } from "./edit/FontsPanel";
import { HistoryPanel } from "./edit/HistoryPanel";
import { OcrPopover } from "./edit/OcrPopover";
import { ClipTool, type Clip } from "./edit/ClipTool";
import { ContextMenu, menuAt, type Menu, type MenuItem } from "./edit/ContextMenu";
import { PLUGIN_EXT, PluginsPanel } from "./edit/PluginsPanel";
import { PasswordDialog, withPassword, type AskPassword, type PasswordRequest } from "./PasswordDialog";
import { CompareBar } from "./edit/CompareBar";
import { stepPlace, useDifferences } from "./edit/compare";
import { SearchPanel } from "./edit/SearchPanel";
import { userRectToCss, viewToUser } from "./edit/geometry";
import { runBench } from "./bench";
import { ask, message } from "./dialogs";
import { coreText, errorText, getLocale, LANGUAGES, setLanguage, t, useLanguage, type Language, setPluginLanguages } from "./i18n";

const EXTENSIONS = ["pdf", "png", "jpg", "jpeg", "tif", "tiff", "webp", "bmp"];
const PROJECT_EXT = "reglyph";
const EMPTY_HISTORY: History = { edits: [], can_undo: false, can_redo: false };
const NO_FIELDS: number[][] = [];
const isMac = navigator.userAgent.includes("Mac");
const MOD = isMac ? "⌘" : "Ctrl+";

type Banner = { kind: "info" | "warn" | "error"; text: string } | null;
type Opening = { name: string; pct: number | null; abort: AbortController } | null;

const baseName = (p: string) => p.split(/[\\/]/).pop() || p;

/** Compare a saved copy with the original; a short verdict for the save banner.
 *  "error" only when the check found a problem or failed; a copy in a format
 *  that cannot be read back, or a stopped check, is said as such. */
async function verifySaved(docId: string, path: string): Promise<{ kind: "info" | "error"; text: string }> {
  const pages = (ns: number[]) => [...new Set(ns)].sort((x, y) => x - y).map((n) => n + 1).join(", ");
  try {
    const v = await call("session.verify", { doc_id: docId, path });
    if (v.unchecked) return { kind: "info", text: t("verifyUnchecked", { why: coreText(v.unchecked) }) };
    if (v.cancelled) return { kind: "info", text: t("verifyCancelled") };
    if (v.mismatch) return { kind: "error", text: t("verifyMismatch", { why: coreText(v.mismatch) }) };
    if (v.ok) return { kind: "info", text: t(v.edits ? "verifyOk" : "verifyUnchanged") };
    const parts: string[] = [];
    if (v.outside.length) parts.push(t("verifyOutside", { pages: pages(v.outside.map((o) => o.page)) }));
    if (v.text.length) parts.push(t("verifyText", { pages: pages(v.text.map((x) => x.page)) }));
    return { kind: "error", text: parts.join(" ") || t("verifyFailed") };
  } catch (e) {
    if (e instanceof RpcError && e.code === ErrorCode.CANCELLED) return { kind: "info", text: t("verifyCancelled") };
    return { kind: "error", text: t("verifyFailed") };
  }
}

function describe(e: unknown, name: string): string {
  if (e instanceof RpcError) {
    if (e.code === ErrorCode.NOT_FOUND) return t("errNotFound", { name });
    if (e.code === ErrorCode.UNSUPPORTED) return t("errUnsupported", { name });
    if (e.code === ErrorCode.NEEDS_PASSWORD) return t("errPassword", { name });
    if (e.code === ErrorCode.SOURCE_CHANGED) return t("errSourceChanged", { name });
  }
  return t("error", { msg: errorText(e) });
}

export function App() {
  const language = useLanguage();  // draws the whole interface again when it changes
  const [info, setInfo] = useState<DocumentInfo | null>(null);
  const [path, setPath] = useState<string | null>(null);
  const [opening, setOpening] = useState<Opening>(null);
  const [banner, setBanner] = useState<Banner>(null);
  const [mode, setMode] = useState<ZoomMode>({ kind: "fit-width" });
  const [zoom, setZoom] = useState(1);
  const [page, setPage] = useState(0);
  const [pageInput, setPageInput] = useState("1");
  const [epoch, setEpoch] = useState(0);
  const [dragging, setDragging] = useState(false);
  const [benchOut, setBenchOut] = useState<string | null>(null);
  const [selection, setSelection] = useState<Selection | null>(null);
  const [picked, setPicked] = useState<SplitObject | null>(null);  // a picture or line of a rebuilt page (ADR 0015)
  const [wholeText, setWholeText] = useState(false); // the selection is a whole piece of text, not a word
  // drawings hiding the clicked text: shown with the selection, or alone when it has none
  const [covers, setCovers] = useState<{ page: number; list: Cover[] } | null>(null);
  const [history, setHistory] = useState<History>(EMPTY_HISTORY);
  const [revs, setRevs] = useState<Record<number, number>>({});
  const [showHistory, setShowHistory] = useState(true);
  const [showBoxes, setShowBoxes] = useState(true);
  // false on a slow computer (no AVX2, or two CPUs): a scanned page is read only when asked
  const [readAhead, setReadAhead] = useState(true);
  const readAheadRef = useRef(true);
  readAheadRef.current = readAhead;
  const [dirty, setDirty] = useState(false);
  const [ocr, setOcr] = useState<{ page: number; line: OcrLine; script: string; corrected?: OcrCorrectResult;
    start?: "correct" | "lexicon" } | null>(null);
  // where the text of scanned pages stands: the lines, or boxes with no text until they are read
  const [ocrPages, setOcrPages] = useState<Record<number, Pick<OcrLine, "quad" | "text">[]>>({});
  // text being added where there was none, and the tool that adds it wherever is clicked next
  const [adding, setAdding] = useState<Adding | null>(null);
  const [placing, setPlacing] = useState(false);
  const [clipping, setClipping] = useState(false);  // copying, cutting or erasing a part of a page
  const [clipboard, setClipboard] = useState<Clip | null>(null);  // what Copy or Cut holds, across pages
  // a rebuild shown before it is kept: Apply keeps it, Cancel undoes it; "original" shows the page as it was
  type Review = { doc_id: string; steps: number; text: string; original: boolean; busy: boolean };
  const [review, setReview] = useState<Review | null>(null);
  const reviewing = useRef(false);
  reviewing.current = !!review;
  const addText = useRef<AddTextHandle>(null);
  const addingKey = useRef(0);
  // the optional parts of the core: whether formulas can be set
  const [plugins, setPlugins] = useState<Plugin[]>([]);
  const formulas = plugins.some((p) => p.name === "formula" && p.installed && p.enabled && p.available);
  const [showPlugins, setShowPlugins] = useState(false);
  const notePlugins = useCallback((list: Plugin[]) => { setPluginLanguages(list); setPlugins(list); }, []);
  // the blanks of the page on screen to fill in (user space), in reading order
  const [fields, setFields] = useState<{ key: string; rects: number[][] }>({ key: "", rects: [] });
  // "doc_id:page" -> the page is a scan; each page judged by itself (a PDF can mix both)
  const [scanPages, setScanPages] = useState<Record<string, boolean>>({});
  const askedScan = useRef(new Set<string>());
  const [recognizing, setRecognizing] = useState<{ page: number; abort: AbortController } | null>(null);
  const readAbort = useRef<AbortController | null>(null);
  const revsRef = useRef(revs);
  revsRef.current = revs;
  const boxesOf = useRef<Record<number, number>>({});  // the revision of a page its boxes were found in
  const autoRead = useRef(new Set<number>());  // scanned pages read without being asked: once each
  const [searching, setSearching] = useState(false);
  const [showFonts, setShowFonts] = useState(false);
  const [hits, setHits] = useState<FindMatch[]>([]);
  const [imageHits, setImageHits] = useState<OcrFindMatch[]>([]);
  const view = useRef<DocumentViewHandle>(null);
  // each page as opened beside it as edited; ``mode``: the zoom to go back to
  const [compare, setCompare] = useState<{ doc_id: string; mode: ZoomMode; at: { page: number; rect: number[] } | null } | null>(null);
  const comparing = !!compare && compare.doc_id === info?.doc_id;
  const { places, busy: comparingBusy } = useDifferences(info, revs, comparing, page,
    (e) => setBanner({ kind: "error", text: t("error", { msg: errorText(e) }) }));
  const placeAt = places.findIndex((p) => p.rect === compare?.at?.rect);
  const toggleCompare = () => {
    if (!info) return;
    if (comparing) { setMode(compare.mode); setCompare(null); return; }
    setCompare({ doc_id: info.doc_id, mode, at: null });
    setMode({ kind: "fit-width" });  // both copies of the page in view
  };
  const stepCompare = (dir: 1 | -1) => {
    const i = stepPlace(places, placeAt < 0 ? null : placeAt, dir, page);
    if (i === null || !compare || !info) return;
    const at = places[i];
    setCompare({ ...compare, at });
    const v = userRectToView(info.pages[at.page].to_view, at.rect);
    view.current?.scrollToSpot(at.page, v.x + v.w / 2, v.y + v.h / 2);
  };
  const placesOn = (pg: number) => (info && comparing ? places.filter((p) => p.page === pg).map((p) => (
    <div key={p.rect.join("_")} className={`changed-place${p.rect === compare.at?.rect ? " current" : ""}`}
      style={userRectToCss(info, pg, p.rect, zoom)} />
  )) : null);
  const dirtyRef = useRef(false);
  dirtyRef.current = dirty;
  const current = useRef<{ info: DocumentInfo | null; path: string | null }>({ info: null, path: null });
  current.current = { info, path };

  const [passwordAsk, setPasswordAsk] = useState<PasswordRequest | null>(null);
  const askPassword = useCallback<AskPassword>((name, wrong) => new Promise((resolve) =>
    setPasswordAsk({ name, wrong, resolve: (v) => { setPasswordAsk(null); resolve(v); } })), []);

  const openPath = useCallback(async (p: string, quiet = false): Promise<DocumentInfo | null> => {
    let opened: DocumentInfo | null = null;
    const name = baseName(p);
    const abort = new AbortController();
    setOpening((prev) => { prev?.abort.abort(); return { name, pct: null, abort }; });
    try {
      const d = await withPassword(name, (password) => core.open(p, {
        signal: abort.signal,
        onProgress: (pr) => setOpening((o) => (o && o.abort === abort
          ? { ...o, pct: Math.round((100 * pr.done) / Math.max(1, pr.total)) } : o)),
      }, password), askPassword);
      if (!d) return null;  // no password given: nothing changes
      const prev = current.current.info;
      if (prev && prev.doc_id !== d.doc_id) void core.close(prev.doc_id).catch(() => undefined);
      setInfo(d);
      setPath(p);
      opened = d;
      if (!quiet) {
        setBanner(null); setPage(0); setPageInput("1"); setMode({ kind: "fit-width" });
        setSelection(null); setPicked(null); setCovers(null); setHistory(EMPTY_HISTORY); setRevs({}); setDirty(false);
        readAbort.current?.abort(); autoRead.current.clear();
        setOcr(null); setOcrPages({}); setAdding(null); setPlacing(false);
        // Unsaved edits from a session that ended without saving (AppleScript quit, logout, crash)
        if (d.recovery_edits > 0) {
          const restore = await ask(t("recoverPrompt", { n: d.recovery_edits, name: d.name }),
                                    { title: t("recoverTitle"), kind: "info" });
          if (restore) {
            const c = await call("project.recover", { doc_id: d.doc_id });
            applyChangesRef.current(c);
          } else {
            await call("project.discard_recovery", { doc_id: d.doc_id });
          }
        }
      }
    } catch (e) {
      if (!(e instanceof RpcError && e.code === ErrorCode.CANCELLED)) setBanner({ kind: "error", text: describe(e, name) });
    } finally {
      setOpening((o) => (o && o.abort === abort ? null : o));
    }
    return opened;
  }, [askPassword]);

  const applyChangesRef = useRef<(c: Changes) => void>(() => undefined);
  const applyChanges = useCallback((c: Changes) => {
    setHistory(c.history);
    setRevs((r) => {
      const next = { ...r };
      for (const [k, v] of Object.entries(c.page_revs)) next[Number(k)] = v;
      return next;
    });
    if (Object.keys(c.page_revs).length) setDirty(true);
  }, []);
  applyChangesRef.current = applyChanges;

  const discardRecovery = useCallback(async () => {
    const d = current.current.info;
    if (d) await call("project.discard_recovery", { doc_id: d.doc_id }).catch(() => undefined);
  }, []);

  const openProject = useCallback(async (p: string) => {
    try {
      const r = await withPassword(baseName(p), (password) =>
        call("project.open", password === undefined ? { path: p } : { path: p, password }), askPassword);
      if (!r) return;
      setInfo(r.info); setPath(null); setBanner(null); setSelection(null); setPicked(null); setCovers(null); setRevs({});
      setPage(0); setPageInput("1"); setMode({ kind: "fit-width" });
      applyChanges(r.changes);
      setDirty(false);
    } catch (e) {
      setBanner({ kind: "error", text: describe(e, baseName(p)) });
    }
  }, [applyChanges, askPassword]);

  const openAny = useCallback(async (p: string) => {
    // Opening another file drops the current edits: ask first (Finder, drag and drop, ⌘O alike).
    if (dirtyRef.current) {
      if (!(await ask(t("unsavedOpen"), { title: t("unsavedTitle"), kind: "warning" }))) return;
      await discardRecovery();
      setDirty(false);
    }
    if (p.toLowerCase().endsWith(`.${PROJECT_EXT}`)) void openProject(p);
    else void openPath(p);
  }, [openPath, openProject, discardRecovery]);

  const pickFile = useCallback(async () => {
    const p = await openDialog({ title: t("openTitle"), multiple: false, directory: false,
                                 filters: [{ name: t("fileFilter"), extensions: [...EXTENSIONS, PROJECT_EXT] }] });
    if (typeof p === "string") void openAny(p);
  }, [openAny]);

  const closeFile = useCallback(async () => {
    const d = current.current.info;
    if (!d) return;
    if (dirtyRef.current) {
      if (!(await ask(t("unsavedClose"), { title: t("unsavedTitle"), kind: "warning" }))) return;
      await discardRecovery();
    }
    if (current.current.info?.doc_id !== d.doc_id) return;  // another file was opened meanwhile
    readAbort.current?.abort(); autoRead.current.clear();
    setInfo(null); setPath(null); setBanner(null); setDirty(false);
    setSelection(null); setPicked(null); setCovers(null); setHistory(EMPTY_HISTORY); setRevs({});
    setOcr(null); setOcrPages({}); setAdding(null); setPlacing(false); setSearching(false); setHits([]);
    setPage(0); setPageInput("1"); setMode({ kind: "fit-width" });
    void core.close(d.doc_id).catch(() => undefined);
  }, [discardRecovery]);

  const showError = useCallback((m: string) => setBanner({ kind: "error", text: t("error", { msg: m }) }), []);
  const installPlugin = useCallback(async (path: string) => {
    notePlugins((await call("plugins.install", { path })).plugins);
    setBanner({ kind: "info", text: t("pluginInstalled") });
  }, [notePlugins]);
  const openAdding = useCallback((pg: number, x: number, y: number, existing?: AddedText, draft?: Adding["draft"]) => {
    setOcr(null); setSelection(null); setPicked(null); setCovers(null); setPlacing(false); setBanner(null);
    addingKey.current += 1;  // a new box each time, also straight after another
    setAdding({ key: addingKey.current, page: pg, x, y, existing, draft });
  }, []);

  useEffect(() => {
    const ask = () => void call("ocr.status", {}).then((r) => setReadAhead(r.read_ahead)).catch(() => undefined);
    ask();
    const sub = onCoreRestarted(ask);
    return () => { void sub.then((u) => u()); };
  }, []);

  useEffect(() => {
    const ask = () => void call("plugins.list", {}).then((r) => notePlugins(r.plugins)).catch(() => undefined);
    ask();
    const sub = onCoreRestarted(ask);
    return () => { void sub.then((u) => u()); };
  }, [notePlugins]);

  // A picture of one formula -> that formula, drafted from what was read in it.
  const toFormula = useCallback(async (pg: number, line: OcrLine) => {
    const d = current.current.info;
    if (!d) return;
    try {
      const r = await call("insert.formula_for_picture", { doc_id: d.doc_id, page: pg, line });
      openAdding(pg, r.box.x, r.box.y, undefined, r);
    } catch (e) {
      showError(errorText(e));
    }
  }, [openAdding, showError]);

  const clickAbort = useRef<AbortController | null>(null);
  // ``blank``: what a click on nothing does (a PDF takes text there; an image file does not yet)
  const ocrAt = useCallback(async (d: DocumentInfo, pg: number, x: number, y: number, blank?: () => void,
                                  start?: "correct" | "lexicon") => {
    const abort = clickAbort.current = new AbortController();
    const r = await call("ocr.at", { doc_id: d.doc_id, page: pg, x, y }, { signal: abort.signal });
    if (abort.signal.aborted) return;  // clicked elsewhere meanwhile
    if (r.native_at) {  // a click beside the page's own text
      const s = await call("edit.select", { doc_id: d.doc_id, page: pg, x: r.native_at[0], y: r.native_at[1], mode: "word" });
      if (s.selection?.editable) { setOcr(null); setCovers(null); setSelection(s.selection); setWholeText(false); return; }
      if (s.selection) {
        setOcr(null); setSelection(null); setCovers(null);
        setBanner({ kind: "info", text: t("notEditable", { reason: coreText(s.selection.reason) }) });
        return;
      }
    }
    if (r.reason === "ok" && r.line) { setSelection(null); setCovers(null); setOcr({ page: pg, line: r.line, script: r.script, start }); }
    else {
      setOcr(null);
      if (r.reason === "models_missing") setBanner({ kind: "error", text: t("ocrModelsMissing") });
      else if (r.reason === "seal") setBanner({ kind: "info", text: t("ocrSeal") });
      else if (blank) blank();
      else if (r.reason === "no_text") setBanner({ kind: "info", text: t("ocrNone") });
    }
  }, []);

  const onPick = useCallback(async (pg: number, xPt: number, yPt: number, mode: PickMode) => {
    if (clickState.current.clipping) return;  // Copy part takes the page's clicks: a click must not open a line
    if (reviewing.current) return;  // a rebuild is waiting for Apply or Cancel
    const d = current.current.info;
    if (!d) return;
    clickAbort.current?.abort();  // only the last click counts; the one before would hold up the OCR
    const [x, y] = viewToUser(d, pg, xPt, yPt);
    const { placing: anywhere, open } = clickState.current;
    setPicked(null);
    try {
      if (d.kind !== "pdf") { await ocrAt(d, pg, x, y); return; }
      if (addText.current && !(await addText.current.finish())) return;  // what was typed stays until it can be added
      setAdding(null);
      if (anywhere) { openAdding(pg, x, y); return; }
      const inField = clickState.current.fields.some(([x0, y0, x1, y1]) => pg === clickState.current.page
        && x >= x0 && x <= x1 && y >= y0 && y <= y1);
      const r = await call("edit.select", { doc_id: d.doc_id, page: pg, x, y, mode });
      if (r.added) { openAdding(pg, x, y, r.added); return; }
      if (r.object) { setOcr(null); setSelection(null); setCovers(null); setPicked(r.object); return; }
      if (inField) { openAdding(pg, x, y); return; }
      const sel = r.selection;
      const hidden = r.covers.length ? { page: pg, list: r.covers } : null;
      if (sel?.editable) { setOcr(null); setCovers(hidden); setSelection(sel); setWholeText(mode === "line"); return; }
      if (hidden) { setOcr(null); setSelection(null); setCovers(hidden); return; }  // text that is hidden, not editable
      if (sel) { setBanner({ kind: "info", text: t("notEditable", { reason: coreText(sel.reason) }) }); return; }
      setSelection(null); setCovers(null);
      // no native text here: maybe a scanned image (the core decides). A click on nothing closes
      // what was open, or else adds text there.
      await ocrAt(d, pg, x, y, () => { if (!open) openAdding(pg, x, y); });
    } catch (e) {
      if (e instanceof RpcError && e.code === ErrorCode.CANCELLED) return;
      setBanner({ kind: "error", text: describe(e, d.name) });
    }
  }, [ocrAt, openAdding]);

  // Right-click on a page: what a click does, and copying, correcting, adding text or a part from here
  const [pageMenu, setPageMenu] = useState<Menu | null>(null);
  const scanRef = useRef(scanPages);
  scanRef.current = scanPages;
  const copyLineAt = useCallback(async (pg: number, x: number, y: number) => {
    const d = current.current.info;
    if (!d) return;
    try {
      const lineAt = async (px: number, py: number) =>
        (await call("edit.select", { doc_id: d.doc_id, page: pg, x: px, y: py, mode: "line" })).selection?.text ?? "";
      let text = d.kind === "pdf" ? await lineAt(x, y) : "";
      if (!text.trim()) {
        const r = await call("ocr.at", { doc_id: d.doc_id, page: pg, x, y });
        text = r.native_at ? await lineAt(r.native_at[0], r.native_at[1]) : r.reason === "ok" && r.line ? r.line.text : "";
      }
      if (!text.trim()) { setBanner({ kind: "info", text: t("menuNoText") }); return; }
      await navigator.clipboard.writeText(text);
      setBanner({ kind: "info", text: t("menuCopied", { text }) });
    } catch (e) {
      if (!(e instanceof RpcError && e.code === ErrorCode.CANCELLED)) setBanner({ kind: "error", text: describe(e, d.name) });
    }
  }, []);
  const onMenu = useCallback((pg: number, xPt: number, yPt: number, e: React.MouseEvent<HTMLDivElement>) => {
    const d = current.current.info;
    if (!d || clickState.current.clipping || reviewing.current) { e.preventDefault(); return; }
    const [x, y] = viewToUser(d, pg, xPt, yPt);
    const pdf = d.kind === "pdf";
    const scan = !pdf || !!scanRef.current[`${d.doc_id}:${pg}`];
    const items: MenuItem[] = pdf
      ? [{ label: t("menuEdit"), onSelect: () => void onPick(pg, xPt, yPt, "word") },
         { label: t("menuEditLine"), onSelect: () => void onPick(pg, xPt, yPt, "line") },
         { label: t("menuEditChar"), onSelect: () => void onPick(pg, xPt, yPt, "char") }]
      : [{ label: t("menuEdit"), onSelect: () => void onPick(pg, xPt, yPt, "line") }];
    items.push("-", { label: t("menuCopyLine"), onSelect: () => void copyLineAt(pg, x, y) });
    if (scan) {
      const open = (start: "correct" | "lexicon") => () => {
        clickAbort.current?.abort();
        void ocrAt(d, pg, x, y, undefined, start).catch((err) => {
          if (!(err instanceof RpcError && err.code === ErrorCode.CANCELLED)) setBanner({ kind: "error", text: describe(err, d.name) });
        });
      };
      items.push({ label: t("menuCorrect"), onSelect: open("correct") }, { label: t("menuLexicon"), onSelect: open("lexicon") });
    }
    items.push("-");
    if (pdf) {
      items.push({ label: t("menuAddText"), onSelect: () => void (async () => {
        if (addText.current && !(await addText.current.finish())) return;  // what was typed stays until it can be added
        setSelection(null); setCovers(null); setOcr(null);
        openAdding(pg, x, y);
      })() });
    }
    items.push({ label: t("menuClip"), onSelect: () => {
      setClipping(true); setClipboard(null); setOcr(null); setSelection(null); setPicked(null); setPlacing(false);
    } });
    setPageMenu(menuAt(e, items));
  }, [onPick, ocrAt, openAdding, copyLineAt]);

  // ADR 0012: the page's text lines taken off the picture and added as PDF text, one edit
  const [rebuilding, setRebuilding] = useState(false);
  // Adding text and rebuilding are PDF features: an image is first turned into a PDF
  // copy with its edits (in ReGlyph's cache; the image itself never changes), then the
  // asked-for action runs on it once it is on screen.
  const [afterConvert, setAfterConvert] = useState<"add" | "rebuild" | null>(null);
  const convertImage = useCallback(async (then: "add" | "rebuild") => {
    const d = current.current.info;
    if (!d || d.kind !== "image") return;
    if (!(await ask(t("toPdfAsk"), { title: t("toPdfTitle"), kind: "info" }))) return;
    try {
      // not searchable when about to be rebuilt: the rebuilt text is the PDF's own
      const r = await call("session.to_pdf", { doc_id: d.doc_id, searchable: then !== "rebuild" });
      const pdf = await openPath(r.path);
      if (!pdf) return;  // the error is shown
      setDirty(true);  // the copy is in the cache until it is saved with Save As
      setBanner({ kind: "info", text: t("toPdfDone", { name: pdf.name }) });
      setAfterConvert(then);
    } catch (e) {
      setBanner({ kind: "error", text: describe(e, d.name) });
    }
  }, [openPath]);

  const rebuildPage = useCallback(async () => {
    const d = current.current.info;
    if (!d) return;
    const text = t("rebuildAsk") + (d.is_signed ? `\n\n${t("signedWarning")}` : "");
    if (!(await ask(text, { title: t("rebuildTitle"), kind: "warning" }))) return;
    // all pages, so that the document is one font throughout; or only the page in view
    const all = d.pages.length > 1 && await ask(t("rebuildScope", { n: d.pages.length }), {
      title: t("rebuildTitle"), okLabel: t("rebuildAll", { n: d.pages.length }), cancelLabel: t("rebuildThis") });
    const pages = all ? d.pages.map((_p, i) => i) : [page];
    // ADR 0015: what is left of the picture (table lines, logos, seals) as objects of their own
    // without the layout model (Windows without its plugin) parts are grouped by how close they are: say so
    const layout = await call("plugins.list", {}).then((r) => r.plugins.find((p) => p.name === "layout")).catch(() => undefined);
    const noLayout = layout && !layout.built_in && !(layout.installed && layout.enabled && layout.available);
    const objects = await ask(t("rebuildObjectsAsk") + (noLayout ? `\n\n${t("rebuildObjectsNoLayout", { file: layout.file })}` : ""), {
      title: t("rebuildTitle"), okLabel: t("rebuildObjects"), cancelLabel: t("rebuildKeepPicture") });
    setOcr(null); setSelection(null); setClipping(false); setClipboard(null); setPlacing(false);
    setRebuilding(true);
    let lines = 0, done = 0, font = "", parts = 0;
    const failed: string[] = [];
    try {
      for (const pg of pages) {
        setBanner({ kind: "info", text: t("rebuildBusy", { n: pg + 1 }) });
        try {
          const r = await call("page.rebuild", { doc_id: d.doc_id, page: pg, acknowledge_signature: !!d.is_signed, objects });
          if (current.current.info?.doc_id !== d.doc_id) return;
          applyChanges(r.changes);
          if (r.status === "ok") { lines += r.lines; done += 1; font = font || r.font; parts += r.objects; }
          else failed.push(`${pg + 1}: ${coreText(r.status)}`);
        } catch (e) {
          if (current.current.info?.doc_id !== d.doc_id) return;
          failed.push(`${pg + 1}: ${describe(e, d.name)}`);
        }
      }
      const head = pages.length === 1 && done === 1
        ? t(font ? "rebuildDoneMono" : "rebuildDone", { n: pages[0] + 1, lines, font })
        : t(font ? "rebuildDonePagesMono" : "rebuildDonePages", { pages: done, lines, font });
      const split = objects && done ? ` ${t("rebuildObjectsDone", { n: parts })}` : "";
      if (done) {
        // each rebuilt page is one step of the history: Cancel undoes them all
        setBanner(null);
        setReview({ doc_id: d.doc_id, steps: done, original: false, busy: false,
          text: (failed.length ? `${head} ${t("rebuildSkipped", { which: failed.join("; ") })}` : head) + split });
      } else setBanner({ kind: "error", text: failed.join("; ") });
    } finally {
      setRebuilding(false);
    }
  }, [page, applyChanges]);

  const recognizePage = useCallback(async (auto = false) => {
    const d = current.current.info;
    if (!d) return;
    const pg = page, at = revsRef.current[pg] ?? 0;
    const abort = readAbort.current = new AbortController();
    autoRead.current.add(pg);
    if (!auto) setOcr(null);
    setRecognizing({ page: pg, abort });
    try {
      // finding the text is quick, reading it is not (a minute a page on a slow computer): show the boxes first
      const found = await call("ocr.boxes", { doc_id: d.doc_id, page: pg }, { signal: abort.signal });
      if (abort.signal.aborted || current.current.info?.doc_id !== d.doc_id) return;
      boxesOf.current[pg] = at;
      setOcrPages((m) => ({ ...m, [pg]: found.quads.map((quad) => ({ quad, text: "" })) }));
      if (!auto) setShowBoxes(true);
      const r = await call("ocr.page", { doc_id: d.doc_id, page: pg }, { signal: abort.signal });
      if (abort.signal.aborted || current.current.info?.doc_id !== d.doc_id) return;
      setOcrPages((m) => ({ ...m, [pg]: r.lines }));
      if (auto) return;
      setBanner({ kind: "info", text: t("ocrPageDone", { n: pg + 1, lines: r.lines.length }) });
    } catch (e) {
      if (!abort.signal.aborted && !(e instanceof RpcError && e.code === ErrorCode.CANCELLED)) {
        setBanner({ kind: "error", text: describe(e, d.name) });
      }
    } finally {
      setRecognizing((now) => (now?.abort === abort ? null : now));
    }
  }, [page]);

  // The text boxes of a scanned page come from reading it: done once it has stayed on
  // screen for a moment, while the boxes are on. Cancelled or failed, it is not tried again.
  const isScan = !!info && (info.kind === "image" || !!scanPages[`${info.doc_id}:${page}`]);
  const unread = isScan && !ocrPages[page];
  useEffect(() => {
    if (!unread || !showBoxes || !readAhead || recognizing || autoRead.current.has(page)) return;
    const timer = setTimeout(() => void recognizePage(true), 300);
    return () => clearTimeout(timer);
  }, [unread, showBoxes, readAhead, recognizing, page, recognizePage]);

  const rev = revs[page] ?? 0;
  // An edit, or undoing one, changed how long the text is: the boxes of the page are found again,
  // without reading it. Not on a slow computer, where a click would have to wait for it.
  const read = !!ocrPages[page];
  useEffect(() => {
    if (!info || !read || !showBoxes || !readAhead || recognizing || boxesOf.current[page] === rev) return;
    const abort = new AbortController();
    const timer = setTimeout(() => {
      call("ocr.boxes", { doc_id: info.doc_id, page }, { signal: abort.signal })
        .then((r) => {
          if (abort.signal.aborted) return;
          boxesOf.current[page] = rev;
          setOcrPages((m) => (m[page] ? { ...m, [page]: r.quads.map((quad) => ({ quad, text: "" })) } : m));
        })
        .catch(() => undefined);  // the old boxes stay
    }, 400);
    return () => { clearTimeout(timer); abort.abort(); };
  }, [info, page, rev, read, showBoxes, readAhead, recognizing]);

  // The blanks of the page on screen, once it has stayed there for a moment. Those filled in are left out.
  // on a scanned page the blanks are found by OCR: not unasked on a slow computer
  const fieldsKey = info?.kind === "pdf" && (readAhead || !isScan) ? `${info.doc_id}:${page}:${rev}` : "";
  useEffect(() => {
    if (!info || !fieldsKey) return;
    const abort = new AbortController();
    const timer = setTimeout(() => {
      call("insert.fields", { doc_id: info.doc_id, page }, { signal: abort.signal })
        .then((r) => {
          if (!abort.signal.aborted) setFields({ key: fieldsKey, rects: r.fields.filter((f) => f.kind === "rule").map((f) => f.rect) });
        })
        .catch(() => undefined);  // only a help: text can be added without it
    }, 400);
    return () => { clearTimeout(timer); abort.abort(); };
  }, [info, page, fieldsKey]);
  const blanks = fields.key === fieldsKey || (fieldsKey && fields.key.startsWith(`${info?.doc_id}:${page}:`)) ? fields.rects : NO_FIELDS;
  const clickState = useRef({ placing: false, open: false, page: 0, fields: NO_FIELDS, clipping: false });
  clickState.current = { placing, open: !!(selection || ocr || covers || adding), page, fields: blanks, clipping };

  const nextBlank = useCallback((from: { x: number; y: number }, back: boolean) => {
    const { fields: all, page: pg } = clickState.current;
    const here = all.findIndex(([x0, y0, x1, y1]) => from.x >= x0 - 1 && from.x <= x1 && from.y >= y0 - 2 && from.y <= y1);
    const next = all[here < 0 ? (back ? all.length - 1 : 0) : here + (back ? -1 : 1)];
    if (next) openAdding(pg, (next[0] + next[2]) / 2, (next[1] + next[3]) / 2);
    else setAdding(null);
  }, [openAdding]);

  const historyCall = useCallback(async (fn: () => Promise<Changes>) => {
    try {
      applyChanges(await fn()); setSelection(null); setPicked(null); setCovers(null);
      setBanner((b) => (b?.kind === "error" ? null : b));  // why the last try failed is no longer news
    } catch (e) { setBanner({ kind: "error", text: describe(e, current.current.info?.name ?? "") }); }
  }, [applyChanges]);

  const undo = useCallback(() => {
    const d = current.current.info;
    if (d) void historyCall(() => call("edit.undo", { doc_id: d.doc_id }));
  }, [historyCall]);
  const redo = useCallback(() => {
    const d = current.current.info;
    if (d) void historyCall(() => call("edit.redo", { doc_id: d.doc_id }));
  }, [historyCall]);

  /** Step the rebuild under review back (undo) or forward (redo), every page of it. */
  const stepReview = useCallback(async (r: Review, method: "edit.undo" | "edit.redo") => {
    for (let i = 0; i < r.steps; i++) applyChanges(await call(method, { doc_id: r.doc_id }));
  }, [applyChanges]);
  const finishReview = useCallback(async (keep: boolean) => {
    const r = review;
    if (!r || r.busy) return;
    setReview({ ...r, busy: true });
    try {
      if (keep && r.original) await stepReview(r, "edit.redo");
      if (!keep && !r.original) await stepReview(r, "edit.undo");
      setReview(null);
      setBanner({ kind: "info", text: keep ? r.text : t("rebuildCancelled") });
    } catch (e) {
      setReview(null);
      setBanner({ kind: "error", text: describe(e, current.current.info?.name ?? "") });
    }
  }, [review, stepReview]);
  const compareReview = useCallback(async () => {
    const r = review;
    if (!r || r.busy) return;
    setReview({ ...r, busy: true });
    try {
      await stepReview(r, r.original ? "edit.redo" : "edit.undo");
      setReview({ ...r, original: !r.original, busy: false });
    } catch (e) {
      setReview(null);
      setBanner({ kind: "error", text: describe(e, current.current.info?.name ?? "") });
    }
  }, [review, stepReview]);
  useEffect(() => { if (review && info?.doc_id !== review.doc_id) setReview(null); }, [info, review]);

  useEffect(() => {
    if (!afterConvert || info?.kind !== "pdf") return;
    setAfterConvert(null);
    if (afterConvert === "add") setPlacing(true);
    else void rebuildPage();
  }, [afterConvert, info, rebuildPage]);

  const saveAs = useCallback(async () => {
    const d = current.current.info;
    if (!d) return;
    const ext = (d.name.match(/\.([^.]+)$/)?.[1] ?? "pdf").toLowerCase();
    const stem = d.name.replace(/\.[^.]+$/, "");
    // images keep their own format by default; PNG, JPEG and PDF are always offered (plan section 12)
    const filters = d.kind === "image"
      ? [{ name: ext.toUpperCase(), extensions: [ext] }, { name: "PNG", extensions: ["png"] },
         { name: "JPEG", extensions: ["jpg", "jpeg"] }, { name: t("pdfFilter"), extensions: ["pdf"] }]
      : [{ name: t("pdfFilter"), extensions: ["pdf"] }];
    const out = await saveDialog({ title: t("saveAs"), defaultPath: `${stem}-${t("editedSuffix")}.${d.kind === "image" ? ext : "pdf"}`,
                                   filters });
    if (!out) return;
    // An image saved as a PDF carries what OCR read as invisible text, so the PDF can be
    // searched. A slow computer (ADR 0011) only uses a page read before: reading it
    // there takes half a minute or more, so it is never done unasked.
    const toPdf = d.kind === "image" && /\.pdf$/i.test(out);
    const read = toPdf && readAheadRef.current;
    const abort = new AbortController();
    if (read) setRecognizing({ page: 0, abort });
    try {
      const r = await call("session.save_as",
                           { doc_id: d.doc_id, path: out, xmp: true, text_layer: !toPdf ? "off" : read ? "read" : "cached" },
                           { signal: abort.signal });
      setDirty(false);
      const msg = t("savedTo", { n: r.edits, path: baseName(r.path) }) +
        (r.conflicts.length ? " " + t("savedConflicts", { n: r.conflicts.length }) : "") +
        (r.encrypted ? " " + t("savedEncrypted") : "") +
        (!toPdf ? "" : r.text_lines ? " " + t("savedSearchable", { lines: r.text_lines })
          : read ? " " + t("savedNoText") : " " + t("savedNotSearchableSlow"));
      setBanner({ kind: r.conflicts.length ? "error" : "info", text: msg });
      // Read the written file back and compare it with the original.
      const check = await verifySaved(d.doc_id, r.path);
      setBanner({ kind: r.conflicts.length || check.kind === "error" ? "error" : "info", text: `${msg} ${check.text}` });
    } catch (e) {
      if (abort.signal.aborted || (e instanceof RpcError && e.code === ErrorCode.CANCELLED)) {
        setBanner({ kind: "info", text: t("saveCancelled") });
      } else {
        setBanner({ kind: "error", text: describe(e, d.name) });
      }
    } finally {
      setRecognizing((now) => (now?.abort === abort ? null : now));
    }
  }, []);

  const saveProject = useCallback(async () => {
    const d = current.current.info;
    if (!d) return;
    const out = await saveDialog({ title: t("saveProject"), defaultPath: d.name.replace(/\.[^.]+$/, "") + `.${PROJECT_EXT}`,
                                   filters: [{ name: t("projectFilter"), extensions: [PROJECT_EXT] }] });
    if (!out) return;
    try {
      const r = await call("project.save", { doc_id: d.doc_id, path: out });
      setDirty(false);
      setBanner({ kind: "info", text: t("projectSaved", { path: baseName(r.path) }) });
    } catch (e) {
      setBanner({ kind: "error", text: describe(e, d.name) });
    }
  }, []);

  // Launch options (also used by the scroll benchmark).
  useEffect(() => {
    launchConfig().then((cfg) => {
      setBenchOut(cfg.bench_out);
      if (cfg.open) void openPath(cfg.open);
    });
  }, [openPath]);

  useEffect(() => { void setMenuLocale(getLocale()).catch(() => undefined); }, [language]);

  // Files the OS asked us to open (Finder double-click, "Open With", a second launch on Windows).
  useEffect(() => {
    void takeOpenRequests().then((ps) => { const p = ps[ps.length - 1]; if (p) void openAny(p); });
    const sub = listen<string>("app://open-file", (ev) => void openAny(ev.payload));
    return () => { void sub.then((u) => u()); };
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  // Updates: on demand from the menu; automatically only if the user turned it on.
  const checkForUpdates = useCallback(async (manual: boolean) => {
    try {
      const st = await updates.status();
      if (!st.configured) {
        if (manual) await message(t("updatesNotConfigured"), { title: t("updateTitle"), kind: "info" });
        return;
      }
      const r = await updates.check();
      if (!r.available) {
        if (manual) await message(t("upToDate", { current: st.current_version }), { title: t("updateTitle"), kind: "info" });
        return;
      }
      const go = await ask(t("updateAvailable", { version: r.version ?? "", current: st.current_version }),
                           { title: t("updateTitle"), kind: "info" });
      if (!go) return;
      if (dirtyRef.current) {
        if (!(await ask(t("unsavedClose"), { title: t("unsavedTitle"), kind: "warning" }))) return;
        await discardRecovery();
      }
      await setUnsaved(false);
      await updates.install();  // restarts the app when done
    } catch (e) {
      if (manual) setBanner({ kind: "error", text: t("updateFailed", { msg: errorText(e) }) });
    }
  }, [discardRecovery]);
  useEffect(() => {
    const subs = [
      listen("app://check-updates", () => void checkForUpdates(true)),
      listen<{ done: number; total: number | null }>("app://update-progress", (ev) => {
        const { done, total } = ev.payload;
        setBanner({ kind: "info", text: t("updateDownloading", { pct: total ? Math.round((100 * done) / total) : "…" }) });
      }),
    ];
    void updates.status().then((st) => { if (st.auto_due) void checkForUpdates(false); }).catch(() => undefined);
    return () => { subs.forEach((s) => void s.then((u) => u())); };
  }, [checkForUpdates]);

  // Core supervision: reopen the document after a restart and re-request tiles.
  useEffect(() => {
    const subs = [
      onCoreRestarted(() => {
        setBanner({ kind: "info", text: t("coreRestarted") });
        const p = current.current.path;
        if (p) void openPath(p, true).then(() => setEpoch((n) => n + 1));
      }),
      onCoreFailed((reason) => setBanner({ kind: "error", text: t("coreFailed", { reason: coreText(reason) }) })),
    ];
    return () => { subs.forEach((s) => void s.then((u) => u())); };
  }, [openPath]);

  // Drag and drop a file onto the window.
  useEffect(() => {
    const sub = getCurrentWebview().onDragDropEvent((ev) => {
      const p = ev.payload;
      if (p.type === "over" || p.type === "enter") setDragging(true);
      else if (p.type === "leave") setDragging(false);
      else if (p.type === "drop") {
        setDragging(false);
        const plugin = p.paths.find((f) => f.toLowerCase().endsWith(`.${PLUGIN_EXT}`));
        if (plugin) { setShowPlugins(true); void installPlugin(plugin).catch((e) => showError(errorText(e))); return; }
        const file = p.paths.find((f) => [...EXTENSIONS, PROJECT_EXT].includes(f.split(".").pop()?.toLowerCase() ?? ""));
        if (file) void openAny(file);
        else if (p.paths[0]) setBanner({ kind: "error", text: t("errUnsupported", { name: baseName(p.paths[0]) }) });
      }
    });
    return () => { void sub.then((u) => u()); };
  }, [openAny, installPlugin, showError]);

  const zoomBy = useCallback((dir: 1 | -1) => setMode({ kind: "fixed", zoom: stepZoom(zoom, dir) }), [zoom]);

  // Whether the page on screen is a scan, asked once per page: "Recognise page" is offered there.
  useEffect(() => {
    if (!info || info.kind !== "pdf") return;
    const key = `${info.doc_id}:${page}`;
    if (askedScan.current.has(key)) return;
    askedScan.current.add(key);
    call("page.kind", { doc_id: info.doc_id, page })
      .then((r) => setScanPages((m) => ({ ...m, [key]: r.scanned })))
      .catch(() => askedScan.current.delete(key));  // ask again next time this page is shown
  }, [info, page]);

  // Keyboard shortcuts.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") { setOcr(null); setPlacing(false); return; }  // the edit popover handles its own Esc
      const mod = isMac ? e.metaKey : e.ctrlKey;
      if (!mod) return;
      const k = e.key.toLowerCase();
      const inField = (e.target as HTMLElement).closest("input, select, textarea") !== null;
      if (reviewing.current && (k === "z" || k === "s")) { e.preventDefault(); return; }  // Apply or Cancel first
      if (k === "z" && !inField) { e.preventDefault(); if (e.shiftKey) redo(); else undo(); return; }
      if (k === "s") { e.preventDefault(); if (e.shiftKey) void saveAs(); else void saveProject(); return; }
      if (k === "f") { e.preventDefault(); if (current.current.info) setSearching(true); return; }
      if (k === "o") { e.preventDefault(); void pickFile(); }
      else if (k === "=" || k === "+") { e.preventDefault(); zoomBy(1); }
      else if (k === "-") { e.preventDefault(); zoomBy(-1); }
      else if (k === "0") { e.preventDefault(); setMode({ kind: "fit-width" }); }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [pickFile, zoomBy, undo, redo, saveAs, saveProject]);

  // Ask before closing the window with unsaved edits.
  useEffect(() => { void setUnsaved(dirty).catch(() => undefined); }, [dirty]);
  useEffect(() => {
    const sub = listen("app://quit-requested", async () => {
      if (await ask(t("unsavedClose"), { title: t("unsavedTitle"), kind: "warning" })) {
        await discardRecovery();  // the user chose to drop these edits
        await exitApp();
      }
    });
    return () => { void sub.then((u) => u()); };
  }, []);
  useEffect(() => {
    const win = getCurrentWindow();
    const sub = win.onCloseRequested(async (ev) => {
      if (!dirtyRef.current) return;
      ev.preventDefault();
      if (await ask(t("unsavedClose"), { title: t("unsavedTitle"), kind: "warning" })) {
        await discardRecovery();
        // not win.destroy(): the shell would still count the edits as unsaved, refuse to
        // quit and ask a window that is gone, leaving an app without one
        await exitApp();
      }
    });
    return () => { void sub.then((u) => u()); };
  }, []);

  const onPageChange = useCallback((p: number) => { setPage(p); setPageInput(String(p + 1)); }, []);
  const goToPage = () => {
    const n = parseInt(pageInput, 10);
    if (info && Number.isFinite(n)) view.current?.scrollToPage(n - 1);
    else setPageInput(String(page + 1));
  };

  // Scroll benchmark (REGLYPH_BENCH_OUT): runs once, writes a report, exits.
  useEffect(() => {
    if (!info || !benchOut) return;
    (async () => {
      await new Promise((r) => setTimeout(r, 300)); // let DocumentView mount and measure
      try {
        const report = await runBench(view.current!, info.page_count, (m) => void core.log(m));
        await core.writeBenchReport(benchOut, report as unknown as Record<string, unknown>);
      } catch (e) {
        await core.log(`bench failed: ${(e as Error).stack ?? e}`, "error");
      }
      await exitApp();
    })();
  }, [info, benchOut]);

  const boxesNeedOcr = unread && !recognizing;  // pressing the button reads the page

  return (
    <div className="app" onContextMenu={(e) => {
      // the WebView's own menu (Reload and the like) only in text fields, for their editing
      if (!(e.target as HTMLElement).closest("input, textarea, select, [contenteditable]")) e.preventDefault();
    }}>
      <ContextMenu menu={pageMenu} onClose={() => setPageMenu(null)} />
      <div className="toolbar" role="toolbar">
        <button onClick={pickFile} title={`${t("open")} (${MOD}O)`}>{t("open")}</button>
        <button onClick={() => void closeFile()} disabled={!info}>{t("closeFile")}</button>
        <button onClick={saveAs} disabled={!info || !!review} title={`${t("saveAs")} (${MOD}⇧S)`}>{t("saveAs")}</button>
        <button onClick={saveProject} disabled={!info || !history.edits.length || !!review} title={`${t("saveProject")} (${MOD}S)`}>{t("saveProject")}</button>
        <span className="sep" />
        <button onClick={() => zoomBy(-1)} disabled={!info} title={`${t("zoomOut")} (${MOD}-)`} aria-label={t("zoomOut")}>−</button>
        <span className="zoom">{info ? `${Math.round(zoom * 100)}%` : ""}</span>
        <button onClick={() => zoomBy(1)} disabled={!info} title={`${t("zoomIn")} (${MOD}+)`} aria-label={t("zoomIn")}>+</button>
        <button onClick={() => setMode({ kind: "fit-width" })} disabled={!info} aria-pressed={mode.kind === "fit-width"}
          title={`${t("fitWidth")} (${MOD}0)`}>{t("fitWidth")}</button>
        {info && (
          <span className="pager">
            {t("page")}
            <input value={pageInput} inputMode="numeric" aria-label={t("page")}
              onChange={(e) => setPageInput(e.target.value)} onBlur={goToPage}
              onKeyDown={(e) => e.key === "Enter" && goToPage()} />
            {t("pageOf", { total: info.page_count })}
          </span>
        )}
        <span className="status">
          {opening
            ? <>{opening.pct === null ? t("loading", { name: opening.name }) : t("hashing", { name: opening.name, pct: opening.pct })}
                <button className="link" onClick={() => opening.abort.abort()}>{t("cancel")}</button></>
            : info ? `${dirty ? "● " : ""}${info.name} · ${info.page_count === 1 ? t("onePage") : t("pages", { n: info.page_count })}` : ""}
        </span>
        {isScan && (recognizing
          ? <span className="status">{t("recognizing", { n: recognizing.page + 1 })}
              <button className="link" onClick={() => recognizing.abort.abort()}>{t("cancel")}</button></span>
          : <button onClick={() => void recognizePage()}>{t("recognizePage")}</button>)}
        {info && (
          <button onClick={() => { if (boxesNeedOcr) void recognizePage(); else setShowBoxes((v) => !v); }}
            aria-pressed={showBoxes && !boxesNeedOcr}
            title={t(boxesNeedOcr ? "textBoxesOcr" : showBoxes ? "textBoxesHide" : "textBoxesHint")}>
            {t("textBoxes")}</button>
        )}
        {info && (
          <button onClick={() => { if (info.kind === "image") void convertImage("add"); else setPlacing((v) => !v); }}
            aria-pressed={placing} disabled={!!review} title={t(info.kind === "image" ? "toPdfHint" : "addTextHint")}>{t("addText")}</button>
        )}
        {info && (
          <button onClick={() => { setClipping((v) => !v); setClipboard(null); setOcr(null); setSelection(null); setPicked(null); setPlacing(false); }}
            aria-pressed={clipping} disabled={!!review} title={t("clipHint", { mod: MOD })}>{t("clip")}</button>
        )}
        {info && (
          <button onClick={() => { if (info.kind === "image") void convertImage("rebuild"); else void rebuildPage(); }}
            disabled={rebuilding || !!review} title={t(info.kind === "image" ? "toPdfHint" : "rebuildHint")}>
            {t("rebuild")}</button>
        )}
        {info && (
          <button onClick={() => setSearching((v) => !v)} aria-pressed={searching} title={`${t("search")} (${MOD}F)`}>
            {t("search")}</button>
        )}
        {info && (
          <button onClick={() => setShowFonts((v) => !v)} aria-pressed={showFonts}>{t("docFonts")}</button>
        )}
        <button onClick={() => setShowPlugins((v) => !v)} aria-pressed={showPlugins}>{t("plugins")}</button>
        {info && (
          <button onClick={toggleCompare} disabled={!comparing && !history.edits.length} aria-pressed={comparing}
            title={t("compareHint")}>{t("compare")}</button>
        )}
        {info && (
          <button onClick={() => setShowHistory((v) => !v)} aria-pressed={showHistory}>{t("showHistory")}</button>
        )}
        <select className="language" value={language} aria-label={t("language")} title={t("language")}
          onChange={(e) => setLanguage(e.target.value as Language)}>
          <option value="auto">{t("languageAuto")}</option>
          {LANGUAGES.map((l) => <option key={l.value} value={l.value} lang={l.value}>{l.name}</option>)}
        </select>
      </div>
      {review && (
        <div className="banner review" role="status">
          <span>{review.original ? t("rebuildShowingOriginal") : `${t("rebuildReview")} ${review.text}`}</span>
          <button onClick={() => void finishReview(true)} disabled={review.busy}>{t("rebuildApply")}</button>
          <button onClick={() => void finishReview(false)} disabled={review.busy}>{t("rebuildCancel")}</button>
          <button className="link" onClick={() => void compareReview()} disabled={review.busy}>
            {t(review.original ? "rebuildShowRebuilt" : "rebuildShowOriginal")}</button>
        </div>
      )}
      {banner && (
        <div className={`banner ${banner.kind}`} role={banner.kind === "error" ? "alert" : "status"}>
          <span>{banner.text}</span>
          <button className="link" onClick={() => setBanner(null)}>{t("dismiss")}</button>
        </div>
      )}
      {info?.is_signed && <div className="banner warn" role="status">{t("signedWarning")}</div>}
      {comparing && <CompareBar count={places.length} at={placeAt < 0 ? null : placeAt} busy={comparingBusy}
        onStep={stepCompare} onClose={toggleCompare} />}
      <div className={`workspace ${placing ? "placing" : ""}`}>
        {info
          ? <DocumentView key={info.doc_id} ref={view} info={info} mode={mode} epoch={epoch}
              onPageChange={onPageChange} onZoom={setZoom} revs={revs} onPick={onPick} onMenu={onMenu}
              compare={comparing ? { before: t("compareBefore"), after: t("compareAfter"), overlayFor: placesOn } : undefined}
              overlayFor={(pg) => <>
                {placesOn(pg)}
                {clipping && pg === page && <ClipTool key={`${info.doc_id}:${pg}`} info={info} page={pg} zoom={zoom}
                  clipboard={clipboard} onClipboard={setClipboard}
                  onCommitted={applyChanges} onClose={() => { setClipping(false); setClipboard(null); }} />}
                {showBoxes && !clipping && !comparing && info.kind === "pdf" && <TextBoxes info={info} page={pg} rev={revs[pg] ?? 0} zoom={zoom} />}
                {showBoxes && pg === page && blanks.map((r) => (
                  <div key={r.join("_")} className="fill-in" style={userRectToCss(info, pg, r, zoom)} />
                ))}
                {adding && adding.page === pg && (
                  <AddTextPopover key={adding.key} formulas={formulas} notations={plugins.find((p) => p.name === "formula")?.ui?.notations ?? []} onGetFormulas={() => setShowPlugins(true)} handle={addText} info={info} adding={adding} zoom={zoom}
                    scale={quantiseScale(zoom * (window.devicePixelRatio || 1))}
                    onCommitted={applyChanges} onNext={nextBlank} onClose={() => setAdding(null)} onError={showError} />
                )}
                {picked && picked.page === pg && (
                  <ObjectTool key={`${picked.edit_id}_${picked.part}`} info={info} object={picked} zoom={zoom}
                    onCommitted={(c, moved) => { applyChanges(c); setPicked(moved); }}
                    onClose={() => setPicked(null)} onError={showError} />
                )}
                {selection && selection.page === pg ? (
                <EditPopover key={`${selection.page}_${selection.op}_${selection.start}_${selection.end}_${revs[pg] ?? 0}`}
                  info={info} selection={selection} zoom={zoom}
                  covers={covers && covers.page === pg ? covers.list : []}
                  scale={quantiseScale(zoom * (window.devicePixelRatio || 1))}
                  onWhole={wholeText ? undefined : () => {
                    const v = userRectToView(info.pages[pg].to_view, selection.rect);
                    void onPick(pg, v.x + v.w / 2, v.y + v.h / 2, "line");
                  }}
                  onCommitted={(c) => { applyChanges(c); setSelection(null); setCovers(null); }}
                  onClose={() => { setSelection(null); setCovers(null); }}
                  onError={(m) => setBanner({ kind: "error", text: t("error", { msg: m }) })} />
              ) : covers && covers.page === pg ? (
                <CoverPopover key={`${pg}_${covers.list.map((c) => c.target).join("|")}_${revs[pg] ?? 0}`}
                  info={info} page={pg} covers={covers.list} zoom={zoom}
                  scale={quantiseScale(zoom * (window.devicePixelRatio || 1))}
                  onCommitted={(c) => { applyChanges(c); setCovers(null); }}
                  onClose={() => setCovers(null)}
                  onError={(m) => setBanner({ kind: "error", text: t("error", { msg: m }) })} />
              ) : (hits.some((h) => h.selection.page === pg) || imageHits.some((h) => h.page === pg))
                  && !(ocr && ocr.page === pg) ? (
                <>{[...hits.filter((h) => h.selection.page === pg).map((h) => h.selection.rect),
                    ...imageHits.filter((h) => h.page === pg).map((h) => h.rect)].map((r) => (
                  <div key={r.join("_")} className="search-hit" style={userRectToCss(info, pg, r, zoom)} />
                ))}</>
              ) : (ocr && ocr.page === pg) || ocrPages[pg] ? (
                <>
                  {(showBoxes && !clipping && !comparing ? ocrPages[pg] ?? [] : []).map((ln, i) => {
                    const xs = ln.quad.map((p) => p[0]), ys = ln.quad.map((p) => p[1]);
                    return <div key={i} className="ocr-page-line" title={ln.text}
                      style={userRectToCss(info, pg, [Math.min(...xs), Math.min(...ys), Math.max(...xs), Math.max(...ys)], zoom)} />;
                  })}
                  {ocr && ocr.page === pg && (
                    <OcrPopover key={`${pg}_${ocr.line.reading_order}_${ocr.line.text}_${ocr.start ?? ""}`} info={info} page={pg} start={ocr.start}
                      line={ocr.line} script={ocr.script} zoom={zoom} onClose={() => setOcr(null)}
                      onFormula={formulas && info.kind === "pdf" && !scanPages[`${info.doc_id}:${pg}`]
                        ? () => void toFormula(pg, ocr.line) : undefined}
                      onCommitted={(c, note, doubtful) => {
                        applyChanges(c); setOcr(null);
                        // the boxes stay (reading the page again takes long without a GPU), not what they said
                        setOcrPages((m) => (m[pg] ? { ...m, [pg]: m[pg].map((ln) => ({ ...ln, text: "" })) } : m));
                        const said = note ? t("textLayerStale", { reason: coreText(note) }) : "";
                        if (doubtful) setBanner({ kind: "warn", text: [t("rasterDoubtfulDone"), said].filter(Boolean).join(" ") });
                        else if (said) setBanner({ kind: "info", text: said });
                      }}
                      onCorrected={(r) => {
                        setOcr({ ...ocr, line: r.line, corrected: r });
                        setOcrPages((m) => (m[pg] ? { ...m, [pg]: m[pg].map((ln) => (ln.text === ocr.line.text
                          && JSON.stringify(ln.quad) === JSON.stringify(ocr.line.quad) ? { ...ln, text: r.line.text } : ln)) } : m));
                      }}
                      corrected={ocr.corrected}
                      onError={(m) => setBanner({ kind: "error", text: t("error", { msg: m }) })} />
                  )}
                </>
              ) : null}
              </>} />
          : <div className="empty">{t("emptyHint", { key: `${MOD}O` })}</div>}
        {/* a key of its own: with DocumentView's, React left the closed document on the page */}
        {info && searching && (
          <SearchPanel key={`search_${info.doc_id}`} info={info} page={page} revs={revs} onMatches={setHits} onImageMatches={setImageHits}
            onOpenImage={(m, script) => {
              view.current?.scrollToPage(m.page);
              setSelection(null); setCovers(null); setOcr({ page: m.page, line: m.line, script });
            }}
            onGoTo={(pg) => view.current?.scrollToPage(pg)}
            onApplied={(c) => applyChanges(c)} onClose={() => { setSearching(false); setHits([]); }} />
        )}
        {info && showFonts && !searching && (
          <FontsPanel info={info} revision={history.edits.length} onClose={() => setShowFonts(false)}
            onGoTo={(pg) => view.current?.scrollToPage(pg)} />
        )}
        {passwordAsk && <PasswordDialog request={passwordAsk} />}
        {showPlugins && <PluginsPanel plugins={plugins} onChange={notePlugins} onInstall={installPlugin} onClose={() => setShowPlugins(false)} onError={showError} />}
        {info && showHistory && !searching && !showFonts && !showPlugins && (
          <HistoryPanel history={history} onUndo={undo} onRedo={redo}
            onGoTo={(pg) => view.current?.scrollToPage(pg)}
            onSeal={(id, seal) => void historyCall(() => call("edit.set_seal", { doc_id: info.doc_id, edit_id: id, seal }))}
            onToggle={(id, enabled) => void historyCall(() => call("edit.set_enabled", { doc_id: info.doc_id, edit_id: id, enabled }))} />
        )}
      </div>
      {dragging && <div className="drop-overlay">{t("dropHere")}</div>}
    </div>
  );
}
