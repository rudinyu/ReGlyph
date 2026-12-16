# ReGlyph Python source reference

[中文](../README.md)

**New here? Start with the [reading guide](guide.md).**

Covers all 100 Python files in the repository: 959 functions and methods and 157 classes. For the overall design see the [architecture plan](../../en/architecture-plan.md).

## How to read

- Each file starts with its purpose, followed by its classes, functions and methods: signature, what it does, and the project functions it calls.
- "Calls" is derived automatically from the syntax tree and lists only functions and classes of this project (`module.name` is from another module, `self.name` is a method of the same class), including functions passed as arguments (for example to a thread or process pool). Standard library and third-party calls are not listed, nor are methods called on ordinary objects (such as `session.save_as()`), whose type cannot be told from the syntax.
- Coordinates: outside the imaging subsystem everything is PDF user space (pt, origin bottom-left).
- This is a snapshot of version 0.1.4; it needs updating when the code changes.

## Main flows

1. **Start**: the UI (Tauri) starts the sidecar; `rpc.server.main` → `serve` reads JSON-RPC requests from stdin and `Server` handles them on the dispatch thread, a thread pool or the tile process pool, by kind.
2. **Open and display**: `session.open` describes the document; `page.render_tile` goes into a priority queue and `workers.tiles.render_tile` renders in a process, returning only the cache file path.
3. **Native PDF text editing**: `edit.select` → `edit.preview` → `edit.commit`; `EditSession` uses `document.pdf.editor.PdfEditor` to change the content stream; missing glyphs are embedded by `fonts.embed.FallbackFonts`.
4. **Scan / image text editing**: `ocr.at` / `ocr.page` (`workers.ocr` → `ocr.pipeline`) → `fonts.match` → `render.fit` (`render.inverse`) → `raster.preview` / `raster.commit` (`render.raster_edit.apply`: `inpaint` erases, `text_renderer` draws).
5. **Saving**: `session.save_as` writes a new file (never the original), optionally with an XMP record; project files keep the edits for replay.

## Contents

### [Package entry, command line and JSON-RPC server](rpc.md)

| File | Purpose |
| --- | --- |
| [`core/src/reglyph_core/__init__.py`](rpc.md#coresrcreglyph_core__init__py) | Package entry; only defines the version `__version__` (rewritten by `tools/version.py`). |
| [`core/src/reglyph_core/cli.py`](rpc.md#coresrcreglyph_coreclipy) | Command-line interface `reglyph find / edit / info`. Same core as the desktop app, without a window; `edit` never writes to the input file, checks every match first and writes output only if at least one can be replaced. Exit codes: 0 all done, 2 some skipped, 1 error. |
| [`core/src/reglyph_core/model.py`](rpc.md#coresrcreglyph_coremodelpy) | Core data model from the early proof-of-concept (Spike A); all coordinates are PDF user space (pt, origin bottom-left). |
| [`core/src/reglyph_core/rpc/__init__.py`](rpc.md#coresrcreglyph_corerpc__init__py) | Empty package marker. |
| [`core/src/reglyph_core/rpc/__main__.py`](rpc.md#coresrcreglyph_corerpc__main__py) | Entry point of `python -m reglyph_core.rpc`; calls `server.main()`. |
| [`core/src/reglyph_core/rpc/protocol.py`](rpc.md#coresrcreglyph_corerpcprotocolpy) | Catalogue of JSON-RPC methods shared by the core and the UI. Each method's parameters and result are declared once as Pydantic models; the server validates input with them and `schema.py` generates the TypeScript types. `METHODS` lists every method and its execution kind (inline / thread / tile); `NOTIFICATIONS` lists notifications the core sends. |
| [`core/src/reglyph_core/rpc/schema.py`](rpc.md#coresrcreglyph_corerpcschemapy) | Generates the UI's TypeScript type file from `protocol.METHODS`; `--check` tells whether the file is stale. Fails outright on JSON Schema constructs it does not support. |
| [`core/src/reglyph_core/rpc/server.py`](rpc.md#coresrcreglyph_corerpcserverpy) | Newline-delimited JSON-RPC 2.0 stdio server, run as the Tauri sidecar. The main thread only reads, validates and dispatches; `thread` methods run in a request thread pool (progress and cancellation); tiles are fed to render processes by a scheduler thread; OCR has its own process pool. stdout carries only JSON-RPC; logs go to stderr. |

### [Edit session](session.md)

| File | Purpose |
| --- | --- |
| [`core/src/reglyph_core/session/__init__.py`](session.md#coresrcreglyph_coresession__init__py) | Empty package marker. |
| [`core/src/reglyph_core/session/verify.py`](session.md#coresrcreglyph_coresessionverifypy) | Checks a saved copy against its original: changes outside the areas the edits changed, and edited text that did not change. |
| [`core/src/reglyph_core/session/edit_session.py`](session.md#coresrcreglyph_coresessionedit_sessionpy) | `EditSession` is the only way the UI edits. State is "original document + ordered edit records": any change first restores the affected pages and then replays the enabled edits in order, so the result does not depend on the path taken. The original file is never written; render processes read a working copy and page revision numbers tell the UI which tiles to fetch again. |
| [`core/src/reglyph_core/session/xmp.py`](session.md#coresrcreglyph_coresessionxmppy) | XMP edit record of exported files: only version, number of edits and time, no document content; own namespace. |

### [Opening documents, native PDF editing and image documents](document.md)

| File | Purpose |
| --- | --- |
| [`core/src/reglyph_core/document/__init__.py`](document.md#coresrcreglyph_coredocument__init__py) | Empty package marker. |
| [`core/src/reglyph_core/document/opener.py`](document.md#coresrcreglyph_coredocumentopenerpy) | Opens a file as a viewable document (PDF or image). Runs in the request thread pool because hashing large files takes time. |
| [`core/src/reglyph_core/document/pdf/__init__.py`](document.md#coresrcreglyph_coredocumentpdf__init__py) | Empty package marker. |
| [`core/src/reglyph_core/document/pdf/content_stream.py`](document.md#coresrcreglyph_coredocumentpdfcontent_streampy) | Small PDF content stream tokenizer: finds the string operands of text operators (Tj, TJ, ', "), their exact byte ranges and the text state at that moment, so the editor changes only a few bytes. |
| [`core/src/reglyph_core/document/pdf/editor.py`](document.md#coresrcreglyph_coredocumentpdfeditorpy) | Native PDF text editing. The unit is one text-showing operator: a contiguous run of glyphs in it is rewritten, untouched strings keep their original bytes, and TJ spacing places things according to the layout mode. Refuses rather than guesses: stream and texttrace disagree, missing glyph, not enough room. |
| [`core/src/reglyph_core/document/pdf/font_codec.py`](document.md#coresrcreglyph_coredocumentpdffont_codecpy) | Per-font encoding helpers: bytes ↔ codes ↔ Unicode, glyph presence, widths. Supports simple TrueType, Type0 Identity, Type1 with embedded CFF, and non-embedded standard Latin fonts; everything else is refused. |
| [`core/src/reglyph_core/document/pdf/forms.py`](document.md#coresrcreglyph_coredocumentpdfformspy) | Makes text inside Form XObjects text of the page, which looks the same, so that it can be edited. |
| [`core/src/reglyph_core/document/pdf/mupdf_backend.py`](document.md#coresrcreglyph_coredocumentpdfmupdf_backendpy) | Early proof-of-concept PyMuPDF backend: click → character and font → change one character → save as. Changes only bytes of one string operand; no redaction. |
| [`core/src/reglyph_core/document/raster.py`](document.md#coresrcreglyph_coredocumentrasterpy) | Access to the pixels behind a page (image document or scanned PDF). Edits happen at native resolution; PDFs keep the original image object bytes for exact restoration. |

### [Font index, matching, substitution and embedding](fonts.md)

| File | Purpose |
| --- | --- |
| [`core/src/reglyph_core/fonts/__init__.py`](fonts.md#coresrcreglyph_corefonts__init__py) | Empty package marker. |
| [`core/src/reglyph_core/fonts/embed.py`](fonts.md#coresrcreglyph_corefontsembedpy) | Embeds glyphs a PDF font subset lacks, as a separate new subset of the full installed font (Type0 / Identity-H, glyph ids kept); the original subset is untouched. Refused when the licence flags (fsType) forbid embedding. |
| [`core/src/reglyph_core/fonts/index.py`](fonts.md#coresrcreglyph_corefontsindexpy) | Index of locally installed fonts (SQLite): fonts are read in place, never copied; incremental rebuild; records names, weight, embedding permission, metrics and character coverage. |
| [`core/src/reglyph_core/fonts/match.py`](fonts.md#coresrcreglyph_corefontsmatchpy) | Font matching for scanned or image text (levels 1–3): hard filters → quick comparison on a few characters → scoring on all characters (SSIM and Chamfer distance); Latin lines are compared word by word. Returns the top five and the margin between first and second. |
| [`core/src/reglyph_core/fonts/raster.py`](fonts.md#coresrcreglyph_corefontsrasterpy) | Small single-glyph rasteriser for font matching (FreeType). Preview and export of document text do not use it. |
| [`core/src/reglyph_core/fonts/shape.py`](fonts.md#coresrcreglyph_corefontsshapepy) | Measures glyph outlines so a substitute looks like the original: size scale, baseline shift, and whether the face is serif/Ming or sans/Hei. |
| [`core/src/reglyph_core/fonts/substitute.py`](fonts.md#coresrcreglyph_corefontssubstitutepy) | Picks a stand-in when the original font is not installed or lacks characters: a well-known text face of the same class (Ming / Hei / Kai; serif / sans / mono) and weight that holds every character and may be embedded. Depends only on installed fonts, so replay gives the same result. |

### [OCR](ocr.md)

| File | Purpose |
| --- | --- |
| [`core/src/reglyph_core/ocr/__init__.py`](ocr.md#coresrcreglyph_coreocr__init__py) | Empty package marker. |
| [`core/src/reglyph_core/ocr/models.py`](ocr.md#coresrcreglyph_coreocrmodelspy) | Where OCR models are and which execution provider to use: `REGLYPH_MODEL_DIR`, packaged folder, then `models/` in the source tree; Core ML for the recogniser on macOS, CPU elsewhere. |
| [`core/src/reglyph_core/ocr/pipeline.py`](ocr.md#coresrcreglyph_coreocrpipelinepy) | PP-OCRv5 detection + recognition pipeline: image in, text lines out (quads, text, confidence, per-character quads, all in image pixels). Includes table column splitting, half-size re-reading, restoring dropped punctuation and thousands commas, and a look-alike lexicon; vertical text is not recognised. |
| [`core/src/reglyph_core/ocr/ppocr_onnx.py`](ocr.md#coresrcreglyph_coreocrppocr_onnxpy) | Runs PP-OCRv5 recognition and detection on ONNX Runtime; only CPU and Core ML are allowed (cloud providers refused). Outputs the glyphs it sees, with no Traditional/Simplified conversion. |
| [`core/src/reglyph_core/ocr/seals.py`](ocr.md#coresrcreglyph_coreocrsealspy) | Lets OCR read text under red / blue seals (changes only the OCR input, never the document) and tells whether a clicked point is the seal's own content. |

### [Image text rendering, repair and editing](render.md)

| File | Purpose |
| --- | --- |
| [`core/src/reglyph_core/render/__init__.py`](render.md#coresrcreglyph_corerender__init__py) | Empty package marker. |
| [`core/src/reglyph_core/render/inpaint.py`](render.md#coresrcreglyph_corerenderinpaintpy) | Removes old text from the background: plain/gradient backgrounds use a per-channel plane model plus matching noise; textured ones a clone stamp, then PatchMatch; if the texture still does not continue, the edit is refused. Table rules and underlines are protected. |
| [`core/src/reglyph_core/render/interrupt.py`](render.md#coresrcreglyph_corerenderinterruptpy) | Mid-way cancellation and draft quality of image edits (per thread): typing cancels old previews; commits and replays are always full quality. |
| [`core/src/reglyph_core/render/inverse.py`](render.md#coresrcreglyph_corerenderinversepy) | Inverse rendering: find parameters that reproduce a text line in an image. Colour, rotation, blur and position are measured directly; size, horizontal scale and tracking are optimised with Nelder-Mead; then weight is chosen and candidates re-ranked by grayscale error. |
| [`core/src/reglyph_core/render/layout.py`](render.md#coresrcreglyph_corerenderlayoutpy) | Where new text goes: left, right, centre, decimal alignment or fit the old width; reports `overflow_px` when it exceeds the free space. |
| [`core/src/reglyph_core/render/patchmatch.py`](render.md#coresrcreglyph_corerenderpatchmatchpy) | Exemplar-based hole filling with PatchMatch (content-aware fill) in pure NumPy / OpenCV; same seed, same result; only pixels in the hole change. |
| [`core/src/reglyph_core/render/raster_edit.py`](render.md#coresrcreglyph_corerenderraster_editpy) | Replaces one text line in an image: erase old text, decide position, draw new text. Only changed characters are touched; same-length number edits replace slot by slot; glyphs are copied from this line / page first; seal text or text under a seal is refused. Reproducible. |
| [`core/src/reglyph_core/render/text_renderer.py`](render.md#coresrcreglyph_corerendertext_rendererpy) | The only renderer for image/scan text: HarfBuzz shaping, FreeType rasterising (4× supersampling, no hinting), shared by preview and export. Native PDF text is not drawn here. |

### [Worker processes and text handling](workers-text.md)

| File | Purpose |
| --- | --- |
| [`core/src/reglyph_core/text/__init__.py`](workers-text.md#coresrcreglyph_coretext__init__py) | Empty package marker. |
| [`core/src/reglyph_core/text/normalize.py`](workers-text.md#coresrcreglyph_coretextnormalizepy) | Search normalisation: one-to-one character mapping (non-breaking space, hyphen variants, full-width), positions unchanged; used for matching only, never changes stored content. |
| [`core/src/reglyph_core/text/pattern.py`](workers-text.md#coresrcreglyph_coretextpatternpy) | Regular-expression search on normalised text; replacement templates filled from the original text. |
| [`core/src/reglyph_core/text/regex_worker.py`](workers-text.md#coresrcreglyph_coretextregex_workerpy) | Runs regular-expression searches in a child process with a time limit, so a pattern that backtracks without end cannot freeze the core. |
| [`core/src/reglyph_core/text/numbers.py`](workers-text.md#coresrcreglyph_coretextnumberspy) | Number edit mode: keeps how the original number is written (thousands separators, decimals, currency, percent, negative style, full-width); never rounds silently. |
| [`core/src/reglyph_core/text/script.py`](workers-text.md#coresrcreglyph_coretextscriptpy) | Tells whether text is Traditional or Simplified and flags characters of the other script as low confidence (with counterparts); never converts. |
| [`core/src/reglyph_core/workers/__init__.py`](workers-text.md#coresrcreglyph_coreworkers__init__py) | Empty package marker. |
| [`core/src/reglyph_core/workers/ocr.py`](workers-text.md#coresrcreglyph_coreworkersocrpy) | OCR worker process: models loaded once per worker; renders the requested page region, recognises, returns PDF user coordinates. |
| [`core/src/reglyph_core/workers/tile_cache.py`](workers-text.md#coresrcreglyph_coreworkerstile_cachepy) | Size-capped tile cache folder with least-recently-used eviction (by mtime). |
| [`core/src/reglyph_core/workers/tiles.py`](workers-text.md#coresrcreglyph_coreworkerstilespy) | Tile rendering workers: PyMuPDF is not thread-safe, so each process opens documents itself; results go to the cache folder and RPC carries only paths. |

### [Tools and packaging scripts](tools.md)

| File | Purpose |
| --- | --- |
| [`packaging/reglyph_core_main.py`](tools.md#packagingreglyph_core_mainpy) | Entry point of the packaged macOS core (started with the bundled CPython by `packaging/macos/reglyph-core.sh`): JSON-RPC sidecar without arguments, command line with a subcommand of `cli.COMMANDS`. |
| [`packaging/smoke_sidecar.py`](tools.md#packagingsmoke_sidecarpy) | Smoke test of a built sidecar: in a folder with a Chinese name, edit a PDF and an image, OCR, save and read back, check that no worker outlives the core, run the command line. Standard library only. |
| [`packaging/windows_cross/entry.py`](tools.md#packagingwindows_crossentrypy) | Empty file for py2bin to analyse; real startup is in sitecustomize.py. |
| [`packaging/windows_cross/sitecustomize.py`](tools.md#packagingwindows_crosssitecustomizepy) | Starts the core in the Windows folder assembled on macOS (ADR 0005): the embedded Python imports this at startup; worker processes stay ordinary Python. |
| [`tools/bench.py`](tools.md#toolsbenchpy) | Performance benchmark of the core's hot paths (tile rendering, inverse rendering, Chinese and Latin font matching); can store a per-machine baseline; exit 3 if more than 15 % slower. |
| [`tools/check_local_paths.py`](tools.md#toolscheck_local_pathspy) | Fails if files to be published name the build machine's home or project folder; looks inside folders, zip and tar.gz. |
| [`tools/convert_models/convert.py`](tools.md#toolsconvert_modelsconvertpy) | Build time: download PP-OCRv5 Paddle models and convert to ONNX, writing a manifest (source, revision, SHA-256, licence). |
| [`tools/convert_models/verify.py`](tools.md#toolsconvert_modelsverifypy) | Script (no functions): compares Paddle and ONNX outputs on random inputs. |
| [`tools/fetch_fonts.py`](tools.md#toolsfetch_fontspy) | Downloads the open-licensed bundled fonts into `fonts/bundled/`, verified against SHA-256 pinned in the manifest. |
| [`tools/fetch_vc_runtime.py`](tools.md#toolsfetch_vc_runtimepy) | Takes the VC++ runtime DLLs out of Microsoft's redistributable (installer never run, hashes pinned) for the Windows folder built on macOS. |
| [`tools/gen_script_tables/gen_script_tables.py`](tools.md#toolsgen_script_tablesgen_script_tablespy) | Generates `script_tables.json` (Traditional-only / Simplified-only characters) from OpenCC data; for detection only, never conversion. |
| [`tools/gen_testset/gen_dataset.py`](tools.md#toolsgen_testsetgen_datasetpy) | Generates the phase 10 synthetic test dataset (scan lines, native PDFs, ideal edited results and annotations). |
| [`tools/gen_testset/gen_spike_a.py`](tools.md#toolsgen_testsetgen_spike_apy) | Synthetic PDFs for Spike A: same content, two embedding styles (TrueType simple font, CFF Identity-H), deliberately without the digit 9. |
| [`tools/gen_testset/gen_spike_b.py`](tools.md#toolsgen_testsetgen_spike_bpy) | 300-page synthetic PDF for Spike B (text, tables, vector chart, images). |
| [`tools/gen_testset/gen_spike_c.py`](tools.md#toolsgen_testsetgen_spike_cpy) | Synthetic text line images for Spike C (Traditional / Simplified, several fonts and dpi, optionally degraded) for OCR accuracy. |
| [`tools/gen_testset/gen_spike_d.py`](tools.md#toolsgen_testsetgen_spike_dpy) | Synthetic scanned pages with ground truth for Spike D: a Traditional Chinese quote (table, seal), an English letter (logo), a payment notice on patterned paper. |
| [`tools/license_audit.py`](tools.md#toolslicense_auditpy) | License audit and SBOM: collects shipped Python, Rust, JS and model components, checks AGPL-3.0 compatibility and produces third-party license texts. |
| [`tools/updater_manifest.py`](tools.md#toolsupdater_manifestpy) | Writes the update manifest latest.json (download URL and signature per platform). |
| [`tools/version.py`](tools.md#toolsversionpy) | One version number for the whole project: check consistency or write it everywhere. |

### [Performance and accuracy evaluation](bench.md)

| File | Purpose |
| --- | --- |
| [`core/bench/bench_spike_a.py`](bench.md#corebenchbench_spike_apy) | Spike A timings: hit test, in-memory edit with region preview, export. |
| [`core/bench/bench_spike_c.py`](bench.md#corebenchbench_spike_cpy) | Spike C: PP-OCRv5 ONNX recognition accuracy (CER, cross-script swaps) and speed. |
| [`core/bench/eval_dataset.py`](bench.md#corebencheval_datasetpy) | Phase 10 evaluation through the product's own code paths: OCR CER, cross-script swaps, box IoU, font identification, layout invariance, image edit results, object preservation. |
| [`core/bench/spike_d_rebuild.py`](bench.md#corebenchspike_d_rebuildpy) | Spike D: take a scanned page apart into a background and text objects, rebuild it as layered PDF (pixels / font) and SVG, and measure appearance and text against a control. |

### [Tests](tests.md)

| File | Purpose |
| --- | --- |
| [`core/tests/__init__.py`](tests.md#coretests__init__py) | Empty package marker. |
| [`core/tests/conftest.py`](tests.md#coretestsconftestpy) | Shared pytest fixture: generates the Spike A test PDFs. |
| [`core/tests/dotmatrix.py`](tests.md#coretestsdotmatrixpy) | Test helper: synthetic photographs of dot-matrix printouts. |
| [`core/tests/test_cli_entry.py`](tests.md#coreteststest_cli_entrypy) | The packaged core runs the command line for every subcommand. |
| [`core/tests/test_content_stream.py`](tests.md#coreteststest_content_streampy) | Content stream tokenizer and font encoding parsing. |
| [`core/tests/test_dot_matrix.py`](tests.md#coreteststest_dot_matrixpy) | Thin / dot-matrix print: borrowing glyphs from the page and matching stroke weight and density. |
| [`core/tests/test_edit_rpc.py`](tests.md#coreteststest_edit_rpcpy) | Native PDF editing over JSON-RPC. |
| [`core/tests/test_edit_session.py`](tests.md#coreteststest_edit_sessionpy) | Native PDF editing behaviour of EditSession. |
| [`core/tests/test_fonts_phase4.py`](tests.md#coreteststest_fonts_phase4py) | Font index, missing-glyph embedding, font matching. |
| [`core/tests/test_fuzz.py`](tests.md#coreteststest_fuzzpy) | Fuzzing. |
| [`core/tests/test_line_trim.py`](tests.md#coreteststest_line_trimpy) | Trimming OCR boxes that took in symbols, ink boost, Han copying and more. |
| [`core/tests/test_local_paths.py`](tests.md#coreteststest_local_pathspy) | Local path check of published files. |
| [`core/tests/test_numbers.py`](tests.md#coreteststest_numberspy) | Number format preservation. |
| [`core/tests/test_ocr.py`](tests.md#coreteststest_ocrpy) | PP-OCRv5 recogniser reads Traditional and Simplified as seen. |
| [`core/tests/test_ocr_commas.py`](tests.md#coreteststest_ocr_commaspy) | Restoring thousands commas. |
| [`core/tests/test_ocr_phase3.py`](tests.md#coreteststest_ocr_phase3py) | OCR pipeline, script flags and ocr.* RPC. |
| [`core/tests/test_ocr_seals.py`](tests.md#coreteststest_ocr_sealspy) | Reading text under seals. |
| [`core/tests/test_page_cache.py`](tests.md#coreteststest_page_cachepy) | Limit on parsed page cache. |
| [`core/tests/test_page_glyphs.py`](tests.md#coreteststest_page_glyphspy) | Borrowing page glyphs, full-width characters, cut quality, seals and coloured grounds. |
| [`core/tests/test_phase1_core.py`](tests.md#coreteststest_phase1_corepy) | Protocol validation, open errors, cancellation, tile cache cap, process lifetime. |
| [`core/tests/test_picture_edit.py`](tests.md#coreteststest_picture_editpy) | Text in pictures on native pages (web logos): written back to their own image object, colour spaces, why a picture cannot be edited in place. |
| [`core/tests/test_raster_phase6.py`](tests.md#coreteststest_raster_phase6py) | Editing text in images and scanned PDFs. |
| [`core/tests/test_raster_replay_cache.py`](tests.md#coreteststest_raster_replay_cachepy) | Replay cache, mid-way preview cancellation, drafts not affecting saves. |
| [`core/tests/test_release_tools.py`](tests.md#coreteststest_release_toolspy) | Release tooling. |
| [`core/tests/test_render_phase5.py`](tests.md#coreteststest_render_phase5py) | Text renderer, inverse rendering, layout, re-ranking. |
| [`core/tests/test_rpc.py`](tests.md#coreteststest_rpcpy) | JSON-RPC of the sidecar and non-blocking dispatch. |
| [`core/tests/test_script.py`](tests.md#coreteststest_scriptpy) | Script detection. |
| [`core/tests/test_search_phase7.py`](tests.md#coreteststest_search_phase7py) | Find, batch replace, CLI. |
| [`core/tests/test_session_safety.py`](tests.md#coreteststest_session_safetypy) | Safety: copies of one file, closing waits, RPC cannot overwrite documents. |
| [`core/tests/test_spike_a_edit.py`](tests.md#coreteststest_spike_a_editpy) | Spike A: click, change one digit, save as. |
| [`core/tests/test_stdio_encoding.py`](tests.md#coreteststest_stdio_encodingpy) | stdio is always UTF-8. |
| [`core/tests/test_type1_fonts.py`](tests.md#coreteststest_type1_fontspy) | Type 1 editing, substitutes, font preference, size matching. |
| [`core/tests/test_type3_fonts.py`](tests.md#coreteststest_type3_fontspy) | Type3 fonts (as Chrome writes them): read, the rest of the page not blocked, edits with the font's own glyphs, missing characters reported. |
| [`core/tests/test_windows_startup.py`](tests.md#coreteststest_windows_startuppy) | Startup of the Windows folder (simulated with the local interpreter). |
| [`core/tests/test_worker_exit.py`](tests.md#coreteststest_worker_exitpy) | Render and OCR workers end when their core leaves with `os._exit`. |
| [`core/tests/test_word_pdf.py`](tests.md#coreteststest_word_pdfpy) | PDFs exported by Word (no ToUnicode, width 0). |
