// Page images come from the core through the tile:// protocol; the WebView
// never renders document text itself (architecture plan section 2).

export const TILE_PX = 1024; // device pixels per tile edge
export const THUMB_SCALE = 0.35; // device px per pt for the low-res placeholder

const base = navigator.userAgent.includes("Windows") ? "http://tile.localhost/" : "tile://localhost/";

export function tileUrl(doc: string, page: number, scale: number, tx = -1, ty = -1, fmt = "png"): string {
  return `${base}${doc}/${page}/${Math.round(scale * 1000)}/${tx}/${ty}?fmt=${fmt}`;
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
