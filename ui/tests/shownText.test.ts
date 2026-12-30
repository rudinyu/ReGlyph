import { expect, test } from "vitest";
import { shownText } from "../src/edit/shownText";

test("a minus sign the font calls a soft hyphen is seen", () => {
  expect(shownText("\u00ad338,993.10")).toBe("-338,993.10");
  expect(shownText("A\u00ad12 \u2013 B")).toBe("A-12 \u2013 B"); // others are seen as they are
});
