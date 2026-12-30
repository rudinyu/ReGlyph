# Smart PDF and Image Text Editor: Phase 1 Technical Review and Architecture Design

[繁體中文](../architecture-plan.md)

Dec 1, 2026 · @rudin yu

## Executive summary

**Conclusion: it can be built, but native PDF editing and image / scan editing are really two products of different difficulty.** Editing text and numbers in native PDFs can reach commercial quality within 5–6 months; making edits to images and scans leave "no visible trace" works reliably only on plain or lightly textured backgrounds at ≥ 200 dpi, while complex backgrounds and exact identification of Chinese fonts remain "best effort".

**Recommended architecture (AGPL-3.0 open source):** Tauri 2 + React for the UI, a separate Python 3.12 process for the core, communicating over JSON-RPC. PDFs are rendered and rewritten with PyMuPDF (MuPDF); new text in images and scans is rendered by **our own FreeType + HarfBuzz pipeline**, shared by preview and export. OCR runs PaddleOCR PP-OCRv5, exported to ONNX, on ONNX Runtime. Performance hot spots are rewritten in Rust only after measurement, in Tauri's Rust layer.

### 10 points in the requirements that must be corrected

1. **With AGPL open source, PyMuPDF can be used directly.** MuPDF already has content stream access, text redaction and font embedding, saving about 3–4 person-months of building a PDF editing layer. The price: going closed-source commercial later requires owning the copyright to all code (contributors sign a CLA) and buying an Artifex commercial license.
2. **Preview cannot use the text rendering of a GUI framework or browser.** Qt and WebView use Core Text on macOS and DirectWrite on Windows, with different glyph shapes, hinting and anti-aliasing. WYSIWYG requires preview and export to go through the same FreeType + HarfBuzz pipeline.
3. **Do not package the PaddlePaddle framework into the installer.** It is large and has no GPU acceleration on Apple Silicon. Convert the PP-OCRv5 models to ONNX and ship only ONNX Runtime.
4. **Black-box optimisation of all 15 inverse rendering parameters together is not feasible.** Most parameters (baseline, rotation, colour, blur) can be measured directly; only 3–5 need optimisation, see section 7.
5. **"Editing PDF text" is not editing a string.** Native PDFs have no concept of paragraphs or lines, only glyph drawing operators. The right method is to remove the old glyph operators and write the new text object with the same font (or a supplementary subset); multi-line reflow can only be heuristic.
6. **When a font subset lacks a character, it cannot be "added" to the original subset.** The original subset contains only used glyphs; keep the old subset for unmodified text and embed a new subset (from a complete local font) for the new text.
7. **The best font source for scans is often the document itself.** Characters of the same font already in the document (for example an "8" elsewhere) look more alike than any system font; build an "in-document glyph library" as the first candidate.
8. **Do not package a decoder with pillow-heif for HEIC.** The encoders it contains involve GPL and HEVC patents; use the system decoders, macOS ImageIO and Windows WIC.
9. **The LaMa model weights have license concerns.** The code is Apache-2.0, but the terms of the Places dataset used for the pretrained weights lean towards research use; legal review is needed before commercial use. Document backgrounds are mostly plain or paper grain, where traditional repair algorithms are usually enough.
10. **No native Windows ARM64 at first.** Ship x64 running under Prism emulation, and produce a native build after the ARM64 packages of PyMuPDF, OpenCV and ONNX Runtime are all verified.

## 1. Technical feasibility

Of the 17 features below, 8 can reach commercial quality, 7 are reliable only under limited conditions, and 2 cannot be guaranteed with current technology. Feasibility: **High** = mature components exist, mainly integration; **Medium** = doable but needs much tuning and data, with known failure cases; **Low** = research-level, only an assisting feature.

| Feature | Feasibility | Basis and risk |
| --- | --- | --- |
| Open and render PDF / images | High | PDFium, Pillow and system image decoders are mature |
| Document type detection (per region) | High | Judged from the content stream: text operators, image XObjects, vector paths; no AI needed |
| Click to select text in native PDF | High | Take glyph positions of Tj/TJ operators; correct with OCR when ToUnicode is missing |
| Edit native PDF text (glyph in font) | High | Reuse the original font and text matrix; quality indistinguishable from the original |
| Edit native PDF text (subset lacks glyph) | Medium | Needs a complete local font with the same PostScript name; otherwise only a substitute |
| Number editing mode and format preservation | High | Rule-based parsing (ICU number formats) + decimal alignment |
| Traditional / Simplified Chinese + English OCR | High | A single PP-OCRv5 model covers all; accuracy drops at low resolution and for vertical text |
| Editing vertical Chinese | Medium | Needs HarfBuzz vert/vrt2 features and vertical punctuation; high testing cost |
| Visual matching of Latin fonts | Medium | Common fonts reach high Top-5 hit rates; near-identical fonts such as Arial and Helvetica cannot be told apart reliably |
| Visual matching of Chinese fonts | Medium / Low | Little information with few selected characters; differences among sans families are tiny |
| In-document glyph library (borrow from same document) | High | The best way to change numbers in scans, closer to the original than system fonts |
| Inverse rendering | Medium | Staged estimation is feasible; joint optimisation of all parameters is not |
| Plain / gradient background repair | High | Traditional OpenCV inpainting suffices |
| Textured, photo, security-pattern background repair | Low | Generative repair produces visible artefacts and unstable results; paper texture is handled by traditional exemplar-based repair instead (ADR 0003), security patterns are out of scope |
| Table cell editing | Medium | Needs table line detection so repair does not cover lines |
| Automatic paragraph reflow | Medium | PDF has no paragraph structure; only heuristics from line spacing and indentation |
| Keeping digital signatures | Low | Any change invalidates the signature; we can only warn and use incremental save |

Performance is no obstacle: page render < 200 ms, one region OCR < 300 ms (CPU) and candidate font coarse filtering < 100 ms are all reachable, provided OCR and font search run in background processes.

## 2. Recommended cross-platform architecture

**Five layers; the key is three boundaries: the UI does not touch the engines, document text is not rendered by the browser, heavy computation is not in the UI process.** These solve testability, WYSIWYG and a UI that never stalls. UI and core are separate processes communicating over JSON-RPC.

&#91;embedded content: layered system architecture · 5 layers, 8 engines\]

- **IME handling**: while editing, an HTML input box is placed over the page image; the operating system and WebView handle Zhuyin, Cangjie and Pinyin composition (text is sent to `preview` only after the `compositionend` event). The browser's IME support is far more mature than implementing one on a canvas.
- **Rendering path**: the preview of native PDF editing applies the change to an in-memory copy of the document and has MuPDF redraw the area, so the preview is the export result. New text in images and scans is composited by our own FreeType + HarfBuzz renderer, the same one used for export.
- **Page image transfer**: large images are not put in JSON. The core writes page tiles into a local cache and the front end loads them through a Tauri custom protocol (such as `tile://`); JSON-RPC carries only coordinates, text and state. The front end reports the visible page range with `view.set_visible`; the core orders tile jobs by distance from the visible range and drops jobs that have left it; `tile://` answers a dropped request with HTTP 410, and the front end retries as long as the tile is mounted. Each page first shows a low-resolution thumbnail, then sharp 1024 px tiles on top; zoom is quantised to multiples of 0.25 to raise cache hits (Spike B).
- **Process model**: one process each for the UI (Tauri) and the Python core; inside the core two worker process pools: a render pool (about 4 processes; Spike B showed more only adds memory) and an OCR / font matching pool (keeping OCR models and font caches loaded), so background OCR does not slow scrolling. If the core crashes the UI can restart it and restore from the project file.
- **Caches**: three levels in the user cache directory: page tiles (keyed by page, zoom, edit version), OCR results (by image hash) and font matching results (by text line). The tile cache needs a size limit with LRU eviction: in Spike B one 300-page document used about 235 MB.

## 3. Comparison of technical options

**Option E is adopted: Tauri 2 UI + Python core, pushing hot spots down to Rust.** It combines option C (Tauri) and D (Python + Rust hot spots): a web-technology UI is quick to build with mature IME support, and the core keeps Python's CV / OCR ecosystem. The main original doubt about Tauri was that WebView text rendering differs per platform; since document text is always rendered to images by the core, the problem disappears. With AGPL-3.0, Qt's LGPL would not have been a license obstacle anyway; the reasons not to use Qt are development speed, installer size and the barrier for contributors.

### Why Tauri: user experience and AI development

Development is done by AI agents, so "two languages, more manpower" is no longer a main cost, and the choice follows user experience.

| Experience | PySide6 / Qt | Tauri 2 + React |
| --- | --- | --- |
| Chinese IME | Good, needs an overlaid input widget | Best, it is the browser's input box |
| Visuals and animation | Leans traditional desktop; a modern look needs much customisation | Rich modern component libraries; dark / light and animation are easy to do well |
| Installer download | About 200–300 MB | About 150–250 MB |
| Scrolling and zooming large PDFs | Smoothest (native drawing) | Smooth, needs lazy tile loading and virtualised lists |
| Native menus, file dialogs, drag and drop | Yes | Yes (provided by Tauri) |

Tauri is also better from the AI agent's point of view: React is the UI technology AI knows best, and the front end can be opened alone in a browser so the agent can check screens itself with Playwright screenshots. The only experience risk to watch is scrolling large PDFs, included in phase 1 acceptance. Also, the Python core takes about 1–2 s to cold start, so the UI should show first and start the core in the background.

### Full comparison

Scores 1–5, 5 best.

| Criterion | A. Python + PySide6 | B. C++ + Qt 6 | C. All Rust + Tauri | E. Tauri 2 + Python core (adopted) |
| --- | --- | --- | --- | --- |
| Development speed | 5 | 2 | 3 | 4 |
| Cross-platform compatibility | 4 | 5 | 4 | 4 |
| Chinese IME | 4 | 5 | 5 | 5 |
| Font rendering consistency | 4 (own pipeline) | 5 | 4 (core renders) | 4 (core renders) |
| PDF editing ability | 5 (PyMuPDF) | 5 (MuPDF) | 4 (MuPDF bindings less mature) | 5 (PyMuPDF) |
| Execution performance | 3 | 5 | 5 | 4 |
| Memory use | 3 | 5 | 5 | 3 |
| Installer size | 2 (200–300 MB) | 4 (80–150 MB) | 5 (60–100 MB) | 3 (150–250 MB) |
| AGPL compatibility | 5 | 5 | 5 | 5 |
| Barrier for contributors | 4 | 2 | 2 | 4 |
| CV / ML ecosystem | 5 | 3 | 2 | 5 |

- **E's main risk** is two languages (TypeScript, Python) plus inter-process communication. Mitigation: the core exposes only one `EditSession` JSON-RPC interface (section 10), with TypeScript types generated from JSON Schema.
- **A** remains a viable fallback with an identical core. If the Tauri prototype has scrolling problems with large PDFs, we can return to PySide6 without rewriting the engines.
- **C** is lightest and fastest, but Rust's ecosystem for OCR post-processing, image algorithms and font tooling is far behind Python's, so algorithm experiments would be much slower. It suits moving hot spots over gradually after 1.0, not starting all in Rust.
- **B** has the best performance and consistency, but C++ is the highest barrier for open-source contributors and CV algorithm development is slowest.

## 4. PDF editing engine choice and license analysis

**PyMuPDF (MuPDF, AGPL-3.0) is adopted as the only PDF engine, with fontTools for fonts.** With the project under AGPL, MuPDF is the most complete editing option in open source: rendering, character-level coordinates, content stream read / write, text redaction, font embedding and subsetting, and incremental save are all in one library. The layer that "replaces exactly a few glyphs and touches nothing else" still has to be written, but is far less work than building it on qpdf.

| Library | License | Use in this project | Compatible with an AGPL project |
| --- | --- | --- | --- |
| PyMuPDF (MuPDF) | AGPL-3.0 | Rendering, character coordinates, content stream rewriting, redaction, font embedding, incremental save, reading signature fields | Yes |
| fontTools | MIT | Font indexing, reading cmap / OS2 / fsType, instancing variable fonts | Yes |
| pikepdf (backup) | MPL-2.0 | Damaged files MuPDF cannot repair, a few low-level object operations | Yes |
| pypdfium2 (cross-check) | Apache-2.0 / BSD-3 | A second renderer to check exported files in tests; not shipped | Yes |
| Poppler | GPL | Not used, overlaps with MuPDF | Not needed, not evaluated |

### Native PDF text editing flow

1. MuPDF's `get_texttrace()` gives the characters, glyph IDs, font, colour, size and text span at the clicked position.
2. Our own content stream interpreter parses the page, locates the matching `BT…ET` block and `Tj` / `TJ` operands, and records the text matrix, font resource, `Tc` / `Tw` / `Tz` / `Ts` state and fill colour. The interpreter must recurse into Form XObjects; editing is refused, not guessed, when the character counts of texttrace and content stream do not match (Spike A finding 7).
3. Decide whether the original font can encode the new text. "The glyph exists" requires all three: a code can be looked up from ToUnicode or cmap, the font program has that glyph slot, and the glyph has an outline. Subset fonts often keep empty glyph slots, so looking at cmap alone misjudges (Spike A finding 4). If the glyph exists, rewrite the string bytes directly. A font traced by scanning software often has many glyphs for one letter, some traced or read wrongly: a character that stays keeps its own code, and a typed one takes the code used for it in the selection, then the one the page uses most (2026-12-30, `editor._codes_for`). One glyph can stand for several characters (the ligature "fi", or letters that touched in a scan): `page_model` splits it into that many characters side by side (`GlyphInfo.part`/`of`; `index` counts characters, not glyphs). Untouched, it keeps its glyph; when only one of its characters changes, `replace` widens the range to the whole glyph and writes the others again. When the font has no glyph for one of them alone, it is cut out of the joined glyph (where there is the least ink) and embedded, with the other letters of the word, in a small font of its own (`fonts/own_shapes.py`), rather than using another font. Vertical text, and text that slopes by more than `SHAPE_SLOPE`, is not split and stays uneditable.
4. If it does not: find the complete font in the local font index by PostScript name (without the `ABCDEF+` prefix), add it as a new font resource, subset only the new font on export, and leave the old subset as is. **New subsets are always produced with fontTools, not MuPDF's `subset_fonts()`**: when MuPDF 1.28.6 fails to subset Source Han Sans TC it reports no error and embeds the complete font. After embedding, check the BaseFont subset prefix, the file size, and that a CID font's /W array uses the same numbering as the content stream (CID, not GID; use `retain_gids` or write /W ourselves) (Spike A findings 1, 2).
5. Split the original text span into "before / after / replaced", keep the original operators of the unchanged parts and replace only the middle. When old and new widths differ, insert a compensation in the `TJ` array after the modified glyphs (−Δwidth × 1000 ÷ font size) so later glyphs in the same operator stay put; this is also the basis of the "keep font size" layout mode (Spike A finding 6). **MuPDF redaction is not used to delete characters**: it rewrites the whole page content and may change neighbouring images and vector objects. Redaction is used only when the user explicitly wants "delete and cover".
6. Compute the new width according to the layout mode; if it exceeds the original box, report to the UI instead of covering neighbouring characters.
7. By default write a complete new file (with garbage collection and font subsetting); signed documents use incremental save with a warning.

**Phase 2 implementation (2026-12-02)**: the unit of editing is one text-showing operator, a selection is limited to one operator, and operators are neither added nor removed, so "page, operator index, glyph range, original text" serves as a stable anchor for an edit; Undo / Redo and disabling individual edits are implemented as "restore the original content stream + replay in order". Not yet supported and explicitly refused: selections across operators, text inside Form XObjects, Type 3 fonts, text without ToUnicode; filling missing subset glyphs from local fonts (step 4) depends on the phase 4 font index. "Save as" for a signed document copies the original and appends the changes with an incremental save.

**Substitute fonts (2026-12-03)**: when step 4 finds no complete font of the same name (or it cannot be embedded, or also lacks the glyph), `fonts/substitute.py` picks from installed fonts that permit embedding: it infers the class (Ming, Hei, Kai; serif, sans, monospace) and weight from the original font name (common fonts whose names do not say it, such as DengXian, Segoe UI and Aptos, are listed) and chooses, from a fixed preference list, one that covers all new characters; the UI marks it as a substitute. Chinese Ming-class prefers SimSun and Hei-class SimHei, but the upright strokes of the original's characters on the page are measured: the first family of the list with a face about as heavy (within 15%) is chosen, and the nearest when none is (2026-12-23); Arabic numerals and amounts (only digits, punctuation, symbols and spaces) follow the original's class (2026-12-29): of Ming, Kai and unknown fonts in order Times New Roman, STXihei (STHeiti Light on macOS), SimHei, then the class list; of a sans font only sans faces (Chinese: STXihei, SimHei, Arial; Latin: Arial first), the first about as heavy as the original's own digits; of a monospaced font a monospaced face first. For image edits the user may choose the font of new characters (only that face is applied, no glyphs from other lines; characters already in the same line still come from the original image). These commercial fonts are only read if installed locally and are not shipped. Installers also include OFL substitutes: Noto Serif CJK TC (for SimSun), Noto Sans CJK TC (for SimHei, Light for STXihei) and Liberation (for Times New Roman, Arial, Courier), about 104 MB, with sources and SHA-256 pinned in `fonts/manifest.json`, downloaded at build time by `tools/fetch_fonts.py` and not committed.

**Size and baseline of substitute fonts (2026-12-04)**: take the median face height of same-class characters (Han, digits or Latin letters) in the original embedded font versus the same characters in the substitute, scale the substitute's `Tf` size proportionally (limited to 0.75–1.25) and restore the baseline with `Ts`. Advance widths of non-full-width characters scale by the same ratio; full-width characters keep the original spacing with the glyph centred. When the class cannot be told from the font name, judge by the ratio of vertical to horizontal stroke thickness of the original glyphs (≥ 1.6 counts as Ming / serif); Kai is still judged by name only. The UI can also list local fonts that cover the new text and permit embedding so the user can set a global preference; it is saved with each PDF edit record, and replay still prefers in order the complete font of the same name, that preferred font, then the existing automatic list. Fonts outside the lists are never chosen automatically; if none remains, the edit is refused with the reason.

**Type 1 fonts (2026-12-03)**: Type 1 fonts with embedded CFF (FontFile3 `/Type1C`, `/OpenType`) are supported, as are the 12 **non-embedded** standard Latin fonts (Times, Helvetica and Courier, four weights each). When not embedded, glyph presence and widths come from the built-in substitute MuPDF uses to draw that font (included in PyMuPDF, no new dependency), and saving still embeds no font. Symbol, ZapfDingbats, other non-embedded Type 1 fonts, and fonts with an embedded classic PFB (FontFile) program are still explicitly refused.

**Ways of writing numbers (2026-12-26)**: **told, never forced (2026-12-27, decided by the user)**: what is written is always what was typed; the rules below only make `EditCheck.suggested`, which the edit box shows and puts in the field when the user clicks it. nothing goes by country; the document shows how it writes numbers. `Style` in `text/numbers.py` (thousands separator, decimal mark, Indian grouping) reads `1,234.56`, `1.234,56`, `1 234,56`, `1'234.50` and `12,34,567`; `page_style` tells it from the numbers of the page, and does not decide when they contradict each other. What the original leaves open (a number below 1000 that gets four digits or more; whether `1.234` is more than a thousand or less than two) is decided by the numbers of its column (`EditSession._numbers_around`), and for amounts (with a currency or decimals) then by the page; a bare whole number may be a code and does not go by the page. Four digits and five or more are counted apart, since Spanish, Polish and others separate from five on. Where nothing tells, the number stays as typed. Where the column has at least two other numbers and most of them have another count of decimals than the original (quantities and unit prices: 3, 10, 2.5), decimals stay as typed and no zeros are added; an original that ends in a zero (980.00) or has a currency sign still has its decimals filled up (2026-12-27). A number starting with 0 is a code and is not reformatted. Text in pictures is still written as typed.

**A colour for edited text; widths kept by reference (2026-12-21)**: the edit popover can set the text colour (`TextStyle.color`, RGB), the old text's by default (`Selection.color`, as MuPDF draws it). With a colour the edit goes through `_replace_styled`: `rg` before the new text and, after it, the fill colour operators in force before (`PdfEditor._fill_before`: `cs`, `sc/scn` and `g/rg/k` followed through `q/Q` in the page's content, black when none was set), so the rest of the line keeps its colour. Some producers write a CID font's widths as `/W [ 0 45 0 R ]` (the array an object of its own); the reference was read as numbers (CIDs 0–45 of width 0), so an edit measured the text wrongly and pushed what follows off the page. `_resolve` now reads the array it refers to.

### PDF cases needing special handling

- **Identity-H encoding without ToUnicode**: common in Chinese official PDFs; extracted text is garbage. Render locally + OCR to get the text, then map by glyph ID.
- **Type 3 fonts**: the glyphs are drawing operators and cannot be replaced by system fonts; use the "outlined vector text" flow.
- **Outlined vector text**: group path objects in a region into characters by bounding box, delete them and insert new paths or text objects.
- **Spot colour (Separation / DeviceN) and CMYK**: new text must keep the original colour space, never converted to RGB.
- **Tagged PDF**: after editing, the actual text (ActualText) in the structure tree must be updated, or search and screen readers will disagree with what is shown.

## 5. Traditional / Simplified Chinese OCR model choice

**Main engine: PaddleOCR PP-OCRv5 (detection + recognition) converted to ONNX, run on ONNX Runtime.** PP-OCRv5 covers Simplified, Traditional and English with one recognition model, keeps the original character forms in its output and does not force Simplified; license Apache-2.0. Version and accuracy are still to be fixed after validation on our own test set.

| Engine | Traditional / Simplified Chinese | Deployment | Role |
| --- | --- | --- | --- |
| PP-OCRv5 → ONNX | One model supports Traditional, Simplified, English | ONNX Runtime; Core ML / DirectML / CUDA execution providers | Default main engine: mobile detection (4.8 MB) + server recognition (84.5 MB), about 89 MB; low-end computers can use mobile recognition (16.6 MB) (Spike C) |
| PP-Structure (tables) | Same | ONNX | Table cell structure, added in version 2 |
| Apple Vision | zh-Hant, zh-Hans | Built into macOS, zero size | Optional macOS backend and cross-check |
| Windows.Media.Ocr | Needs the language pack | Built into Windows | Fallback only; Chinese quality below PP-OCR |
| Tesseract 5 | chi\_tra, chi\_sim | Offline capable | Not recommended; weaker on Chinese and low resolution |

### Design points

- **No PaddlePaddle framework**: convert with paddle2onnx at build time; installers carry only .onnx files. The open-source project RapidOCR already provides ONNX versions of the same series for reference.
- **No OCR on native PDF**: text with correct ToUnicode is read from the text layer; OCR is used only for scanned regions, images and text with broken encoding.
- **Recognition on demand**: on click, only the area near the click is recognised; whole-page OCR runs in a background queue and is cached.
- **Vertical and rotated text**: the detection model yields polygons in any direction; vertical lines are rotated 90 degrees or split per character before recognition, and need a dedicated test set. (Built 2026-12-23: both readings are combined, see [ADR 0022](adr/0022-vertical-text-and-reflow-in-scans.md).)
- **Traditional / Simplified vocabulary correction**: for low-confidence characters, offer candidates according to the document's language (Traditional / Simplified) instead of replacing automatically.
- **Glyph consistency check**: the model itself confuses look-alike Traditional and Simplified characters (Spike C: about 0.05% of characters, such as 「營」→「营」, 「戶」→「户」). This is not conversion by the program, but the result equally violates "never silently swap Traditional and Simplified". So the writing system of the document or region is determined first, recognised characters of the other system are all marked low confidence, both candidates are listed in the UI, and nothing is written into the document directly. Since 2026-12-27 (ADR 0025), where the picture gives enough evidence (a probability of 0.02 or more for the other form) the model's own next candidate is taken, equally marked low confidence with the first reading listed; Japanese is judged by its own forms.
- **Execution provider allowlist**: only CPU and each platform's GPU provider (Core ML on macOS) are allowed, specified explicitly by the program; others are refused. The macOS ONNX Runtime package contains `AzureExecutionProvider`, which connects to the cloud and violates the offline rule (Spike C).
- **When to use Core ML**: only for the server models (recognition about 1.9× faster, detection about 3.6×); first load plus compilation takes about 1.7 s and needs warming up in the background. Mobile models are slower on Core ML and stay on CPU.
- **Traditional / Simplified conversion**: OpenCC (Apache-2.0), off by default; for Taiwanese vocabulary use profiles with phrases such as s2twp / tw2sp. The character count may change after conversion (such as 「軟體」↔「软件」), so it must go through the layout mode check.
- **Unified interface**: all engines output the same `OcrResult` (section 9), with polygon and confidence per character; font matching depends on per-character segmentation.
- **Phase 3 implementation (2026-12-02)**: on click only 1 inch above and below the click is detected and only the clicked line recognised (about 150–200 ms); whole-page recognition runs in a separate OCR process pool and is cached by page version. The Traditional / Simplified character table is generated at build time from OpenCC dictionaries, excluding characters used in both systems (such as 后, 乾), and used only for judging and flagging. An exception (2026-12-27): 17 characters such as 价, 适, 种 and 确 are also rare Traditional ones (outside the common level of Big5, with their counterpart inside it) that modern Traditional documents hardly use, so in a document known to be Traditional they are treated as Simplified. 「拮据」 and characters still used in names and places (筱, 璇, 涂, 淀) are left out, and none of them counts as evidence of the writing system. Details in `docs/roadmap.md`.

## 6. Chinese and English font matching algorithm

**A four-level funnel: cheap structural features narrow hundreds of fonts to 20, rendering comparison ranks the top 5, and parameter optimisation runs only on the top 3.** Rendering-comparing every font would take seconds each time and cannot be interactive.

### Level 0: certain information in the document (before any guessing)

- Native PDF: the embedded font's PostScript name and FontDescriptor (StemV, CapHeight, Flags) decide the font directly; no visual comparison needed.
- Scans: characters already recognised on the same page form an "in-document glyph library". If characters of the new text already appear in a line of the same font, their glyph images are used directly. All ten digits can almost always be found in number tables.

**Copying the page's own letters: where each character is (2026-12-20)**: `render/glyph_copy.py` changes a scanned line character by character, copying each new character from the page. A typewriter's or a fax printer's line is monospaced, so its cells are an even grid fitted to its ink, as before. A line is treated so only when the grid fits (no character's ink more than a quarter pitch off it), every grid cell finds all of its character's ink, and erasing a cell stays off the characters beside it: the erase box is padded by 1 px, its region widened by 1 px, and `inpaint.erase` takes a soft edge of at least 2 px along. Other lines (full-width Han beside half-width digits, proportional print, a 19-digit account number set 1 px apart) are measured: the line's ink (table rules left out) is split between the characters by a small dynamic program over the columns, whose cuts go through the least ink, give every character some ink and widths like OCR's, leave out ink OCR did not read (a bracket) and, all else equal, lie nearest OCR's positions. OCR's character boxes come from CTC frames and drift, on a receipt's 5 px digits by a whole digit, so a cut cannot simply be looked for near them. Only a changed character's own ink is erased, and the ink of the characters beside it is passed to the fill as pixels that must not change. The new character is centred on the old one's ink and, when both are letters or digits on the baseline, set on its bottom (a skewed fax's line is not level); only cells added or taken away are placed a pitch from their neighbours. A cell much wider than the line's other characters of its kind is not copied from. (Added 2026-12-23.) A character the line lacks is borrowed only from other lines of the page printed like it (`raster_edit.line_print`, `_same_print`). Whole lines are compared, not the one glyph with the line: 口 is lower than 號 and 聯 has thinner strokes, so a single character misleads. When both lines have a kind in common (digits or Han), its ink height must agree within 20% and its stroke width within 12% (digits) or 17% (Han), or 0.4 px; fewer than 5 different Han on either line do not tell its weight, so up to 40% is allowed, but such a line lends only what no surer line has. With no kind in common, line heights must agree within 40% and strokes within 20%, and the line again comes last. A heading's bold digits or a footnote's small ones are thus usually no longer copied in, and the font draws those characters; a bold line of only a few Han may still lend. Glyphs the user frames are used as they are.

**Copy part as a clipboard; erasing a part (2026-12-21)**: the clip tool (`ui/src/edit/ClipTool.tsx`) works like a clipboard. A framed part is copied (⌘C / Ctrl+C) or cut (⌘X); the copy then follows the pointer and is pasted where the pointer is (⌘V or a click), shown as a preview, nudged by dragging or the arrow keys and applied with Enter. A copy can be pasted again; a cut is pasted once, as a move. Delete or Backspace erases the framed part: `raster.clip_preview` / `raster.clip_commit` take `erase`, and `render.raster_edit.paste_clip` then fills the part like the paper around it and pastes nothing, so several lines, a table cell or a stamp go in one undoable step. While a cut is held its place is previewed as erased; Done without pasting it erases it, Esc changes nothing. The keys are the clip tool's own (`clipKey`): they do nothing while typing in a box or while an input method is composing. From one page to another, and on pages of PDF text, the part is kept in the edit as a picture of it as the page shows it when pasted (`session/clipboard.py`; `raster.clip_*` take `from_page`), so changing the page it came from later does not change it: on a scan it is a `piece` raster edit (darker wins), on a page of PDF text a `paste` edit, an image with its paper transparent drawn over the page's content and under added text. Erasing a part of a page of PDF text deletes each run of characters whose middle lies in it as a PDF text edit (the rest of the line stays where it is) and fills the part of each picture in it like the paper; lines and shapes stay by default, so a table keeps its rules; with Cut lines too (`lines`) those wholly in the part are taken off as well (`clipboard.hide_lines`: the painting operator of each in the page's content becomes `n`, so the path is not painted and a clip it sets stays, and no operator is added or removed, so the text edits' anchors stay valid; kept as `lines` in a `drop` edit). The tool is now named 剪貼 in Chinese (2026-12-21). Pasted from PDF text onto PDF text, the part is not a picture: its lines of text in one font and size are written again as added text (ADR 0009) where they stood, when that font is installed, so they can be edited, and the rest (lines, shapes, pictures, text in fonts that are not installed) comes from a one-page PDF of the source page kept in the edit, without those characters, drawn as a form clipped to the part. Erasing a part also takes off the comments, form fields and stamps wholly in it, and forms that only this page draws (a seal, a logo); a form other pages share stays. A cut is the paste and the erasing of its own place in one batch, one step to undo, also across pages. A turned page works as it is shown: a part keeps the look it had where it was copied. On a searchable scan (an image under an invisible OCR text layer), the invisible characters in a part pasted as pixels go with it to where it lands, still invisible (`hidden` in the raster or `paste` edit: a one-page PDF of the source page with only those characters left, drawn as a form clipped to the part, on the same page or another, and again when that copy is copied), and those in a part cut or erased from a scan are deleted (`hidden_drop`), so search and copied text find what the page now shows. The Paste button (the pointer is not on the page) pastes just below the part, or where it is on its own page when pasted on another, not where the pointer last left the page (under the panel); the copy that follows the pointer shows the part. A scan with something drawn over it (a page whose scan had its letters taken off and written again as PDF text over it, rebuilt or edited by another program, or a signature or lines put on it) is still one scanned image, but a part with such things in it is not a `clip`, which reads only the scan's pixels (blank paper there; `Clipboard.drawn_over`): it is pasted in the page's two layers, the scan's own pixels (a `piece`) and what is drawn over the scan (`over`: the source page without the scan and without what lies outside the part, drawn as a form clipped to the part, so text stays text that can be searched and lines and pictures stay sharp). Text over the scan in a font that is installed (a PDF producer's `*Family-Style-1234` names are matched too) is written as added text that can be edited, as from PDF text; cutting or erasing it also deletes the characters drawn over the scan in it (`hidden_drop`) and fills the other pictures in it like the paper.

**Taking off the upper layer, putting it back, editing anyway (2026-12-28)**: Copy part can take a stamp, a watermark or a picture off the text and leave the text (on scans the coloured ink is separated, `render/lift.py`; on pages of PDF text the objects are taken off, `session/clipboard.py`), and the history puts it back; the user decides whether it is a seal (`edit.set_seal`). Refusals about how the result looks can be waived with `force`. Three are locked, with the reasons in `render/locked.py`: the text of a seal, text on a security pattern, and a seal put back over changed text. Text a PDF draws more than once is changed together. Design: [ADR 0026](adr/0026-lifting-the-upper-layer.md).

### Level 1: hard filters (about 1 ms)

- Coverage: the font must contain all Unicode code points of old and new text (cmap bitmap in the SQLite index).
- Language region: Traditional Chinese text considers only fonts with TC / HK glyphs, or multi-region fonts supporting the OpenType `locl` language tag `ZHT` (such as Source Han in OTC form).
- Embedding permission: when exporting to PDF, exclude fonts whose OS/2 fsType is "restricted license".

### Level 2: structural feature coarse filter (< 50 ms)

Measure from the image and compare with values precomputed in the index:

- Latin / digits: x-height to cap-height ratio, stroke thickness to height ratio, thick-thin contrast (serif / sans), width ratio, whether digits are tabular figures.
- Chinese: horizontal to vertical stroke width ratio (Song class ≫ 1, Hei class ≈ 1), stroke terminal shape (Kai class more irregular), face size as a share of the em, centre of gravity height.
- Compute a weighted distance over these features and take the top 20.

### Level 3: rendering comparison (about 100–300 ms)

1. Render the OCR result in each candidate with FreeType + HarfBuzz, first aligning height and baseline to the image measurements.
2. Align per character (centroids against OCR boxes), so spacing errors do not grow into a whole-line mismatch.
3. Compute two complementary scores and combine them for ranking:

```latex
S = w_1 \cdot \mathrm{SSIM}(I, R) + w_2 \cdot \left(1 - \frac{\mathrm{Chamfer}(E_I, E_R)}{d_{\max}}\right)
```

where I is the binarised original, R the candidate rendering and E the edges. Defaults w1 = 0.4, w2 = 0.6, tuned on the test set.

| Method | Accuracy | Cost | Advice |
| --- | --- | --- | --- |
| SSIM | Medium, sensitive to alignment error | Low | One of the main scores |
| Normalised cross-correlation (NCC) | Medium, steadier under lighting | Low | For alignment search, not ranking |
| Chamfer / distance transform | High, tolerant of small offsets and stroke width | Medium | One of the main scores |
| Edge similarity | Medium | Low | Already included in Chamfer |
| Glyph outline similarity | High but needs clean segmentation | High | Only for high-resolution native vector text |
| Feature embedding (CNN) | High for Latin, unverified for Chinese | High to train, low to infer | Version 2, trained on synthetic data |

### Level 4: inverse rendering on the top 3 (section 7)

Re-rank by residual after optimisation; confidence is the gap between first and second scores, not the absolute value: a small gap means "several fonts look equally alike", and the UI should show "close" instead of feigning certainty.

**Revision after phase 10 (2026-12-02)**: ranking now uses the grayscale reproduction error after fitting (squared difference around the ink, after colour and blur are fitted, divided by contrast) instead of the mask distance residual from optimisation. After scan blur, the thin horizontals of Ming faces fall below the binarisation threshold, the mask looks like Hei, and Hei gets a smaller residual; grayscale comparison still sees the thin strokes. The residual is still used for optimisation and quality grading. For Latin lines, levels 2 and 3 compare whole words instead: each word is rendered with the font's own spacing and kerning, scaled to the measured height and blurred like the image, and scored by SSIM + Chamfer. Hairlines of high-contrast and serif fonts break after scanning, leaving no blank columns between letters to split at, but word spaces are reliable. Latin lines do not apply the x-height filter (it depends on letter crops and OS/2 values, and fonts with identical glyphs but different values were found).

**Phase 4 implementation (2026-12-02)**: the level 1 region filter gives priority to TC / HK / TW / SC marks in the font name and only then the OS/2 code page, because fonts with wrong declarations were found (Songti TC declares only the Simplified code page). Level 2 for now compares actual renderings of a few distinctive characters instead of precomputed structural features; with many Latin fonts the first comparison takes several seconds, and phase 8 switches to precomputed features. OCR character boxes are aligned to the gaps between characters before comparison, otherwise crops cut into neighbours. Details in `docs/roadmap.md`.

### Practical limits for Chinese fonts

For Chinese the goal should not be "identify which font" but "no visible difference between rendering and original". Microsoft JhengHei, PingFang and Source Han Sans are often indistinguishable in 12 pt scans; as long as weight and face size are right, any of them will do. So Top-1 accuracy is a poor metric for Chinese; use "rate of reaching rendering similarity" instead (section 14).

## 7. Inverse rendering implementation

**10 of the 15 parameters can be measured directly; only 5 need optimisation, in two separate stages.** This way tuning one candidate font takes 100–200 ms; a 15-dimensional joint search easily falls into local optima and takes seconds.

| Parameter | Estimation | Stage |
| --- | --- | --- |
| Rotation | OCR polygon direction + robust line fit to the bottom points of the line | Measured |
| Skew | Direction histogram of vertical strokes | Measured |
| Baseline | Median bottom of non-descender characters | Measured |
| Text colour | Median of foreground pixels without edges (Lab space) | Measured |
| Background colour | Median of the ring around the selection | Measured |
| Opacity | Back-computed from foreground / background difference and stroke centre brightness | Measured |
| Blur (point spread) | Width of the edge tangent profile | Measured |
| Gamma / anti-aliasing | Render at 4× + blur above + downscale on the fly; not estimated separately | Measured |
| Vertical scale | From character height, usually 1 | Measured |
| Sub-pixel position | Quadratic surface interpolation of NCC alignment | Measured |
| Font size | Initial value from height, then optimised | Stage 1 |
| Horizontal scale | Initial 1.0 | Stage 1 |
| Character spacing | Initial 0 | Stage 1 |
| Weight | wght axis for variable fonts; otherwise choose among weights of the family | Stage 2 |
| Kerning | Use the font's kern / GPOS first; fine-tune only pairs with large residual | Stage 2 |

### Optimisation strategy

1. **Objective**: distance transform residual between the image foreground mask and the rendering (smoother than pixel L2, with gradient for small offsets).
2. **Stage 1** (3 dimensions: size, horizontal scale, spacing): coarse grid at half resolution (about 5×5×5), then refine at full resolution with Nelder-Mead or bounded BOBYQA. A three-dimensional problem needs none of SciPy's large toolbox; about 100 lines of our own save about 40 MB of installed SciPy.
3. **Stage 2** (discrete + low-dimensional): evaluate weight candidates one by one; kerning corrects only pairs whose residual exceeds a threshold.
4. **Parameter reuse**: later edits in the same line or paragraph inherit estimated parameters, stored in the project file; this is also how "do not search all fonts again each time" is implemented.

**Phase 5 implementation (2026-12-02)**: the baseline is not measured separately; every trial aligns by cross-correlation (sub-pixel), because Chinese and Latin bottoms are not on the same line. The objective is now "edge distance + (1 − overlap)"; using only the distance transform of filled masks compensated a smaller size with wider glyphs. Blur is chosen by grayscale comparison and text colour solved by least squares after fitting. Currently about 1.5–2.5 s per candidate, short of this section's 100–200 ms target; listed for phase 8. Details in `docs/roadmap.md`.

**Typewriter faces (2026-12-21)**: when a line in an image has a fixed pitch (a typewriter or fax; the interquartile range of the character steps at most 15% of their median), the candidate faces are, besides font matching's first three and the usual Song and Hei faces, the installed typewriter faces (the bundled Courier Prime, Courier New, Courier; at most 4 faces), and the inverse-rendering residual decides. Matching by outline alone seldom ranks them high (typed print is blurred and uneven), so a line redrawn whole came out in an unrelated sans-serif face; Windows has no face close to a typewriter's, hence Courier Prime (SIL OFL 1.1) is bundled.

**Colour of text in images (2026-12-22)**: the image edit box can also set a text colour, for the characters selected only (one character selected in the box changes that character, the whole line changes the line; nothing selected is the whole line). Nothing is redrawn: each pixel keeps how much ink it has (its darkness against the paper, 0–1) and only the ink's colour changes (pixel + ink × (new colour − the line's ink colour)), so the shapes, edges and grain stay. Where the characters are: one the edit left alone keeps OCR's box; those the edit drew are found in the ink of the changed area, one run of ink per character (pieces of one character joined, touching ones split where they have the least ink). Both come from the edited pixels and the record alone, so a replay gives the same result (the record's `colors`: each run's start, end and RGB, with the old line's box and character boxes). Text drawn as shapes and a moved or resized line cannot be recoloured yet.

**Right-click menus (2026-12-22)**: the UI draws its own right-click menus (`ContextMenu`); the WebView's own menu (Reload and the like) is kept only in text fields. On a page: edit the text here, the whole line or only this character (PDF; an image has edit this line), copy the line's text, correct the reading and add to the word list (scanned pages: the edit box opens at that step), add text here (PDF), copy or cut a part. In the image edit box: the selected characters (or the whole line) in black, red, blue or another colour, or back to their own; in the box also cut, copy, paste and select all; correct the reading, add to the word list. A right-click reads the selection as it is then (on macOS a right-click first selects the word under the pointer). In Copy part: copy, cut, paste where the right-click was, erase, take the lines too, put in place of another, choose again, apply, done. In the PDF edit box: black, red, blue or another colour for the text, or its own back; in the box cut, copy, paste and select all; delete the text, the whole text, apply, cancel. The menus are another way to the existing buttons and keys; they add no new kind of edit.

**Split objects can be moved and deleted (2026-12-22)**: the pictures and lines a rebuild split off (ADR 0015) are picked by a click where there is no text (`object` in `edit.select`; lines are drawn over pictures, so a line comes first, and of pictures the smallest). Drag them or nudge them with the arrow keys (1 pt, with Shift 10 pt; the steps become one edit after a pause of about half a second), Delete takes one off, Esc ends; the right-click menu has Delete too. `objects.edit` keeps the move (user space pt) in the split record's `moved` and a deletion in `removed` (`b<n>` a picture, `r<n>` a line), replacing that record, so Undo takes one step back. The objects are still cut from the current pixels; a move only changes where they are drawn. A project with a moved or deleted object is written as `format_version: 9`: versions up to 0.1.56 do not know these fields and would draw the object where it was, so they refuse it. `objects.list` lists a page's objects where they stand now.

### Future option: differentiable rendering

A differentiable renderer based on glyph SDFs (signed distance fields) would allow gradient descent on all continuous parameters. Its accuracy ceiling is higher, but it needs large dependencies such as PyTorch, and SDF rendering does not fully match FreeType hinting. Evaluate as research after 1.0.

## 8. GUI wireframe

**Editing happens in place on the document, not in the right panel.** After the user clicks a number, a selection box marks the original text, an inline edit box sits right below it, and the preview is overlaid on the page as the user types.

&#91;embedded content: main window wireframe · simple mode, editing an amount field\]

- **Five areas** as required: toolbar on top, thumbnails left, canvas centre, properties right, status bar bottom. The simple mode toolbar has only 8 buttons.
- **Confirmation**: Enter commits, Esc cancels; everything before commit is only preview and not part of the edit history.
- **Overflowing the original box**: a yellow notice below the edit box offers three options (smaller size, compressed width, extend left) for the user to choose.
- **Showing confidence**: simple mode uses only three words, "high / medium / low"; at "low" the candidate fonts expand automatically for the user to click.
- **Batch replace** lists page number, context and thumbnail of each occurrence in a dialog, all checked by default and individually deselectable.

## 9. Core data structures

**All coordinates are PDF user space (pt, origin bottom-left); image coordinates are used only inside the imaging subsystem.** This rule avoids conversion errors from zoom, rotated pages and Retina scale, the most common source of bugs in this kind of software. All structures are immutable (frozen); an edit replaces an old object with a new one, so Undo only needs to keep references.

```python
from dataclasses import dataclass, field
from enum import Enum
from typing import Literal

class RegionKind(Enum):
    NATIVE_TEXT = "native_text"        # usable text objects
    BROKEN_TEXT = "broken_text"        # text objects without ToUnicode
    VECTOR_OUTLINE = "vector_outline"  # outlined paths or Type 3
    RASTER = "raster"                  # text in scans or images

@dataclass(frozen=True)
class Quad:                     # quadrilateral in any direction (rotation, vertical)
    pts: tuple[tuple[float, float], ...]  # 4 points, user space pt

@dataclass(frozen=True)
class FontRef:
    source: Literal["embedded", "system", "bundled", "doc_glyph_bank"]
    postscript_name: str
    file_hash: str | None       # SHA-256 of system or bundled font
    collection_index: int = 0   # face index in TTC/OTC
    variation: tuple[tuple[str, float], ...] = ()  # e.g. (("wght", 550.0),)
    pdf_resource: str | None = None  # resource name in the PDF, e.g. /F1

@dataclass(frozen=True)
class TextStyle:
    font: FontRef
    size_pt: float
    fill: tuple[str, tuple[float, ...]]  # (colour space name, components); keeps CMYK/Separation
    char_spacing: float = 0.0   # Tc
    word_spacing: float = 0.0   # Tw
    h_scale: float = 1.0        # Tz/100
    rise: float = 0.0           # Ts
    matrix: tuple[float, ...] = (1, 0, 0, 1, 0, 0)
    vertical: bool = False
    language: Literal["zh-Hant", "zh-Hans", "en", "und"] = "und"

@dataclass(frozen=True)
class Glyph:
    char: str                   # normalised (NFC) character
    glyph_id: int | None
    quad: Quad
    confidence: float = 1.0     # 1.0 for native text

@dataclass(frozen=True)
class TextRun:                  # consecutive characters of one style
    id: str
    page: int
    region_kind: RegionKind
    glyphs: tuple[Glyph, ...]
    style: TextStyle
    baseline: tuple[tuple[float, float], tuple[float, float]]
    content_ref: tuple[int, int] | None = None  # operator position in the content stream

@dataclass(frozen=True)
class OcrResult:
    text: str
    quad: Quad
    glyphs: tuple[Glyph, ...]
    confidence: float
    language: str
    orientation: Literal[0, 90, 180, 270]
    reading_order: int

@dataclass(frozen=True)
class FontCandidate:
    font: FontRef
    score: float
    margin_to_next: float       # gap to the next candidate, used as confidence
    render_params: "RenderParams"

@dataclass(frozen=True)
class RenderParams:
    size_pt: float
    h_scale: float
    char_spacing: float
    rotation_deg: float
    skew_deg: float
    color_rgba: tuple[float, float, float, float]
    blur_sigma_px: float
    variation: tuple[tuple[str, float], ...] = ()

class LayoutMode(Enum):
    PRESERVE_SIZE = "preserve_size"
    FIT_BOX = "fit_box"
    ALIGN_LEFT = "align_left"
    ALIGN_RIGHT = "align_right"
    ALIGN_CENTER = "align_center"
    ALIGN_DECIMAL = "align_decimal"
    EXPAND = "expand"
    WRAP = "wrap"

@dataclass(frozen=True)
class EditOp:                   # one user edit = one record
    id: str
    timestamp: str              # ISO 8601
    page: int
    target_run: str
    char_range: tuple[int, int]
    old_text: str
    new_text: str
    style: TextStyle
    layout: LayoutMode
    engine: Literal["pdf_text", "pdf_vector", "raster"]
    mask: Quad | None = None    # area image repair may touch
    enabled: bool = True        # disable edits individually

@dataclass
class Project:
    format_version: int
    source_path: str            # relative to the project file: a shared project names no folder of the maker's machine
    source_sha256: str          # verifies the original is unchanged on open
    edits: list[EditOp] = field(default_factory=list)
    signature_warning_acknowledged: bool = False
```

**Project file format**: a ZIP container (own extension) with `manifest.json`, `edits.jsonl` (one EditOp per line, easy to diff), `cache/` (OCR and font matching results, deletable and rebuildable) and an optional copy of the original. SQLite is not used for project files, only for the local font index.

## 10. API interface design

**The core engine exposes only one `EditSession` facade to the GUI; each engine is defined with `typing.Protocol` so it can be replaced and tested on its own.** Long operations always return a `Job` (cancellable, reports progress) running in a background process, so the GUI main thread is never blocked.

**Phase 1 implementation (2026-12-02)**: the method catalogue is in `core/src/reglyph_core/rpc/protocol.py`; each method declares Pydantic parameter and result models and its execution mode (`inline` on the dispatch thread, `thread` in the request thread pool, `tile` into the render queue). `Job` is implemented with JSON-RPC itself: long requests send `rpc.progress` notifications before finishing, the front end cancels with `rpc.cancel`, and a cancelled request returns error code `CANCELLED`. TypeScript types are generated by `python -m reglyph_core.rpc.schema` into `ui/src/rpc/protocol.gen.ts`, and `tools/check.sh` checks that they match. The core imports no UI module and can run tests and command-line batches without a GUI.

```python
from typing import Protocol, Iterable
import numpy as np

class Job[T](Protocol):
    def result(self, timeout: float | None = None) -> T: ...
    def cancel(self) -> None: ...
    def on_progress(self, cb: "Callable[[float], None]") -> None: ...

class DocumentBackend(Protocol):          # PDFium+qpdf implementation; images have their own
    def page_count(self) -> int: ...
    def page_size(self, page: int) -> tuple[float, float]: ...
    def render_tile(self, page: int, rect: tuple[float, float, float, float],
                    scale: float) -> np.ndarray: ...
    def classify_regions(self, page: int) -> list["Region"]: ...
    def text_runs(self, page: int) -> list[TextRun]: ...
    def hit_test(self, page: int, x: float, y: float,
                 mode: "SelectionMode") -> TextRun | None: ...
    def signature_info(self) -> list["SignatureInfo"]: ...

class OcrEngine(Protocol):
    name: str
    def recognize(self, image: np.ndarray,
                  langs: Iterable[str]) -> list[OcrResult]: ...

class FontIndex(Protocol):
    def rebuild(self, dirs: Iterable[str]) -> Job[int]: ...  # incremental; unchanged fonts skipped by file hash
    def covering(self, text: str, lang: str) -> list[FontRef]: ...
    def by_postscript_name(self, name: str) -> FontRef | None: ...
    def embedding_allowed(self, font: FontRef) -> bool: ...

class TextRenderer(Protocol):            # the only text rendering entry, shared by preview and export
    def shape(self, text: str, style: TextStyle) -> "ShapedText": ...
    def rasterize(self, shaped: "ShapedText", params: RenderParams,
                  supersample: int = 4) -> np.ndarray: ...

class FontMatcher(Protocol):
    def match(self, crop: np.ndarray, ocr: OcrResult,
              hint: FontRef | None, top_k: int = 5) -> Job[list[FontCandidate]]: ...

class InverseRenderer(Protocol):
    def fit(self, crop: np.ndarray, ocr: OcrResult, font: FontRef,
            init: RenderParams | None) -> RenderParams: ...

class Inpainter(Protocol):
    def restore(self, image: np.ndarray, mask: np.ndarray,
                protect: np.ndarray) -> np.ndarray: ...  # protect = table lines, neighbouring text

class LayoutEngine(Protocol):
    def fit(self, new_text: str, run: TextRun, mode: LayoutMode) -> "LayoutResult": ...
    # LayoutResult has overflow: bool and suggestions; never covers neighbours

class EditSession(Protocol):             # the only entry the GUI uses
    def open(self, path: str) -> Job["DocumentInfo"]: ...
    def select(self, page: int, x: float, y: float, mode: "SelectionMode") -> Job["Selection"]: ...
    def preview(self, sel: "Selection", new_text: str,
                overrides: dict | None = None) -> Job["PreviewImage"]: ...
    def commit(self, sel: "Selection", new_text: str, layout: LayoutMode) -> EditOp: ...
    def undo(self) -> None: ...
    def redo(self) -> None: ...
    def set_enabled(self, edit_id: str, enabled: bool) -> None: ...
    def find(self, query: str, regex: bool = False,
             scope: "Scope" = ...) -> Job[list["Match"]]: ...
    def replace_all(self, matches: list["Match"], new_text: str) -> list[EditOp]: ...
    def save_project(self, path: str) -> None: ...
    def export(self, path: str, fmt: "ExportFormat",
               incremental: bool = False) -> Job["ExportReport"]: ...
```

- **Transport**: each `EditSession` method maps to one JSON-RPC 2.0 method sent over the Tauri sidecar's stdin / stdout; `Job` progress and results are pushed to the front end as notifications. Page tiles do not go through RPC; the core writes them to the cache and they are loaded over `tile://`.
- **Type synchronisation**: the dataclasses of section 9 export JSON Schema through Pydantic, from which TypeScript types are generated, so front and back end do not each write their own.
- **Preview latency budget**: `preview` is called on every keystroke and the previous preview Job is cancelled automatically; target < 50 ms for native PDF and < 150 ms in image mode (font and parameters are settled at selection). The RPC round trip itself is about 1–2 ms and not a bottleneck.
- **Export report** `ExportReport` lists places that used substitute fonts, edits overflowing their box and invalidated signatures, for the user to confirm after export.
- **Search normalisation**: before matching, `find` normalises compatibility characters (such as U+00A0 → space, U+2011 and U+00AD → hyphen, full-width and half-width digits), for matching only, without changing stored or written text. ToUnicode often maps one glyph to such code points (Spike A finding 3).
- **Command-line interface**: the same core runs without UI (`reglyph edit in.pdf --find ... --replace ...`), handy for testing and a common request in open-source communities.
- **Phase 7 implementation (2026-12-02)**: `find` normalises with a one-to-one character mapping, so match positions are positions in the original; `replace_all` checks everything first (batch preview) and replaces only what passes, as one undo step. The CLI is `reglyph find / edit / info`, provided after packaging by the sidecar executable with subcommands.
- **Phase 8 implementation (2026-12-02)**: optimised after measuring with `tools/bench.py`, without GPU or Rust: inverse rendering about 0.26 s per candidate (close to the 100–200 ms target of section 7; was 1.5–2.7 s); with FreeType rendering, font matching takes 0.2–0.7 s per line without precomputed structural features; text tiles are encoded losslessly as grayscale PNG, about three times faster. Performance baselines are stored per machine and a regression over 15% raises an alarm (section 14). Details in `docs/roadmap.md`.
- **Phase 9 implementation (2026-12-02)**: auto-update follows point 5 of section 15, but **automatic checking is off by default** and turned on by the user in the menu (the product must work fully offline); only builds given the public key by the release script can update, with `requireSignedVersion` enabled against downgrades. The Windows installer registers only `.reglyph`, not PDF or images (Tauri's NSIS makes registered extensions the default program). The license review of the section 15 pipeline became `tools/license_audit.py` (which also produces the SBOM) and is part of the local checks. The DMG is now made with `hdiutil`. Details in `docs/roadmap.md` and `docs/packaging.md`.
- **Phase 10 implementation (2026-12-02)**: the metrics of section 14 are measured on synthetic data sets; the development set passes everything, and two items of the validation set are at the threshold (Traditional Chinese 300 dpi error rate 2.08%, Latin font Top-5 86.7%). Adjustments from the data: OCR additionally recognises large lines at half size (fixing missed centred 「、」 of Taiwanese fonts) but never adopts a result that reads a character into the other writing system; line boxes are tightened to the ink; inverse rendering measures slanted lines along the baseline and estimates the start from line width; level 2 font matching takes 5 Latin characters. The Traditional / Simplified consistency check was extended: when the document's writing system is undetermined and one line mixes characters exclusive to each, the minority side is flagged. Fuzz testing fixed an infinite loop in the content stream parser. Results in `docs/quality-report.md`.
- **Fixes after phase 10 (2026-12-02)**: the two unmet validation items were addressed. OCR uses the model's own evidence to restore 「、。，」 dropped by greedy decoding (a spacing in the line wider than the character spacing by a full cell, with a high enough punctuation probability there; results at both sizes count), and turns a 「·」 that was almost read as 「。」 back into 「。」; restored punctuation is flagged low confidence with the original reading recorded. Font matching and inverse rendering measurements no longer count punctuation in height and baseline (「、：」 are centred in Taiwanese fonts). Latin font matching now works by word (see level 4 note in section 6), about 0.6–1.1 s per line, some 40% slower than per character. All three data sets (including a new validation set generated afterwards) pass; see `docs/quality-report.md`.
- **Image edit evaluation and fixes (2026-12-03)**: the data set adds to every scan sample the ideal result of "change one number or word", and read-back rate, pixels outside the edited line and similarity are evaluated through the app's RPC flow (OCR, font matching, edit, save as). Fixes: image documents were OCRed at about 3× upscaling (MuPDF does not list embedded images for image documents), now at original resolution; adjacent table columns are split at column gaps and widely spaced words stay whole; image edits touch only changed characters and put them back one by one, new characters blended with multiply plus the original grain, textured backgrounds repaired by copying, text under stamps refused (ADR 0002). Native PDF: WinAnsi TrueType fonts exported by Word without ToUnicode are resolved from the encoding, and characters with zero width in the subset get their actual width written. See `docs/quality-report.md`.
- **OCR reads text under stamps (2026-12-03)**: red or blue stamps (large coloured shapes with an outer ring or frame) become transparent in the image OCR reads, according to their colour channel, corrected to paper colour, so numbers under a stamp are read correctly and text inside the stamp is no longer merged into the line (`core/src/reglyph_core/ocr/seals.py`). Only OCR input is affected; document and saved file are unchanged; text under stamps still cannot be edited (ADR 0002). The OCR cache version was raised to 6.

## 11. Repository directory structure

**A single monorepo with three subprojects, the Python core, React front end and Tauri shell; the core must not import any UI module.** Released under AGPL-3.0, with `LICENSE` and the DCO explanation at the root (no CLA, see section 18).

```
ReGlyph/
├── LICENSE                     # full AGPL-3.0 text
├── CONTRIBUTING.md             # including the DCO
├── THIRD_PARTY_LICENSES/       # assembled at build time
├── core/                       # Python core (managed by uv)
│   ├── pyproject.toml
│   └── src/reglyph_core/
│       ├── model/              # section 9 data structures (Pydantic)
│       ├── document/
│       │   ├── pdf/            # mupdf_backend.py, content_stream.py, font_embed.py, signature.py
│       │   ├── image/          # loaders (ImageIO/WIC bridge), exporters
│       │   └── classify.py
│       ├── ocr/                # base.py, ppocr_onnx.py, apple_vision.py
│       ├── fonts/              # index/, match/, glyph_bank.py, locale.py
│       ├── render/             # FreeType + HarfBuzz renderer
│       ├── inverse/
│       ├── inpaint/
│       ├── layout/
│       ├── text/               # Unicode normalisation, full/half width, OpenCC
│       ├── session/            # EditSession, Undo/Redo, project files
│       ├── workers/            # process pools, Job, caches
│       ├── rpc/                # JSON-RPC server, schema export
│       └── cli.py              # command-line interface
├── ui/                         # React + TypeScript front end (pnpm)
│   ├── src/
│   │   ├── canvas/             # page tile view, selection, inline edit box
│   │   ├── panels/             # thumbnails, properties, history, find/replace
│   │   ├── rpc/                # generated types and client
│   │   └── i18n/               # zh-TW.json, zh-CN.json, en-US.json
│   └── tests/                  # front-end unit tests
├── src-tauri/                  # Tauri 2 shell (Rust)
│   ├── tauri.conf.json         # sidecar, permissions, installer settings
│   └── src/                    # sidecar management, tile:// protocol, future Rust hot spots
├── models/                     # model list (URL, SHA-256, license)
├── fonts/                      # list of distributable OFL fonts
├── tools/
│   ├── convert_models.py       # paddle → onnx
│   ├── gen_testset/            # synthetic test document generator
│   └── license_audit.py        # checks dependency licenses against AGPL
├── tests/
│   ├── unit/  integration/  golden/  bench/
│   └── e2e/                    # end-to-end and screenshot tests driving Tauri
├── packaging/                  # py2bin build scripts, macOS entitlements
├── docs/                       # ADRs, developer guide, RPC docs
└── tools/check.sh              # local checks replacing cloud CI (ADR 0001)
```

## 12. MVP scope

**The MVP centres on native PDF; images and scans get only "single line, plain background" edits.** Native PDF is the most common user need and the part that can leave "no visible trace" in the first version; completing image mode would roughly double the time to MVP.

### In the MVP

- macOS (Apple Silicon, Intel) and Windows 10/11 x64
- Open PDF, PNG, JPEG, TIFF, WebP; export PDF, PNG, JPEG
- Native PDF: click / double-click editing, character / word / line selection, Chinese, English and digits, original embedded font first, local font fills missing subset glyphs
- Number editing mode: thousands separators, decimals, currency symbols, percent, negatives, right and decimal alignment
- Traditional / Simplified Chinese and English OCR (PP-OCRv5, CPU) for scanned regions and PDFs without ToUnicode
- Images / scans: single-line text, plain or gradient backgrounds, in-document glyph library, top 5 candidate fonts, stage 1 inverse rendering
- Layout modes: keep size, fit box, align left / right / centre; warn on overflow
- Find and replace on one page and the whole document (native text only), with batch preview
- Multi-level Undo / Redo, edit history, per-item disable, project files, save as by default
- Digital signature detection and warning
- Complete Simple Mode; Advanced Mode offers only font, size, colour, spacing, candidate fonts and confidence
- Traditional Chinese, Simplified Chinese and English UI (can be changed in the app; follows the system by default), light and dark, high DPI

### Version 2 and later

- Vertical Chinese in images and scans and paragraph reflow in scans (reading, editing and reflow within one paragraph are implemented; see [ADR 0022](adr/0022-vertical-text-and-reflow-in-scans.md))
- Table cell mode (design in [ADR 0023](adr/0023-table-cells.md): cells are found by their rules, without a model. In PDFs and scans, text that is edited does not go over the lines of its cell; filling in tables and editing whole cells are still to do)
- Complex (photo) background repair (design in [ADR 0024](adr/0024-photo-backgrounds.md): classic methods, no AI model. Refusing what cannot be repaired and leaving security printing alone is implemented; making text on photos editable is still to do); paper texture was handled in phase 10 with repair by copying and PatchMatch (ADR 0002, 0003)
- Stage 2 inverse rendering, feature-embedding font recognition
- Editing outlined vector text and Type 3 fonts
- GPU acceleration (Core ML, DirectML, CUDA)
- Native Windows ARM64, HEIC, advanced TIFF / WebP export options
- (Regular expression search, the before / after comparison view and Traditional / Simplified conversion are implemented, see below)

**Before / after comparison view (implemented 2026-12-23)**: each page is drawn twice side by side, as opened on the left and as edited on the right, in one scrolling area, so nothing has to be kept in step; the right one is the ordinary page and can be edited as usual. Tile revision 0 always means the page as opened: for an edited page, `page.render_tile` with `rev = 0` draws from the original file (not the working copy), with the shell and the cache keys unchanged; other old revisions still give `STALE`. If the original file was replaced, moved or changed after it was opened, it is refused (`SOURCE_CHANGED`) rather than showing something else as the original. The places that differ come from comparing the two renderings (`page.differences`, `session/verify.changed_areas`, sharing its rendering and threshold with the check after Save As), whatever kind of edit made them: edited text, pasted parts, moved objects, rebuilt pages. Differences within 12 pt across and 2 pt down are one place, and so are those that overlap along one line of text (the page's own lines, or the edited lines of its images), as the parts of a large character stand further apart than small lines do; coordinates are PDF user space. The comparison runs in the render processes; the UI asks page by page, the page on screen first.

**Traditional / Simplified conversion (implemented 2026-12-23)**: only when the user asks for it on the Find panel's own tab, in the direction and with or without the vocabulary they choose (`tw2s`, `tw2sp`, `s2tw`, `s2twp`). `text/conversion.py` applies OpenCC's rules itself (cut at the dictionary's words, then the longest entry at each step); `tools/gen_script_tables` turns the dictionaries into `conversion.txt.gz` (about 0.5 MB) at build time, so no native library ships and nothing is opened by path, which works under a Chinese Windows user name. Tests compare it with OpenCC; the only difference is `TSCharactersExt`, left out because hardly any font has its Simplified forms. The vocabulary has exceptions (`_KEPT`, `_ADDED`): everyday words that OpenCC changes by their meaning in computing (项目, 代码, 审核, 社区; 行程, 執行) keep the word and change only the characters, while compounds that can only be computing's (源代码, 应用程序, 项目经理) still change. `edit.replace_all` and `raster.replace_all` report `rpc.progress` and can be cancelled until something has changed. `convert` in `edit.find` and `ocr.find` lists the smallest ranges that change with their new text, which then go through `edit.replace_all` and `raster.replace_all` (`texts`, one per place): checked first, applied together, one undo step. Doubtful readings in images (`low_confidence`, `cross_script`) are not converted. Fitted one by one, the lines of a page came out in different weights, so lines printed alike (`raster_edit.printed_alike`) share the face most of their characters were fitted with, if it has the new ones, else one of its class (Kai for Kai), made for Simplified where the text becomes Simplified. Lines whose characters look like Kai one by one are Kai, as a whole line of it is often fitted best with the Song tried beside. A shared face that only looks like the print when blurred gives way to the next (`BLUR_TOL`). A line whose fitted size is far from the others' keeps its first size; one that no face comes near (a company name stamped in a hand of its own) is not converted (`failed`). No glyphs are borrowed from other lines: a character of the other script that seems to be on the page is mostly a misreading. When Han replace Han, the marks and numbers between them are not redrawn, and each new character is centred on the old one. Lines of Japanese (with kana) are left out. Each line is read back after the edit, by itself and, when that is not enough, with its surroundings: every changed part must read as the new text and at least 0.8 of the line as expected (`_unread`; punctuation OCR often loses does not count, except inside numbers, and a character misread elsewhere is no fault of the edit). A character read in its other form (貨 as 货) is told apart by its shape (`_drawn_as`).

**Characters the reading missed (implemented 2026-12-26)**: in a horizontal line of a scan, a character that recognition missed is no longer erased or drawn over. `render/unread.py` finds the ink that belongs to no character read and keeps it in the record as `unread`; an edit cuts the line there, edits the stretches that change, and moves the others as pixels. A character typed back is not put in twice; where its place cannot be told the status is `unread` and the user is asked to correct the reading first. A line read whole records nothing and comes out pixel for pixel as before. See ADR 0002.

**Phase 6 implementation (2026-12-02)**: image and scan edits are done at the image's original resolution; PDF image objects are rewritten in place with the original bytes kept for restoring; backgrounds are repaired with a plane model protecting table lines, textured backgrounds explicitly refused; characters already present in the same line come from the original image (in-document glyph library). Details in `docs/roadmap.md`.

## 13. Development time and difficulty estimate

**Estimated for a team of 4: MVP about 20 person-months, about 5–6 months; release 1.0 about 44 person-months, about 12–14 months (including about 10% buffer).** Switching to PyMuPDF reduced phase 2 from 7 to 4.5 person-months. Assumed team: 1 PDF / font engineer, 1 computer vision engineer, 1 front-end (React + Tauri) engineer, 1 test and DevOps. Open-source community contributions are not counted.

Two adjustments to the schedule in the requirements: Undo / Redo and project files must be built with the command pattern already in phase 2, since adding them later means rewriting the editing layer; installers, signing and notarization should be in CI from phase 1, not only in phase 9.

| Phase | Content | Person-months | Difficulty | Main risk | MVP |
| --- | --- | --- | --- | --- | --- |
| 1 | Tauri shell, Python sidecar, JSON-RPC, page tile rendering, packaging and signing | 3 | Medium | Smooth scrolling of large PDFs, sidecar signing | Yes |
| 2 | Native PDF text and number editing (PyMuPDF), Undo/Redo, project files | 4.5 | High | Content stream edge cases, font subsets | Yes |
| 3 | Traditional / Simplified Chinese and English OCR (ONNX) | 2 | Medium | Accuracy at low resolution | Yes |
| 4 | Font index and automatic matching | 4 | High | Chinese candidates hard to tell apart | Yes (simplified) |
| 5 | Inverse rendering, layout modes | 3 | High | Parameters not converging | Stage 1 |
| 6 | Image text editing, background repair | 4 | High | Artefacts on textured backgrounds | Plain backgrounds |
| 7 | Find and replace, batch preview, command line | 1.5 | Low | — | Yes |
| — | Version 2 features: vertical, tables, vector text, complex backgrounds | 10 | High | Not enough test data | No |
| 8 | Performance, GPU, Rust hot spots | 3 | Medium | Execution provider compatibility per platform | No |
| 9 | Installer polish, auto-update | 1.5 | Medium | macOS notarization, antivirus false positives | Basic |
| 10 | Test data sets, license review, release | 4 | Medium | Font licensing | Partly |
| — | Buffer | 3–4 | — | — | — |

## 14. Test plan

**Test data is mainly synthesised by program: every document carries known font, size, position and text, so accuracy can be computed automatically.** Real scans are used only for a little end-to-end acceptance and must be self-made or licensed.

### Synthetic data generator (`tools/gen_testset`)

1. Produce PDFs with ReportLab (BSD) or our own renderer, covering: mixed Traditional / Simplified / English, font subsets, missing ToUnicode, vector outlines, rotation, vertical text, tables, full / half width, variable fonts, CMYK, signed.
2. Rasterise the same PDFs at 72–600 dpi and add blur, noise, skew, 0.5–2 degree rotation and JPEG quality 50–95 to simulate scanning and rephotographing.
3. Each sample outputs a JSON annotation: text, font, size, colour, quadrilateral of each character.
4. Fonts are mainly OFL / Apache; system fonts are generated only on the CI runner of the matching platform, and results are not committed.
5. A dedicated set of characters used in Taiwanese official, household and land administration documents (謄、戶、籍、繳、釐 and so on). In Spike C, 44% of server recognition errors came from the single character 「謄」. Comparisons count full / half width punctuation and Latin case differences separately so they do not hide real wrong characters.

### Metrics and acceptance thresholds

The thresholds below are initial targets, recalibrated with measured data at the end of phase 4.

| Metric | Computation | MVP threshold |
| --- | --- | --- |
| OCR character error rate CER (300 dpi) | Edit distance ÷ characters | Trad. ≤ 2%, Simp. ≤ 2%, Latin and digits ≤ 1% |
| OCR character error rate (150 dpi) | Same | ≤ 6% |
| Latin font Top-1 / Top-5 | Synthetic samples; near-identical font groups count as one | ≥ 70% / ≥ 92% |
| Chinese rendering similarity pass rate | Share of samples whose best candidate has SSIM ≥ 0.9 | ≥ 85% |
| Bounding box accuracy | IoU against annotation | Mean ≥ 0.9 |
| Layout preservation | Pixel difference of unmodified areas before and after export | 0 pixels changed |
| Native PDF object preservation | Byte comparison of bookmarks, links, image streams | 100% |
| Preview latency (P95) | Keystroke to screen update | Native < 80 ms, image < 200 ms |
| Click to editable (P95) | Click to edit box shown | Native < 150 ms, image < 1.5 s |
| Memory | Resident after opening a 300-page document | < 1.5 GB |
| Scroll smoothness (300 pages) | Frame time at reading and browsing speed; share of blank-page frames | p95 ≤ 20 ms; blank 0% |
| Sharpening after page jump (P95) | Jump to any page until sharp tiles show | < 300 ms |
| OCR Traditional / Simplified swaps | Characters swapped to the other writing system and not stopped by the consistency check | 0 |
| Cross-platform rendering consistency | Pixel difference of the same edit exported on macOS and Windows | Text rendering bit-identical; image repair areas ≤ 1 grey level per pixel |

### Test levels

- **Unit tests** (pytest): content stream parsing and rewriting, number formats, Unicode normalisation, font index. Core coverage ≥ 80%.
- **Integration tests**: "open → select → edit → export → reopen → extract text", verifying the new text is searchable and the old text gone.
- **Golden image tests**: compare export results with expected images. Because the renderer is the bundled FreeType, bit-identical results across platforms are required, not a tolerance.
- **Visual regression tests** (WebdriverIO or Playwright driving Tauri): screenshots of main screens at 1× and 2×, light and dark, small differences allowed.
- **Fuzz tests**: damaged and unusual PDF samples must not crash the parser or loop forever.
- **Performance baselines**: record the latencies and memory above on every merge; a regression over 15% raises an alarm.

## 15. Installers and cross-platform CI/CD

**Tauri's bundler handles installers and signing; on macOS the Python core is first assembled into a sidecar with py2bin and put inside (ADR 0006; Windows: ADR 0005). macOS builds separate arm64 and x86\_64 installers rather than universal2.** onedir starts fast, does not unpack into a temporary directory and triggers fewer antivirus false positives. Every executable and dynamic library in the sidecar must be signed first or macOS notarization fails; this is the step this architecture most easily gets stuck on and should be solved in phase 1.

| Build target | GitHub Actions runner | Installer | Signing |
| --- | --- | --- | --- |
| macOS arm64 | macos-14 or later (Apple Silicon) | DMG | Developer ID (including all binaries in the sidecar) + notarytool notarization |
| macOS x86\_64 | Intel runner (availability to confirm) | DMG | Same |
| Windows ARM64 | Version 2 | — | — |
| Windows x64 (ADR 0005) | Built on macOS, smoke test on windows-latest | Portable folder (core assembled with py2bin, shell compiled with cargo-xwin); no PyInstaller, no installer | None yet |
| Linux (open-source bonus) | ubuntu-latest | AppImage, deb | Evaluate in version 2 |

GitHub's Intel macOS runners are being phased out; if unavailable, build with Rosetta on Apple Silicon or host an Intel Mac runner.

### Pipeline

Cloud CI is currently replaced by local checks (ADR 0001, specification in `docs/ci-spec.md`); steps 1–2 below run on the developer's computer instead, and step 3 is decided before release.

1. **Every push**: Python (ruff, mypy, pytest) and front end (eslint, tsc, vitest) on a three-platform matrix; check that the RPC schema matches the generated TypeScript types.
2. **Every merge to main**: integration tests, golden image tests, performance baselines, `license_audit.py` (fails on a license incompatible with AGPL-3.0), end-to-end screenshot tests, unsigned test installers.
3. **Release tags**: py2bin assembles the sidecar → sign the sidecar → `tauri build` → sign and notarize → install smoke test on a clean virtual machine (open, edit, export a sample) → generate SBOM (CycloneDX) and third-party license list → publish to GitHub Releases with the corresponding source archive (required by AGPL).
4. **Models and fonts**: model conversion runs in a separate environment (`tools/convert_models/`) with every dependency locked (including onnx-graphsurgeon, sympy) and `POLYGRAPHY_AUTOINSTALL_DEPS=0`; otherwise paddle2onnx and Polygraphy install missing packages from the network with pip at run time (Spike C). OCR models are included in the installer by default (about 89 MB) to meet the offline requirement; the Noto CJK font pack is an optional download or offline extension. All downloads are verified by SHA-256.
5. **Auto-update**: Tauri's updater plugin (update packages are signature-verified); the update check sends only the version number and can be turned off.

### Estimated installer size

Tauri shell and front end about 10–15 MB (system WebView; Windows 10/11 includes WebView2), Python runtime about 15 MB, PyMuPDF about 20–30 MB (compressed; PyMuPDF 2.x always brings in onnxruntime, shared with OCR, and both versions must be locked together), OpenCV headless about 40–60 MB, ONNX Runtime about 20–60 MB, OCR models about 89 MB (mobile detection + server recognition; fp16 might bring it to about 45 MB, accuracy not yet verified). Compressed installer about 150–250 MB. Further slimming: no SciPy, headless OpenCV, and download the larger OCR model on first use (keeping an offline installer).

**Phase 1 measurement (macOS arm64, no OCR yet)**: sidecar 77 MB (37 MB compressed), of which PyMuPDF 47 MB and Python runtime 17 MB; ReGlyph.app 118 MB in total. The PyMuPDF wheel includes a `layout` analysis model of about 49 MB that the product does not use and excludes at packaging. Details in `docs/packaging.md`.

## 16. Open-source release and third-party license risks

**All recommended components can be combined into an AGPL-3.0 project; only three things need attention: choose FreeType's GPL license option, add no GPL-2.0-only components, and do not publish on the Mac App Store.** The following is an engineering reading of licenses, not legal advice; a lawyer familiar with open-source licensing should review before formal release.

### Compatibility with AGPL-3.0

| License | May be combined into AGPL-3.0 | Components here |
| --- | --- | --- |
| AGPL-3.0 | Yes | PyMuPDF (MuPDF) |
| GPL-3.0 (including "or later") | Yes; section 13 of GPLv3 allows combining with AGPLv3 | FreeType (choosing the GPL-2.0-or-later option allows upgrading to GPLv3) |
| GPL-2.0 only | No | Avoid; `license_audit.py` should block it |
| LGPL-2.1+ / 3.0 | Yes | libheif etc. (if used later) |
| MPL-2.0 | Yes | pikepdf |
| Apache-2.0 | Yes (compatible with the GPLv3 family, not GPLv2) | PaddleOCR, OpenCV, OpenCC, Tauri (dual licensed) |
| MIT / BSD | Yes | React, fontTools, ONNX Runtime, NumPy, HarfBuzz |
| SIL OFL 1.1 | May be bundled; the font keeps its own OFL | Source Han / Noto CJK, Inter, Liberation |
| GPL + exception | Yes | (none at present; the PyInstaller bootloader is no longer shipped since ADR 0006) |

### Font licensing

- **System fonts must not be bundled**: Microsoft JhengHei, PMingLiU, PingFang, Helvetica, Calibri, Aptos and the like are licensed with the operating system; only the copies installed on the user's computer may be read. The requirements state this, correctly.
- **The DIN family is usually commercial** and not part of the system; usable only if the user installed it.
- **Embedding permission**: check OS/2 fsType before exporting PDF. "Restricted license" fonts are not embedded; use the closest embeddable font and say so in the export report.
- The license of **Apple fonts such as PingFang** limits use to Apple platforms; whether embedding them in a PDF opened on Windows is compliant needs legal confirmation.
- **Fonts already embedded in a PDF** are reused only within the same document, never extracted into the local font library or used in other documents.

### Other release risks

- **Future commercial options depend on a CLA**: if the project requires a CLA from day one (or DCO plus copyright assignment), a commercial license can still be offered later; a closed-source edition would still need a MuPDF license bought from Artifex. Without a CLA the project stays AGPL forever. (Decided 2026-12-02: DCO, no CLA, see section 18.)
- **AGPL obligations**: releasing installers requires providing the complete source of that version (including build scripts). Desktop software does not involve the AGPL "network service" clause, but an online version later would also have to publish its source.
- **Mac App Store**: App Store terms are known to conflict with GPL / AGPL; release only as DMG and GitHub Releases.
- **HEVC patents**: bundling an HEIC decoder creates patent issues; the system decoders leave it to the OS vendor.
- **Model weights**: every bundled OCR / repair model must be recorded in the `models/` list with source, license and training data terms. PP-OCR models are Apache-2.0; the training data terms of the LaMa weights still need confirmation.
- **Risk of document forgery misuse**: once open source anyone can remove built-in protections, so code-level restrictions are not binding. Still recommended: write an edit record into exports by default (PDF XMP metadata; optional C2PA for images) and state the project's purpose in the README and user guide, which also helps review by code hosting platforms and signing services.

## 17. Features and limits that cannot currently be done reliably

**"As easy as editing Word" is achievable in operation, but it cannot be guaranteed that every document's result shows no trace.** The product must say honestly when it cannot do well (confidence, export report) instead of producing a result that looks successful but is flawed.

- **Exact identification of Chinese fonts**: with fewer than 5 characters, or scans below 200 dpi, fonts within the same sans or serif class cannot be told apart.
- **Perfect matching when the original font is absent**: substitutes are usually acceptable for digits and English, but Chinese face size and stroke style often differ visibly.
- **Complex backgrounds**: text on photographs, security patterns, halftone print or watermarks usually shows traces after repair.
- **Low resolution and heavy recompression**: below 150 dpi or JPEG quality 60, the compression noise of new text does not match its surroundings.
- **Handwriting and signatures**: out of scope.
- **Digital signatures**: any change invalidates the signature for the new version; that is what signatures are designed for and cannot and should not be circumvented.
- **Paragraph reflow**: PDF has no paragraph structure; reflow across lines, columns or justified paragraphs can only be heuristic and fails on complex layouts.
- **Encrypted and permission-restricted PDFs**: cannot be opened without the open password; "no modification" permissions should be respected by default; no cracking is offered.
- **XFA dynamic forms**: neither PDFium nor qpdf fully supports them; only the static layer can be shown.
- **Vertical Chinese punctuation and horizontal digits in vertical lines**: doable but full of edge cases; not promised in version 1.
- **Chinese quality of Windows built-in OCR**: depends on the installed language packs; cannot be the main engine.
- **Identical GPU results across platforms**: floating point differences of Core ML, DirectML and CUDA make OCR results differ in rare cases; CPU is the reference for consistent results.

## 18. Pending decisions and next steps

Settled: AGPL-3.0 open source, PyMuPDF as PDF engine, Tauri 2 + React UI, Python core, development by AI agents. The 4 open items were decided on 2026-12-02:

- [x] **No CLA; DCO instead**: contributors add `Signed-off-by` to commits and the project stays purely AGPL. Offering a commercial license later would need the consent of all contributors.
- [x] **Image / scan editing keeps the scope of section 12**: single line, plain or gradient background, top 5 candidate fonts, stage 1 inverse rendering; textured backgrounds wait for version 2. (Amended 2026-12-03: touch only changed characters, repair textured backgrounds by copying, do not edit text under stamps, see ADR 0002.)
- [x] **Edit record: XMP on by default, C2PA deferred**: exported files get XMP recording "modified by ReGlyph", version and time, without document content; the user can turn it off in settings. C2PA signing waits for version 2.
- [x] **Taiwan and mainland China equally**: the default UI language follows the operating system locale; font priority follows the writing system (Traditional / Simplified) determined for the document or region; test documents are half and half, plus the Taiwanese official document character set of section 14.

**The next step is 2–3 weeks of technical spikes**: with PyMuPDF, complete the shortest path "click a number → change it → export" on 20 real Chinese PDFs; with Tauri + React, build a page view that scrolls a 300-page PDF and get signing and notarization of the Python sidecar working; run PP-OCRv5 ONNX on an M-series Mac and a Windows laptop without GPU.

**Spike progress (2026-12-01, M-series Mac)**: the reports of the three spikes are in `docs/spikes/`; all conclude the architecture is feasible, and corrections are merged into sections 2, 4, 5, 10, 14 and 15. Not yet done: 20 real Chinese PDFs (Spike A used only synthetic files), PyInstaller packaging and signing / notarization of the sidecar (Spike B), measurements on a Windows laptop without GPU and acceptance with real scans (Spike C), implementation of OCR detection post-processing and the glyph consistency check.
