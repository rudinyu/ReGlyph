import { useSyncExternalStore } from "react";
import zhTW from "./zh-TW.json";
import zhCN from "./zh-CN.json";
import enUS from "./en-US.json";
import coreZhTW from "./core/zh-TW.json";
import coreZhCN from "./core/zh-CN.json";
import { coreTranslator } from "./coreMessages";

type Key = keyof typeof enUS;
export type Locale = "zh-TW" | "zh-CN" | "en-US";
/** What the user chose: a language, or "auto" for the system's. */
export type Language = Locale | "auto";

const tables: Record<Locale, Record<Key, string>> = { "zh-TW": zhTW, "zh-CN": zhCN, "en-US": enUS };
const translateCore: Record<Locale, (message: string) => string> = {
  "zh-TW": coreTranslator(coreZhTW), "zh-CN": coreTranslator(coreZhCN), "en-US": (m) => m,
};

/** The languages to choose from, each under its own name. */
export const LANGUAGES: readonly { value: Locale; name: string }[] = [
  { value: "zh-TW", name: "繁體中文" }, { value: "zh-CN", name: "简体中文" }, { value: "en-US", name: "English" },
];

/** The UI language for a system language tag. */
export function localeFor(lang: string): Locale {
  const l = lang.toLowerCase();
  // Never fall back across scripts: zh-Hant/HK/MO/TW -> zh-TW, zh-Hans/CN/SG -> zh-CN.
  if (/^zh-(hant|tw|hk|mo)/.test(l)) return "zh-TW";
  if (l.startsWith("zh")) return "zh-CN";
  return "en-US";
}

export const pick = (lang: string): Record<Key, string> => tables[localeFor(lang)];

const STORAGE_KEY = "reglyph.language";
const listeners = new Set<() => void>();

function savedLanguage(): Language {
  try {
    const v = window.localStorage.getItem(STORAGE_KEY);
    return LANGUAGES.find((l) => l.value === v)?.value ?? "auto";
  } catch {
    return "auto";
  }
}

let language: Language = savedLanguage();
let locale: Locale = "en-US";

function applyLanguage(): void {
  locale = language === "auto" ? localeFor(navigator.language || "en-US") : language;
  // also picks the Han glyph shapes the interface is drawn with (styles.css)
  if (typeof document !== "undefined") document.documentElement.lang = locale;
}
applyLanguage();

export const getLocale = (): Locale => locale;

export function setLanguage(next: Language): void {
  language = next;
  applyLanguage();
  try {
    if (next === "auto") window.localStorage.removeItem(STORAGE_KEY);
    else window.localStorage.setItem(STORAGE_KEY, next);
  } catch {
    // Keep the choice for this run if storage is unavailable.
  }
  for (const listener of listeners) listener();
}

function subscribe(listener: () => void) {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

/** The chosen language; a component using it is drawn again when it changes. */
export const useLanguage = (): Language => useSyncExternalStore(subscribe, () => language, () => language);

export function t(key: Key, vars: Record<string, string | number> = {}): string {
  return tables[locale][key].replace(/\{(\w+)\}/g, (_, k) => String(vars[k] ?? ""));
}

/** A message in the core's own (English) words, in the UI language when it is a known one. */
export const coreText = (message: string): string => translateCore[locale](message);

/** What went wrong, in the UI language as far as it is known. */
export const errorText = (e: unknown): string => coreText(e instanceof Error ? e.message : String(e));
