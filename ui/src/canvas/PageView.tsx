import { memo, useEffect, useRef, useState, type CSSProperties, type MouseEvent, type ReactNode } from "react";
import { THUMB_SCALE, TILE_PX, tileUrl, tracker } from "./tiles";

export type PickMode = "char" | "word" | "line";

interface Props {
  doc: string;
  page: number;
  rev: number;
  wPt: number;
  hPt: number;
  zoom: number; // CSS px per pt
  scale: number; // device px per pt (zoom * devicePixelRatio, quantised)
  top: number;
  /** Click on the page: view coordinates in pt (top-left origin). */
  onPick?: (page: number, xPt: number, yPt: number, mode: PickMode) => void;
  /** Right-click on the page: view coordinates in pt, and the event (for where the menu goes). */
  onMenu?: (page: number, xPt: number, yPt: number, e: MouseEvent<HTMLDivElement>) => void;
  /** Beside its other state (the compare view): how far from the middle, CSS px, and what it is called. */
  shift?: number;
  caption?: string;
  /** The page as opened, shown beside the edited one: only to look at. */
  original?: boolean;
  /** Overlays (selection, preview, editor) positioned in CSS px relative to the page. */
  overlay?: ReactNode;
}

/** One page: a stretched low-res thumbnail underneath a grid of sharp tiles. */
export const PageView = memo(function PageView({ doc, page, rev, wPt, hPt, zoom, scale, top, onPick, onMenu,
  shift = 0, caption, original, overlay }: Props) {
  const wDev = Math.ceil(wPt * scale);
  const hDev = Math.ceil(hPt * scale);
  const cols = Math.ceil(wDev / TILE_PX);
  const rows = Math.ceil(hDev / TILE_PX);
  const cssPerDev = zoom / scale;

  const counted = original ? -1 - page : page;  // the tracker keeps the two copies of a page apart
  useEffect(() => {
    tracker.setExpected(counted, cols * rows);
    return () => tracker.resetPage(counted);
  }, [counted, cols, rows]);

  const onClick = (e: MouseEvent<HTMLDivElement>) => {
    if (!onPick) return;
    const r = e.currentTarget.getBoundingClientRect();
    const mode: PickMode = e.altKey ? "char" : e.detail >= 3 ? "line" : "word";
    onPick(page, (e.clientX - r.left) / zoom, (e.clientY - r.top) / zoom, mode);
  };

  const tiles = [];
  for (let ty = 0; ty < rows; ty++) {
    for (let tx = 0; tx < cols; tx++) {
      const w = Math.min(TILE_PX, wDev - tx * TILE_PX);
      const h = Math.min(TILE_PX, hDev - ty * TILE_PX);
      tiles.push(
        <Tile key={`${tx}_${ty}`} src={tileUrl(doc, page, rev, scale, tx, ty)} page={counted}
          style={{ left: tx * TILE_PX * cssPerDev, top: ty * TILE_PX * cssPerDev,
                   width: w * cssPerDev, height: h * cssPerDev }} />,
      );
    }
  }
  return (
    <div className={original ? "page original" : "page"} onClick={onClick}
      onContextMenu={onMenu && ((e) => {
        if ((e.target as HTMLElement).closest(".edit-popover")) return;  // a panel on the page: not the page
        const r = e.currentTarget.getBoundingClientRect();
        onMenu(page, (e.clientX - r.left) / zoom, (e.clientY - r.top) / zoom, e);
      })}
      style={{ top, width: wPt * zoom, height: hPt * zoom, marginLeft: -(wPt * zoom) / 2 + shift }}>
      {caption && <span className="page-caption">{caption}</span>}
      <Tile thumb src={tileUrl(doc, page, rev, THUMB_SCALE, -1, -1, "jpeg")} page={counted} />
      {tiles}
      {overlay && <div className="page-overlay">{overlay}</div>}
    </div>
  );
});

const MAX_RETRIES = 5;

function Tile({ src, page, style, thumb }: { src: string; page: number; style?: CSSProperties; thumb?: boolean }) {
  const t0 = useRef(0);
  const [attempt, setAttempt] = useState(0);
  if (t0.current === 0) t0.current = tracker.started();
  // The core drops tiles for pages that scrolled away (HTTP 410). If this
  // element is still mounted, the page is near the viewport again: retry.
  const onError = () => {
    tracker.failed();
    if (attempt < MAX_RETRIES) setTimeout(() => setAttempt((a) => a + 1), 50 * (attempt + 1));
  };
  return (
    <img
      className={thumb ? "thumb" : undefined}
      src={attempt ? `${src}&retry=${attempt}` : src}
      style={style}
      decoding="async"
      draggable={false}
      alt=""
      onLoad={() => (thumb ? tracker.thumbLoaded(page, t0.current) : tracker.tileLoaded(page, t0.current))}
      onError={onError}
    />
  );
}
