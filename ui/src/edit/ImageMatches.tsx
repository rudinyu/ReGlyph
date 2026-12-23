import { useCallback, useEffect, useRef, useState } from "react";
import { ask } from "../dialogs";
import { call, ErrorCode, RpcError, type DocumentInfo } from "../rpc/client";
import type { Changes, FindParams, ImageReplaceOutcome, OcrFindMatch } from "../rpc/protocol.gen";
import { coreText, errorText, t } from "../i18n";

/** A conversion between Traditional and Simplified the core knows. */
export type ConversionName = NonNullable<FindParams["convert"]>;

export interface ImageQuery { query: string; case_sensitive: boolean; regex: boolean; uncertain: boolean; pages: number[] | null;
                              convert: ConversionName | null }

interface State { matches: OcrFindMatch[]; pending: number[]; pages: number; truncated: boolean; script: string }

/** Pages read without asking; more than this takes a while, so there is a button. */
const READ_AT_ONCE = 3;

const inOrder = (a: OcrFindMatch, b: OcrFindMatch) => a.page - b.page;

/** The set with ``i`` put in, or taken out when it was in. */
export function toggled(set: ReadonlySet<number>, i: number): Set<number> {
  const next = new Set(set);
  if (!next.delete(i)) next.add(i);
  return next;
}

/** Pages to read, the one on screen and those after it first. */
export function readingOrder(pending: number[], page: number): number[] {
  return [...pending.filter((p) => p >= page), ...pending.filter((p) => p < page)];
}

/**
 * Search in the text of images: pages recognised before are searched at once,
 * the others are read one by one, each adding its matches as it is done.
 */
export function useImageSearch(info: DocumentInfo, page: number, revs: Record<number, number>,
                               onMatches: (m: OcrFindMatch[]) => void) {
  const [state, setState] = useState<State | null>(null);
  const [reading, setReading] = useState<{ done: number; total: number } | null>(null);
  const [error, setError] = useState("");
  const last = useRef<ImageQuery | null>(null);
  const abort = useRef<AbortController | null>(null);
  const seenRevs = useRef(revs);
  const pageNow = useRef(page);
  pageNow.current = page;

  useEffect(() => { onMatches(state?.matches ?? []); }, [state]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => () => { abort.current?.abort(); onMatches([]); }, []); // eslint-disable-line react-hooks/exhaustive-deps

  const stop = useCallback(() => { abort.current?.abort(); abort.current = null; setReading(null); }, []);
  const clear = useCallback(() => { stop(); last.current = null; setState(null); setError(""); }, [stop]);

  /** Reads ``pages`` one by one; a result replaces what was found on its page before. */
  const read = useCallback(async (q: ImageQuery, pages: number[]) => {
    abort.current?.abort();
    const mine = new AbortController();
    abort.current = mine;
    setError("");
    try {
      for (const [i, p] of pages.entries()) {
        setReading({ done: i, total: pages.length });
        const r = await call("ocr.find", { doc_id: info.doc_id, ...q, pages: [p], recognise: true }, { signal: mine.signal });
        if (mine.signal.aborted) return;
        setState((s) => s && { ...s, script: r.script, pending: s.pending.filter((x) => x !== p),
                               truncated: s.truncated || r.truncated,
                               matches: [...s.matches.filter((m) => m.page !== p), ...r.matches].sort(inOrder) });
      }
    } catch (e) {
      if (mine.signal.aborted || (e instanceof RpcError && e.code === ErrorCode.CANCELLED)) return;
      setError(errorText(e));
    } finally {
      if (abort.current === mine) { abort.current = null; setReading(null); }
    }
  }, [info.doc_id]);

  const search = useCallback(async (q: ImageQuery): Promise<OcrFindMatch[]> => {
    stop();
    last.current = q;
    seenRevs.current = revs;
    setError("");
    const r = await call("ocr.find", { doc_id: info.doc_id, ...q });
    if (last.current !== q) return [];  // another search was started meanwhile
    setState({ matches: r.matches, pending: r.pending, pages: r.pages, truncated: r.truncated, script: r.script });
    if (r.pending.length && r.pending.length <= READ_AT_ONCE) void read(q, readingOrder(r.pending, pageNow.current));
    return r.matches;
  }, [info.doc_id, read, revs, stop]);

  // An edit changes what a page shows: what was found there is looked up again.
  useEffect(() => {
    const before = seenRevs.current;
    seenRevs.current = revs;
    const q = last.current;
    if (!q || !state || state.pages === 0) return;
    const changed = new Set(Object.keys(revs).map(Number).filter((p) => revs[p] !== before[p]));
    const again = [...changed].filter((p) => !state.pending.includes(p) && (!q.pages || q.pages.includes(p)));
    if (!again.length) return;
    setState({ ...state, matches: state.matches.filter((m) => !changed.has(m.page)) });
    void read(q, again);
  }, [revs]); // eslint-disable-line react-hooks/exhaustive-deps

  const readRest = useCallback(() => {
    if (last.current && state?.pending.length) void read(last.current, readingOrder(state.pending, pageNow.current));
  }, [read, state]);

  return { state, reading, error, search, clear, stop, readRest, docId: info.doc_id };
}

/** How far a batch is, with a way to stop it. */
export interface Progress { done: number; total: number }

export function BatchProgress({ at, start, onCancel }: { at: Progress; start: string; onCancel: () => void }) {
  return (
    <div className="batch-progress" role="status">
      <progress max={at.total || 1} value={at.total ? at.done : undefined} aria-label={t("working")} />
      <span className="muted">{at.total ? `${Math.floor((100 * at.done) / at.total)}%` : start}</span>
      <button className="link" onClick={onCancel}>{t("cancel")}</button>
    </div>
  );
}

type Search = ReturnType<typeof useImageSearch>;

interface MatchesProps {
  search: Search;
  onOpen: (m: OcrFindMatch, script: string) => void;
  /** What replaces each match; null when the search cannot replace in images (a regex). */
  replacement: string | null;
  /** A conversion between Traditional and Simplified: every match has its own new text. */
  converting?: boolean;
  onApplied: (c: Changes) => void;
}

/**
 * The matches in images, below those in the document's own text. They are
 * replaced apart from the document's text: checked first (each line fitted as
 * a single image edit is, about a second or more a line), then those that pass
 * are replaced together, as one undo step. Doubtful readings are left alone.
 */
export function ImageMatches({ search, onOpen, replacement, converting = false, onApplied }: MatchesProps) {
  const { state, reading, error } = search;
  const [checks, setChecks] = useState<ImageReplaceOutcome[] | null>(null);
  const [checked, setChecked] = useState<{ matches: OcrFindMatch[]; text: string } | null>(null);
  const [skipped, setSkipped] = useState<ReadonlySet<number>>(new Set());
  const [busy, setBusy] = useState<Progress | null>(null);
  const [note, setNote] = useState("");
  const abort = useRef<AbortController | null>(null);
  // a check holds for the matches and the text it was made for
  useEffect(() => { setChecks(null); setChecked(null); }, [state?.matches, replacement]);
  useEffect(() => { setSkipped(new Set()); }, [state?.matches]);
  useEffect(() => () => abort.current?.abort(), []);

  async function replace(dry: boolean, acknowledge = false): Promise<void> {
    // a check looks at every place; ticking one off later needs no new check
    const ms = dry ? state?.matches : checked?.matches.filter((_, i) => !(converting && skipped.has(i)));
    const text = dry ? replacement : checked?.text;
    if (!ms?.length || text == null) return;
    const mine = new AbortController();
    abort.current = mine;
    setBusy({ done: 0, total: 0 }); setNote("");
    try {
      const r = await call("raster.replace_all", {
        doc_id: search.docId, text: converting ? "" : text, dry_run: dry, acknowledge_signature: acknowledge,
        matches: ms.map((m) => ({ page: m.page, line: m.line, start: m.start, end: m.end, uncertain: m.uncertain })),
        texts: converting ? ms.map((m) => m.replacement ?? m.line.text.slice(m.start, m.end)) : null,
      }, { signal: mine.signal, onProgress: (p) => setBusy({ done: p.done, total: p.total }) });
      if (dry) { setChecks(r.results); setChecked({ matches: ms, text }); return; }
      const n = r.results.filter((x) => x.edit_id).length;
      setChecks(null); setChecked(null);
      setNote(t("replacedN", { n, total: ms.length }));
      if (r.changes) onApplied(r.changes);
    } catch (e) {
      if (mine.signal.aborted || (e instanceof RpcError && e.code === ErrorCode.CANCELLED)) return;
      if (e instanceof RpcError && e.code === ErrorCode.SIGNATURE_NOT_ACKNOWLEDGED) {
        if (await ask(t("signedConfirm"), { title: t("signedConfirmTitle"), kind: "warning" })) {
          setBusy(null);
          return replace(dry, true);
        }
      } else setNote(errorText(e));
    } finally {
      if (abort.current === mine) abort.current = null;
      setBusy(null);
    }
  }

  if (!state || state.pages === 0) return null;
  const around = converting ? 6 : 12;
  const okCount = checks?.filter((c) => c.status === "ok" && !(converting && skipped.has(c.index))).length ?? 0;
  const outcome = (i: number) => checks?.find((c) => c.index === i);
  return (
    <>
      <p className="muted">{t("imageMatchesN", { n: state.matches.length })}{state.truncated ? " +" : ""}</p>
      {reading
        ? <p className="muted" role="status">{t("imageReading", { n: reading.done + 1, total: reading.total })}{" "}
            <button className="link" onClick={search.stop}>{t("cancel")}</button></p>
        : state.pending.length > 0 && (
          <p className="muted">{t("imagePending", { n: state.pending.length })}{" "}
            <button onClick={search.readRest}>{t("imageRead")}</button></p>
        )}
      {error && <p className="muted" role="alert">{error}</p>}
      {state.matches.length > 0 && (
        <>
          {(converting || replacement !== null) && (
            <div className="row">
              <button onClick={() => void replace(true)} disabled={!!busy || !!reading}>{converting ? t("imageConvertCheck") : t("imageCheck")}</button>
              <button className="primary" disabled={!checks || okCount === 0 || !!busy || !!reading}
                onClick={() => void replace(false)}>{converting ? (checks ? t("imageConvertN", { n: okCount }) : t("imageConvert"))
                  : checks ? t("imageReplaceN", { n: okCount }) : t("imageReplace")}</button>
            </div>
          )}
          {busy && <BatchProgress at={busy} start={t("imageCheckingStart")} onCancel={() => abort.current?.abort()} />}
          {note && <p className="muted">{note}</p>}
          <ol className="matches">
            {state.matches.map((m, i) => {
              const pct = Math.round(m.confidence * 100);
              const c = outcome(i);
              return (
                <li key={`${m.page}_${m.line.reading_order}_${m.rect[0]}_${m.rect[1]}_${m.start}`}>
                  {converting && <input type="checkbox" checked={!m.uncertain && !skipped.has(i)} disabled={m.uncertain}
                    aria-label={t("convertThis")} title={t("convertThis")} onChange={() => setSkipped(toggled(skipped, i))} />}
                  <button className="link" onClick={() => onOpen(m, state.script)}>{t("pageN", { n: m.page + 1 })}</button>
                  <span className="ctx">{m.line.text.slice(Math.max(0, m.start - around), m.start)}
                    <mark>{m.line.text.slice(m.start, m.end)}</mark>{m.line.text.slice(m.end, m.end + around)}</span>
                  {converting && m.replacement != null && <span className="ctx new">→ {m.replacement}</span>}
                  <span className={`badge ${m.uncertain || pct < 80 ? "warn" : "ok"}`}>
                    {m.uncertain ? t(converting ? "imageStatus_uncertain" : "imageUncertain") : `OCR ${pct}%`}</span>
                  {c && <span className={`badge ${c.status === "ok" ? "ok" : "warn"}`}
                    title={coreText(c.detail)}>{t(`imageStatus_${c.status}` as const)}</span>}
                </li>
              );
            })}
          </ol>
          <p className="muted">{t(converting ? "imageConvertHint" : "imageEditHint")}</p>
        </>
      )}
    </>
  );
}
