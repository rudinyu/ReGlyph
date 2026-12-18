import { useEffect, useRef, useState, type PointerEvent } from "react";
import type { DocumentInfo } from "../rpc/protocol.gen";
import { viewToUser } from "./geometry";

interface Props {
  info: DocumentInfo;
  page: number;
  zoom: number;
  hint: string;
  /** x0, y0, x1, y1 in PDF user space */
  onPick: (rect: number[]) => void;
  onCancel: () => void;
}

/** A box dragged on the page: the glyph to borrow, or the part of a picture to copy.
 * Covers the page while it is up, so the drag does not also click what is under it. */
export function BoxPicker({ info, page, zoom, hint, onPick, onCancel }: Props) {
  const layer = useRef<HTMLDivElement>(null);
  const [from, setFrom] = useState<[number, number] | null>(null);
  const [to, setTo] = useState<[number, number] | null>(null);

  useEffect(() => {
    const key = (e: KeyboardEvent) => { if (e.key === "Escape") { e.stopPropagation(); onCancel(); } };
    window.addEventListener("keydown", key, true);
    return () => window.removeEventListener("keydown", key, true);
  }, [onCancel]);

  const at = (e: PointerEvent): [number, number] => {
    const r = layer.current!.getBoundingClientRect();
    return [e.clientX - r.left, e.clientY - r.top];
  };
  const down = (e: PointerEvent) => {
    e.stopPropagation();
    e.preventDefault();
    layer.current?.setPointerCapture(e.pointerId);
    const p = at(e);
    setFrom(p);
    setTo(p);
  };
  const move = (e: PointerEvent) => { if (from) setTo(at(e)); };
  const up = (e: PointerEvent) => {
    e.stopPropagation();
    if (!from) return;
    const end = at(e);
    setFrom(null);
    setTo(null);
    if (Math.abs(end[0] - from[0]) < 3 || Math.abs(end[1] - from[1]) < 3) return;  // a click, not a box
    const [ax, ay] = viewToUser(info, page, from[0] / zoom, from[1] / zoom);
    const [bx, by] = viewToUser(info, page, end[0] / zoom, end[1] / zoom);
    onPick([Math.min(ax, bx), Math.min(ay, by), Math.max(ax, bx), Math.max(ay, by)]);
  };

  return (
    <div ref={layer} className="box-picker" onPointerDown={down} onPointerMove={move} onPointerUp={up}
      onClick={(e) => e.stopPropagation()}>
      {from && to && (
        <div className="box-picker-rect" style={{
          left: Math.min(from[0], to[0]), top: Math.min(from[1], to[1]),
          width: Math.abs(to[0] - from[0]), height: Math.abs(to[1] - from[1]),
        }} />
      )}
      <div className="box-picker-hint">{hint}</div>
    </div>
  );
}
