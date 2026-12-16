import { expect, test } from "vitest";
import { readingOrder } from "../src/edit/ImageMatches";

test("pages are read from the one on screen on, then from the start", () => {
  expect(readingOrder([0, 2, 5, 9], 4)).toEqual([5, 9, 0, 2]);
  expect(readingOrder([0, 2], 0)).toEqual([0, 2]);
  expect(readingOrder([], 3)).toEqual([]);
});
