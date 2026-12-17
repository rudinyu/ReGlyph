import { t } from "../i18n";
import type { Selection } from "../rpc/protocol.gen";

type LayoutName = Selection["default_layout"];

const OTHERS: LayoutName[] = ["align_center", "align_decimal", "fit_box"];

interface Props {
  /** What the user chose; null: the core picks the side with room. */
  value: LayoutName | null;
  /** The layout the last preview used. */
  used: LayoutName | null;
  column?: boolean; // vertical text grows down or up
  disabled?: boolean;
  onChange: (l: LayoutName | null) => void;
}

/** Which way a longer text grows: to the left, to the right, or by itself. */
export function GrowControl({ value, used, column, disabled, onChange }: Props) {
  const back = column ? "growUp" : "growLeft", on = column ? "growDown" : "growRight";
  const auto = value === null && used
    ? (used === "align_left" ? on : used === "align_right" || used === "align_decimal" ? back : null) : null;
  const button = (l: LayoutName | null, label: string) => (
    <button type="button" aria-pressed={value === l} disabled={disabled} onClick={() => onChange(l)}>{label}</button>);
  return (
    <span className="grow" role="group" aria-label={t("grow")}>
      <span>{t("grow")}</span>
      <span className="segments">
        {button("align_right", t(back))}
        {button(null, auto ? t("growAutoAs", { way: t(auto) }) : t("growAuto"))}
        {button("align_left", t(on))}
      </span>
      <select aria-label={t("layout")} disabled={disabled} value={value && OTHERS.includes(value) ? value : ""}
        onChange={(e) => onChange((e.target.value || null) as LayoutName | null)}>
        <option value="">{t("growOther")}</option>
        {OTHERS.map((l) => <option key={l} value={l}>{t(`layout_${l}` as const)}</option>)}
      </select>
    </span>
  );
}
