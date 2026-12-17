export interface Box { left: number; top: number; width: number; height: number }
/** Lines to show while dragging: what the text is level with (px on the page). */
export interface Guides { x: number | null; y: number | null }
export interface Snapped { dx: number; dy: number; guides: Guides }

export const SNAP_PX = 5;

const xs = (b: Box) => [b.left, b.left + b.width / 2, b.left + b.width];
const ys = (b: Box) => [b.top, b.top + b.height / 2, b.top + b.height];

/** The smallest shift that brings one of ``mine`` level with the same line of another box. */
function nearest(mine: number[], others: number[][], near: number): { by: number; at: number } | null {
  let best: { by: number; at: number } | null = null;
  for (const o of others) {
    o.forEach((at, i) => {
      const by = at - mine[i];
      if (Math.abs(by) <= near && (!best || Math.abs(by) < Math.abs(best.by))) best = { by, at };
    });
  }
  return best;
}

/**
 * A drag by (dx, dy) px of the text at ``box``, level with other text where it
 * nearly is: left, middle and right, top, middle and bottom. The text's own
 * first place (``home``) counts too, so that it is easy to keep its line.
 */
export function snapMove(box: Box, home: Box, dx: number, dy: number, others: Box[], near = SNAP_PX): Snapped {
  const now = { ...box, left: box.left + dx, top: box.top + dy };
  const all = [home, ...others];
  const x = nearest(xs(now), all.map(xs), near), y = nearest(ys(now), all.map(ys), near);
  return { dx: dx + (x?.by ?? 0), dy: dy + (y?.by ?? 0), guides: { x: x?.at ?? null, y: y?.at ?? null } };
}

/** With Shift: only along the direction it was dragged further in. */
export const alongOneAxis = (dx: number, dy: number): [number, number] => (Math.abs(dx) >= Math.abs(dy) ? [dx, 0] : [0, dy]);

/** Arrow keys move the text by half a point, with Shift by five; null for other keys. */
export function nudge(key: string, shift: boolean): { x: number; y: number } | null {
  const d = shift ? 5 : 0.5;
  return ({ ArrowLeft: { x: -d, y: 0 }, ArrowRight: { x: d, y: 0 }, ArrowUp: { x: 0, y: -d }, ArrowDown: { x: 0, y: d } } as
    Record<string, { x: number; y: number }>)[key] ?? null;
}
