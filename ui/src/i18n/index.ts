import zhTW from "./zh-TW.json";
import zhCN from "./zh-CN.json";
import enUS from "./en-US.json";

type Key = keyof typeof enUS;
const tables: Record<string, Record<Key, string>> = { "zh-TW": zhTW, "zh-CN": zhCN, "en-US": enUS };

export function pick(lang: string): Record<Key, string> {
  const l = lang.toLowerCase();
  // Never fall back across scripts: zh-Hant/HK/MO/TW -> zh-TW, zh-Hans/CN/SG -> zh-CN.
  if (/^zh-(hant|tw|hk|mo)/.test(l)) return tables["zh-TW"];
  if (l.startsWith("zh")) return tables["zh-CN"];
  return tables["en-US"];
}

const table = pick(navigator.language || "en-US");

export function t(key: Key, vars: Record<string, string | number> = {}): string {
  return table[key].replace(/\{(\w+)\}/g, (_, k) => String(vars[k] ?? ""));
}

/** The UI language actually used: "zh-TW", "zh-CN" or "en-US". */
export const locale = (Object.entries(tables).find(([, v]) => v === table) ?? ["en-US"])[0];
