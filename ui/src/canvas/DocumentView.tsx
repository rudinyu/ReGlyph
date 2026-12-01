import { forwardRef, useEffect, useImperativeHandle, useLayoutEffect, useRef, useState } from "react";
import { useVirtualizer } from "@tanstack/react-virtual";
import { core, type DocumentInfo } from "../rpc/client";
import { PageView } from "./PageView";
import { quantiseScale } from "./tiles";

const GAP = 16; // CSS px between pages
const PAD = 24; // CSS px around the page column

export interface DocumentViewHandle {
  scroller: HTMLDivElement | null;
  visibleRange: () => [number, number];
  pageTop: (page: number) => number;
}

/** Virtualised vertical page list: only pages near the viewport are mounted. */
export const DocumentView = forwardRef<DocumentViewHandle, { info: DocumentInfo }>(function DocumentView({ info }, ref) {
  const scroller = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(800);

  useLayoutEffect(() => {
    const el = scroller.current!;
    const ro = new ResizeObserver(() => setWidth(el.clientWidth));
    ro.observe(el);
    setWidth(el.clientWidth);
    return () => ro.disconnect();
  }, []);

  const maxW = Math.max(...info.pages.map((p) => p.w));
  const zoom = Math.max(0.1, (width - 2 * PAD) / maxW); // fit width
  const scale = quantiseScale(zoom * (window.devicePixelRatio || 1));

  const v = useVirtualizer({
    count: info.page_count,
    getScrollElement: () => scroller.current,
    estimateSize: (i) => info.pages[i].h * zoom + GAP,
    overscan: 2,
    paddingStart: PAD,
    paddingEnd: PAD,
  });

  // Re-measure when zoom changes (page heights are known exactly, no DOM measuring).
  useEffect(() => { v.measure(); }, [zoom]); // eslint-disable-line react-hooks/exhaustive-deps

  const items = v.getVirtualItems();
  const first = items.length ? items[0].index : 0;
  const last = items.length ? items[items.length - 1].index : 0;

  // Tell the core what is on screen so it renders those tiles first and drops stale ones.
  useEffect(() => {
    void core.setVisible(info.doc_id, first, last);
  }, [info.doc_id, first, last]);

  useImperativeHandle(ref, () => ({
    scroller: scroller.current,
    visibleRange: () => {
      const el = scroller.current!;
      const top = el.scrollTop, bottom = top + el.clientHeight;
      const vis = v.getVirtualItems().filter((it) => it.end > top && it.start < bottom);
      return vis.length ? [vis[0].index, vis[vis.length - 1].index] : [0, -1];
    },
    pageTop: (page: number) => v.getOffsetForIndex(page, "start")?.[0] ?? 0,
  }));

  return (
    <div className="scroller" ref={scroller}>
      <div style={{ height: v.getTotalSize(), position: "relative" }}>
        {items.map((it) => (
          <PageView key={it.index} doc={info.doc_id} page={it.index} wPt={info.pages[it.index].w}
            hPt={info.pages[it.index].h} zoom={zoom} scale={scale} top={it.start} />
        ))}
      </div>
    </div>
  );
});
