import { describe, expect, it } from "vitest";
import { panelPlace, popoverPlace } from "../src/edit/geometry";

// page at x 100..900 on screen; the visible view is x 0..600, y 0..500
const page = { left: 100, top: 0, right: 900, bottom: 1200 };
const view = { left: 0, top: 0, right: 600, bottom: 500 };
const size = { w: 320, h: 200 };

describe("popoverPlace", () => {
  it("sits under the line when it fits", () => {
    expect(popoverPlace({ left: 50, top: 40, width: 100, height: 20 }, size, page, view)).toEqual({ left: 50, top: 66 });
  });
  it("moves left instead of running past the right edge of the view", () => {
    const p = popoverPlace({ left: 400, top: 40, width: 80, height: 20 }, size, page, view);
    expect(p.left + 100 + size.w).toBeLessThanOrEqual(600 - 8);
  });
  it("goes above the line when there is no room below", () => {
    const p = popoverPlace({ left: 50, top: 420, width: 100, height: 20 }, size, page, view);
    expect(p.top).toBe(420 - 6 - 200);
  });
  it("never starts left of the visible area", () => {
    const narrow = { left: 0, top: 0, right: 300, bottom: 500 };
    const p = popoverPlace({ left: 10, top: 40, width: 80, height: 20 }, size, page, narrow);
    expect(p.left).toBe(-100 + 8);
  });
  it("goes beside vertical text, on the side with room, and under it without", () => {
    const column = { left: 420, top: 40, width: 20, height: 300 };
    expect(popoverPlace(column, size, page, view, 8, true)).toEqual({ left: 420 - 10 - 320, top: 40 });
    expect(popoverPlace({ ...column, left: 20 }, size, page, view, 8, true)).toEqual({ left: 50, top: 40 });
    const narrow = { ...view, right: 450 };
    expect(popoverPlace({ ...column, left: 100 }, size, page, narrow, 8, true).top).toBe(346);
  });
});

describe("panelPlace", () => {
  const size = { w: 400, h: 160 };
  const view = { left: 0, top: 70, right: 1000, bottom: 800 };
  const usual = { left: 350, top: 176 };
  const box = (left: number, top: number, w: number, h: number) => ({ left, top, right: left + w, bottom: top + h });
  const clear = (p: { left: number; top: number }, b: ReturnType<typeof box>) =>
    p.left + size.w <= b.left || p.left >= b.right || p.top + size.h <= b.top || p.top >= b.bottom;
  const visible = (p: { left: number; top: number }) =>
    p.left >= view.left && p.top >= view.top && p.left + size.w <= view.right && p.top + size.h <= view.bottom;

  it("stays where it usually is when that covers nothing framed", () => {
    expect(panelPlace(size, [box(100, 500, 200, 40)], view, usual)).toEqual(usual);
    expect(panelPlace(size, [], view, usual)).toEqual(usual);
  });
  it("goes just below what it would cover", () => {
    const b = box(480, 276, 190, 34);
    const p = panelPlace(size, [b], view, usual);
    expect(p.top).toBe(b.bottom + 12);
    expect(clear(p, b) && visible(p)).toBe(true);
  });
  it("covers no frame of any place or size that leaves it room", () => {
    for (let left = -50; left < 1000; left += 90) for (let top = 0; top < 800; top += 45) for (const [w, h] of [[60, 20], [300, 60], [500, 250], [120, 600]]) {
      const b = box(left, top, w, h);
      const p = panelPlace(size, [b], view, usual);
      expect([left, top, w, h, clear(p, b), visible(p)]).toEqual([left, top, w, h, true, true]);
    }
  });
  it("keeps off the place pasted at too", () => {
    const a = box(450, 200, 200, 60), b = box(420, 290, 200, 160);
    const p = panelPlace(size, [a, b], view, usual);
    expect(clear(p, a) && clear(p, b) && visible(p)).toBe(true);
  });
  it("does not go back and forth: it stays while where it is covers nothing", () => {
    const now = { left: 300, top: 400 };
    expect(panelPlace(size, [box(100, 80, 50, 20)], view, usual, now)).toEqual(now);
    expect(panelPlace(size, [box(350, 420, 50, 20)], view, usual, now)).toEqual(usual);
  });
  it("covers as little as it can of a frame as large as the page", () => {
    const p = panelPlace(size, [box(20, 80, 900, 700)], view, usual);
    expect(visible(p)).toBe(true);
  });
  it("does not mind a frame scrolled out of sight", () => {
    expect(panelPlace(size, [box(450, -400, 200, 60)], view, usual)).toEqual(usual);
  });
});
