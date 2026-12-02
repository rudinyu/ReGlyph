import { describe, expect, it } from "vitest";
import { clampZoom, currentPage, fitWidthZoom, MAX_ZOOM, MIN_ZOOM, PAD, resolveZoom, stepZoom } from "../src/canvas/zoom";

describe("zoom", () => {
  it("fits the widest page into the viewport", () => {
    expect(fitWidthZoom(595 + 2 * PAD, 595)).toBeCloseTo(1);
    expect(fitWidthZoom(10, 595)).toBe(MIN_ZOOM);
  });
  it("steps through the zoom ladder and clamps at the ends", () => {
    expect(stepZoom(1, 1)).toBe(1.1);
    expect(stepZoom(1, -1)).toBe(0.9);
    expect(stepZoom(1.03, 1)).toBe(1.1); // between steps: next step up
    expect(stepZoom(1.03, -1)).toBe(1);
    expect(stepZoom(MAX_ZOOM, 1)).toBe(MAX_ZOOM);
    expect(stepZoom(MIN_ZOOM, -1)).toBe(MIN_ZOOM);
    expect(clampZoom(100)).toBe(MAX_ZOOM);
  });
  it("resolves fixed and fit-width modes", () => {
    expect(resolveZoom({ kind: "fixed", zoom: 2 }, 100, 595)).toBe(2);
    expect(resolveZoom({ kind: "fit-width" }, 595 * 2 + 2 * PAD, 595)).toBeCloseTo(2);
  });
  it("finds the page in the middle of the viewport", () => {
    const starts = [24, 1000, 2000, 3000];
    expect(currentPage(starts, 0, 800)).toBe(0);
    expect(currentPage(starts, 700, 800)).toBe(1);
    expect(currentPage(starts, 5000, 800)).toBe(3);
  });
});
