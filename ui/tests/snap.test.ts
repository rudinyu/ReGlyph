import { describe, expect, it } from "vitest";
import { alongOneAxis, nudge, snapMove } from "../src/edit/snap";

const box = { left: 100, top: 100, width: 40, height: 12 };
const other = { left: 200, top: 150, width: 80, height: 12 };

describe("moving text", () => {
  it("lines up with other text it is nearly level with", () => {
    expect(snapMove(box, box, 97, 48, [other])).toEqual({ dx: 100, dy: 50, guides: { x: 200, y: 150 } }); // left sides
    expect(snapMove(box, box, 137, 80, [other]).dx).toBe(140); // right sides
    expect(snapMove(box, box, 50, 80, [other])).toEqual({ dx: 50, dy: 80, guides: { x: null, y: null } });
  });
  it("keeps its own line or column when it is hardly left", () => {
    expect(snapMove(box, box, 60, 3, [])).toEqual({ dx: 60, dy: 0, guides: { x: null, y: 100 } });
    const moved = { ...box, left: 160 };
    expect(snapMove(moved, box, -58, 30, [])).toMatchObject({ dx: -60, dy: 30 });
  });
  it("goes one way with Shift", () => {
    expect(alongOneAxis(30, -12)).toEqual([30, 0]);
    expect(alongOneAxis(3, -12)).toEqual([0, -12]);
  });
  it("moves in small steps with the arrow keys", () => {
    expect(nudge("ArrowLeft", false)).toEqual({ x: -0.5, y: 0 });
    expect(nudge("ArrowDown", true)).toEqual({ x: 0, y: 5 });
    expect(nudge("a", false)).toBeNull();
  });
});
