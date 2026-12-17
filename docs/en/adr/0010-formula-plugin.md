# ADR 0010: Formula plugin (mathematics, physics, chemistry)

[繁體中文](../../adr/0010-formula-plugin.md)

Date: 2026-12-17 · Status: accepted, replaces ADR 0008

## Background

The project owner asked for formulas of physics and mathematics as well as chemistry, as a plugin; written the simple way or read from a picture, turned into LaTeX, shown in a preview, and applied only when right.

## Decision

1. **Plugins** (`core/src/reglyph_core/plugins/`): the core knows an interface (`FormulaPlugin`) and works without it. **A plugin does not come with the app**: it is one file (`.rgplugin`, the same for every system) that the user installs, turns off or removes (see [`docs/en/plugins.md`](../plugins.md)). While it is missing, off or broken, formulas already added stay in the records and are reported as not applied when saving; none disappears silently.
   A plugin brings its own words: `i18n/<language>.json` (texts and translated messages) and `ui.json` (notations, symbol buttons, examples, steps). The app draws them with its own controls in the language chosen there, and names of the app's buttons in them come from the app (`{apply}`). A language added to the app has to be added to the plugin (`ui/tests/pluginTexts.test.ts`); one that an older plugin lacks is shown in English, never in the other Chinese script.
2. **Only files that were published are taken**, since a plugin reads documents with the user's rights. Each version of ReGlyph holds the SHA-256 of the files it knows (`plugins/known.json`), checked on installing and on every load; unpacked files that were changed are put back. No signing key: app and plugins are published by the same project, and a hash is simpler. The price is that a new plugin needs a new ReGlyph. `tools/build_plugin.py` makes the file, always with the same bytes from the same sources.
3. **ziamath sets the formulas** (MIT, pure Python, about 4 MB, no network; the font is STIX Two Math, OFL): one engine for all three fields. Characters it lacks, Chinese above all, come from the Noto Serif CJK shipped with ReGlyph.
4. **Three notations**, each turned into LaTeX first, which is shown: the simple way (the common part of AsciiMath, `simple.py`); LaTeX, with `\ce{}` and `\pu{}` inside; chemistry (the common part of mhchem, `chem.py`).
5. **Applied only on request**: a formula has to have been shown, and is written with Apply or Enter. A click elsewhere does not apply it, as it does with ordinary text.
6. **Written as outlines**, with plain text that shows nothing for searching and copying.
7. **A picture can give way to a formula** when all it shows is one line, and it is drawn once. What OCR reads is a draft; what is raised or lowered is guessed by rules and left to the user to check. The picture's object is replaced by an empty one; undo gives back the original page.

## Other engines

Typst: good, but about 30 MB and with a language of its own. MathJax and KaTeX need a WebView or a JavaScript engine, and document text is never drawn by the WebView.

ziamath is a small project of one author. It sits behind the interface and the records keep the source as written, so it can be replaced.

## Limits

- Only formulas of **one line** are read from pictures. Fractions, roots and integrals need a formula recognition model (a plugin of its own); they can be typed the simple way.
- Only the common part of mhchem; the rest is refused with a reason.
- Not yet on turned pages: replacing a picture.
