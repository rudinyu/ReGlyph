import { useEffect, useRef, useState, type MouseEvent as ReactMouseEvent, type PointerEvent } from "react";
import { ask } from "../dialogs";
import { previewUrl } from "../canvas/tiles";
import { coreText, errorText, t } from "../i18n";
import { call, ErrorCode, RpcError, type DocumentInfo } from "../rpc/client";
import type { Changes, ClipCommitParams, RasterPreviewResult } from "../rpc/protocol.gen";
import { BoxPicker } from "./BoxPicker";
import { ContextMenu, menuAt, type Menu } from "./ContextMenu";
import { clipKey, pastePlace } from "./clipKeys";
import { usePanelPlace, userRectToCss, viewToUser } from "./geometry";

const isMac = navigator.userAgent.includes("Mac");
const MOD = isMac ? "⌘" : "Ctrl+";

/** What Copy or Cut holds: a part of a page (user space), until it is pasted or let go. */
export interface Clip {
  page: number;
  src: number[];
  kind: "copy" | "cut";
}

interface Props {
  info: DocumentInfo;
  page: number;
  zoom: number;
  /** held across pages: the tool is made again on each page it is used on */
  clipboard: Clip | null;
  onClipboard: (c: Clip | null) => void;
  onCommitted: (changes: Changes) => void;
  onClose: () => void;
}

type Params = Omit<ClipCommitParams, "doc_id" | "acknowledge_signature">;

/** Copy, cut or erase a part of a page, the way a clipboard does: frame the part, Copy (⌘C)
 * or Cut (⌘X), point where it goes, on this page or another, and Paste (⌘V, or a click),
 * check the preview, Apply (Enter). Delete erases the part; a cut never pasted is erased on
 * Done. On a scan the pixels change; on a page of PDF text its characters are deleted and the
 * part is pasted as a picture. Nothing on the page changes before Apply (or Delete). What lies
 * over the text in the part (a stamp, a watermark) can be taken off alone; it goes back from the
 * history. */
export function ClipTool({ info, page, zoom, clipboard, onClipboard, onCommitted, onClose }: Props) {
  const [src, setSrc] = useState<number[] | null>(null);  // the part framed on this page
  const [picking, setPicking] = useState(!clipboard);  // framing a part (with one held: framing another)
  const [place, setPlace] = useState<[number, number] | null>(null);  // pasted here, CSS px, not yet applied
  const [pointer, setPointer] = useState<[number, number] | null>(null);  // on the page, CSS px
  const [pasted, setPasted] = useState(0);
  // one character for another (the smallest unit): the character framed second is replaced by the first
  const [replacing, setReplacing] = useState(false);
  const [target, setTarget] = useState<number[] | null>(null);
  const [align, setAlign] = useState<"left" | "center" | "right">("center");  // the user's choice, not a guess
  const [lines, setLines] = useState(false);  // a cut or erase takes the lines in the part too (by default they stay)
  const [nudge, setNudge] = useState<[number, number]>([0, 0]);  // CSS px the replacement is moved by
  const [preview, setPreview] = useState<RasterPreviewResult | "busy" | null>(null);
  // a picture of the part held, shown in the copy that follows the pointer until the preview is there
  const [snap, setSnap] = useState<{ key: string; file: string } | null>(null);
  const [error, setError] = useState("");
  const [mayForce, setMayForce] = useState(false);  // taking the upper layer off was refused, and need not be
  const [lifted, setLifted] = useState(false);  // the upper layer was just taken off: where it goes back
  const [busy, setBusy] = useState(false);
  const drag = useRef<{ x: number; y: number; from: [number, number] } | null>(null);
  const layer = useRef<HTMLDivElement>(null);
  const [menu, setMenu] = useState<Menu | null>(null);

  const shift = (): number[] => {
    const [ax, ay] = viewToUser(info, page, 0, 0);
    const [bx, by] = viewToUser(info, page, nudge[0] / zoom, nudge[1] / zoom);
    return [bx - ax, by - ay];
  };
  const held = clipboard;
  const heldHere = !!held && held.page === page;
  const heldBox = held ? userRectToCss(info, held.page, held.src, zoom) : null;  // its size; its place on its own page
  const box = src ? userRectToCss(info, page, src, zoom) : null;
  const following = !!held && !place && !replacing;
  const ghost = heldBox && !replacing
    ? place ? { ...heldBox, left: place[0], top: place[1] }
      : pointer ? { ...heldBox, left: pointer[0] - heldBox.width / 2, top: pointer[1] - heldBox.height / 2 } : null
    : null;
  const dst = (): number[] | null => {
    if (!ghost) return null;
    const [ax, ay] = viewToUser(info, page, ghost.left / zoom, ghost.top / zoom);
    const [bx, by] = viewToUser(info, page, (ghost.left + ghost.width) / zoom, (ghost.top + ghost.height) / zoom);
    return [Math.min(ax, bx), Math.min(ay, by), Math.max(ax, bx), Math.max(ay, by)];
  };
  // the panel keeps off what is framed, and off where it goes
  const targetBox = replacing && target ? userRectToCss(info, page, target, zoom) : null;
  const panel = usePanelPlace([box, targetBox, place && !replacing ? ghost : null].filter((b) => b !== null),
    layer, !picking && !(replacing && !target && box), () => drag.current !== null);
  const still = replacing ? target === null : !place;
  const cutShown = heldHere && held!.kind === "cut" && !place && !replacing;  // its place shown as paper until pasted

  const pasteParams = (): Params | null => {
    const d = dst();
    return held && d ? { page, from_page: held.page, src: held.src, dst: d, cut: held.kind === "cut", lines } : null;
  };

  useEffect(() => {
    let params: Params | null = null;
    if (replacing && src && target) params = { page, src, dst: target, replace: true, align, shift: shift() };
    else if (cutShown) params = { page, src: held!.src, dst: held!.src, erase: true, lines };
    else if (place) params = pasteParams();
    if (!params) { setPreview(null); return; }
    const abort = new AbortController();
    const timer = setTimeout(() => {
      setPreview("busy");
      call("raster.clip_preview", { doc_id: info.doc_id, ...params }, { signal: abort.signal })
        .then((r) => { if (!abort.signal.aborted) { setPreview(r); setError(r.status === "ok" ? "" : coreText(r.detail || r.status)); } })
        .catch((e) => { if (!abort.signal.aborted) { setPreview(null); setError(errorText(e)); } });
    }, 250);
    return () => { clearTimeout(timer); abort.abort(); };
  }, [src, place, held, zoom, replacing, target, align, nudge, lines]); // eslint-disable-line react-hooks/exhaustive-deps

  // a picture of what is held, taken once: the part as it stands on its page (pasted onto itself)
  const heldKey = held ? `${held.page}:${held.src.join(",")}` : "";
  useEffect(() => {
    if (!held || snap?.key === heldKey) return undefined;
    const abort = new AbortController();
    call("raster.clip_preview", { doc_id: info.doc_id, page: held.page, from_page: held.page, src: held.src, dst: held.src },
      { signal: abort.signal })
      .then((r) => { if (!abort.signal.aborted && r.status === "ok" && r.file) setSnap({ key: heldKey, file: r.file }); })
      .catch(() => undefined);  // only a picture to follow the pointer: the paste itself is previewed again
    return () => abort.abort();
  }, [heldKey]); // eslint-disable-line react-hooks/exhaustive-deps
  const snapFile = snap && snap.key === heldKey ? snap.file : null;

  /** Copy or Cut: the part framed here is held; the copy follows the pointer, on any page. */
  function hold(kind: Clip["kind"]) {
    if (!src || replacing) return;
    onClipboard({ page, src, kind });
    setPlace(null);
    setError("");
  }

  /** Paste where the pointer is on the page; with no pointer on the page (the Paste button) just
   * below the part on its own page, or where it was on its page on another one. */
  function paste(here: [number, number] | null) {
    if (!heldBox || replacing) return;
    setPlace(pastePlace(here, heldBox, heldHere));
  }

  async function commit(params: Params, acknowledge = false): Promise<boolean> {
    setBusy(true);
    try {
      const r = await call("raster.clip_commit", { doc_id: info.doc_id, ...params, acknowledge_signature: acknowledge });
      if (r.status === "ok") {
        onCommitted(r.changes);
        setError(r.detail ? coreText(r.detail) : "");
        return true;
      }
      setError(coreText(r.detail || r.status));
      setMayForce(!!params.upper && r.status === "complex_background");
    } catch (e) {
      if (e instanceof RpcError && e.code === ErrorCode.SIGNATURE_NOT_ACKNOWLEDGED) {
        if (await ask(t("signedConfirm"), { title: t("signedConfirmTitle"), kind: "warning" })) {
          setBusy(false);
          return commit(params, true);
        }
      } else setError(errorText(e));
    } finally {
      setBusy(false);
    }
    return false;
  }

  async function apply() {
    if (still || busy) return;
    if (replacing) {
      if (!src || !target) return;
      if (await commit({ page, src, dst: target, replace: true, align, shift: shift() })) {
        setPreview(null); setTarget(null); setNudge([0, 0]); setPasted((n) => n + 1);
      }
      return;
    }
    const params = pasteParams();
    if (!params || !(await commit(params))) return;
    setPasted((n) => n + 1);
    setPreview(null);
    setPlace(null);  // a copy: the next one follows the pointer
    if (held!.kind === "cut") {  // moved: nothing is left there to paste again
      onClipboard(null);
      if (heldHere) setSrc(null);
      setPicking(true);
    }
  }

  /** Delete: the part framed is erased, nothing pasted. */
  async function erase() {
    if (!src || busy || replacing) return;
    if (await commit({ page, src, dst: src, erase: true, lines })) {
      setSrc(null);
      if (heldHere) onClipboard(null);  // what it held is gone
      setPicking(!held || heldHere);
    }
  }

  /** What lies over the text in the part framed is taken off, and the text stays. */
  async function lift(force = false) {
    if (!src || busy || replacing) return;
    setMayForce(false);
    setLifted(false);
    if (await commit({ page, src, dst: src, upper: true, force })) {
      setLifted(true);
      if (heldHere) onClipboard(null);  // it held the part as it was
    }
  }

  /** Done: a part cut and never pasted is taken off its page, as a cut would. */
  async function finish() {
    if (held?.kind === "cut" && !(await commit({ page: held.page, src: held.src, dst: held.src, erase: true, lines }))) {
      return;
    }
    onClipboard(null);
    onClose();
  }

  function close() {
    onClipboard(null);
    onClose();
  }

  const keys = useRef({ hold, paste, erase, apply, close, pointer });
  keys.current = { hold, paste, erase, apply, close, pointer };
  useEffect(() => {
    if (picking || (replacing && !target)) return undefined;  // the box picker has the keys
    const key = (e: KeyboardEvent) => {
      const inField = (e.target as HTMLElement | null)?.closest?.("input, select, textarea") != null;
      const k = keys.current;
      const what = clipKey(e, isMac, inField);
      if (what === "close") { e.stopPropagation(); k.close(); return; }
      if (what) {
        e.preventDefault();
        e.stopPropagation();
        if (what === "copy") k.hold("copy");
        else if (what === "cut") k.hold("cut");
        else if (what === "paste") k.paste(k.pointer);
        else if (what === "erase") void k.erase();
        else if (what === "apply") void k.apply();
        return;
      }
      if (inField) return;
      const step = e.shiftKey ? 10 : 1;
      const by: Record<string, [number, number]> = { ArrowLeft: [-step, 0], ArrowRight: [step, 0], ArrowUp: [0, -step], ArrowDown: [0, step] };
      if (by[e.key] && (replacing || place)) {
        e.preventDefault();
        const move = ([x, y]: [number, number]): [number, number] => [x + by[e.key][0], y + by[e.key][1]];
        if (replacing) setNudge(move); else setPlace((p) => (p ? move(p) : p));
      }
    };
    window.addEventListener("keydown", key, true);
    return () => window.removeEventListener("keydown", key, true);
  }, [picking, replacing, target, place]);

  if (picking) {
    return <>
      {heldHere && heldBox && <div className={`clip-source ${held!.kind === "cut" ? "cut" : ""}`} style={heldBox} />}
      <BoxPicker info={info} page={page} zoom={zoom} hint={t("clipPickHint")}
        onPick={(r) => { setSrc(r); setPicking(false); setPlace(null); setError(""); setMayForce(false); setLifted(false); }}
        onCancel={() => { if (held) setPicking(false); else onClose(); }} />
    </>;
  }
  if (replacing && !target && box) {
    return <>
      <div className="clip-source" style={box} />
      <BoxPicker info={info} page={page} zoom={zoom} hint={t("clipTargetHint")} onPick={setTarget}
        onCancel={() => setReplacing(false)} />
    </>;
  }

  const onPage = (e: PointerEvent): [number, number] => {
    const r = layer.current!.getBoundingClientRect();
    return [e.clientX - r.left, e.clientY - r.top];
  };
  const down = (e: PointerEvent<HTMLDivElement>, onPart = false) => {
    e.stopPropagation();
    e.preventDefault();
    if (following) { paste(onPage(e)); return; }  // a click pastes, as ⌘V does
    if (!replacing && !place) {
      if (!onPart || !src || !box) return;  // nothing held: the page is not dragged
      onClipboard({ page, src, kind: "copy" });  // dragging the part itself copies it
      setPlace([box.left, box.top]);
      e.currentTarget.setPointerCapture(e.pointerId);
      drag.current = { x: e.clientX, y: e.clientY, from: [box.left, box.top] };
      return;
    }
    e.currentTarget.setPointerCapture(e.pointerId);
    drag.current = { x: e.clientX, y: e.clientY, from: replacing ? nudge : place! };
  };
  const move = (e: PointerEvent<HTMLDivElement>) => {
    setPointer(onPage(e));
    const g = drag.current;
    if (!g) return;
    const to: [number, number] = [g.from[0] + e.clientX - g.x, g.from[1] + e.clientY - g.y];
    if (replacing) setNudge(to); else setPlace(to);
  };
  const up = (e: PointerEvent<HTMLDivElement>) => { e.stopPropagation(); drag.current = null; panel.place(); };
  // right-click: what the panel's buttons do, pasting where the click was
  const openMenu = (e: ReactMouseEvent<HTMLDivElement>) => {
    const r = layer.current!.getBoundingClientRect();
    const here: [number, number] = [e.clientX - r.left, e.clientY - r.top];
    setMenu(menuAt(e, [
      { label: t("clipCopy"), keys: `${MOD}C`, disabled: !src || replacing, onSelect: () => hold("copy") },
      { label: t("clipCutShort"), keys: `${MOD}X`, disabled: !src || replacing, onSelect: () => hold("cut") },
      { label: t("clipPaste"), keys: `${MOD}V`, disabled: !held || replacing, onSelect: () => paste(here) },
      { label: t("clipErase"), keys: "Delete", disabled: busy || !src || replacing, onSelect: () => void erase() },
      { label: t("clipLift"), disabled: busy || !src || replacing, onSelect: () => void lift() },
      { label: t("clipLines"), checked: lines, disabled: busy || replacing, onSelect: () => setLines((v) => !v) },
      "-",
      replacing
        ? { label: t("clipMoveInstead"), onSelect: () => { setReplacing(false); setTarget(null); setNudge([0, 0]); } }
        : { label: t("clipReplace"), disabled: !src,
            onSelect: () => { setReplacing(true); setTarget(null); setPlace(null); setNudge([0, 0]); } },
      { label: t("clipAgain"), onSelect: () => { setSrc(null); setPlace(null); setPicking(true); } },
      "-",
      { label: t("apply"), keys: "Enter", disabled: busy || still, onSelect: () => void apply() },
      { label: t(pasted > 0 || held || lifted ? "clipDone" : "cancel"), disabled: busy, onSelect: () => void finish() },
    ]));
  };
  // off the page (on the panel, say) the pointer is nowhere to paste: not where it last left the page
  const leave = () => { if (!drag.current) setPointer(null); };

  const shown = typeof preview === "object" && preview?.file && preview.rect
    ? userRectToCss(info, page, preview.rect, zoom) : null;
  const status = preview === "busy" ? t("clipPreviewing")
    : replacing ? ""
    : following ? t(held!.kind === "cut" ? "clipCutHeld" : "clipCopyHeld", { mod: MOD })
      + (heldHere ? "" : " " + t("clipFromPage", { n: held!.page + 1 }))
    : place ? t("clipPlacedHint")
    : pasted > 0 ? t("clipPasted", { n: pasted, mod: MOD })
    : t("clipChooseHint", { mod: MOD });
  return (
    <>
      {shown && typeof preview === "object" && preview?.file &&
        <img className="edit-preview" src={previewUrl(preview.file)} alt="" draggable={false} style={shown} />}
      {/* the whole page takes the pointer: the copy follows it, a click pastes, a drag moves the pasted copy */}
      <div ref={layer} className={`clip-drag-layer ${following ? "pasting" : ""}`}
        title={following ? t("clipPasteHere", { mod: MOD }) : t("clipDragHint")}
        onPointerDown={(e) => { if (e.button === 0) down(e); }} onPointerMove={move} onPointerUp={up} onPointerLeave={leave}
        onClick={(e) => e.stopPropagation()} onContextMenu={openMenu} />
      {heldHere && heldBox && <div className={`clip-source ${held!.kind === "cut" ? "cut" : ""}`} style={heldBox} />}
      {box && !(heldHere && held!.src === src) && <div className="clip-source" style={box} />}
      {targetBox
        ? <div className="clip-target" style={targetBox} />
        : ghost
          ? <div className={`clip-copy ${following ? "following" : ""}`} style={ghost} title={t("clipDragHint")}
              onPointerDown={(e) => { if (e.button === 0) down(e, true); }} onPointerMove={move} onPointerUp={up}
              onClick={(e) => e.stopPropagation()} onContextMenu={openMenu}>
              {snapFile && !shown && <img className="clip-snap" src={previewUrl(snapFile)} alt="" draggable={false} />}
            </div>
          : !held && box && <div className="clip-copy" style={box} title={t("clipDragHint")}
              onPointerDown={(e) => { if (e.button === 0) down(e, true); }} onPointerMove={move} onPointerUp={up}
              onClick={(e) => e.stopPropagation()} onContextMenu={openMenu} />}
      <div ref={panel.ref} className="edit-popover clip-panel" style={panel.style}
        onClick={(e) => e.stopPropagation()} onPointerDown={(e) => e.stopPropagation()}>
        <div className="row small muted clip-status">{status}</div>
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
        {!replacing && (
          <div className="row small">
            <button disabled={!src} aria-pressed={heldHere && held!.kind === "copy" && held!.src === src}
              onClick={() => hold("copy")} title={t("clipCopyHint", { mod: MOD })}>{t("clipCopy")} <kbd>{MOD}C</kbd></button>
            <button disabled={!src} aria-pressed={heldHere && held!.kind === "cut" && held!.src === src}
              onClick={() => hold("cut")} title={t("clipCutHint", { mod: MOD })}>{t("clipCutShort")} <kbd>{MOD}X</kbd></button>
            <button disabled={!held} onClick={() => paste(null)}
              title={t("clipPasteHint", { mod: MOD })}>{t("clipPaste")} <kbd>{MOD}V</kbd></button>
            <button disabled={busy || !src} onClick={() => void erase()}
              title={t("clipEraseHint")}>{t("clipErase")} <kbd>Delete</kbd></button>
          </div>
        )}
        {!replacing && (
          <div className="row small">
            <button disabled={busy || !src} onClick={() => void lift()} title={t("clipLiftHint")}>{t("clipLift")}</button>
          </div>
        )}
        {!replacing && (
          <label className="row small" title={t("clipLinesHint")}>
            <input type="checkbox" checked={lines} disabled={busy} onChange={(e) => setLines(e.target.checked)} />
            {" "}{t("clipLines")}</label>
        )}
        <div className="row small">
          {replacing
            ? <button onClick={() => { setReplacing(false); setTarget(null); setNudge([0, 0]); }}>{t("clipMoveInstead")}</button>
            : <button title={t("clipReplaceHint")} disabled={!src}
                onClick={() => { setReplacing(true); setTarget(null); setPlace(null); setNudge([0, 0]); }}>
                {t("clipReplace")}</button>}
        </div>
        {error && <div className="row small status">{error}</div>}
        {error && mayForce && <div className="row small">
          <button disabled={busy} onClick={() => void lift(true)} title={t("editAnywayHint")}>{t("clipLiftAnyway")}</button></div>}
        {lifted && !error && <div className="row small muted" role="status">{t("clipLifted")}</div>}
        <div className="row">
          <button className="primary" disabled={busy || still} onClick={() => void apply()} title="Enter">{t("apply")}</button>
          <button onClick={() => { setSrc(null); setPlace(null); setPicking(true); }}>{t("clipAgain")}</button>
          <button disabled={busy} onClick={() => void finish()}
            title={held?.kind === "cut" ? t("clipCutDoneHint") : undefined}>
            {t(pasted > 0 || held || lifted ? "clipDone" : "cancel")}</button>
        </div>
      </div>
      <ContextMenu menu={menu} onClose={() => setMenu(null)} />
    </>
  );
}
