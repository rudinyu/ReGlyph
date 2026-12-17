# ADR 0010: Formula plugin (mathematics, physics, chemistry)

[繁體中文](../../adr/0010-formula-plugin.md)

Date: 2026-12-17 · Status: accepted, replaces ADR 0008

## Background

The project owner asked for formulas of physics and mathematics as well as chemistry, as a plugin; written the simple way or read from a picture, turned into LaTeX, shown in a preview, and applied only when right.

## Decision

1. **Plugins** (`core/src/reglyph_core/plugins/`): the core knows an interface (`FormulaPlugin`) and works without it. A plugin can be turned off in the UI. While it is off or broken, formulas already added stay in the records and are reported as not applied when saving; none disappears silently.
2. **Only plugins that come with ReGlyph are loaded.** Code from elsewhere would read documents with the user's rights.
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
