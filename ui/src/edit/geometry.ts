import { useCallback, useLayoutEffect, useRef, useState } from "react";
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
