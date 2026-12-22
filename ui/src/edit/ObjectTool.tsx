import { useEffect, useRef, useState, type KeyboardEvent, type MouseEvent as ReactMouseEvent, type PointerEvent } from "react";
import { call, type DocumentInfo } from "../rpc/client";
import type { Changes, SplitObject } from "../rpc/protocol.gen";
import { errorText, t } from "../i18n";
import { userRectToCss, viewToUser } from "./geometry";
import { ContextMenu, menuAt, type Menu } from "./ContextMenu";

interface Props {
  info: DocumentInfo;
  object: SplitObject;
  zoom: number;
  onCommitted: (changes: Changes, moved: SplitObject | null) => void;  // moved: where it stands now; null: deleted
  onClose: () => void;
  onError: (message: string) => void;
}

/** How long arrow-key steps gather before they are one edit (one Undo). */
const NUDGE_MS = 450;

/**
 * A picture or line a rebuilt page was split into (ADR 0015), picked: drag it,
 * or nudge it with the arrow keys (Shift: 10 pt), to move it; Delete takes it
 * off the page. Each move is one edit, so Undo puts it back.
 */
export function ObjectTool({ info, object, zoom, onCommitted, onClose, onError }: Props) {
  const page = object.page;
  const [shift, setShift] = useState({ x: 0, y: 0 });  // CSS px the frame is moved by, not yet kept
  const [busy, setBusy] = useState(false);
  const [menu, setMenu] = useState<Menu | null>(null);
  const frame = useRef<HTMLDivElement>(null);
  const drag = useRef<{ x: number; y: number; id: number } | null>(null);
  const nudge = useRef<number | null>(null);
  const shiftRef = useRef(shift);
  shiftRef.current = shift;

  useEffect(() => { frame.current?.focus({ preventScroll: true }); }, [object]);
  useEffect(() => () => { if (nudge.current !== null) window.clearTimeout(nudge.current); }, []);

  /** The user-space distance of a move of (x, y) CSS px on the screen. */
  const toUser = (x: number, y: number): [number, number] => {
    const [ax, ay] = viewToUser(info, page, 0, 0);
    const [bx, by] = viewToUser(info, page, x / zoom, y / zoom);
    return [bx - ax, by - ay];
  };

  const send = async (params: { dx?: number; dy?: number; remove?: boolean }) => {
    setBusy(true);
    try {
      const r = await call("objects.edit", { doc_id: info.doc_id, page, edit_id: object.edit_id, part: object.part,
                                             acknowledge_signature: !!info.is_signed, ...params });
      const [x0, y0, x1, y1] = object.rect;
      const dx = params.dx ?? 0, dy = params.dy ?? 0;
      onCommitted(r.changes, params.remove ? null : { ...object, rect: [x0 + dx, y0 + dy, x1 + dx, y1 + dy] });
    } catch (e) {
      onError(errorText(e));
    } finally {
      setShift({ x: 0, y: 0 });
      setBusy(false);
    }
  };

  const keep = () => {
    if (nudge.current !== null) { window.clearTimeout(nudge.current); nudge.current = null; }
    const { x, y } = shiftRef.current;
    if (Math.abs(x) < 0.5 && Math.abs(y) < 0.5) { setShift({ x: 0, y: 0 }); return; }
    const [dx, dy] = toUser(x, y);
    void send({ dx, dy });
  };

  const remove = () => {
    if (nudge.current !== null) { window.clearTimeout(nudge.current); nudge.current = null; }
    void send({ remove: true });
  };

  const onDown = (e: PointerEvent<HTMLDivElement>) => {
    if (e.button !== 0 || busy) return;
    e.preventDefault();
    e.stopPropagation();
    e.currentTarget.setPointerCapture(e.pointerId);
    drag.current = { x: e.clientX - shift.x, y: e.clientY - shift.y, id: e.pointerId };
  };
  const onMove = (e: PointerEvent<HTMLDivElement>) => {
    if (!drag.current || drag.current.id !== e.pointerId) return;
    setShift({ x: e.clientX - drag.current.x, y: e.clientY - drag.current.y });
  };
  const onUp = (e: PointerEvent<HTMLDivElement>) => {
    if (!drag.current || drag.current.id !== e.pointerId) return;
    drag.current = null;
    keep();
  };

  const onKey = (e: KeyboardEvent<HTMLDivElement>) => {
    const step = (e.shiftKey ? 10 : 1) * zoom;  // 1 pt (10 pt) on the page
    const arrows: Record<string, [number, number]> = {
      ArrowLeft: [-step, 0], ArrowRight: [step, 0], ArrowUp: [0, -step], ArrowDown: [0, step] };
    if (arrows[e.key] && !busy) {
      e.preventDefault();
      e.stopPropagation();
      const [x, y] = arrows[e.key];
      setShift((s) => ({ x: s.x + x, y: s.y + y }));
      if (nudge.current !== null) window.clearTimeout(nudge.current);
      nudge.current = window.setTimeout(keep, NUDGE_MS);
    } else if ((e.key === "Delete" || e.key === "Backspace") && !busy) {
      e.preventDefault();
      e.stopPropagation();
      remove();
    } else if (e.key === "Escape") {
      e.preventDefault();
      e.stopPropagation();
      keep();
      onClose();
    }
  };

  const openMenu = (e: ReactMouseEvent) => {
    setMenu(menuAt(e, [
      { label: t("objectDelete"), keys: "Delete", disabled: busy, onSelect: remove },
      "-",
      { label: t("clipDone"), keys: "Esc", onSelect: () => { keep(); onClose(); } },
    ], t(object.kind === "line" ? "objectLine" : "objectPicture")));
  };

  const box = userRectToCss(info, page, object.rect, zoom);
  const moved = { ...box, left: box.left + shift.x, top: box.top + shift.y };
  return (
    <>
      {(shift.x !== 0 || shift.y !== 0) && <div className="object-from" style={box} />}
      <div ref={frame} className={`object-frame ${busy ? "busy" : ""}`} style={moved} tabIndex={0}
        role="button" aria-label={t(object.kind === "line" ? "objectLine" : "objectPicture")} title={t("objectHint")}
        onPointerDown={onDown} onPointerMove={onMove} onPointerUp={onUp} onPointerCancel={onUp}
        onKeyDown={onKey} onClick={(e) => e.stopPropagation()} onContextMenu={openMenu}>
        <div className="object-bar" onPointerDown={(e) => e.stopPropagation()}>
          <span>{t(object.kind === "line" ? "objectLine" : "objectPicture")}</span>
          <button onClick={remove} disabled={busy} title={t("objectDeleteHint")}>{t("objectDelete")}</button>
          <button onClick={() => { keep(); onClose(); }}>{t("clipDone")}</button>
        </div>
      </div>
      <ContextMenu menu={menu} onClose={() => setMenu(null)} />
    </>
  );
}
