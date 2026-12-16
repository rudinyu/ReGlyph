import { useRef, type PointerEvent } from "react";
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
  disabled?: boolean;
}

type Grab = { kind: "move" | "scale" | Side; x: number; y: number; move: Move; length: number; dragged: boolean };

/**
 * The selected text as an object, as in other page editors: drag it to move it,
 * its corner to resize it, its side to set the width of its text box. A click
 * without a drag goes to the page (it selects the word, or the line).
 */
export function TextObject({ shown, layout, end, zoom, move, onMove, onScale, onBox, disabled }: Props) {
  const grab = useRef<Grab | null>(null);
  if (disabled) return <div className="edit-highlight" style={shown} />;
  const at = corner(layout, end);

  const down = (kind: Grab["kind"]) => (e: PointerEvent<HTMLDivElement>) => {
    if (e.button !== 0) return;
    e.preventDefault();
    e.stopPropagation();
    e.currentTarget.setPointerCapture(e.pointerId);
    grab.current = { kind, x: e.clientX, y: e.clientY, move, dragged: false,
                     length: isVertical(end) ? shown.height : shown.width };
  };
  const drag = (e: PointerEvent<HTMLDivElement>) => {
    const g = grab.current;
    if (!g) return;
    e.stopPropagation();
    const dx = e.clientX - g.x, dy = e.clientY - g.y;
    if (!g.dragged && Math.hypot(dx, dy) < 4) return;
    const start = !g.dragged;
    g.dragged = true;
    if (g.kind === "move") onMove({ x: g.move.x + dx / zoom, y: g.move.y + dy / zoom });
    else if (g.kind === "scale") onScale(scaleFromDrag(g.length, dx, dy, layout, end), start);
    else onBox?.(boxFromDrag(g.length, dx, dy, g.kind, layout, zoom));
  };
  const up = (e: PointerEvent<HTMLDivElement>) => {
    if (grab.current?.dragged) swallowClick();
    if (grab.current) e.stopPropagation();
    grab.current = null;
  };
  const on = (kind: Grab["kind"]) => ({
    onPointerDown: down(kind), onPointerMove: drag, onPointerUp: up, onPointerCancel: () => { grab.current = null; },
  });
  return (
    <div className="edit-highlight movable" style={shown} title={t("dragMove")} {...on("move")}>
      {onBox && handles(layout, end).map((side) =>
        <div key={side} className={`edit-handle ${side}`} title={t("dragBox")} {...on(side)} />)}
      <div className={`edit-corner ${at}`} title={t("dragScale")} {...on("scale")} />
    </div>
  );
}

/** A drag ends with a click wherever the pointer is; the page would take it for
 *  a click beside the text and close the editor. */
function swallowClick() {
  const stop = (e: Event) => e.stopPropagation();
  window.addEventListener("click", stop, { capture: true, once: true });
  setTimeout(() => window.removeEventListener("click", stop, { capture: true }), 0);
}
