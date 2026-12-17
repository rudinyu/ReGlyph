import { t } from "../i18n";
import type { Move } from "./textStyle";

const MAX_PT = 20000; // what the core accepts

/** How far the text was moved, to be typed exactly; and the way back. */
export function MoveRow({ move, onMove }: { move: Move; onMove: (m: Move) => void }) {
  const field = (axis: "x" | "y", label: string) => (
    <label>{label}{" "}
      <input type="number" step={0.5} value={Math.round(move[axis] * 10) / 10} aria-label={label}
        onChange={(e) => {
          const v = Number(e.target.value);
          if (Number.isFinite(v)) onMove({ ...move, [axis]: Math.max(-MAX_PT, Math.min(MAX_PT, v)) });
        }} /> pt</label>);
  return (
    <div className="row small sizes">
      {field("x", t("moveX"))}{field("y", t("moveY"))}
      <button onClick={() => onMove({ x: 0, y: 0 })}>{t("moveBack")}</button>
    </div>
  );
}
