import { describe, expect, it } from "vitest";
import enUS from "../src/i18n/en-US.json";
import zhCN from "../src/i18n/zh-CN.json";
import zhTW from "../src/i18n/zh-TW.json";
import { pick } from "../src/i18n";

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
});
