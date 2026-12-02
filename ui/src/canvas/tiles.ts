// Page images come from the core through the tile:// protocol; the WebView
// never renders document text itself (architecture plan section 2).

export const TILE_PX = 1024; // device pixels per tile edge
export const THUMB_SCALE = 0.35; // device px per pt for the low-res placeholder

const base = navigator.userAgent.includes("Windows") ? "http://tile.localhost/" : "tile://localhost/";

/** `rev` is the page revision; edits bump it so the page gets fresh URLs. */
export function tileUrl(doc: string, page: number, rev: number, scale: number, tx = -1, ty = -1, fmt = "png"): string {
  return `${base}${doc}/${page}/${rev}/${Math.round(scale * 1000)}/${tx}/${ty}?fmt=${fmt}`;
}

export type Mat = number[]; // [a b c d e f], PDF convention: x' = a x + c y + e, y' = b x + d y + f

export function apply(m: Mat, x: number, y: number): [number, number] {
  return [m[0] * x + m[2] * y + m[4], m[1] * x + m[3] * y + m[5]];
}

/** Axis-aligned view rect (pt, top-left origin) of a user-space rect. */
export function userRectToView(toView: Mat, r: number[]): { x: number; y: number; w: number; h: number } {
  const pts = [apply(toView, r[0], r[1]), apply(toView, r[2], r[3]), apply(toView, r[0], r[3]), apply(toView, r[2], r[1])];
  const xs = pts.map((p) => p[0]), ys = pts.map((p) => p[1]);
  const x = Math.min(...xs), y = Math.min(...ys);
  return { x, y, w: Math.max(...xs) - x, h: Math.max(...ys) - y };
}

/** Quantise the render scale so small window resizes reuse cached tiles. */
export function quantiseScale(s: number): number {
  return Math.max(0.25, Math.round(s * 4) / 4);
}

/** Load bookkeeping for the benchmark: which pages have a thumb / all tiles. */
export class TileTracker {
  thumbs = new Set<number>();
  tilesLoaded = new Map<number, number>();
  tilesExpected = new Map<number, number>();
  latencies: number[] = [];
  errors = 0;
  requested = 0;

  started(): number { this.requested++; return performance.now(); }
  thumbLoaded(page: number, t0: number) { this.thumbs.add(page); this.latencies.push(performance.now() - t0); }
  tileLoaded(page: number, t0: number) {
    this.tilesLoaded.set(page, (this.tilesLoaded.get(page) ?? 0) + 1);
    this.latencies.push(performance.now() - t0);
  }
  failed() { this.errors++; }
  setExpected(page: number, n: number) { this.tilesExpected.set(page, n); }
  resetPage(page: number) { this.tilesLoaded.delete(page); }
  isSharp(page: number): boolean {
    const e = this.tilesExpected.get(page);
    return e !== undefined && (this.tilesLoaded.get(page) ?? 0) >= e;
  }
}

export const tracker = new TileTracker();

/** URL of an edit preview image the core wrote (served by the shell from its preview folder). */
export function previewUrl(file: string): string {
  return `${base}_preview/${file.split(/[\\/]/).pop()}`;
}
