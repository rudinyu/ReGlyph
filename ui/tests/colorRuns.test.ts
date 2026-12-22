import { describe, expect, it } from "vitest";
import { codePoints, colorRuns, mapRange, paint, respliceColors, type CharColors } from "../src/edit/colorRuns";

const R = [1, 0, 0], B = [0, 0, 1];
const none = (s: string): CharColors => Array.from(s).map(() => null);

describe("text colour of image edits", () => {
  it("colours the selected characters, or the whole line when nothing is selected", () => {
    expect(colorRuns(paint(none("12,345"), 3, 6, R))).toEqual([{ start: 3, end: 6, color: R }]);
    expect(colorRuns(paint(none("12,345"), 4, 4, R))).toEqual([{ start: 0, end: 6, color: R }]);
    expect(colorRuns(paint(paint(none("12,345"), 0, 6, R), 1, 2, null)))
      .toEqual([{ start: 0, end: 1, color: R }, { start: 2, end: 6, color: R }]);
  });

  it("keeps the colours of the characters around what is typed", () => {
    const c = paint(paint(none("A 12 B"), 0, 1, R), 5, 6, B);
    const after = respliceColors("A 12 B", "A 345 B", c);
    expect(colorRuns(after)).toEqual([{ start: 0, end: 1, color: R }, { start: 6, end: 7, color: B }]);
  });

  it("gives typed characters the colour of what they replace", () => {
    const c = paint(none("A 12 B"), 2, 4, R);
    expect(colorRuns(respliceColors("A 12 B", "A 345 B", c))).toEqual([{ start: 2, end: 5, color: R }]);
  });

  it("counts code points, as the core does", () => {
    expect(codePoints("𠀋ab", 2)).toBe(1);
    expect(respliceColors("𠀋a", "𠀋ab", paint(none("𠀋a"), 0, 1, R))).toEqual([R, null, null]);
  });

  it("takes characters selected in the line as read to the text in the box", () => {
    expect(mapRange("TYPE 358", "TYPE 358", 5, 6)).toEqual([5, 6]);
    expect(mapRange("A 12 B", "A 345 B", 0, 1)).toEqual([0, 1]);   // before what was typed
    expect(mapRange("A 12 B", "A 345 B", 5, 6)).toEqual([6, 7]);   // after it
    expect(mapRange("A 12 B", "A 345 B", 2, 4)).toBeNull();        // what was typed over
    expect(mapRange("日本", "日本", 1, 2)).toEqual([1, 2]);
  });
});
