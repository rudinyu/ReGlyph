/**
 * Text colour of image edits: a colour per character of the new text (null:
 * the colour it has), kept in step as the text is typed, and sent to the core
 * as runs. Indexes count code points, as the core does.
 */
export type Rgb = number[]; // r, g, b each 0-1
export type CharColors = (Rgb | null)[];

export interface ColorRun { start: number; end: number; color: Rgb }

const same = (a: Rgb | null, b: Rgb | null) =>
  a === b || (a !== null && b !== null && a.length === b.length && a.every((v, i) => v === b[i]));

/** A UTF-16 index of ``text`` (as an input's selection gives it) in code points. */
export const codePoints = (text: string, index: number) => Array.from(text.slice(0, index)).length;

/**
 * The colours after ``before`` was changed to ``after``: the characters kept
 * before and after the change keep theirs; typed ones take the colour of what
 * they replace when all of it had one colour, else none.
 */
export function respliceColors(before: string, after: string, colors: CharColors): CharColors {
  const a = Array.from(before), b = Array.from(after);
  if (!colors.some((c) => c)) return b.map(() => null);
  let p = 0;
  while (p < a.length && p < b.length && a[p] === b[p]) p++;
  let s = 0;
  while (s < a.length - p && s < b.length - p && a[a.length - 1 - s] === b[b.length - 1 - s]) s++;
  const replaced = colors.slice(p, a.length - s);
  const inherit = replaced.length > 0 && replaced.every((c) => same(c, replaced[0])) ? replaced[0] : null;
  return [...colors.slice(0, p), ...b.slice(p, b.length - s).map(() => inherit), ...colors.slice(a.length - s)];
}

/** ``colors`` with ``color`` (null: back to its own) on [start, end); nothing selected: the whole line. */
export function paint(colors: CharColors, start: number, end: number, color: Rgb | null): CharColors {
  const [lo, hi] = start === end ? [0, colors.length] : [Math.min(start, end), Math.max(start, end)];
  return colors.map((c, i) => (i >= lo && i < hi ? color : c));
}

/** The runs of one colour, for raster.preview and raster.commit. */
export function colorRuns(colors: CharColors): ColorRun[] {
  const runs: ColorRun[] = [];
  colors.forEach((c, i) => {
    if (!c) return;
    const last = runs[runs.length - 1];
    if (last && last.end === i && same(last.color, c)) last.end = i + 1;
    else runs.push({ start: i, end: i + 1, color: c });
  });
  return runs;
}

/** ``#rrggbb`` of a colour, and back. */
export const hexColour = (c: Rgb) => "#" + c.map((v) => Math.round(v * 255).toString(16).padStart(2, "0")).join("");
export const rgbColour = (h: string): Rgb => [1, 3, 5].map((i) => Math.round(parseInt(h.slice(i, i + 2), 16) / 255 * 1000) / 1000);

/**
 * Characters [lo, hi) of the line as read (``before``) as indexes into the
 * text in the box (``after``): the characters kept before and after what was
 * typed move with it; a range that reaches into what was typed has none (null).
 */
export function mapRange(before: string, after: string, lo: number, hi: number): [number, number] | null {
  const a = Array.from(before), b = Array.from(after);
  let p = 0;
  while (p < a.length && p < b.length && a[p] === b[p]) p++;
  let s = 0;
  while (s < a.length - p && s < b.length - p && a[a.length - 1 - s] === b[b.length - 1 - s]) s++;
  const at = (i: number, end: boolean) => {
    if (end ? i <= p : i < p) return i;
    if (end ? i > a.length - s : i >= a.length - s) return i + b.length - a.length;
    return null;
  };
  const x = at(lo, false), y = at(hi, true);
  return x !== null && y !== null && y > x ? [x, y] : null;
}
