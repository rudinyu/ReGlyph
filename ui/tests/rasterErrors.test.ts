import { describe, expect, it } from "vitest";
import enUS from "../src/i18n/en-US.json";
import { canForce, describeRasterReason, describeReflow, isNoParagraph, rasterFailure } from "../src/edit/rasterErrors";
import { ErrorCode } from "../src/rpc/protocol.gen";

const refused = (why: string) => `this picture cannot be edited in place: ${why}`;
const rpcError = (code: number, message: string) => Object.assign(new Error(message), { code });

describe("raster reasons", () => {
  it("translates the core's reasons instead of a generic failure", () => {
    // the core's own wording (core/src/reglyph_core/rpc/server.py, document/raster.py)
    const cases: [string, string, Record<string, string>?][] = [
      ["this page has no image text to edit", "rasterNoImage"],
      ["the line has no recognised characters", "rasterNoChars"],
      ["the characters of this column do not stand each in a cell of its own", "rasterVertical"],
      ["this text is drawn as shapes that cannot be edited: vertical text", "shapesVertical"],
      [refused("the picture is an inline image, not an image object of its own"), "rasterPicInline"],
      [refused("the picture is drawn more than once on this page"), "rasterPicTwice"],
      [refused("the same picture is used on other pages too (2, 3): editing it would change them all"),
        "rasterPicShared", { pages: "2, 3" }],
      [refused("the picture is rotated, mirrored or skewed on the page"), "rasterPicRotated"],
      [refused("the line runs past the edge of the picture"), "rasterPicEdge"],
      [refused("the text there is the page's own text, drawn over the picture"), "rasterPicPageText"],
      [refused("the picture cannot be written back: it has a colour-key or stencil mask the edit cannot keep"),
        "rasterPicMask"],
      [refused("the picture cannot be written back: its transparency is premultiplied (/Matte)"), "rasterPicMask"],
      [refused("the picture cannot be written back: it uses spot colours, which cannot be written back"),
        "rasterPicColours"],
      [refused("the picture cannot be written back: it has 16 bits per component"), "rasterPicColours"],
    ];
    for (const [message, key, vars] of cases) {
      expect(describeRasterReason(message), message).toEqual({ key, vars });
      expect(enUS).toHaveProperty(key);
    }
  });
  it("keeps the core's words when it does not know them", () => {
    expect(describeRasterReason(refused("something new"))).toEqual({ key: "rasterPicOther", vars: { reason: "something new" } });
    expect(describeRasterReason("no installed font matches this line"))
      .toEqual({ key: "rasterFailed", vars: { reason: "no installed font matches this line" } });
  });
  it("locks the edit only when the line can never be edited", () => {
    expect(rasterFailure(rpcError(ErrorCode.CANCELLED, "cancelled"))).toBeNull();
    expect(rasterFailure(rpcError(ErrorCode.UNSUPPORTED, refused("the picture is drawn more than once on this page"))))
      .toEqual({ reason: { key: "rasterPicTwice" }, final: true });
    expect(rasterFailure(rpcError(ErrorCode.INVALID_PARAMS, "the line has no recognised characters"))?.final).toBe(true);
    // a font that is missing can still be chosen by hand: not final
    expect(rasterFailure(rpcError(ErrorCode.NOT_FOUND, "no installed font matches this line"))?.final).toBe(false);
  });
});

it("why text cannot go on to the next line is said in the user's language, and the line stays editable", () => {
  expect(describeReflow("there is no clear paper below the paragraph for 7 characters")).toEqual({ key: "reflowNoRoom", vars: { n: "7" } });
  expect(describeReflow("the characters of these lines touch, and cannot be told apart").key).toBe("reflowNoCut");
  expect(describeReflow("something else is printed among the lines of this paragraph").key).toBe("reflowInTheWay");
  const none = rpcError(ErrorCode.UNSUPPORTED, "the lines around this one do not make a paragraph");
  expect(isNoParagraph(none)).toBe(true);
  expect(rasterFailure(none)?.final).toBe(false);
});

describe("edit anyway", () => {
  it("is offered for how an edit looks, never for a seal's text or a security pattern (LOCKED)", () => {
    expect(["complex_background", "unread"].every(canForce)).toBe(true);
    expect(["seal_text", "security_pattern", "stamp", "ok"].some(canForce)).toBe(false);
  });
});
