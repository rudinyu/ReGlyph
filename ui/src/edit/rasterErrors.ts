import { ErrorCode } from "../rpc/protocol.gen";
import type enUS from "../i18n/en-US.json";

type Key = keyof typeof enUS;

/** A reason an image line cannot be edited, as a translation key and its values. */
export interface Reason {
  key: Key;
  vars?: Record<string, string>;
}

// The core's own wording (core/src/reglyph_core/rpc/server.py and document/raster.py).
const NO_IMAGE_TEXT = "this page has no image text to edit";
const NOT_IN_CELLS = "the characters of this column do not stand each in a cell of its own";
const VERTICAL_SHAPES = "this text is drawn as shapes that cannot be edited: vertical text";
const NO_CHARS = "the line has no recognised characters";
const SHAPES_REFUSED = "this text is drawn as shapes that cannot be edited: ";
const PICTURE_REFUSED = "this picture cannot be edited in place: ";
const RECOLOR_SHAPES = "text drawn as shapes cannot be given another colour yet";
const NO_PARAGRAPH = "the lines around this one do not make a paragraph";
const REFLOW_MOVED = "a moved or resized line cannot push its text on to the next line";
const RECOLOR_MOVED = "a moved or resized line cannot be given another colour yet";

const PICTURE_RULES: [RegExp, Key, ((m: RegExpMatchArray) => Record<string, string>)?][] = [
  [/^the picture is an inline image/, "rasterPicInline"],
  [/^the picture is drawn more than once/, "rasterPicTwice"],
  [/^the same picture is used on other pages too \(([^)]*)\)/, "rasterPicShared", (m) => ({ pages: m[1] })],
  [/^the picture is rotated, mirrored or skewed/, "rasterPicRotated"],
  [/^the line runs past the edge of the picture/, "rasterPicEdge"],
  [/^the text there is the page's own text/, "rasterPicPageText"],
  [/^the picture cannot be written back: .*(mask|transparency)/, "rasterPicMask"],
  [/^the picture cannot be written back: .*(colour|16 bits)/, "rasterPicColours"],
];

/** The reason in the core's words, as a translated message key (the core's text when it is not known). */
export function describeRasterReason(message: string): Reason {
  if (message === NO_IMAGE_TEXT) return { key: "rasterNoImage" };
  if (message === NOT_IN_CELLS) return { key: "rasterVertical" };
  if (message === VERTICAL_SHAPES) return { key: "shapesVertical" };
  if (message === NO_CHARS) return { key: "rasterNoChars" };
  if (message === RECOLOR_SHAPES) return { key: "rasterColorShapes" };
  if (message === NO_PARAGRAPH) return { key: "rasterNoParagraph" };
  if (message === REFLOW_MOVED) return { key: "rasterReflowMoved" };
  if (message === RECOLOR_MOVED) return { key: "rasterColorMoved" };
  if (message.startsWith(SHAPES_REFUSED)) {
    const why = message.slice(SHAPES_REFUSED.length);
    return why.startsWith("the characters of this line cannot be told apart")
      ? { key: "shapesNotApart" } : { key: "shapesOther", vars: { reason: why } };
  }
  if (message.startsWith(PICTURE_REFUSED)) {
    const why = message.slice(PICTURE_REFUSED.length);
    for (const [re, key, vars] of PICTURE_RULES) {
      const m = why.match(re);
      if (m) return { key, vars: vars?.(m) };
    }
    return { key: "rasterPicOther", vars: { reason: why } };
  }
  return { key: "rasterFailed", vars: { reason: message } };
}

/** Why text could not go on to the next lines of its paragraph (core/src/reglyph_core/render/reflow.py). */
export function describeReflow(detail: string): Reason {
  const room = detail.match(/^there is no clear paper below the paragraph for (\d+) characters/);
  if (room) return { key: "reflowNoRoom", vars: { n: room[1] } };
  if (detail.startsWith("the characters of these lines touch")) return { key: "reflowNoCut" };
  if (detail.startsWith("something else is printed")) return { key: "reflowInTheWay" };
  return describeRasterReason(detail);
}

/**
 * A refusal about how the edit would look, which the user may take on themselves ("Edit anyway").
 * Not seal_text and security_pattern: LOCKED, no way round them is offered or accepted (the reasons are in
 * core/src/reglyph_core/render/locked.py). A stamp over the text has its own button ("Not a stamp").
 */
export const canForce = (status: string) => status === "complex_background" || status === "unread";

/** Pushing text on was refused because the lines around do not make a paragraph. */
export const isNoParagraph = (e: unknown) => e instanceof Error && e.message === NO_PARAGRAPH;

/**
 * A failed raster.preview or raster.commit: what to say, and whether the line
 * can never be edited (the image it is in is refused, or nothing was read),
 * so the popup stops offering an edit. Null for a cancelled request.
 */
export function rasterFailure(e: unknown): { reason: Reason; final: boolean } | null {
  const code = typeof e === "object" && e !== null && "code" in e ? (e as { code: unknown }).code : undefined;
  if (code === ErrorCode.CANCELLED) return null;
  const message = e instanceof Error ? e.message : String(e);
  // a character the page lacks: the user can frame one (Take from the page), so not final
  const missing = /the page has no .+ to copy/.test(message);
  // about the colour or the reflow chosen, not the line: without it the line can be edited
  const colour = message === RECOLOR_SHAPES || message === RECOLOR_MOVED || message === REFLOW_MOVED || message === NO_PARAGRAPH;
  const final = !missing && !colour && (code === ErrorCode.UNSUPPORTED || code === ErrorCode.INVALID_PARAMS);
  return { reason: describeRasterReason(message), final };
}
