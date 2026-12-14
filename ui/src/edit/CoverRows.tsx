import { useState } from "react";
import { ask } from "@tauri-apps/plugin-dialog";
import { call, ErrorCode, RpcError, type DocumentInfo } from "../rpc/client";
import type { Changes, Cover, SendBehindPreview } from "../rpc/protocol.gen";
import { previewUrl } from "../canvas/tiles";
import { t } from "../i18n";
import { useInView, userRectToCss } from "./geometry";

type Preview = { target: string; result: SendBehindPreview };

interface RowsProps {
  info: DocumentInfo;
  page: number;
  covers: Cover[];
  scale: number; // device px per pt, for a sharp preview
  preview: Preview | null;
  onPreview: (p: Preview | null) => void;
  onCommitted: (changes: Changes) => void;
  onError: (message: string) => void;
}

const NOTE_KEYS = {
  form: "coverNoteForm", form_text: "coverNoteFormText", outline: "coverNoteOutline", tag: "coverNoteTag",
  shared_form: "coverNoteSharedForm", annotation: "coverNoteAnnotation",
} as const;

/** "white shape" / "line" / "image" / "annotation": what hides the text, in words and a swatch. */
function what(c: Cover) {
  if (c.kind === "image") return <>{t("coverImage")}</>;
  const swatch = (rgb: number[]) => (
    <span className="swatch" style={{ background: `rgb(${rgb.join(", ")})` }} aria-hidden="true" />
  );
  if (c.kind === "annotation") {
    return <>{c.colour && swatch(c.colour.map((v) => Math.round(v * 255)))}{t("coverAnnotation")}</>;
  }
  const [r, g, b] = (c.colour ?? [1, 1, 1]).map((v) => Math.round(v * 255));
  const words = c.kind === "line" ? t("coverLine")
    : r > 245 && g > 245 && b > 245 ? t("coverWhiteShape") : t("coverShape");
  return <>{swatch([r, g, b])}{words}</>;
}

/**
 * One row per drawing that hides the clicked text: what it is, a preview of
 * the page with it moved behind the text, and the move itself (an edit like
 * any other: it can be undone or turned off).
 */
export function CoverRows({ info, page, covers, scale, preview, onPreview, onCommitted, onError }: RowsProps) {
  const [busy, setBusy] = useState(false);

  async function showPreview(c: Cover) {
    if (preview?.target === c.target) { onPreview(null); return; }
    try {
      const r = await call("edit.send_behind_preview", { doc_id: info.doc_id, page, target: c.target, scale });
      onPreview({ target: c.target, result: r });
    } catch (e) {
      onError(e instanceof Error ? e.message : String(e));
    }
  }

  async function move(c: Cover, acknowledge = false) {
    setBusy(true);
    try {
      const r = await call("edit.send_behind", { doc_id: info.doc_id, page, target: c.target,
                                                  acknowledge_signature: acknowledge });
      if (r.status === "ok") { onPreview(null); onCommitted(r.changes); }
      else onError(t("coverFailed", { detail: r.detail }));
    } catch (e) {
      if (e instanceof RpcError && e.code === ErrorCode.SIGNATURE_NOT_ACKNOWLEDGED) {
        const yes = await ask(t("signedConfirm"), { title: t("signedConfirmTitle"), kind: "warning" });
        if (yes) { setBusy(false); return move(c, true); }
      } else {
        onError(e instanceof Error ? e.message : String(e));
      }
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      {covers.map((c) => (
        <div key={c.target} className="cover-row">
          <div className="row small">
            <span>{t("coveredBy")} {what(c)}</span>
          </div>
          {c.movable ? (
            <div className="row small">
              <button aria-pressed={preview?.target === c.target} disabled={busy}
                onClick={() => void showPreview(c)}>{t("coverPreview")}</button>
              <button className="primary" disabled={busy} onClick={() => void move(c)}>{t("sendBehind")}</button>
            </div>
          ) : (
            <div className="row small status unsupported">{t("coverCannot", { reason: c.reason })}</div>
          )}
          {c.movable && c.notes.map((n) => n in NOTE_KEYS && (
            <div key={n} className="row small muted">{t(NOTE_KEYS[n as keyof typeof NOTE_KEYS])}</div>
          ))}
          {preview?.target === c.target && preview.result.status !== "ok" && (
            <div className="row small status unsupported">{t("coverFailed", { detail: preview.result.detail })}</div>
          )}
        </div>
      ))}
    </>
  );
}

/** The rendered preview of a move, laid over the page where it would change it. */
export function CoverPreviewImage({ info, page, preview, zoom }: {
  info: DocumentInfo; page: number; preview: Preview | null; zoom: number;
}) {
  const r = preview?.result;
  if (!r || r.status !== "ok" || !r.file || !r.rect) return null;
  const box = userRectToCss(info, page, r.rect, zoom);
  return <img className="edit-preview" src={previewUrl(r.file)} alt="" draggable={false}
    style={{ left: box.left, top: box.top, width: box.width, height: box.height }} />;
}

interface PopoverProps {
  info: DocumentInfo;
  page: number;
  covers: Cover[];
  zoom: number;
  scale: number;
  onCommitted: (changes: Changes) => void;
  onClose: () => void;
  onError: (message: string) => void;
}

/** For hidden text that cannot be edited itself (or is not the page's own
 *  text): only what hides it, and the move. */
export function CoverPopover({ info, page, covers, zoom, scale, onCommitted, onClose, onError }: PopoverProps) {
  const [preview, setPreview] = useState<Preview | null>(null);
  const rects = covers.map((c) => c.text_rect);
  const union = [Math.min(...rects.map((r) => r[0])), Math.min(...rects.map((r) => r[1])),
                 Math.max(...rects.map((r) => r[2])), Math.max(...rects.map((r) => r[3]))];
  const box = userRectToCss(info, page, union, zoom);
  const pop = useInView(box);
  return (
    <>
      <CoverPreviewImage info={info} page={page} preview={preview} zoom={zoom} />
      <div className="edit-highlight" style={box} />
      <div className="edit-popover" ref={pop.ref} style={pop.style} role="dialog" aria-label={t("coverTitle")}
        onClick={(e) => e.stopPropagation()}
        onKeyDown={(e) => { if (e.key === "Escape") { e.preventDefault(); onClose(); } }}>
        <div className="row"><strong>{t("coverTitle")}</strong><span className="spacer" />
          <button onClick={onClose}>{t("cancel")}</button></div>
        <CoverRows info={info} page={page} covers={covers} scale={scale} preview={preview} onPreview={setPreview}
          onCommitted={onCommitted} onError={onError} />
      </div>
    </>
  );
}
