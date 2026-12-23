import { describe, expect, it } from "vitest";
import { toggled } from "./ImageMatches";
import { conversionName } from "./SearchPanel";

describe("conversion between Traditional and Simplified", () => {
  it("names the direction, and whether words change too", () => {
    expect([conversionName(true, false), conversionName(true, true)]).toEqual(["tw2s", "tw2sp"]);
    expect([conversionName(false, false), conversionName(false, true)]).toEqual(["s2tw", "s2twp"]);
  });
  it("leaves a place out and takes it back, without changing the set it was given", () => {
    const none: ReadonlySet<number> = new Set();
    const one = toggled(none, 3);
    expect([...one]).toEqual([3]);
    expect([...toggled(one, 3)]).toEqual([]);
    expect(none.size + one.size).toBe(1);
  });
});
