import { describe, expect, it } from "vitest";
import { apply, quantiseScale, TileTracker, tileUrl, userRectToView } from "../src/canvas/tiles";

describe("tiles", () => {
  it("quantises render scale to quarter steps so resizes reuse cached tiles", () => {
    expect(quantiseScale(1.13)).toBe(1.25);
    expect(quantiseScale(1.1)).toBe(1);
    expect(quantiseScale(0.01)).toBe(0.25);
  });
  it("builds tile URLs the shell can parse", () => {
    expect(tileUrl("ab_v0", 3, 2, 1.25, 0, -1, "jpeg")).toMatch(/ab_v0\/3\/2\/1250\/0\/-1\?fmt=jpeg$/);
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

describe("coordinates", () => {
  // A4 portrait without rotation: user space has y up, view space y down.
  const toView = [1, 0, 0, -1, 0, 842];
  const toUser = [1, 0, 0, -1, 0, 842];
  it("maps view clicks to user space and back", () => {
    expect(apply(toUser, 100, 42)).toEqual([100, 800]);
    expect(apply(toView, 100, 800)).toEqual([100, 42]);
  });
  it("turns a user rect into a view rect", () => {
    expect(userRectToView(toView, [100, 790, 160, 805])).toEqual({ x: 100, y: 37, w: 60, h: 15 });
  });
});
