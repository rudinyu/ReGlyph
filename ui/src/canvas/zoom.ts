// Zoom model for the page view. Zoom is CSS px per PDF point.

export type ZoomMode = { kind: "fit-width" } | { kind: "fixed"; zoom: number };

export const ZOOM_STEPS = [0.25, 0.33, 0.5, 0.67, 0.75, 0.9, 1, 1.1, 1.25, 1.5, 1.75, 2, 2.5, 3, 4, 5, 6];
export const MIN_ZOOM = ZOOM_STEPS[0];
export const MAX_ZOOM = ZOOM_STEPS[ZOOM_STEPS.length - 1];

export const GAP = 16; // CSS px between pages
export const PAD = 24; // CSS px around the page column

export function fitWidthZoom(viewportWidth: number, maxPageWidthPt: number): number {
  return clampZoom((viewportWidth - 2 * PAD) / Math.max(1, maxPageWidthPt));
}

export function clampZoom(z: number): number {
  return Math.min(MAX_ZOOM, Math.max(MIN_ZOOM, z));
}

/** Next zoom step above (dir = 1) or below (dir = -1) the current zoom. */
export function stepZoom(current: number, dir: 1 | -1): number {
  const eps = 1e-6;
  if (dir > 0) return ZOOM_STEPS.find((z) => z > current + eps) ?? MAX_ZOOM;
  for (let i = ZOOM_STEPS.length - 1; i >= 0; i--) if (ZOOM_STEPS[i] < current - eps) return ZOOM_STEPS[i];
  return MIN_ZOOM;
}

export function resolveZoom(mode: ZoomMode, viewportWidth: number, maxPageWidthPt: number): number {
  return mode.kind === "fixed" ? clampZoom(mode.zoom) : fitWidthZoom(viewportWidth, maxPageWidthPt);
}

/** Page shown in the middle of the viewport, given page start offsets (sorted). */
export function currentPage(starts: number[], scrollTop: number, viewportHeight: number): number {
  const mid = scrollTop + viewportHeight / 2;
  let lo = 0, hi = starts.length - 1, ans = 0;
  while (lo <= hi) {
    const m = (lo + hi) >> 1;
    if (starts[m] <= mid) { ans = m; lo = m + 1; } else hi = m - 1;
  }
  return ans;
}
