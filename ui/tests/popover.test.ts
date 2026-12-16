import { describe, expect, it } from "vitest";
import { popoverPlace } from "../src/edit/geometry";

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
