# ReGlyph

[繁體中文](README.zh-TW.md)

A cross-platform (macOS / Windows) editor for text in PDFs and images: open a file, click a word or number, type the new content. The app matches the original font and layout automatically, shows a preview and saves to a new file. Everything runs offline on your computer.

> **Open → Click → Edit → Preview → Save**

Current version: **0.1.62 (public preview)**. Changes in each version are listed in [`CHANGELOG.md`](CHANGELOG.md). For what each phase contains and measured results see [`docs/roadmap.md`](docs/en/roadmap.md), for quality measurements [`docs/quality-report.md`](docs/en/quality-report.md), and for the full design [`docs/architecture-plan.md`](docs/en/architecture-plan.md). The Python core has a [reading guide and per-function reference](docs/python/en/guide.md).

**How to use it:** the [user guide](docs/en/user-guide.md) ([繁體中文](docs/user-guide.md), [简体中文](docs/zh-CN/user-guide.md)) walks through opening files, editing text, Copy part, Rebuild page, find and replace, saving and the keyboard shortcuts.

## Features

- **Native PDF**: rewrites text and numbers directly in the content stream, keeping the original embedded font and spacing; missing characters are filled in from local fonts, and a preferred fallback font can be chosen. Numbers are written as typed; when the document writes them in another format (thousands separators, decimals, currency symbols), the edit box says so and offers it. Alignment can be chosen. TrueType, CID, Type 1 and Type 3 fonts are supported (Chrome often writes a web page's fonts as Type 3 when printing); annotations, form fields and fake-bold (fill and stroke) text on a page do not make the whole page uneditable.
- **Scans and images**: OCR (PP-OCRv5; Traditional Chinese, Simplified Chinese, English) finds the text, the closest local font is picked, inverse rendering estimates size, width, rotation, blur and colour, the background is repaired and the new text drawn; all other pixels stay as they were. A PDF may mix native and scanned pages; each page is judged by itself. A searchable scan (an image under an invisible OCR text layer, as Acrobat or a scanner's software often save it) counts as a scan: the image is edited, the hidden text follows, and search and copy find what the page now shows. Text in a picture on an ordinary PDF page (a logo in a web page printed from Chrome, say) can be edited too: at the picture's own pixels, written back to that picture alone, keeping its colour space, bits per component and transparency; light text on a dark ground as well. A picture that is rotated, used on other pages too, or masked in a way that cannot be kept is refused with the reason.
- **Document fonts**: lists the fonts a PDF uses and marks those not installed on this computer, says whether the file carries a subset, that the font has to be downloaded or bought, and copies its name; a stand-in is always called a similar font, not guaranteed to be the original. Nothing goes online.
- **Hidden text**: text hidden under an image, an opaque shape, a thick line or an annotation drawn after it (a white box over an amount, say) can be previewed and then shown with "Send behind text", like Word's command of that name; only the order of drawing changes, and it can be undone. An annotation becomes part of the page; the annotation itself stays in the file, hidden.
- **Find and replace all**: every occurrence is checked first and only those that can be replaced safely are replaced, as a single undo step. A command-line version is available. Text in images and scans is found too and replaced on its own: each edited line is read again, and one that does not read as the new text is left alone, as are doubtful readings.
- **Safety**: always saves to a new file and never overwrites the original; a password-protected PDF opens once its password is typed, and a saved copy is encrypted with the same password, while a file that allows no changes can only be viewed (see [ADR 0017](docs/en/adr/0017-password-protected-pdfs.md)); warns before editing digitally signed PDFs; unsaved edits can be recovered after a crash or forced quit; exported PDFs record the changes in XMP metadata.
- **No Traditional / Simplified swapping**: characters that OCR reads in the other writing system are flagged for you to confirm, never silently converted.
- **Personal word list**: a text file with one word per line (company names, products, part numbers). A misreading of one or two characters is written as in the list, and the changed characters are marked; open it from the Plugins panel, or press Add to word list in the recognised-text box. The list stays on your computer. See [ADR 0016](docs/en/adr/0016-user-word-list.md).
- **Correct reading**: correct how a line in a scan was read without changing the picture; search, copy and searchable PDFs use the corrected text. An optional record keeps corrected lines with their pictures on your computer for testing and later training; `tools/private-eval/private_eval.py` measures how well ReGlyph reads them ([private test set](docs/en/private-testset.md)). See [ADR 0018](docs/en/adr/0018-ocr-corrections.md).
- **Copy the page's own letters**: on a scan, a changed character can be copied from the same page instead of drawn in a font, so it keeps the print's own shape, weight and grey. A monospaced fax or typewriter line is laid out on an even grid; other lines (Han beside digits, proportional print, digits set 1 px apart) are measured character by character, so only the changed character's ink is erased and its neighbours are not cut.
- **Glyph library**: a character a scan lacks, when its own letters are copied, can come from your other scans and faxes printed the same way; letters are kept by style on your computer only, and the ReGlyph Glyph Library app (macOS and Windows, self-contained) or `tools/glyph-library/` reads whole folders of old documents at once. A style with enough digits, letters and punctuation can be made into a font file that font matching uses ([glyph library](docs/en/glyph-library.md), [ADR 0019](docs/en/adr/0019-glyph-library.md), [ADR 0020](docs/en/adr/0020-personal-fonts.md)).
- **New text and formulas**: add text to blank places on a page; with the formula plugin, installed separately, also formulas of mathematics, physics and chemistry. The plugin has its own version number, in its file name (such as `ReGlyph-formula-1.0.0.rgplugin`), and one file serves Windows and macOS; download it from the same release page as your ReGlyph. How to install and use it, and which versions go together: [`docs/en/plugins.md`](docs/en/plugins.md).
- **Images to PDF**: an image saved as a PDF carries what OCR read as an invisible text layer in place, so the PDF can be searched and copied (Traditional and Simplified exactly as read). A slow computer (no AVX2, or two CPUs) does not read while saving: press Text boxes to read the page first. Adding text or rebuilding the page on an image first turns it into a PDF copy to edit; the image does not change. See [ADR 0014](docs/en/adr/0014-images-to-pdf.md).
- **Rebuild page previews first**: the result is shown first; Apply keeps it, Cancel puts the page back, and Show original compares the two.
- **Split into objects**: Rebuild page can split what is not text: table lines become vector lines, logos, photos, seals and signatures pictures of their own (the paper transparent), and the page turns white; a click then picks an object to drag, nudge with the arrow keys or delete, each step undoable. macOS has a layout model built in that keeps each photo, chart and seal one object; on Windows install the layout plugin (about 130 MB), and without it the parts are grouped by how close they are. See [ADR 0015](docs/en/adr/0015-split-into-objects.md).
- **Copy, cut, paste and erase a part**: frame a part of any page and copy (⌘C / Ctrl+C) or cut (⌘X) it, point where it goes on this page or another, and paste (⌘V); Delete erases it, so several lines, a table cell or a stamp go in one step. On a scan the part is pasted as pixels and erased by repairing the paper. On a page of PDF text erasing deletes the characters, comments, form fields and stamps in the part while lines and shapes stay; pasted from PDF text, a part keeps its lines and pictures sharp and its text can be edited again when its font is installed. Turned pages work as they are shown, and a cut to another page is one step to undo.
- The interface is available in Traditional Chinese, Simplified Chinese and English.

## Installation

Download from [GitHub Releases](https://github.com/rudinyu/ReGlyph/releases). The current releases are previews without auto-update:

- macOS (Apple Silicon): a DMG, signed with Developer ID and notarized by Apple. There is no Intel build: PyMuPDF 2.x and current onnxruntime are no longer published for Intel Macs.
- Windows x64: an unsigned zip that runs without installation — unzip it completely and run `ReGlyph\reglyph.exe` (WebView2 required; see [ADR 0005](docs/en/adr/0005-windows-build-on-macos-with-py2bin.md)). Every release's zip is checked on a GitHub Windows runner: the core edits a PDF, runs a regex search, edits an image, runs OCR, saves and runs the command line under a Chinese folder name, the app starts its core, and the core tests of that release's source run on Windows (those that need the maintainer's test fonts skip); the results are in each release's notes. The maintainer has tested opening, editing, OCR and saving on Windows by hand, but not on the latest release. Windows on ARM runs this x64 build through Windows' own emulation; on 2026-12-05 starting the core, rendering a page, OCR and starting the app were confirmed on a Windows 11 ARM64 runner, nothing more. There is no native ARM64 build.

You can also build from source as described below.

## Privacy

- Documents are processed only on your computer; nothing about their content or your usage is uploaded or collected.
- Update checking is off by default; when enabled it downloads only the version file from GitHub, at most once a day, and sends no data.
- Only fonts installed on the computer are read; no operating-system proprietary fonts are bundled.

## Limitations

Not every document can be edited without a visible trace. ReGlyph tells you when it cannot do well (confidence, flags, export report) instead of producing a result that looks successful but is flawed. The main limitations (see section 17 of the plan and the quality report):

- With fewer than 5 Chinese characters, or scans below 200 dpi, similar sans (Hei) or serif (Song) typefaces cannot be told apart reliably.
- When the original font is not on the computer, the glyph design and stroke style of the substitute Chinese font may differ visibly.
- Plain, gradient and ordinary paper-texture backgrounds can be repaired; text on photographs or busy backgrounds is refused. Text covered by a stamp or seal is not edited by default; when that judgment is wrong you can confirm and edit it anyway ([ADR 0004](docs/en/adr/0004-user-override-of-stamp-check.md)).
- Vertical Chinese in images and scans can be edited within a column, but a column cannot be moved or resized; longer text can be pushed on to the next lines of its paragraph. Table structure is in scope for version 2. Vertical and rotated PDF text, wrapping inside one text box and text turned into outlines can already be edited.
- Editing a digitally signed PDF necessarily invalidates the signature (that is what signatures are for).

## Command line

The core can be used without a window (development: `uv run --project core reglyph …`; packaged: the `reglyph-core` executable inside the app, with a subcommand):

```bash
reglyph find  quote.pdf "NT$"
reglyph edit  quote.pdf --find "12,345.67" --replace "12,500.00" -o quote-edited.pdf --dry-run
reglyph edit  quote.pdf --find "12,345.67" --replace "12,500.00" -o quote-edited.pdf
reglyph edit  quote.pdf --regex --find "A-(\d{4})(\d{4})" --replace "A-\2\1" -o quote-edited.pdf
reglyph edit  quotes/ --find "2025" --replace "2026" -o edited/ --verify
reglyph compare quote.pdf quote-edited.pdf
reglyph covers quote.pdf
reglyph send-behind quote.pdf --text "12,500" -o quote-shown.pdf --verify
```

`edit` does not overwrite the original; it checks every occurrence first and replaces only the safe ones. Exit code 0 = all replaced, 2 = some skipped or nothing found, 1 = error. `--regex` searches with a Python regular expression; `\1` or `\g<name>` in the replacement inserts a group. Several files or a folder (the PDFs directly in it) make a batch: each output keeps its name in the `-o` folder, and a failed file does not stop the others. Only the PDF's own text is handled for now; the invisible OCR text of a searchable scan is skipped with the reason rather than changed while the picture keeps the old text (click the line in the app to edit the image). `--verify` reads each written file back and compares it with the original: if anything changed outside the edited text, or the edited text did not change, the exit code is 1. `compare` lists, page by page, where two files render differently. `covers` lists the images, shapes, lines and annotations that hide text; `send-behind` moves what hides the `--text` behind it (or everything with `--all`, narrowed by `--kind` and `--page`; moving everything can also show text hidden on purpose, so one of the two must be given). The app runs the same check after every Save As and shows the result with the save message.

## Building from source

Step-by-step guide for macOS and Windows: [How to build](docs/en/building.md). In short:

Requires [uv](https://docs.astral.sh/uv/), pnpm, Node.js and Rust (rustup). How to obtain the OCR models and test fonts is described in [`docs/dependencies.md`](docs/en/dependencies.md).

```bash
python3 tools/fetch_fonts.py   # download the bundled open-source fonts (about 104 MB, SHA-256 verified)
tools/check.sh                 # local checks (core, UI, shell, version, licenses); reports the result to GitHub
packaging/build_app.sh         # build the app (macOS: ReGlyph.app)
packaging/release.sh           # release installers, SBOM, license documents and source archive
```

Quality measurement: `tools/gen_testset/gen_dataset.py` generates a synthetic test set and `core/bench/eval_dataset.py` evaluates it against the metrics in section 14 of the plan (see the quality report).

## Technology

| Item | Choice |
| --- | --- |
| UI | Tauri 2 + React + TypeScript |
| Core | Python 3.12, run as a Tauri sidecar, talking JSON-RPC 2.0 |
| PDF | PyMuPDF (MuPDF) |
| Text rendering | FreeType + HarfBuzz, shared by preview and export |
| OCR | PaddleOCR PP-OCRv5 → ONNX Runtime |
| Fonts | fontTools, FreeType and a SQLite index of local fonts |

## Contributing and license

Contributions are welcome; please read [`CONTRIBUTING.md`](CONTRIBUTING.en.md) first (DCO, no CLA). Report security issues privately as described in [`SECURITY.md`](SECURITY.md).

This project is released under the GNU Affero General Public License v3.0 or later (see `LICENSE`). Third-party components and their licenses are listed in `THIRD_PARTY_NOTICES.md`, and installers include the full license texts (`THIRD_PARTY_LICENSES.txt`).
