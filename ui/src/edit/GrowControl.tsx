import { t } from "../i18n";
import type { Selection } from "../rpc/protocol.gen";

type LayoutName = Selection["default_layout"];
/** The way the box gets longer; null: the side with room. */
export type Grow = "left" | "right" | null;
/** The side of the box a shorter text stands at; null: automatic. */
export type Align = LayoutName | null;

interface GrowProps {
  value: Grow;
  /** The layout the last preview used, when the new text needed more room. */
  used: LayoutName | null;
  column?: boolean; // vertical text grows down or up
  disabled?: boolean;
  onChange: (g: Grow) => void;
}

/** Which way the text's box gets longer when the text does not fit in it. */
export function GrowControl({ value, used, column, disabled, onChange }: GrowProps) {
  const back = column ? "growUp" : "growLeft", on = column ? "growDown" : "growRight";
  const auto = value === null && used
    ? (used === "align_left" ? on : used === "align_right" || used === "align_decimal" ? back : null) : null;
  const button = (g: Grow, label: string) => (
    <button type="button" aria-pressed={value === g} disabled={disabled} onClick={() => onChange(g)}>{label}</button>);
  return (
    <span className="grow" role="group" aria-label={t("grow")} title={t("growHint")}>
      <span>{t("grow")}</span>
      <span className="segments">
        {button("left", t(back))}
        {button(null, auto ? t("growAutoAs", { way: t(auto) }) : t("growAuto"))}
        {button("right", t(on))}
      </span>
    </span>
  );
}

const ALIGNS: LayoutName[] = ["align_left", "align_center", "align_right", "align_decimal", "fit_box"];
const IN_A_BOX: LayoutName[] = ALIGNS.slice(0, 3); // lines of a text box

/** Where the text stands in its box when the box is wider. */
export function AlignControl({ value, boxed, disabled, onChange }:
  { value: Align; boxed?: boolean; disabled?: boolean; onChange: (a: Align) => void }) {
  return (
    <label className="align" title={t("alignHint")}>{t("layout")}{" "}
      <select disabled={disabled} value={value ?? ""} onChange={(e) => onChange((e.target.value || null) as Align)}>
        <option value="">{t("growAuto")}</option>
        {(boxed ? IN_A_BOX : ALIGNS).map((l) => <option key={l} value={l}>{t(`layout_${l}` as const)}</option>)}
      </select>
    </label>
  );
}

/** The side a text box's lines stand at, as the core takes it; null: the side that stays. */
export const boxAlign = (a: Align) =>
  (a === "align_left" || a === "align_center" || a === "align_right" ? a : null);

/** How long the box is drawn (px): as long as it was, or as the text if that is longer. */
export const boxLength = (old: number, text: number) => Math.max(old, text);
