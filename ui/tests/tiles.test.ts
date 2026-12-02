import { describe, expect, it } from "vitest";
import { quantiseScale, TileTracker, tileUrl } from "../src/canvas/tiles";

describe("tiles", () => {
  it("quantises render scale to quarter steps so resizes reuse cached tiles", () => {
    expect(quantiseScale(1.13)).toBe(1.25);
    expect(quantiseScale(1.1)).toBe(1);
    expect(quantiseScale(0.01)).toBe(0.25);
  });
  it("builds tile URLs the shell can parse", () => {
    expect(tileUrl("ab_v0", 3, 1.25, 0, -1, "jpeg")).toMatch(/ab_v0\/3\/1250\/0\/-1\?fmt=jpeg$/);
  });
  it("tracks when a page is sharp", () => {
    const t = new TileTracker();
    t.setExpected(2, 2);
    t.tileLoaded(2, 0);
    expect(t.isSharp(2)).toBe(false);
    t.tileLoaded(2, 0);
    expect(t.isSharp(2)).toBe(true);
    t.resetPage(2);
    expect(t.isSharp(2)).toBe(false);
  });
});
