import { readdirSync, readFileSync } from "node:fs";
import { afterEach, describe, expect, it, vi } from "vitest";
import enUS from "../src/i18n/en-US.json";
import zhCN from "../src/i18n/zh-CN.json";
import zhTW from "../src/i18n/zh-TW.json";
import coreZhCN from "../src/i18n/core/zh-CN.json";
import coreZhTW from "../src/i18n/core/zh-TW.json";
import { coreText, getLocale, localeFor, pick, setLanguage, t } from "../src/i18n";

describe("i18n", () => {
  it("has the same keys in every language", () => {
    expect(Object.keys(zhTW).sort()).toEqual(Object.keys(enUS).sort());
    expect(Object.keys(zhCN).sort()).toEqual(Object.keys(enUS).sort());
  });
  it("never falls back across Chinese scripts", () => {
    for (const l of ["zh-TW", "zh-Hant", "zh-Hant-TW", "zh-HK", "zh-MO"]) expect(pick(l)).toBe(zhTW);
    for (const l of ["zh-CN", "zh-Hans", "zh-SG", "zh"]) expect(pick(l)).toBe(zhCN);
    expect(pick("ja-JP")).toBe(enUS);
  });
  it("keeps placeholders consistent across languages", () => {
    const vars = (s: string) => (s.match(/\{\w+\}/g) ?? []).sort();
    for (const k of Object.keys(enUS) as (keyof typeof enUS)[]) {
      expect(vars(zhTW[k]), k).toEqual(vars(enUS[k]));
      expect(vars(zhCN[k]), k).toEqual(vars(enUS[k]));
    }
  });
  it("picks English plurals by count, and Chinese has none", () => {
    setLanguage("en-US");
    expect(t("gtStateNew", { n: 1 })).toBe("1 new page");
    expect(t("gtStateNew", { n: 3 })).toBe("3 new pages");
    expect(t("glyphsSkip_locked", { n: 1 })).toBe("1 PDF that needs a password");
    expect(t("glyphsScanned", { pages: 2, kept: 1 })).toBe("2 pages read, 1 glyph kept.");
    const plural = /\{\w+\|/;
    for (const k of Object.keys(enUS) as (keyof typeof enUS)[]) {
      expect(plural.test(zhTW[k]) || plural.test(zhCN[k]), k).toBe(false);
    }
    setLanguage("auto");
  });
});

describe("language choice", () => {
  afterEach(() => setLanguage("auto"));
  it("switches at once, and tells the interface", () => {
    setLanguage("zh-TW");
    expect([getLocale(), t("open")]).toEqual(["zh-TW", zhTW.open]);
    setLanguage("zh-CN");
    expect([getLocale(), t("open")]).toEqual(["zh-CN", zhCN.open]);
    setLanguage("auto");
    expect(getLocale()).toBe(localeFor(navigator.language));
  });
  it("remembers the choice, and ignores one it does not know", async () => {
    const kept = new Map<string, string>();
    vi.stubGlobal("window", { localStorage: {
      getItem: (k: string) => kept.get(k) ?? null,
      setItem: (k: string, v: string) => void kept.set(k, v),
      removeItem: (k: string) => void kept.delete(k),
    } });
    try {
      setLanguage("zh-CN");
      vi.resetModules();
      expect((await import("../src/i18n")).getLocale()).toBe("zh-CN");
      kept.set("reglyph.language", "xx");
      vi.resetModules();
      expect((await import("../src/i18n")).getLocale()).toBe(localeFor(navigator.language));
      setLanguage("auto");
      expect(kept.size).toBe(0);
    } finally { vi.unstubAllGlobals(); }
  });
});

describe("messages of the core", () => {
  afterEach(() => setLanguage("auto"));
  it("are translated with their values and the reasons inside them", () => {
    setLanguage("zh-TW");
    expect(coreText("the annotation is locked")).toBe("這個註解已鎖定");
    expect(coreText("the image is also a clipping path")).toBe("這張圖片同時也是裁切路徑");
    expect(coreText("the embedded font Foo has no glyph for 龍; Foo is not installed, and no installed substitute has them all"))
      .toBe("內嵌字型 Foo 沒有這些字：龍；本機沒有安裝 Foo，也沒有任何已安裝的替代字型具備全部的字");
    setLanguage("zh-CN");
    expect(coreText("page 3 out of range")).toBe("第 3 页超出范围");
  });
  it("stay as they are in English, or when they are not known", () => {
    setLanguage("zh-TW");
    expect(coreText("something new")).toBe("something new");
    setLanguage("en-US");
    expect(coreText("the annotation is locked")).toBe("the annotation is locked");
  });
  it("have the same entries and values in both scripts", () => {
    const vars = (s: string) => (s.match(/\{\w+\}/g) ?? []).sort();
    expect(Object.keys(coreZhCN)).toEqual(Object.keys(coreZhTW));
    for (const [en, text] of [...Object.entries(coreZhTW), ...Object.entries(coreZhCN)]) expect(vars(text), en).toEqual(vars(en));
  });
  it("are still worded as in the source", () => {
    const root = new URL("../../", import.meta.url);
    const py = new URL("core/src/reglyph_core/", root);
    const files = readdirSync(py, { recursive: true, encoding: "utf8" }).filter((f) => f.endsWith(".py"));
    const source = [...files.map((f) => new URL(f, py)), ...["core_client", "updates"].map((f) => new URL(`src-tauri/src/${f}.rs`, root))]
      .map((f) => readFileSync(f, "utf8")).join("\n")
      .replace(/"\s*\n\s*f?r?"/g, "").replace(/\\\\/g, "\\"); // sentences split over lines
    // put together from two parts in the source
    const composed: Record<string, string[]> = {
      "the embedded font {font} has no glyph for {chars}": ["embedded font", " has no glyph for "],
      "the font {font} has no glyph for {chars}": [" has no glyph for "],
      "the text leaves the picture": ["leaves the picture"],
      "the text lies on something else there": ["lies on something else there"],
      "it uses a pattern colour space, which cannot be written back": ["a pattern colour space", ", which cannot be written back"],
    };
    for (const en of Object.keys(coreZhTW))
      for (const part of composed[en] ?? en.split(/\{\w+\}/)) expect(source.includes(part), en).toBe(true);
  });
});
