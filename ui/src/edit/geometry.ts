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
