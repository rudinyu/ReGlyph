import { readdirSync, readFileSync } from "node:fs";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { coreText, LANGUAGES, pluginText, setLanguage, setPluginLanguages, t } from "../src/i18n";
import enUS from "../src/i18n/en-US.json";
import { newer } from "../src/edit/PluginsPanel";
import type { PluginLanguage, PluginUi } from "../src/rpc/protocol.gen";

const home = new URL("../../plugins/", import.meta.url);
const read = (path: string) => readFileSync(new URL(path, home), "utf8");
const vars = (s: string) => [...new Set(s.match(/\{\w+\}/g) ?? [])].sort();

describe.each(readdirSync(home))("the words of the plugin %s", (name) => {
  const ui = JSON.parse(read(`${name}/ui.json`)) as PluginUi;
  const languages = Object.fromEntries(readdirSync(new URL(`${name}/i18n/`, home))
    .map((f) => [f.replace(".json", ""), JSON.parse(read(`${name}/i18n/${f}`)) as PluginLanguage]));
  const english = languages["en-US"].texts;
  beforeEach(() => setPluginLanguages([{ name, languages }]));
  afterEach(() => { setPluginLanguages([]); setLanguage("auto"); });

  it("are there in every language of the app", () => {
    expect(Object.keys(languages).sort()).toEqual(LANGUAGES.map((l) => l.value).sort());
  });
  it("say the same in each", () => {
    const [first, ...others] = LANGUAGES.map((l) => l.value).filter((l) => l !== "en-US");
    for (const [lang, l] of Object.entries(languages)) {
      expect(Object.keys(l.texts).sort(), lang).toEqual(Object.keys(english).sort());
      for (const k of Object.keys(english)) expect(vars(l.texts[k]), `${lang} ${k}`).toEqual(vars(english[k]));
      for (const [en, text] of Object.entries(l.messages)) expect(vars(text), en).toEqual(vars(en));
    }
    for (const o of others) expect(Object.keys(languages[o].messages)).toEqual(Object.keys(languages[first].messages));
  });
  it("hold all that the interface shows, with the app's names for its buttons", () => {
    for (const { value } of LANGUAGES) {
      setLanguage(value);
      const notations = ui.notations ?? [];  // the formula plugin's; the layout plugin has none
      const keys = [...ui.usage, ...(ui.after ? [ui.after] : []),
                    ...(notations.length ? ["keys", "words"] : []), ...notations.flatMap((n) => [n.id, `${n.id}Placeholder`])];
      for (const k of keys) {
        expect(pluginText(name, k), `${value} ${k}`).not.toBe("");
        for (const v of vars(pluginText(name, k))) expect(v.slice(1, -1) in enUS || /[a-z]{2}/.test(v), `${value} ${k} ${v}`).toBe(false);
      }
      if (ui.usage.includes("use4")) expect(pluginText(name, "use4")).toContain(t("apply"));
    }
  });
  it("are still worded as in the source", () => {
    const py = new URL(`${name}/reglyph_${name}/`, home);
    const source = readdirSync(py).filter((f) => f.endsWith(".py")).map((f) => readFileSync(new URL(f, py), "utf8")).join("\n")
      .replace(/"\s*\n\s*f?r?"/g, "").replace(/\\\\/g, "\\");
    for (const en of Object.keys(languages["zh-TW"].messages))
      for (const part of en.split(/\{\w+\}/)) expect(source.includes(part), en).toBe(true);
  });
  it("translate what the core says for the plugin", () => {
    const plain = Object.entries(languages["zh-TW"].messages).find(([m]) => !m.includes("{"));
    if (!plain) return;  // a plugin that says nothing of its own (the layout plugin)
    const [en, text] = plain;
    setLanguage("zh-TW");
    expect(coreText(en)).toBe(text);
    expect(coreText("the annotation is locked")).toBe("這個註解已鎖定");
    setLanguage("en-US");
    expect(coreText(en)).toBe(en);
  });
});

describe("a plugin that lacks a language", () => {
  afterEach(() => { setPluginLanguages([]); setLanguage("auto"); });
  it("is English there, never the other Chinese script", () => {
    setPluginLanguages([{ name: "x", languages: {
      "zh-TW": { texts: { a: "甲" }, messages: { no: "不行" } }, "en-US": { texts: { a: "A {1}" }, messages: {} } } }]);
    setLanguage("zh-CN");
    expect([pluginText("x", "a"), coreText("no")]).toEqual(["A {1}", "no"]);
    expect(pluginText("gone", "a")).toBe("");
  });
});

describe("plugin versions", () => {
  it("knows which version is newer", () => {
    expect(newer("1.0.1", "1.0.0")).toBe(true);
    expect(newer("1.10.0", "1.9.9")).toBe(true);
    expect(newer("1.0.0", "1.0.0")).toBe(false);
    expect(newer("1.0", "1.0.1")).toBe(false);
  });
  it("says both versions when a plugin file is for another version", () => {
    setLanguage("zh-TW");
    expect(coreText("this plugin is version 1.1.0, but this version of ReGlyph takes version 1.0.0: take the one from the same download page as this version"))
      .toBe("這個外掛是 1.1.0 版，這個版本的 ReGlyph 要用 1.0.0 版，請從這個版本的下載頁取得");
    setLanguage("en-US");
  });
});
