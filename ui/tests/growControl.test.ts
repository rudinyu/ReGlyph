import { expect, test } from "vitest";
import { boxAlign, boxLength } from "../src/edit/GrowControl";

test("the box keeps its length for a shorter text and follows a longer one", () => {
  expect(boxLength(100, 60)).toBe(100);
  expect(boxLength(100, 140)).toBe(140);
});

test("only sides are alignments of a text box's lines", () => {
  expect(boxAlign("align_right")).toBe("align_right");
  expect(boxAlign("align_decimal")).toBeNull();
  expect(boxAlign(null)).toBeNull();
});
