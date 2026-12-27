import { useRef, useState } from "react";
import { t } from "../i18n";

/** What a check said about room: only the parts this needs, of a PDF edit or an edit in a picture. */
type Checked = { status: string; in_cell: boolean } | null;

/** Whether the choice to let the text go over is shown, and whether the line of a table is meant.
 *  Once allowed, the check no longer reports it, so the choice stays until it is taken back. */
export function overChoice(check: Checked, allowed: boolean, wasCell: boolean): { shown: boolean; inCell: boolean } {
  const refused = check?.status === "overflow";
  return { shown: refused || allowed, inCell: refused ? check.in_cell : wasCell };
}

/** The user's choice to let the text go over what stops it, for as long as one text is edited. */
export function useAllowOver(check: Checked) {
  const [allowed, setAllowed] = useState(false);
  const cell = useRef(false);
  const choice = overChoice(check, allowed, cell.current);
  cell.current = choice.inCell;
  return { allowed, setAllowed, ...choice };
}

export function AllowOver({ allowed, setAllowed, shown, inCell }: ReturnType<typeof useAllowOver>) {
  if (!shown) return null;
  return (
    <label className="row small">
      <input type="checkbox" checked={allowed} onChange={(e) => setAllowed(e.target.checked)} />
      {t(inCell ? "allowOverCell" : "allowOverflow")}
    </label>
  );
}
