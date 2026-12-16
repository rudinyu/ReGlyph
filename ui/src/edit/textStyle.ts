import type { Selection, TextStyle } from "../rpc/protocol.gen";

type LayoutName = Selection["default_layout"];

export const MIN_PERCENT = 20;
export const MAX_PERCENT = 500;
const MIN_BOX_PT = 5;

/** A typed percentage as it will be used: kept in range, 100 when it is no number. */
export function clampPercent(v: string): string {
  const n = Number(v);
  if (!v.trim() || !Number.isFinite(n)) return "100";
  return String(Math.min(MAX_PERCENT, Math.max(MIN_PERCENT, n)));
}

/** How far the text was dragged on the screen (pt). */
export interface Move { x: number; y: number }

/** The size, box and place to send to the core; null when the text keeps its own. */
export function textStyle(widthPct: string, heightPct: string, boxWidth: number | null,
                          move: Move = { x: 0, y: 0 }): TextStyle | null {
  const width = Number(clampPercent(widthPct)) / 100;
  const height = Number(clampPercent(heightPct)) / 100;
  if (width === 1 && height === 1 && boxWidth === null && !move.x && !move.y) return null;
  return { width, height, box_width_pt: boxWidth, dx_pt: move.x, dy_pt: move.y, push: true };
}

type Box = { left: number; top: number; width: number; height: number };
export type Side = "left" | "right" | "top" | "bottom";

/** The way the text runs on the screen: the side of the selection its end is at. */
export function runsTo(direction: number[], toView: number[]): Side {
  const x = toView[0] * direction[0] + toView[2] * direction[1];
  const y = toView[1] * direction[0] + toView[3] * direction[1];
  if (Math.abs(x) >= Math.abs(y)) return x >= 0 ? "right" : "left";
  return y > 0 ? "bottom" : "top";
}

const OPPOSITE: Record<Side, Side> = { left: "right", right: "left", top: "bottom", bottom: "top" };
export const isVertical = (end: Side) => end === "top" || end === "bottom";

/** The sides of the box that can be dragged: the ones the placement lets move. */
export function handles(layout: LayoutName, end: Side): Side[] {
  if (layout === "align_center") return [OPPOSITE[end], end];
  return [layout === "align_right" || layout === "align_decimal" ? OPPOSITE[end] : end];
}

/** The text box ``length`` px long on the screen, around the old text ``box``:
 *  the end or the middle the placement keeps does not move. */
export function boxOnScreen(layout: LayoutName, end: Side, box: Box, length: number): Box {
  const old = isVertical(end) ? box.height : box.width;
  const moved = handles(layout, end);
  const shift = moved.length === 2 ? (old - length) / 2
    : moved[0] === "left" || moved[0] === "top" ? old - length : 0;
  return isVertical(end) ? { ...box, top: box.top + shift, height: length }
                         : { ...box, left: box.left + shift, width: length };
}

/** Box length (pt) after dragging one of its sides by (dx, dy) px. A centred
 *  box grows on both sides. */
export function boxFromDrag(startPx: number, dx: number, dy: number, side: Side, layout: LayoutName, zoom: number) {
  const out = { right: dx, left: -dx, bottom: dy, top: -dy }[side];
  return Math.max(MIN_BOX_PT, (startPx + out * (layout === "align_center" ? 2 : 1)) / zoom);
}

/** "↔ 120% ↕ 90% ▭ 200 pt": what an edit changed about the text's size. */
export function styleLabel(s: { width: number; height: number; box_width_pt: number | null;
                               dx_pt: number; dy_pt: number; push: boolean }): string {
  return [s.width !== 1 && `↔ ${Math.round(s.width * 100)}%`, s.height !== 1 && `↕ ${Math.round(s.height * 100)}%`,
          s.box_width_pt !== null && `▭ ${Math.round(s.box_width_pt)} pt`,
          (s.dx_pt !== 0 || s.dy_pt !== 0) && "✥", s.push && s.width === 1 && s.height === 1
            && s.box_width_pt === null && !s.dx_pt && !s.dy_pt && "⇥"].filter(Boolean).join(" ");
}
