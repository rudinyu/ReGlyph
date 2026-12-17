/**
 * The core says why something cannot be done in English. The tables in core/
 * map those sentences to the UI language: each key is the core's wording, with
 * {names} where it puts values. Values are copied as they are, except {why...}
 * and {what}, which are wordings of the core themselves.
 * A sentence that is not in the table is shown as the core wrote it.
 */
export function coreTranslator(table: Record<string, string>): (message: string) => string {
  const literal = (s: string) => s.replace(/\{\w+\}/g, "").length;
  const exact = new Map(Object.entries(table));
  const rules = Object.entries(table)
    .filter(([en]) => en.includes("{"))
    .sort(([a], [b]) => literal(b) - literal(a)) // the most specific wording first
    .map(([en, text]) => {
      const names: string[] = [];
      const source = en.split(/(\{\w+\})/).map((part) => {
        if (!/^\{\w+\}$/.test(part)) return part.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
        names.push(part.slice(1, -1));
        return "(.+?)";
      }).join("");
      return { re: new RegExp(`^${source}$`, "s"), names, text };
    });
  const translate = (message: string): string => {
    const same = exact.get(message);
    if (same !== undefined) return same;
    for (const { re, names, text } of rules) {
      const m = re.exec(message);
      if (!m) continue;
      const value = (name: string) => {
        const v = m[names.indexOf(name) + 1] ?? "";
        return /^(why|what)/.test(name) ? translate(v) : v;
      };
      return text.replace(/\{(\w+)\}/g, (_, name: string) => value(name));
    }
    return message;
  };
  return translate;
}
