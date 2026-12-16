import { describe, expect, it } from "vitest";
import { boxFromDrag, boxOnScreen, clampPercent, handles, runsTo, styleLabel, textStyle } from "../src/edit/textStyle";

describe("text size and box", () => {
  it("sends nothing when the text keeps its size", () => {
    expect(textStyle("100", "100", null)).toBeNull();
    expect(textStyle("", "abc", null)).toBeNull();
    expect(textStyle("120", "90", 200)).toEqual({ width: 1.2, height: 0.9, box_width_pt: 200, dx_pt: 0, dy_pt: 0,
                                                     push: true });
    expect(textStyle("100", "100", null, { x: 5, y: 0 })?.dx_pt).toBe(5);
  });
  it("keeps percentages in the range the core accepts", () => {
    expect(clampPercent("5")).toBe("20");
    expect(clampPercent("9000")).toBe("500");
    expect(clampPercent("-")).toBe("100");
  });
  it("keeps the side the placement keeps", () => {
    const box = { left: 100, top: 10, width: 50, height: 20 };
    expect(boxOnScreen("align_left", "right", box, 80)).toEqual({ ...box, width: 80 });
    expect(boxOnScreen("align_right", "right", box, 80)).toEqual({ ...box, left: 70, width: 80 });
    expect(boxOnScreen("align_center", "right", box, 80)).toEqual({ ...box, left: 85, width: 80 });
    expect(boxOnScreen("align_left", "bottom", box, 80)).toEqual({ ...box, height: 80 });
    expect(boxOnScreen("align_left", "top", box, 80)).toEqual({ ...box, top: -50, height: 80 });
  });
  it("knows which way the text runs on the screen", () => {
    const upright = [1, 0, 0, -1, 0, 400], turned = [0, 1, 1, 0, 0, 0]; // user space -> view
    expect(runsTo([1, 0], upright)).toBe("right");
    expect(runsTo([0, -1], upright)).toBe("bottom");
    expect(runsTo([0, 1], upright)).toBe("top");
    expect(runsTo([1, 0], turned)).toBe("bottom");
    expect(handles("align_left", "bottom")).toEqual(["bottom"]);
    expect(handles("align_right", "bottom")).toEqual(["top"]);
    expect(handles("align_center", "right")).toEqual(["left", "right"]);
  });
  it("turns a drag into a width in points", () => {
    expect(boxFromDrag(100, 40, 9, "right", "align_left", 2)).toBe(70);
    expect(boxFromDrag(100, -40, 9, "left", "align_right", 2)).toBe(70);
    expect(boxFromDrag(100, 20, 9, "right", "align_center", 2)).toBe(70);
    expect(boxFromDrag(100, -900, 9, "right", "align_left", 2)).toBe(5);
    expect(boxFromDrag(100, 9, 40, "bottom", "align_left", 2)).toBe(70);
  });
  it("names only what changed", () => {
    const same = { width: 1, height: 1, box_width_pt: null, dx_pt: 0, dy_pt: 0, push: true };
    expect(styleLabel({ ...same, width: 1.2, box_width_pt: 200 })).toBe("↔ 120% ▭ 200 pt");
    expect(styleLabel({ ...same, dy_pt: 3 })).toBe("✥");
    expect(styleLabel(same)).toBe("⇥");
  });
});
