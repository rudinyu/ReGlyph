import { useEffect, useRef, useState, type PointerEvent } from "react";
import { ask } from "../dialogs";
import { previewUrl } from "../canvas/tiles";
import { coreText, errorText, t } from "../i18n";
import { call, ErrorCode, RpcError, type DocumentInfo } from "../rpc/client";
import type { Changes, RasterPreviewResult } from "../rpc/protocol.gen";
import { BoxPicker } from "./BoxPicker";
import { userRectToCss, viewToUser } from "./geometry";

interface Props {
  info: DocumentInfo;
  page: number;
  zoom: number;
  onCommitted: (changes: Changes) => void;
  onClose: () => void;
}

/** Copy (or cut) a part of a scanned page or picture and paste it elsewhere on it:
 * frame the part, drag the copy where it goes, check the preview, Apply. */
export function ClipTool({ info, page, zoom, onCommitted, onClose }: Props) {
  const [src, setSrc] = useState<number[] | null>(null);
  const [offset, setOffset] = useState<[number, number]>([0, 0]);  // CSS px the copy is moved by
  const [cut, setCut] = useState(false);  // move: the part's own place is filled like the paper; else a copy
  const [pasted, setPasted] = useState(0);  // copies applied from this source: it stays for the next one
  // one character for another (the smallest unit): the character framed second is replaced by the first
  const [replacing, setReplacing] = useState(false);
  const [target, setTarget] = useState<number[] | null>(null);
  const [align, setAlign] = useState<"left" | "center" | "right">("center");  // the user's choice, not a guess
  const [nudge, setNudge] = useState<[number, number]>([0, 0]);  // CSS px the replacement is moved by
  const shift = (): number[] => {
    const [ax, ay] = viewToUser(info, page, 0, 0);
    const [bx, by] = viewToUser(info, page, nudge[0] / zoom, nudge[1] / zoom);
    return [bx - ax, by - ay];
  };
  const [preview, setPreview] = useState<RasterPreviewResult | "busy" | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const drag = useRef<{ x: number; y: number; from: [number, number] } | null>(null);

  const box = src ? userRectToCss(info, page, src, zoom) : null;
  const moved = box ? { ...box, left: box.left + offset[0], top: box.top + offset[1] } : null;
  const dst = (): number[] | null => {
    if (!moved) return null;
    const [ax, ay] = viewToUser(info, page, moved.left / zoom, moved.top / zoom);
    const [bx, by] = viewToUser(info, page, (moved.left + moved.width) / zoom, (moved.top + moved.height) / zoom);
    return [Math.min(ax, bx), Math.min(ay, by), Math.max(ax, bx), Math.max(ay, by)];
  };
  const still = replacing ? target === null : offset[0] === 0 && offset[1] === 0;

  useEffect(() => {
    const d = replacing ? target : dst();
    if (!src || !d || still) { setPreview(null); return; }
    const abort = new AbortController();
    const timer = setTimeout(() => {
      setPreview("busy");
      call("raster.clip_preview", { doc_id: info.doc_id, page, src, dst: d, cut, replace: replacing, align, shift: shift() },
           { signal: abort.signal })
        .then((r) => { if (!abort.signal.aborted) { setPreview(r); setError(""); } })
        .catch((e) => { if (!abort.signal.aborted) { setPreview(null); setError(errorText(e)); } });
    }, 250);
    return () => { clearTimeout(timer); abort.abort(); };
  }, [src, offset, cut, zoom, replacing, target, align, nudge]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    if (!src) return;
    const key = (e: KeyboardEvent) => {
      const step = e.shiftKey ? 10 : 1;
      const by: Record<string, [number, number]> = { ArrowLeft: [-step, 0], ArrowRight: [step, 0], ArrowUp: [0, -step], ArrowDown: [0, step] };
      if (by[e.key]) {
        e.preventDefault();
        const move = ([x, y]: [number, number]): [number, number] => [x + by[e.key][0], y + by[e.key][1]];
        if (replacing) setNudge(move); else setOffset(move);
      }
      else if (e.key === "Escape") { e.stopPropagation(); onClose(); }
    };
    window.addEventListener("keydown", key, true);
    return () => window.removeEventListener("keydown", key, true);
  }, [src, onClose, replacing]);

  if (!src || !box || !moved) {
    return <BoxPicker info={info} page={page} zoom={zoom} hint={t("clipPickHint")} onPick={setSrc} onCancel={onClose} />;
  }
  if (replacing && !target) {
    return <>
      <div className="clip-source" style={box} />
      <BoxPicker info={info} page={page} zoom={zoom} hint={t("clipTargetHint")} onPick={setTarget}
        onCancel={() => setReplacing(false)} />
    </>;
  }

  const down = (e: PointerEvent<HTMLDivElement>) => {
    e.stopPropagation();
    e.preventDefault();
    e.currentTarget.setPointerCapture(e.pointerId);
    drag.current = { x: e.clientX, y: e.clientY, from: replacing ? nudge : offset };
  };
  const move = (e: PointerEvent<HTMLDivElement>) => {
    const g = drag.current;
    if (!g) return;
    const to: [number, number] = [g.from[0] + e.clientX - g.x, g.from[1] + e.clientY - g.y];
    if (replacing) setNudge(to); else setOffset(to);
  };
  const up = (e: PointerEvent<HTMLDivElement>) => { e.stopPropagation(); drag.current = null; };

  async function apply(acknowledge = false) {
    const d = replacing ? target : dst();
    if (!d) return;
    setBusy(true);
    try {
      const r = await call("raster.clip_commit", { doc_id: info.doc_id, page, src: src!, dst: d, cut,
                                                   replace: replacing, align, shift: shift(),
                                                   acknowledge_signature: acknowledge });
      if (r.status === "ok") {
        onCommitted(r.changes);
        setPasted((n) => n + 1);
        setPreview(null);
        setTarget(null);
        setNudge([0, 0]);
        setOffset([0, 0]);
        if (cut) setSrc(null);  // moved: nothing is left there to paste again
      }
      else setError(coreText(r.detail || r.status));
    } catch (e) {
      if (e instanceof RpcError && e.code === ErrorCode.SIGNATURE_NOT_ACKNOWLEDGED) {
        if (await ask(t("signedConfirm"), { title: t("signedConfirmTitle"), kind: "warning" })) {
          setBusy(false);
          return apply(true);
        }
      } else setError(errorText(e));
    } finally {
      setBusy(false);
    }
  }

  const shown = typeof preview === "object" && preview?.file && preview.rect
    ? userRectToCss(info, page, preview.rect, zoom) : null;
  return (
    <>
      {shown && typeof preview === "object" && preview?.file &&
        <img className="edit-preview" src={previewUrl(preview.file)} alt="" draggable={false} style={shown} />}
      {/* the whole page drags the copy (or nudges the replacement): the copy is as small as a letter */}
      <div className="clip-drag-layer" title={t("clipDragHint")}
        onPointerDown={down} onPointerMove={move} onPointerUp={up} onClick={(e) => e.stopPropagation()} />
      <div className="clip-source" style={box} />
      {replacing && target
        ? <div className="clip-target" style={userRectToCss(info, page, target, zoom)} />
        : <div className="clip-copy" style={moved} title={t("clipDragHint")}
            onPointerDown={down} onPointerMove={move} onPointerUp={up} onClick={(e) => e.stopPropagation()} />}
      <div className="edit-popover clip-panel"
        onClick={(e) => e.stopPropagation()} onPointerDown={(e) => e.stopPropagation()}>
        <div className="row small muted clip-status">{preview === "busy" ? t("clipPreviewing")
          : still && pasted > 0 ? t("clipPasted", { n: pasted }) : still ? t("clipDragHint") : ""}</div>
        {replacing && target && (
          <div className="row small">
            {(["left", "center", "right"] as const).map((a) => (
              <button key={a} aria-pressed={align === a} onClick={() => setAlign(a)}>
                {t(a === "left" ? "clipAlignLeft" : a === "center" ? "clipAlignCenter" : "clipAlignRight")}</button>
            ))}
            <span className="muted">{t("clipNudgeHint")}</span>
            {(nudge[0] !== 0 || nudge[1] !== 0) && <button onClick={() => setNudge([0, 0])}>{t("moveBack")}</button>}
          </div>
        )}
        <div className="row small">
          {replacing
            ? <button onClick={() => { setReplacing(false); setTarget(null); setNudge([0, 0]); }}>{t("clipMoveInstead")}</button>
            : <button title={t("clipReplaceHint")} onClick={() => { setReplacing(true); setTarget(null); setOffset([0, 0]); setNudge([0, 0]); }}>
                {t("clipReplace")}</button>}
        </div>
        <div className="row small">
          <button aria-pressed={!cut} onClick={() => setCut(false)} title={t("clipCopyHint")}>{t("clipCopy")}</button>
          <button aria-pressed={cut} onClick={() => setCut(true)} title={t("clipMoveHint")}>{t("clipMove")}</button>
        </div>
        {error && <div className="row small status">{error}</div>}
        <div className="row">
          <button className="primary" disabled={busy || still}
            onClick={() => void apply()}>{t("apply")}</button>
          <button onClick={() => setSrc(null)}>{t("clipAgain")}</button>
          <button onClick={onClose}>{t(pasted > 0 ? "clipDone" : "cancel")}</button>
        </div>
      </div>
    </>
  );
}
