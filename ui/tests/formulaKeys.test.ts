import { describe, expect, it } from "vitest";
import { typeKey } from "../src/edit/FormulaKeys";

describe("formula keys", () => {
  it("type at the caret and leave it where the next character goes", () => {
    expect(typeKey("x = ", 4, 4, "sqrt(|)")).toEqual({ text: "x = sqrt()", caret: 9 });
    expect(typeKey("ab", 1, 1, "±")).toEqual({ text: "a±b", caret: 2 });
  });
  it("take what is selected inside", () => {
    expect(typeKey("a+b", 0, 3, "\\\\frac{|}{}").text).toBe("\\\\frac{a+b}{}");
    expect(typeKey("a+b", 0, 3, "π").text).toBe("π");
  });
});
