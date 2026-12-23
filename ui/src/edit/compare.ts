import { useEffect, useMemo, useRef, useState } from "react";
import { call, type DocumentInfo } from "../rpc/client";

/** A place where an edited page looks different from the page as opened (user space). */
export interface Place { page: number; rect: number[] }

/** The place ``dir`` (1 next, -1 previous) of ``at``, round the ends. Without one
 *  yet: from the page on screen, the first on it or after it (back: on it or before). */
export function stepPlace(places: Place[], at: number | null, dir: 1 | -1, page: number): number | null {
  const n = places.length;
  if (!n) return null;
  if (at !== null && at >= 0 && at < n) return (at + dir + n) % n;
  if (dir > 0) {
    const i = places.findIndex((p) => p.page >= page);
    return i < 0 ? 0 : i;
  }
  for (let i = n - 1; i >= 0; i--) if (places[i].page <= page) return i;
  return n - 1;
}

/** The edited pages, the one on screen first: its places are wanted first. */
export function editedPages(revs: Record<number, number>, page: number): number[] {
  const all = Object.keys(revs).map(Number).filter((p) => revs[p] > 0).sort((a, b) => a - b);
  return all.includes(page) ? [page, ...all.filter((p) => p !== page)] : all;
}

type Found = Record<number, { rev: number; areas: number[][] }>;

/** Where the edited pages differ from the file as opened, page by page while ``on``. */
export function useDifferences(info: DocumentInfo | null, revs: Record<number, number>, on: boolean, page: number,
                               onError: (e: unknown) => void): { places: Place[]; busy: boolean } {
  const [found, setFound] = useState<{ doc: string; pages: Found }>({ doc: "", pages: {} });
  const [busy, setBusy] = useState(false);
  const known = useRef(found);
  known.current = found;
  const onScreen = useRef(page);
  onScreen.current = page;
  const failed = useRef(onError);
  failed.current = onError;
  const doc = info?.doc_id ?? "";
  useEffect(() => {
    if (!on || !doc) return;
    const abort = new AbortController();
    void (async () => {
      setBusy(true);
      const have: Found = known.current.doc === doc ? { ...known.current.pages } : {};
      try {
        for (const p of editedPages(revs, onScreen.current)) {
          if (have[p]?.rev === revs[p]) continue;
          const r = await call("page.differences", { doc_id: doc, page: p }, { signal: abort.signal });
          if (abort.signal.aborted) return;
          have[p] = r;
          setFound({ doc, pages: { ...have } });
        }
      } catch (e) {
        if (!abort.signal.aborted) failed.current(e);
      } finally {
        if (!abort.signal.aborted) setBusy(false);
      }
    })();
    return () => abort.abort();
  }, [doc, on, revs]);
  const places = useMemo(() => (!on || found.doc !== doc ? [] : Object.keys(found.pages).map(Number).sort((a, b) => a - b)
    // a page edited since it was compared: its places come again shortly
    .filter((p) => found.pages[p].rev === (revs[p] ?? 0))
    .flatMap((p) => found.pages[p].areas.map((rect) => ({ page: p, rect })))), [on, found, doc, revs]);
  return { places, busy: on && busy };
}
