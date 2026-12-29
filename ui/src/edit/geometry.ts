import { useCallback, useLayoutEffect, useRef, useState } from "react";
import type { RefObject } from "react";
import type { DocumentInfo } from "../rpc/client";
import { apply, userRectToView } from "../canvas/tiles";

/** View point (pt, top-left origin) -> PDF user space for a page. */
export function viewToUser(info: DocumentInfo, page: number, x: number, y: number): [number, number] {
  return apply(info.pages[page].to_user, x, y);
}

/** User-space rect -> CSS px box relative to the page element. */
export function userRectToCss(info: DocumentInfo, page: number, rect: number[], zoom: number) {
  const v = userRectToView(info.pages[page].to_view, rect);
  return { left: v.x * zoom, top: v.y * zoom, width: v.w * zoom, height: v.h * zoom };
}

type Box = { left: number; top: number; width: number; height: number };
type Rect = { left: number; top: number; right: number; bottom: number };

/** Where a popover of ``size`` goes for an ``anchor`` box (page coordinates):
 *  under it, or above it when there is no room below; shifted so it stays in
 *  the visible ``view`` (screen rects of the page and the scrolling view).
 *  ``beside``: next to it where there is room, for vertical text, which changes below. */
export function popoverPlace(anchor: Box, size: { w: number; h: number }, page: Rect, view: Rect, margin = 8,
                             beside = false) {
  const minLeft = view.left - page.left + margin;
  const maxLeft = view.right - page.left - margin - size.w;
  if (beside) {
    const right = anchor.left + anchor.width + 10, before = anchor.left - 10 - size.w;
    const side = right <= maxLeft ? right : before >= minLeft ? before : null;
    if (side !== null) {
      const lowest = view.bottom - page.top - margin - size.h;
      return { left: side, top: Math.max(view.top - page.top + margin, Math.min(anchor.top, lowest)) };
    }
  }
  let left = Math.max(0, anchor.left);
  if (left > maxLeft) left = maxLeft;
  if (left < minLeft) left = minLeft;
  let top = anchor.top + anchor.height + 6;
  const above = anchor.top - 6 - size.h;
  if (top + size.h > view.bottom - page.top - margin && above >= view.top - page.top + margin) top = above;
  return { left, top };
}

const MIN_WIDTH = 320, MAX_WIDTH = 520; // of a popover, as in styles.css

/** Position of a popover under (or, without room, above) an anchor box, kept
 *  inside the visible part of the scrolling view: shifted left when it would
 *  run past the right edge, so nothing is cut off. Re-measured when its
 *  content changes size. */
export function useInView(anchor: { left: number; top: number; width: number; height: number }, beside = false) {
  const ref = useRef<HTMLDivElement>(null);
  const [pos, setPos] = useState<{ left: number; top: number; maxWidth?: number }>(
    { left: Math.max(0, anchor.left), top: anchor.top + anchor.height + 6 });
  const place = useCallback(() => {
    const el = ref.current;
    const parent = el?.offsetParent as HTMLElement | null;
    const view = el?.closest(".scroller") as HTMLElement | null;
    if (!el || !parent || !view) return;
    const all = view.getBoundingClientRect();
    const shown = { left: all.left, top: all.top,  // without the scroll bars
                    right: all.left + view.clientWidth, bottom: all.top + view.clientHeight };
    const { left, top } = popoverPlace(anchor, { w: el.offsetWidth, h: el.offsetHeight },
                                       parent.getBoundingClientRect(), shown, 8, beside);
    const maxWidth = Math.min(MAX_WIDTH, Math.max(MIN_WIDTH, view.clientWidth - 16));
    setPos((old) => (old.left === left && old.top === top && old.maxWidth === maxWidth ? old : { left, top, maxWidth }));
  }, [anchor.left, anchor.top, anchor.width, anchor.height, beside]);
  useLayoutEffect(() => {
    place();
    const el = ref.current;
    const view = el?.closest(".scroller");
    const ro = new ResizeObserver(() => place());
    if (el) ro.observe(el);
    if (view) ro.observe(view);
    view?.addEventListener("scroll", place, { passive: true });
    return () => { ro.disconnect(); view?.removeEventListener("scroll", place); };
  }, [place]);
  return { ref, style: pos };
}

const PANEL_TOP = 176; // where a panel that floats over the page area usually is
const PANEL_GAP = 12;

function overlap(at: { left: number; top: number }, size: { w: number; h: number }, box: Rect, gap: number): number {
  const w = Math.min(at.left + size.w, box.right + gap) - Math.max(at.left, box.left - gap);
  const h = Math.min(at.top + size.h, box.bottom + gap) - Math.max(at.top, box.top - gap);
  return w > 0 && h > 0 ? w * h : 0;
}

/** Where a floating panel of ``size`` goes so that it covers none of ``boxes`` (all screen rects):
 *  where it is (``now``) while that is free, so that it does not jump about, else its ``usual``
 *  place, else below, above or beside one of them or in a corner of ``view``, whichever is first
 *  free. Nothing free (a box as large as the page): where it covers the least. */
export function panelPlace(size: { w: number; h: number }, boxes: Rect[], view: Rect, usual: { left: number; top: number },
                           now: { left: number; top: number } | null = null, margin = 8) {
  const minLeft = view.left + margin, maxLeft = Math.max(minLeft, view.right - margin - size.w);
  const minTop = view.top + margin, maxTop = Math.max(minTop, view.bottom - margin - size.h);
  const inside = (p: { left: number; top: number }) =>
    ({ left: Math.min(Math.max(p.left, minLeft), maxLeft), top: Math.min(Math.max(p.top, minTop), maxTop) });
  const seen = boxes.filter((b) => b.right > view.left && b.left < view.right && b.bottom > view.top && b.top < view.bottom);
  const covers = (p: { left: number; top: number }) => seen.reduce((sum, b) => sum + overlap(p, size, b, PANEL_GAP / 2), 0);
  const tries = [usual];
  if (now && inside(now).left === now.left && inside(now).top === now.top) tries.unshift(now);
  for (const b of seen) {
    const left = (b.left + b.right - size.w) / 2, top = (b.top + b.bottom - size.h) / 2;
    tries.push(inside({ left, top: b.bottom + PANEL_GAP }), inside({ left, top: b.top - PANEL_GAP - size.h }),
               inside({ left: b.right + PANEL_GAP, top }), inside({ left: b.left - PANEL_GAP - size.w, top }));
  }
  tries.push({ left: maxLeft, top: minTop }, { left: minLeft, top: minTop },
             { left: maxLeft, top: maxTop }, { left: minLeft, top: maxTop });
  let best = tries[0], least = Infinity;
  for (const p of tries) {
    const c = covers(p);
    if (c === 0) return p;
    if (c < least) { best = p; least = c; }
  }
  return best;
}

/** Position on the screen of a floating panel that keeps off ``boxes`` (page coordinates of ``page``,
 *  an element that fills the page). Found again when they, the panel or the window change size and
 *  when the page scrolls, but not while ``still()``: under a drag it would run away from the pointer. */
export function usePanelPlace(boxes: Box[], page: RefObject<HTMLElement | null>, shown: boolean, still: () => boolean) {
  const ref = useRef<HTMLDivElement>(null);
  const [pos, setPos] = useState<{ left: number; top: number } | null>(null);
  const latest = useRef({ boxes, still });
  latest.current = { boxes, still };
  const key = boxes.map((b) => [b.left, b.top, b.width, b.height].map(Math.round).join()).join(";");
  const place = useCallback(() => {
    const el = ref.current, on = page.current, view = on?.closest(".scroller");
    if (!el || !on || !view || latest.current.still()) return;
    const origin = on.getBoundingClientRect(), all = view.getBoundingClientRect();
    const size = { w: el.offsetWidth, h: el.offsetHeight };
    const rects = latest.current.boxes.map((b) => ({ left: origin.left + b.left, top: origin.top + b.top,
      right: origin.left + b.left + b.width, bottom: origin.top + b.top + b.height }));
    const area = { left: all.left, top: all.top, right: all.left + view.clientWidth, bottom: all.top + view.clientHeight };
    setPos((old) => {
      const to = panelPlace(size, rects, area, { left: (window.innerWidth - size.w) / 2, top: PANEL_TOP }, old);
      return old && old.left === to.left && old.top === to.top ? old : to;
    });
  }, [page]);
  useLayoutEffect(() => {
    if (!shown) { setPos(null); return undefined; }  // next time from its usual place
    const el = ref.current, view = page.current?.closest(".scroller");
    const ro = new ResizeObserver(() => place());
    if (el) ro.observe(el);
    if (view) ro.observe(view);
    view?.addEventListener("scroll", place, { passive: true });
    return () => { ro.disconnect(); view?.removeEventListener("scroll", place); };
  }, [shown, place, page]);
  useLayoutEffect(() => { if (shown) place(); }, [shown, key, place]);
  return { ref, place, style: pos ? { ...pos, transform: "none" } : undefined };
}
