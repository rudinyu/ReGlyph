import { describe, expect, it } from "vitest";
import { editedPages, stepPlace, type Place } from "./compare";

const at = (...pages: number[]): Place[] => pages.map((page) => ({ page, rect: [0, 0, 1, 1] }));

describe("stepPlace", () => {
  it("goes through the places and round the ends", () => {
    expect(stepPlace(at(0, 0, 4), 0, 1, 0)).toBe(1);
    expect(stepPlace(at(0, 0, 4), 2, 1, 0)).toBe(0);
    expect(stepPlace(at(0, 0, 4), 0, -1, 0)).toBe(2);
  });
  it("starts from the page on screen", () => {
    expect(stepPlace(at(0, 2, 4), null, 1, 1)).toBe(1);
    expect(stepPlace(at(0, 2, 4), null, -1, 3)).toBe(1);
    expect(stepPlace(at(0, 2, 4), null, 1, 9)).toBe(0);
    expect(stepPlace(at(3), null, -1, 1)).toBe(0);
  });
  it("has nowhere to go without places, and starts again when the one shown is gone", () => {
    expect(stepPlace([], null, 1, 0)).toBeNull();
    expect(stepPlace(at(0, 1), 5, 1, 1)).toBe(1);
  });
});

it("editedPages: the page on screen first, pages without edits left out", () => {
  expect(editedPages({ 0: 1, 3: 2, 5: 0, 10: 1 }, 3)).toEqual([3, 0, 10]);
  expect(editedPages({ 0: 1, 3: 2 }, 7)).toEqual([0, 3]);
});
