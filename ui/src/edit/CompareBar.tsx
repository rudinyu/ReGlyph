import { t } from "../i18n";

interface Props {
  count: number;
  /** The place shown (0-based), or null before the first jump. */
  at: number | null;
  busy: boolean;
  onStep: (dir: 1 | -1) => void;
  onClose: () => void;
}

/** Above the pages while they are compared: how many places differ, and a way through them. */
export function CompareBar({ count, at, busy, onStep, onClose }: Props) {
  return (
    <div className="compare-bar" role="group" aria-label={t("compare")}>
      <span role="status">
        {count === 0 ? t(busy ? "compareLooking" : "compareNone")
          : at === null ? t("compareCount", { n: count }) : t("comparePlace", { i: at + 1, n: count })}
        {busy && count > 0 && ` ${t("compareLooking")}`}
      </span>
      <button onClick={() => onStep(-1)} disabled={!count}>‹ {t("comparePrev")}</button>
      <button onClick={() => onStep(1)} disabled={!count}>{t("compareNext")} ›</button>
      <span className="spacer" />
      <button onClick={onClose}>{t("compareClose")}</button>
    </div>
  );
}
