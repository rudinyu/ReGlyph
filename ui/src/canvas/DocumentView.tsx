import { forwardRef, useEffect, useImperativeHandle, useLayoutEffect, useMemo, useRef, useState, type MouseEvent as ReactMouseEvent, type ReactNode } from "react";
import { useVirtualizer } from "@tanstack/react-virtual";
import { core, type DocumentInfo } from "../rpc/client";
import { PageView, type PickMode } from "./PageView";
import { quantiseScale } from "./tiles";
import { currentPage, GAP, PAD, resolveZoom, type ZoomMode } from "./zoom";

export interface DocumentViewHandle {
  scroller: HTMLDivElement | null;
  visibleRange: () => [number, number];
  pageTop: (page: number) => number;
  scrollToPage: (page: number) => void;
}

interface Props {
  info: DocumentInfo;
  mode: ZoomMode;
  /** Bumped when the core restarts: remounts tiles so they are requested again. */
  epoch: number;
  onPageChange?: (page: number) => void;
  onZoom?: (zoom: number) => void;
  /** Page revisions after edits (missing = 0). */
  revs?: Record<number, number>;
  onPick?: (page: number, xPt: number, yPt: number, mode: PickMode) => void;
  onMenu?: (page: number, xPt: number, yPt: number, e: ReactMouseEvent<HTMLDivElement>) => void;
  overlayFor?: (page: number) => ReactNode;
}

/** Virtualised vertical page list: only pages near the viewport are mounted. */
export const DocumentView = forwardRef<DocumentViewHandle, Props>(function DocumentView(
  { info, mode, epoch, onPageChange, onZoom, revs, onPick, onMenu, overlayFor }, ref) {
  const scroller = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(800);

  useLayoutEffect(() => {
    const el = scroller.current!;
    const ro = new ResizeObserver(() => setWidth(el.clientWidth));
    ro.observe(el);
    setWidth(el.clientWidth);
    return () => ro.disconnect();
  }, []);

  const maxW = useMemo(() => Math.max(...info.pages.map((p) => p.w)), [info]);
  const zoom = resolveZoom(mode, width, maxW);
  const scale = quantiseScale(zoom * (window.devicePixelRatio || 1));

  const v = useVirtualizer({
    count: info.page_count,
    getScrollElement: () => scroller.current,
    estimateSize: (i) => info.pages[i].h * zoom + GAP,
    overscan: 2,
    paddingStart: PAD,
    paddingEnd: PAD,
  });

  // Keep the same spot of the same page in view when the zoom changes.
  const prevZoom = useRef(zoom);
  useLayoutEffect(() => {
    const el = scroller.current;
    const old = prevZoom.current;
    prevZoom.current = zoom;
    if (!el || old === zoom) { v.measure(); return; }
    const ratio = zoom / old;
    const atTop = el.scrollTop <= 1; // e.g. just opened: fit-width settles on the real width
    const anchorY = el.scrollTop + el.clientHeight / 2;
    const anchorX = el.scrollLeft + el.clientWidth / 2;
    v.measure();
    if (!atTop) el.scrollTop = (anchorY - PAD) * ratio + PAD - el.clientHeight / 2;
    el.scrollLeft = Math.max(0, anchorX * ratio - el.clientWidth / 2);
  }, [zoom]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => { onZoom?.(zoom); }, [zoom, onZoom]);

  const items = v.getVirtualItems();
  const first = items.length ? items[0].index : 0;
  const last = items.length ? items[items.length - 1].index : 0;

  // Tell the core what is on screen so it renders those tiles first and drops stale ones.
  useEffect(() => {
    void core.setVisible(info.doc_id, first, last).catch(() => undefined);
  }, [info.doc_id, first, last, epoch]);

  // Report the page in the middle of the viewport.
  const starts = useMemo(() => {
    const s: number[] = [];
    let y = PAD;
    for (const p of info.pages) { s.push(y); y += p.h * zoom + GAP; }
    return s;
  }, [info, zoom]);
  useEffect(() => {
    const el = scroller.current;
    if (!el || !onPageChange) return;
    let raf = 0;
    const update = () => { raf = 0; onPageChange(currentPage(starts, el.scrollTop, el.clientHeight)); };
    const onScroll = () => { if (!raf) raf = requestAnimationFrame(update); };
    update();
    el.addEventListener("scroll", onScroll, { passive: true });
    return () => { el.removeEventListener("scroll", onScroll); if (raf) cancelAnimationFrame(raf); };
  }, [starts, onPageChange]);

  useImperativeHandle(ref, () => ({
    scroller: scroller.current,
    visibleRange: () => {
      const el = scroller.current!;
      const top = el.scrollTop, bottom = top + el.clientHeight;
      const vis = v.getVirtualItems().filter((it) => it.end > top && it.start < bottom);
      return vis.length ? [vis[0].index, vis[vis.length - 1].index] : [0, -1];
    },
    pageTop: (page: number) => v.getOffsetForIndex(page, "start")?.[0] ?? 0,
    scrollToPage: (page: number) => {
      const p = Math.max(0, Math.min(info.page_count - 1, page));
      if (scroller.current) scroller.current.scrollTop = starts[p] - PAD / 2;
    },
  }));

  const contentW = maxW * zoom + 2 * PAD;
  return (
    <div className="scroller" ref={scroller}>
      <div style={{ height: v.getTotalSize(), width: Math.max(contentW, width), position: "relative" }}>
        {items.map((it) => (
          <PageView key={`${it.index}_${epoch}`} doc={info.doc_id} page={it.index} rev={revs?.[it.index] ?? 0}
            wPt={info.pages[it.index].w} hPt={info.pages[it.index].h} zoom={zoom} scale={scale} top={it.start}
            onPick={onPick} onMenu={onMenu} overlay={overlayFor?.(it.index)} />
        ))}
      </div>
    </div>
  );
});
