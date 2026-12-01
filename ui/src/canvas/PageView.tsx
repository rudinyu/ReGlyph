import { memo, useEffect, useRef, useState, type CSSProperties } from "react";
import { THUMB_SCALE, TILE_PX, tileUrl, tracker } from "./tiles";

interface Props {
  doc: string;
  page: number;
  wPt: number;
  hPt: number;
  zoom: number; // CSS px per pt
  scale: number; // device px per pt (zoom * devicePixelRatio, quantised)
  top: number;
}

/** One page: a stretched low-res thumbnail underneath a grid of sharp tiles. */
export const PageView = memo(function PageView({ doc, page, wPt, hPt, zoom, scale, top }: Props) {
  const wDev = Math.ceil(wPt * scale);
  const hDev = Math.ceil(hPt * scale);
  const cols = Math.ceil(wDev / TILE_PX);
  const rows = Math.ceil(hDev / TILE_PX);
  const cssPerDev = zoom / scale;

  useEffect(() => {
    tracker.setExpected(page, cols * rows);
    return () => tracker.resetPage(page);
  }, [page, cols, rows]);

  const tiles = [];
  for (let ty = 0; ty < rows; ty++) {
    for (let tx = 0; tx < cols; tx++) {
      const w = Math.min(TILE_PX, wDev - tx * TILE_PX);
      const h = Math.min(TILE_PX, hDev - ty * TILE_PX);
      tiles.push(
        <Tile key={`${tx}_${ty}`} src={tileUrl(doc, page, scale, tx, ty)} page={page}
          style={{ left: tx * TILE_PX * cssPerDev, top: ty * TILE_PX * cssPerDev,
                   width: w * cssPerDev, height: h * cssPerDev }} />,
      );
    }
  }
  return (
    <div className="page" style={{ top, width: wPt * zoom, height: hPt * zoom, marginLeft: -(wPt * zoom) / 2 }}>
      <Tile thumb src={tileUrl(doc, page, THUMB_SCALE, -1, -1, "jpeg")} page={page} />
      {tiles}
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
