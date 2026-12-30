import { shownText } from "./shownText";
import { styleLabel } from "./textStyle";
import type { History } from "../rpc/protocol.gen";
import { t } from "../i18n";

interface Props {
  history: History;
  onToggle: (editId: string, enabled: boolean) => void;
  /** the user's word on whether what an edit took off the page is a seal */
  onSeal: (editId: string, seal: boolean) => void;
  onUndo: () => void;
  onRedo: () => void;
  onGoTo: (page: number) => void;
}

/** Edit history: every edit can be turned off on its own (plan section 12). */
/** History wording for a drawing sent behind text, by its kind. */
const SENT_BEHIND = {
  image: "sentBehindImage", shape: "sentBehindShape", line: "sentBehindLine", annotation: "sentBehindAnnotation",
} as const;

export function HistoryPanel({ history, onToggle, onSeal, onUndo, onRedo, onGoTo }: Props) {
  return (
    <aside className="history" aria-label={t("history")}>
      <div className="history-head">
        <strong>{t("history")}</strong>
        <span className="spacer" />
        <button onClick={onUndo} disabled={!history.can_undo}>↶ {t("undo")}</button>
        <button onClick={onRedo} disabled={!history.can_redo}>↷ {t("redo")}</button>
      </div>
      {history.edits.length === 0 && <p className="muted">{t("noEdits")}</p>}
      <ol>
        {history.edits.map((e) => (
          <li key={e.id} className={e.enabled ? "" : "off"}>
            <input type="checkbox" checked={e.enabled} aria-label={t("editEnabled")}
              onChange={(ev) => onToggle(e.id, ev.target.checked)} />
            <button className="link" onClick={() => onGoTo(e.page)}>{t("pageN", { n: e.page + 1 })}</button>
            {e.engine === "send_behind" ? (
              <span className="change">
                {t(SENT_BEHIND[e.kind as keyof typeof SENT_BEHIND] ?? "sentBehindShape")}
                {e.colour && <span className="swatch" aria-hidden="true"
                  style={{ background: `rgb(${e.colour.map((v) => Math.round(v * 255)).join(", ")})` }} />}
                {" · "}<q>{shownText(e.old_text)}</q>
              </span>
            ) : e.lifted ? (
              <span className="change">
                {t(e.enabled ? "lifted" : "liftedBack")}{e.old_text && <>{" · "}<q>{shownText(e.old_text)}</q></>}
                <span className="row small lifted">
                  <button onClick={() => onToggle(e.id, !e.enabled)}
                    title={t(e.enabled ? "liftBackHint" : "liftAgainHint")}>{t(e.enabled ? "liftBack" : "liftAgain")}</button>
                  <label title={t("isSealHint")}><input type="checkbox" checked={e.seal}
                    onChange={(ev) => onSeal(e.id, ev.target.checked)} /> {t("isSeal")}</label>
                </span>
              </span>
            ) : e.engine === "insert" ? (
              <span className="change">{t("added")} <ins>{shownText(e.new_text)}</ins></span>
            ) : e.rebuilt ? (
              <span className="change">{t("rebuilt")}</span>
            ) : (e.engine === "raster" || e.engine === "paste") && !e.old_text && !e.new_text ? (
              <span className="change">{t("clipped")}</span>
            ) : e.engine === "drop" ? (
              <span className="change">{t("droppedObjects")}</span>
            ) : !e.new_text ? (
              <span className="change">{t("deleted")} <del>{shownText(e.old_text)}</del></span>
            ) : (
              <span className="change"><del>{shownText(e.old_text)}</del> → <ins>{shownText(e.new_text)}</ins></span>
            )}
            {e.enabled && e.status !== "ok" && <span className="badge" title={e.status}>{t("statusConflictShort")}</span>}
            {e.style && <span className="badge ok" title={t("sizedText")}>{styleLabel(e.style)}</span>}
            {e.allow_overflow && !e.lifted && <span className="badge warn" title={t("allowOverflow")}>↔</span>}
          </li>
        ))}
      </ol>
    </aside>
  );
}
