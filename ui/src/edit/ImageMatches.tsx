import { useCallback, useEffect, useRef, useState } from "react";
import { call, ErrorCode, RpcError, type DocumentInfo } from "../rpc/client";
import type { OcrFindMatch } from "../rpc/protocol.gen";
import { t } from "../i18n";

export interface ImageQuery { query: string; case_sensitive: boolean; regex: boolean; uncertain: boolean; pages: number[] | null }

interface State { matches: OcrFindMatch[]; pending: number[]; pages: number; truncated: boolean; script: string }

/** Pages read without asking; more than this takes a while, so there is a button. */
const READ_AT_ONCE = 3;

const inOrder = (a: OcrFindMatch, b: OcrFindMatch) => a.page - b.page;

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
      setError(e instanceof Error ? e.message : String(e));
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

  return { state, reading, error, search, clear, stop, readRest };
}

type Search = ReturnType<typeof useImageSearch>;

/** The matches in images, below those in the document's own text. */
export function ImageMatches({ search, onOpen }: { search: Search; onOpen: (m: OcrFindMatch, script: string) => void }) {
  const { state, reading, error } = search;
  if (!state || state.pages === 0) return null;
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
          <ol className="matches">
            {state.matches.map((m) => {
              const pct = Math.round(m.confidence * 100);
              return (
                <li key={`${m.page}_${m.line.reading_order}_${m.rect[0]}_${m.rect[1]}_${m.start}`}>
                  <button className="link" onClick={() => onOpen(m, state.script)}>{t("pageN", { n: m.page + 1 })}</button>
                  <span className="ctx">{m.line.text.slice(Math.max(0, m.start - 12), m.start)}
                    <mark>{m.line.text.slice(m.start, m.end)}</mark>{m.line.text.slice(m.end, m.end + 12)}</span>
                  <span className={`badge ${m.uncertain || pct < 80 ? "warn" : "ok"}`}>
                    {m.uncertain ? t("imageUncertain") : `OCR ${pct}%`}</span>
                </li>
              );
            })}
          </ol>
          <p className="muted">{t("imageEditHint")}</p>
        </>
      )}
    </>
  );
}
