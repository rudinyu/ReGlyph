import { useEffect, useRef, useState, type KeyboardEvent, type PointerEvent } from "react";
import { call, type DocumentInfo } from "../rpc/client";
import { userRectToCss } from "./geometry";
import { alongOneAxis, nudge, snapMove, type Box, type Guides } from "./snap";
import { t } from "../i18n";
import { boxFromDrag, corner, handles, isVertical, scaleFromDrag, type Move, type Side } from "./textStyle";
import type { Selection } from "../rpc/protocol.gen";

interface Props {
  /** Where the text is now on the screen (CSS px, relative to the page). */
  shown: { left: number; top: number; width: number; height: number };
  layout: Selection["default_layout"];
  end: Side; // the side the text runs to
  zoom: number;
  move: Move;
  onMove: (m: Move) => void;
  /** Dragging the corner: the factor to resize by, from the size at the start of the drag. */
  onScale: (factor: number, start: boolean) => void;
  /** Dragging a side sets the length of the text box (pt); none: the text has no box. */
  onBox?: (pt: number) => void;
  /** The other text of the page, to line up with while dragging (``useOtherText``). */
  others?: Box[];
  /** A drag starts or ends: what is in the way can step aside. */
  onDragging?: (on: boolean) => void;
  disabled?: boolean;
}

type Grab = { kind: "move" | "scale" | Side; x: number; y: number; move: Move; length: number; dragged: boolean;
              box: Box; home: Box };

/** The boxes (px) of a page's other pieces of text. */
export function useOtherText(info: DocumentInfo, page: number, rect: number[], zoom: number): Box[] {
  const [rects, setRects] = useState<number[][]>([]);
  useEffect(() => {
    let current = true;
    if (info.kind !== "pdf") { setRects([]); return; }
    call("edit.objects", { doc_id: info.doc_id, page })
      .then((r) => { if (current) setRects(r.objects.map((o) => o.rect)); })
      .catch(() => undefined); // only a help
    return () => { current = false; };
  }, [info.doc_id, info.kind, page]);
  const inside = (r: number[]) => r[0] <= rect[0] + 1 && r[1] <= rect[1] + 1 && r[2] >= rect[2] - 1 && r[3] >= rect[3] - 1;
  return rects.filter((r) => !inside(r)).map((r) => userRectToCss(info, page, r, zoom));
}

/**
 * The selected text as an object, as in other page editors: drag it, or the
 * grip beside it, to move it, its corner to resize it, its side to set the
 * width of its text box. While it moves it lines up with other text (not with
 * Cmd or Ctrl held), Shift keeps it on one axis, and arrow keys move it in
 * small steps. A click without a drag goes to the page (it selects the word,
 * or the line).
 */
export function TextObject({ shown, layout, end, zoom, move, onMove, onScale, onBox, others = [], onDragging,
                             disabled }: Props) {
  const grab = useRef<Grab | null>(null);
  const grip = useRef<HTMLDivElement>(null);
  const [guides, setGuides] = useState<Guides | null>(null);
  if (disabled) return <div className="edit-highlight" style={shown} />;
  const at = corner(layout, end);

  const down = (kind: Grab["kind"]) => (e: PointerEvent<HTMLDivElement>) => {
    if (e.button !== 0) return;
    e.preventDefault();
    e.stopPropagation();
    e.currentTarget.setPointerCapture(e.pointerId);
    grab.current = { kind, x: e.clientX, y: e.clientY, move, dragged: false,
                     length: isVertical(end) ? shown.height : shown.width, box: shown,
                     home: { ...shown, left: shown.left - move.x * zoom, top: shown.top - move.y * zoom } };
  };
  const drag = (e: PointerEvent<HTMLDivElement>) => {
    const g = grab.current;
    if (!g) return;
    e.stopPropagation();
    const dx = e.clientX - g.x, dy = e.clientY - g.y;
    if (!g.dragged && Math.hypot(dx, dy) < 4) return;
    const start = !g.dragged;
    g.dragged = true;
    if (start) onDragging?.(true);
    if (g.kind === "move") {
      const [ax, ay] = e.shiftKey ? alongOneAxis(dx, dy) : [dx, dy];
      const s = e.metaKey || e.ctrlKey ? { dx: ax, dy: ay, guides: null } : snapMove(g.box, g.home, ax, ay, others);
      const [x, y] = e.shiftKey ? [ax && s.dx, ay && s.dy] : [s.dx, s.dy];
      setGuides(s.guides);
      onMove({ x: g.move.x + x / zoom, y: g.move.y + y / zoom });
    }
    else if (g.kind === "scale") onScale(scaleFromDrag(g.length, dx, dy, layout, end), start);
    else onBox?.(boxFromDrag(g.length, dx, dy, g.kind, layout, zoom));
  };
  const up = (e: PointerEvent<HTMLDivElement>) => {
    if (grab.current?.dragged) {
      swallowClick();
      if (grab.current.kind === "move") grip.current?.focus({ preventScroll: true }); // arrow keys go on from here
    }
    if (grab.current) e.stopPropagation();
    stop();
  };
  const stop = () => {
    if (grab.current?.dragged) onDragging?.(false);
    grab.current = null;
    setGuides(null);
  };
  const onKey = (e: KeyboardEvent<HTMLDivElement>) => {
    const by = nudge(e.key, e.shiftKey);
    if (!by) return;
    e.preventDefault();
    e.stopPropagation();
    onMove({ x: move.x + by.x, y: move.y + by.y });
  };
  const on = (kind: Grab["kind"]) => ({
    onPointerDown: down(kind), onPointerMove: drag, onPointerUp: up, onPointerCancel: stop,
  });
  return (
    <>
    {guides?.x != null && <div className="guide x" style={{ left: guides.x }} />}
    {guides?.y != null && <div className="guide y" style={{ top: guides.y }} />}
    <div className="edit-highlight movable" style={shown} title={t("dragMove")} {...on("move")}>
      <div ref={grip} className={`edit-grip ${at === "tl" || at === "bl" ? "right" : "left"}`} role="button" tabIndex={0}
        aria-label={t("dragMove")} title={t("gripHint")} onKeyDown={onKey}
        onClick={(e) => { e.stopPropagation(); e.currentTarget.focus(); }} {...on("move")}>✥</div>
      {onBox && handles(layout, end).map((side) =>
        <div key={side} className={`edit-handle ${side}`} title={t("dragBox")} {...on(side)} />)}
      <div className={`edit-corner ${at}`} title={t("dragScale")} {...on("scale")} />
    </div>
    </>
  );
}

/** A drag ends with a click wherever the pointer is; the page would take it for
 *  a click beside the text and close the editor. */
function swallowClick() {
  const stop = (e: Event) => e.stopPropagation();
  window.addEventListener("click", stop, { capture: true, once: true });
  setTimeout(() => window.removeEventListener("click", stop, { capture: true }), 0);
}
