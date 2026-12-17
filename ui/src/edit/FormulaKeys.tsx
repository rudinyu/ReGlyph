import { t } from "../i18n";

export type Notation = "" | "simple" | "math" | "chem";

/** What a key types; "|" is where the caret goes, or what was selected. */
const KEYS: Record<Exclude<Notation, "">, [label: string, types: string][][]> = {
  simple: [
    [["a/b", "(|)/()"], ["√", "sqrt(|)"], ["xⁿ", "^(|)"], ["xₙ", "_(|)"], ["∑", "sum_(|)^()"], ["∫", "int_(|)^()"], ["lim", "lim_(|->0)"],
     ["x⃗", "vec "], ["[ ]", "[[|,],[,]]"], ["∂", "partial "], ["∇", "nabla "]],
    [["±", "±"], ["×", "×"], ["·", "·"], ["≤", "≤"], ["≥", "≥"], ["≠", "≠"], ["≈", "≈"], ["→", "→"], ["∞", "∞"], ["°", "°"],
     ["π", "pi "], ["θ", "theta "], ["λ", "lambda "], ["μ", "mu "], ["α", "alpha "], ["β", "beta "], ["ω", "omega "], ["Δ", "Delta "], ["Ω", "Omega "]],
  ],
  math: [
    [["a/b", "\\frac{|}{}"], ["√", "\\sqrt{|}"], ["xⁿ", "^{|}"], ["xₙ", "_{|}"], ["∑", "\\sum_{|}^{}"], ["∫", "\\int_{|}^{}"],
     ["∮", "\\oint "], ["lim", "\\lim_{|\\to }"], ["( )", "\\left(|\\right)"], ["[ ]", "\\begin{pmatrix}| & \\\\ & \\end{pmatrix}"]],
    [["x⃗", "\\vec{|}"], ["x̂", "\\hat{|}"], ["ẋ", "\\dot{|}"], ["∂", "\\partial "], ["∇", "\\nabla "], ["ℏ", "\\hbar "], ["∞", "\\infty "],
     ["±", "\\pm "], ["×", "\\times "], ["·", "\\cdot "], ["≤", "\\le "], ["≥", "\\ge "], ["≠", "\\ne "], ["≈", "\\approx "], ["→", "\\to "]],
    [["α", "\\alpha "], ["β", "\\beta "], ["γ", "\\gamma "], ["δ", "\\delta "], ["ε", "\\varepsilon "], ["θ", "\\theta "], ["λ", "\\lambda "],
     ["μ", "\\mu "], ["π", "\\pi "], ["ρ", "\\rho "], ["σ", "\\sigma "], ["φ", "\\varphi "], ["ω", "\\omega "], ["Δ", "\\Delta "],
     ["Ω", "\\Omega "], ["m/s²", "\\pu{| m/s2}"]],
  ],
  chem: [
    [["→", " -> "], ["⇌", " <=> "], ["Δ→", " ->[\\Delta] "], ["x⁺", "^+"], ["x²⁻", "^{|}"], ["xₙ", "_{|}"], ["(s)", "(s)"], ["(l)", "(l)"],
     ["(g)", "(g)"], ["(aq)", "(aq)"], ["·", "*"], ["↑", " ^"], ["↓", " v"], ["²²⁷₉₀X", "^{|}_{}"]],
  ],
};

/** The text with a key typed at the selection, and where the caret goes. */
export function typeKey(text: string, start: number, end: number, types: string): { text: string; caret: number } {
  const [before, after] = types.includes("|") ? types.split("|") : [types, ""];
  const held = types.includes("|") ? text.slice(start, end) : "";
  return { text: text.slice(0, start) + before + held + after + text.slice(end), caret: start + before.length + held.length };
}

export function FormulaKeys({ notation, onKey }: { notation: Exclude<Notation, "">; onKey: (types: string) => void }) {
  return (
    <div className="formula-keys" role="group" aria-label={t("formulaKeys")}>
      {KEYS[notation].map((row, i) => (
        <div key={i}>{row.map(([label, types]) => (
          // the text keeps the focus and its selection
          <button key={label} title={types.replace("|", "").trim()} onMouseDown={(e) => e.preventDefault()}
            onClick={() => onKey(types)}>{label}</button>))}</div>
      ))}
    </div>
  );
}
