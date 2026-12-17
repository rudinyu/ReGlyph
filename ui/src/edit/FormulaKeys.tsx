import { pluginText } from "../i18n";
import type { PluginNotation } from "../rpc/protocol.gen";

/** The text with a key typed at the selection, and where the caret goes. */
export function typeKey(text: string, start: number, end: number, types: string): { text: string; caret: number } {
  const [before, after] = types.includes("|") ? types.split("|") : [types, ""];
  const held = types.includes("|") ? text.slice(start, end) : "";
  return { text: text.slice(0, start) + before + held + after + text.slice(end), caret: start + before.length + held.length };
}

/** The symbol buttons of a notation, as the plugin lists them. */
export function FormulaKeys({ notation, onKey }: { notation: PluginNotation; onKey: (types: string) => void }) {
  return (
    <div className="formula-keys" role="group" aria-label={pluginText("formula", "keys")}>
      {notation.keys.map((row, i) => (
        <div key={i}>{row.map(({ label, types }) => (
          // the text keeps the focus and its selection
          <button key={label} title={types.replace("|", "").trim()} onMouseDown={(e) => e.preventDefault()}
            onClick={() => onKey(types)}>{label}</button>))}</div>
      ))}
    </div>
  );
}
