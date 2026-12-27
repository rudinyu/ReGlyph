import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { AllowOver, overChoice } from "./AllowOver";

const over = { status: "overflow", in_cell: true }, ok = { status: "ok", in_cell: false };

describe("the choice to let the text go over", () => {
  it("is offered only when the text does not fit", () => {
    expect(overChoice(null, false, false).shown).toBe(false);
    expect(overChoice(ok, false, false).shown).toBe(false);
    expect(overChoice(over, false, false)).toEqual({ shown: true, inCell: true });
  });

  it("stays once taken, though the check then says ok, and still names the table line", () => {
    expect(overChoice(ok, true, true)).toEqual({ shown: true, inCell: true });
    expect(overChoice(null, true, true)).toEqual({ shown: true, inCell: true });
    expect(overChoice({ status: "overflow", in_cell: false }, true, true).inCell).toBe(false);
  });

  it("can be taken back: the box is shown ticked", () => {
    const html = renderToStaticMarkup(createElement(AllowOver, { allowed: true, setAllowed: () => {}, shown: true, inCell: true }));
    expect(html).toContain("checked");
    expect(renderToStaticMarkup(createElement(AllowOver, { allowed: false, setAllowed: () => {}, shown: false, inCell: true }))).toBe("");
  });
});
