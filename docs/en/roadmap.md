# Development progress

[繁體中文](../roadmap.md)

Work proceeds by the phases of section 13 of the architecture plan; one branch and one PR per phase, which must pass `tools/check.sh` (`reglyph/local-check`) before merging.

The code is written by AI agents: on 2026-12-02 the user explicitly overrode the project's model rule, for the scope of implementing the whole plan.

| Phase | Content | Status |
| --- | --- | --- |
| Spikes | Spike A / B / C (`docs/spikes/`) | Done (PR #1) |
| 1 | Tauri shell, Python sidecar, JSON-RPC, page tile rendering, packaging and signing flow | Done (PR #2; the macOS build is now signed with Developer ID and notarized by Apple) |
| 2 | Native PDF text and number editing, Undo / Redo, project files | Done (PR #3) |
| 3 | Traditional / Simplified Chinese and English OCR (ONNX) | Done (PR #4) |
| 4 | Font index and automatic matching | Done (PR #5) |
| 5 | Inverse rendering, layout modes | Done (PR #6) |
| 6 | Image text editing, background repair (plain backgrounds) | Done (PR #7) |
| 7 | Find and replace, batch preview, command line | Done (PR #8) |
| 8 | Performance optimisation | Done (PR #9) |
| 9 | Installer polish, auto-update | Done (PR #10; the Windows portable build is made in a Linux container since 0.1.4, unsigned; no update signing key yet) |
| 10 | Test data sets, license review, release | Done; 0.1.0 released on 2026-12-04 (preview) |

## Phase 1

Done:

- **JSON-RPC protocol**: method catalogue and Pydantic models (`core/src/reglyph_core/rpc/protocol.py`), parameter validation, error codes, `rpc.progress` notifications and `rpc.cancel`; generated TypeScript types.
- **Core**: file opening moved off the dispatch thread (hashing large files blocks); PDF and PNG / JPEG / TIFF / WebP / BMP supported; separate error codes for file not found, unsupported format and password-protected files; render pool capped at 4 processes; each render process keeps at most 4 documents open.
- **Tile cache**: size limit (default 2 GiB, `REGLYPH_TILE_CACHE_MB`), LRU eviction, open documents evicted last; temporary files left by crashes are removed.
- **Shell**: restarts the core automatically when it crashes (at most 3 times a minute), the UI reopens the document and requests tiles again; core notifications become Tauri events; core log written to the app log directory.
- **UI**: open file dialog, drag and drop, zoom (fit width and fixed ratios, shortcuts), current page and page jump, open progress and cancel, error and restart messages, signature warning; three languages.
- **Packaging**: PyInstaller onedir sidecar, ad-hoc / Developer ID signing scripts, smoke test, `ReGlyph.app` build (`docs/packaging.md`).
- **Checks**: `tools/check.sh` gained type consistency, vitest and Rust unit tests.

Needs input from the project owner to finish:

- Apple Developer ID certificate and app-specific password (signing and notarization).
- A Windows computer and Authenticode certificate (Windows packaging and testing).

GUI testing (2026-12-02, packaged ReGlyph.app, windows opened with the user's consent):

- Passed: opening a 300-page PDF, zoom shortcuts, jumping to page 150, open dialog, error for password-protected files, automatic restart and notice after force-killing the core, no leftover process after quitting the app.
- Found and fixed in testing: page 1 scrolled to the middle on open (fit width triggered the zoom anchor when the real width was measured); render workers orphaned when the core crashed or the app quit (workers now exit when the core disappears; the shell closes stdin first so the core exits normally and force-kills only after 2 s).
- Not yet tested: drag and drop (automation cannot simulate dragging from Finder), digital signature warning (needs a signed test PDF), Windows.

## Phase 2

Done:

- **Editing engine** (`core/src/reglyph_core/document/pdf/editor.py`): works on one text-showing operator (`Tj` / `TJ`), rewriting the selected glyphs with the same embedded font; unselected strings keep their original bytes. When widths differ, new text is placed with TJ spacing according to the layout mode: keep start, keep end, keep centre, decimal alignment, shrink into the original width (tighten per character, at most 0.15 em per gap). Widths include Tc, Tw and Tz.
- **Safety checks**: a missing glyph in a subset font (needs ToUnicode, glyph slot and outline) reports "missing glyph"; new text exceeding the line's blank space reports "overflow" and is not applied unless the user allows it; a page whose texttrace and content stream disagree is not editable, with the reason.
- **EditSession** (`core/src/reglyph_core/session/edit_session.py`): character, word and line selection; number mode keeps thousands separators, decimals, currency, percent, negative notation and full-width digits; preview does not change the document; apply, edit an edit (merged into one record), multi-level Undo / Redo, per-item disable. Every change restores affected pages to the original content stream and replays enabled edits in order, so the result is independent of operation order; edits whose original text is not found are marked conflicts, not guessed.
- **Export**: save as, refusing to overwrite the original; signed documents are copied and appended with an incremental save, keeping the signed revision's bytes intact; XMP edit record (on by default, no document content).
- **Project files** `.reglyph`: a ZIP with `manifest.json` and `edits.jsonl`; on open the original is checked by SHA-256, refusing if missing or changed.
- **UI**: click a word (Option / Alt-click a character, triple-click a line), inline edit box with live preview (nothing sent during IME composition), layout mode choice, missing glyph and overflow notices, history panel (toggle items, jump to page), Undo / Redo, save as, save and open project, signed document confirmation, unsaved changes reminder before closing.

Deferred (noted in the plan):

- Filling missing subset glyphs from local fonts: needs the phase 4 font index.
- Selections across text operators (PDFs positioning character by character), text in Form XObjects, Type 3 fonts, ActualText sync for Tagged PDF, text without ToUnicode (needs phase 3 OCR).

## Phase 3

Done:

- **Detection post-processing** (`core/src/reglyph_core/ocr/pipeline.py`): DB binarisation, minimum area rectangle, mean probability score, expansion by "area × 1.5 ÷ perimeter"; removes thin boxes wedged between two words and mostly overlapping neighbours (they would be read as extra punctuation); reading order; batch recognition after perspective correction; character quadrilaterals mapped back to the line from CTC positions.
- **Glyph consistency check** (`core/src/reglyph_core/text/script.py`): tables of Traditional-only and Simplified-only characters generated from OpenCC dictionaries, excluding characters used in both (后、乾、台、里…); the writing system accumulated from the whole document's recognition; characters of the other system flagged low confidence (capped at 0.5) with counterparts listed, never replaced automatically.
- **OCR service**: separate OCR process pool, models loaded once; warmed up in the background when an image or scan is opened. On macOS server recognition uses Core ML (about 2.5× faster; 64 of 65 lines identical to CPU, the difference one space).
- **On-demand recognition**: `ocr.at` detects within 1 inch above and below the click and recognises only the clicked line, about 150–200 ms. `ocr.page` recognises a whole page, cached by page version; a dense page takes about 6 s (Core ML). Native PDF text is not OCRed.
- **UI**: clicking text on images or scans shows the result, confidence and writing system; low-confidence characters underlined, Traditional / Simplified mismatches in red with candidates; copyable; "recognise this page" can be cancelled and shows line boxes when done.
- **Packaging**: the sidecar includes OCR models, ONNX Runtime and OpenCV; the smoke test confirms models are usable.

Measurement (dense Chinese–English–digit page, 300 dpi, compared with the text layer): all 65 lines found, CER 2.0% (mostly full / half width punctuation and spaces), mean IoU 0.857. IoU is below the 0.9 of section 14, partly because text layer line boxes include the font's ascent and descent, defined differently from detection boxes; re-measure with annotated real scans before deciding on adjustments.

Deferred: vertical and rotated text (version 2), OCR for PDF text without ToUnicode (together with phase 6 image editing), Apple Vision cross-check, DirectML on Windows.

## Phase 4

Done:

- **Local font index** (`core/src/reglyph_core/fonts/index.py`): SQLite in the cache directory, reading only fonts installed on the user's computer, never copying or bundling. Each face (every one in a TTC / OTC) records PostScript name, family, weight, OS/2 fsType embedding permission, OS/2 code page, height metrics and coverage. Incremental rebuild: files with unchanged size and modification time are skipped. On this Mac: 456 files, 942 faces, about 10 s the first time, about 30 ms afterwards; runs in the background 2 s after the core starts.
- **Filling missing subset glyphs** (section 4 step 4): find the complete font by the subset's PostScript name, take only the needed glyphs with fontTools (`retain_gids`, so numbering is stable when adding more), embed as a separate Type0 / Identity-H font; the original subset is untouched. TrueType uses GID as code; CID-keyed CFF (Source Han) uses CID, with /W always keyed by code (Spike A finding 2). The rewritten operator in the content stream is split into "before | switch to fill font, new text | switch back | after"; consecutive text-showing operators continue from the same text position, so following characters do not move. When fsType forbids embedding or subsetting it refuses and explains.
- **Font matching** (section 6 levels 1–3, `fonts/match.py`):
  - Level 1: covers all characters; Traditional lines consider only fonts designed for Traditional (TC / HK / TW in the name first, then OS/2 code page; name first because some fonts declare wrongly, e.g. Songti TC declares only the Simplified code page); Latin text further filtered by x-height to cap-height ratio; hidden system UI fonts excluded.
  - Level 2: a few distinctive characters (avoiding single verticals such as I, l, 1) rendered at the measured size for comparison; top 20.
  - Level 3: each character centroid-aligned to the OCR box, then 0.4 × SSIM + 0.6 × (1 − Chamfer ÷ d_max), top 5; confidence is the gap between first and second, "almost identical" below 0.02. OCR character boxes are only rough CTC positions, aligned to the blank columns between characters before comparing.
  - Candidate glyphs are rasterised from fontTools outlines (non-zero winding, 4× supersampling), reading any face in a TTC; preview and export text is still the job of the phase 5 FreeType + HarfBuzz renderer.
- **UI**: the edit box names the local font used when filling; OCR results list similar local fonts, scores, estimated size and warnings for non-embeddable ones.

Measurement (installed fonts on this Mac, lines rendered in known fonts): Source Han Sans TC, Songti TC, BiauKai TC, Heiti TC, Helvetica and Georgia ranked first; Source Han Sans TC and Times second, the first being the nearly identical Source Han Sans TC Normal and STIX, both marked "almost identical". With many Latin candidates (400–500 faces) the first comparison takes 2–7 s; phase 8 speeds up with precomputed face features.

Deferred: level 4 inverse rendering (phase 5); in-document glyph library (the scan part of level 0, phase 6); precomputed font features (phase 8).

## Phase 5

Done:

- **Shared text renderer** (`core/src/reglyph_core/render/text_renderer.py`): HarfBuzz shaping (including the font's kern and liga), FreeType rasterisation, 4× supersampling without hinting; size, width, spacing, rotation, skew, colour, opacity and blur. Preview and export of image text (phase 6) call the same code with the same parameters.
- **Inverse rendering** (`render/inverse.py`, section 7):
  - Measured directly: text and background colour, light / dark polarity, rotation (using bottoms of one script only, as Chinese and Latin baselines differ), blur.
  - Stage 1: size, width, spacing; coarse search per dimension, then refinement with our own Nelder-Mead (no SciPy). Objective "edge distance + (1 − overlap)": distance transform of filled masks alone cannot see a too-small size and compensates with wider glyphs. Every trial aligns by cross-correlation with a quadratic surface for sub-pixel position.
  - Then blur is chosen by grayscale comparison and text colour solved by least squares (blur keeps thin strokes from ever reaching the true colour, so taking only the darkest pixels is too light).
  - Stage 2: compare faces of similar weight in the same family one by one.
- **Level 4 re-ranking** (section 6): inverse rendering on each of the top 3 matches, sorted by residual. In a test with a wrong font deliberately first, re-ranking corrects it.
- **Layout position** (`render/layout.py`): keep start, end, centre or decimal point, or shrink into the original width (shrink width to 85% first, then the size); overflow beyond the blank space reports the distance and never covers neighbouring text.
- **UI**: an OCR result can "reproduce this line", overlaying the text re-rendered with fitted parameters on the original for comparison, showing font, size, width, spacing, rotation and colour.

Measurements:
- Test lines produced by this renderer with known parameters: size error < 3%, width ±0.03, spacing ±1 px, rotation ±0.3°, position < 1 px, colour ±25 per channel.
- Simulated scans produced with PIL: size about 3% large, width about 7% narrow (residual 0.13, "close"). The reason is that PIL uses FreeType hinting by default, snapping glyphs to the pixel grid; redoing with exact character boxes gives the same result, so OCR boxes are not the cause. Real scans not yet measured.
- Speed: about 1.5–2.5 s per candidate font, about 8 s for three (in the background). The target of section 7 is 100–200 ms per candidate; phase 8 improves it by caching glyph bitmaps and coarse search at lower resolution.

Deferred: per-pair kerning fine-tuning (currently only the font's kern); reusing parameters in project files (with phase 6 image editing).

## Phase 6

Done:

- **Page images** (`core/src/reglyph_core/document/raster.py`): image documents (PNG, JPEG, TIFF, WebP, BMP) and PDFs where "the whole page is one scanned image" are edited at the image's own resolution; unmodified pixels are completely unchanged. PDF image objects are rewritten in place (same object number; JPEG stays JPEG, others lossless); the original dictionary and bytes are kept and restored byte for byte.
- **Background repair** (`render/inpaint.py`): fit the background around the text line as a plane (plain or linear gradient) per channel by least squares, excluding text and table lines; text pixels replaced by the model plus grain noise of the same distribution (seeded by position, so replay is identical). Long horizontal and vertical lines (table lines, underlines) are protected. Textured backgrounds (residual too large) are refused with an explanation; texture repair is version 2.
- **Image text replacement** (`render/raster_edit.py`): after erasing, the new text is placed with parameters from inverse rendering and a layout position. Characters already in the same line are taken from the original image (section 6 level 0, "in-document glyph library"), others drawn by the shared renderer; glyphs are cropped by fitted render positions and not used when source and rendering disagree. New text that would cover following text on the line reports the overflow distance instead of applying.
- **Session**: image edits use the same edit records as PDF text edits, supporting Undo / Redo, per-item disable and project files; on replay page images are restored first and edits applied in order. Working copies of image documents are saved as PNG keeping the original dpi. Save as: images to PNG, JPEG (keeping dpi), TIFF, WebP, BMP or PDF (with XMP edit record).
- **RPC**: `raster.preview`, `raster.commit`; on image pages `render.fit` fits directly on original pixels, cached per line.
- **UI**: the line can be edited right below the OCR result with live preview (the first preview needs a few seconds to match font, size and colour), position mode choice, number of characters taken from the original, notices for complex background or overflow, "apply" to write. Images and scans also show the history panel.

Found and fixed in testing:
- "Save as" ran garbage collection on the open document, renumbering objects in memory so that later Undo, fill fonts and image objects pointed to wrong objects (present since phase 2). Now an uncollected copy is written first, then collected and given XMP; a regression test "continue editing after save, Undo, save again" was added.
- PyMuPDF's `replace_image` creates a new object every time; after three "restore, rewrite" rounds the image object was corrupted; changed to rewriting the same object in place.
- Table lines were treated as part of the text in fitting, giving 1.6× the size; long horizontal and vertical lines are now excluded before measuring.
- The in-document glyph library cropped by OCR character boxes, cutting "N" and "T" badly when boxes were off; now crops by fitted render positions.

Measurement (300 dpi simulated scan, gradient background, grain, table lines): replacing one amount about 0.2–0.4 s (after fitting); pixels outside the line completely unchanged, table lines kept; re-OCR after editing reads the new number.

Deferred: multi-line or cross-line image text, textured background repair (version 2); rewriting a JPEG scan recompresses the whole image once (quality 95); rewriting only affected 8×8 blocks to be evaluated later.

## Phase 7

Done:

- **Find** (`EditSession.find`): one page or whole document, native PDF text only (section 12). One-to-one character normalisation before matching (U+00A0 → space, U+2011 etc. → hyphen, full-width alphanumerics → half-width, optional case sensitivity, `text/normalize.py`), for matching only; since one-to-one, match positions are original positions. Match scope equals editing: one result must lie in one text operator.
- **Replace all with batch preview** (`EditSession.replace_all`): check every occurrence first (replaceable, missing glyph, too wide, not editable), replace only those that pass, all as "one" undo step. Multiple hits in one operator are applied right to left so earlier anchors are unaffected.
- **Command line** (`core/src/reglyph_core/cli.py`, section 10): `reglyph find`, `reglyph edit --find … --replace … -o OUT`, `reglyph info`; `--dry-run` checks without writing, `--json` output, `--project` also saves a project file. Refuses to overwrite the original; exit 0 = all replaced, 2 = some skipped, 1 = error. Missing glyphs use the font index the app built (the CLI does not build one unless `--rebuild-fonts`). The packaged sidecar executable is itself the CLI (with subcommands).
- **RPC**: `edit.find`, `edit.replace_all` (`dry_run` defaults to true).
- **UI**: find panel (⌘F): find, replace with, case sensitive, this page only; results list page and context and mark on the page; "check all" shows each status; "replace N" replaces only the replaceable.

Deferred: regular expression search (version 2, section 12); text across operators (same limit as editing); searching text in images (possible in phase 8 with the OCR cache).

## Phase 8

Measured with `tools/bench.py` (synthetic input with known answers; same Mac, compared with main, median):

| Item | main | Phase 8 | How |
| --- | --- | --- | --- |
| One 1024 px text tile (render + encode) | 20.3 ms | 7.5 ms | Pure grayscale tiles (black on white) encoded as 8-bit grayscale PNG (OpenCV, compression level 1, RLE), still lossless; coloured tiles stay RGB |
| Inverse rendering, one line one font (with rotation and blur) | 2,683 ms | 261 ms | Glyph bitmaps read directly from FreeType buffers; alignment searched only near the previous position, peak found at half resolution then refined within ±3 px at full; padded image reused |
| Font matching, one line, two candidates | 106 ms | 11 ms | Comparison glyphs rendered by FreeType (previously fontTools outlines with own filling); opened fonts kept in an LRU cache |

On real documents (the same test PDF and scan): inverse rendering of a line fell from about 8.7 s to 0.18–0.34 s, font matching (all installed fonts) from 5–36 s first and 2.4–6.7 s repeated to 0.23–0.66 s; accuracy unchanged (all existing tests pass, ranking slightly better). The phase 5 gap of 1.5–2.5 s per candidate is solved, and so is phase 4's "several seconds for the first comparison with many Latin fonts"; precomputed structural features are not needed.

- **Problems found by app testing and fixed**:
  - The page tile cache was keyed only by page version, which starts at 1 every session, so reopening or recovering showed the previous session's edited result (since phase 2). Edited page tiles are now also keyed by a session token.
  - Font matching on scans: table lines under the line put ink in every column so word gaps were not found, and with unreliable OCR character widths the cropped glyphs were wrong (Latin letters and digits cut into slivers), keeping the right font out of the top five. Long horizontal / vertical lines are now removed first and only the line's rows used; widths of non-CJK characters estimated from neighbouring distances, and runs of Latin letters / digits matched in order when the ink segment count equals the character count. On the test scan (Source Han Sans TC 46 px) the rank went from outside the top five to first (0.79 vs Kai 0.52), measured size 46.3 px.
- **Performance baseline** (section 14): `cd core && uv run --offline python ../tools/bench.py`. Baselines depend on the machine; `--save` stores them in the cache directory (`bench-baseline.json`), later runs compare, exiting 3 if any item is more than 15% slower. Not part of `tools/check.sh` (timing depends on machine load and is unsuitable as a merge gate).
- **GPU and Rust**: measured hot spots were solved algorithmically within Python (OpenCV and FreeType are native already); no GPU provider or Rust rewrite needed for now; per section 1, move only with measured evidence.

Deferred: searching text in images (with the OCR cache; needs a caching strategy for whole-page OCR first); memory (resident for a 300-page document) and scroll frame times need measuring in the app with real documents, pending the phase 10 test sets.

## Phase 9

Done:

- **Opening from Finder / Explorer**: double-click, "Open With", `open -a`, Windows command line and second start (single instance) all open the file. The shell queues and hands over when the UI is ready. macOS registers PDF and images as "alternate" editor without taking the default; Windows registers only `.reglyph` (Tauri's NSIS makes registered extensions the default program).
- **Ask before opening another file**: with unsaved edits, opening another file by any route asks first (phase 7 app testing found it switched directly; edits stayed in the recovery file but the user was not told).
- **Auto-update** (section 15 point 5): Tauri updater, packages verified by public key, `requireSignedVersion` against downgrade. Only release-script builds carry the key and endpoint; checking downloads only `latest.json` from GitHub Releases and sends nothing. Automatic checking is **off by default** (the product can be fully offline); once turned on in the menu, at most once a day; "Check for updates…" always available.
- **Localised menus**: Traditional Chinese, Simplified Chinese or English according to the UI language (the UI tells the shell after start), same rule as the UI, no fallback across writing systems. The interface language can be changed in the toolbar (Auto, 繁體中文, 简体中文, English) and is remembered; reasons the core gives in English are translated by the UI with the tables in `ui/src/i18n/core/`, and shown as they are when not in a table.
- **DMG**: made by `packaging/macos/make_dmg.sh` with `hdiutil`, without driving Finder or opening windows; `packaging/macos/notarize.sh` notarizes and staples (with a certificate).
- **Single version number**: `tools/version.py` reads and writes the versions of shell, UI, core and both lockfiles, `tools/check.sh` checks agreement (previously shell 0.0.1, core 0.1.0; unified as 0.1.0).
- **License audit and SBOM**: `tools/license_audit.py` collects the Python, Rust (by target platform, runtime dependencies only), JavaScript packages and OCR models in the installer, checks SPDX expressions against the section 16 table and produces a CycloneDX 1.5 SBOM; fails on undeterminable or incompatible, exceptions need a stated reason in `tools/license_overrides.json`. All 318 components currently compatible. Added to `tools/check.sh`.
- **Release script**: `packaging/release.sh` produces DMG / installers, update packages and `latest.json` (`tools/updater_manifest.py` merges platforms), SBOM, corresponding source archive (AGPL), license documents and `SHA256SUMS`, uploading nothing.
- **Windows installer settings**: NSIS (current user install, Traditional / Simplified Chinese / English) and MSI (three languages).

Pending from the project owner: Apple Developer ID and notarization account, a Windows computer and Authenticode signing, the update signing key (steps in `docs/packaging.md`); no Intel Mac version for now (PyMuPDF 2.x and current onnxruntime are not published for Intel Macs).

## Phase 10

Done (details and numbers in `docs/quality-report.md`):

- **Test data sets** (`tools/gen_testset/gen_dataset.py`, section 14): 450 scanned lines (Traditional, household and land administration characters, Simplified, Latin and digits, mixed; 150 / 200 / 300 dpi; blur, noise, skew, JPEG) and 3 native PDFs (bookmarks, links, images, table lines, rotated page), all annotated.
- **Evaluation** (`core/bench/eval_dataset.py`): all section 14 metrics measured automatically through the product's own flow (OCR, font index and matching, inverse rendering, EditSession editing and save as). The development set (seed 7) passes; on another validation set (seed 2026) two items are at the threshold: Traditional 300 dpi error rate 2.08% (target 2%), Latin Top-5 86.7% (target 92%).
- **Fixes from the data**: missed 「、」 (half-size re-recognition, Traditional error 5.6% → 1.9%); 謄 / 騰 lexicon fix; flag mixed scripts within a line; line boxes tightened to ink (IoU 0.79 → 0.90); size measurement and fit start for skewed lines (Chinese redraw pass 73% → 86%, fit 261 → 216 ms); level 2 Latin matching takes 5 characters (Top-5 87% → 93%). The OCR cache is keyed by pipeline version so old results are not reused.
- **Fuzzing** (section 14): `core/tests/test_fuzz.py` tests opening, rendering, clicking and searching damaged PDFs. Found and fixed three problems: an extra ")" hung the content stream tokenizer (infinite loop), an extra "]" and damaged `/W` width arrays raised exceptions, damaged font objects leaked MuPDF errors. All 600 damaged files open or are refused normally.
- **License audit**: `tools/license_audit.py --notices` collects the full license text of every released component (`THIRD_PARTY_LICENSES.txt`; components without a license file refer to standard texts in the appendix), packaged into the app (`Resources/licenses/`) and release files.
- **Release documents**: rewrote `README.md` (features, privacy, limitations, building), added `CHANGELOG.md`, `SECURITY.md` (private vulnerability reporting), `docs/release-checklist.md` (one-time preparation and per-release steps).

Pending from the project owner: Apple Developer ID and notarization, Windows computer and signing, update signing key, legal license review, a little end-to-end acceptance with real documents; then release 0.1.0 following `docs/release-checklist.md`.

## After release (0.1.0 – 0.1.13)

Versions after 0.1.0 are mostly fixes, security hardening and small features; see [`CHANGELOG.md`](../../CHANGELOG.md) for each one. Highlights:

- **Large documents** (0.1.2, 0.1.3): long work is no longer reported as a core timeout; searching a long document keeps only the 32 most recently parsed pages.
- **Release files and security** (0.1.4 – 0.1.7): release files no longer name the build machine's folders; the Windows build is made in a Linux container and started, with a file opened, on a Windows runner before release; project files name the original by relative path and are read within limits; the core answers malformed requests with an error instead of exiting; release builds no longer read `REGLYPH_CORE_CMD`.
- **Packaging** (0.1.6, 0.1.8): the macOS core is packaged with py2bin (ADR 0006); an optional compile-capi build (ADR 0007, not the default).
- **Document fonts** (0.1.8): lists the fonts a PDF uses and those missing here, and says how to get them; stand-ins are called similar fonts.
- **Whole-page refusals fixed** (0.1.9): annotations, form fields and fake-bold text no longer make the whole page uneditable.
- **Scanned pages and OCR** (0.1.10): each page of a PDF is judged by itself, so a scanned page behind a native cover can be edited; cancelling OCR keeps the reading; the OCR cache is limited to 256 MB.
- **Image edits on tight line spacing** (0.1.11): a line is measured without the ink of the lines above and below, so new text is no longer drawn twice as large, grey and off to the left.
- **Image editing, tested in the app** (0.1.12): editing one piece of a line no longer erases the piece before it, clicking image text picks the piece under the pointer, and magnified images are resampled with Lanczos so they look sharper.
- **Clicking beside image text** (0.1.13): a click on a leading comma read as nothing, or just inside a line's edge, offers the nearest piece of that line instead of "No text found here" or the line above.

## After release (0.1.14 – 0.1.42)

See [`CHANGELOG.md`](../../CHANGELOG.md) for each version. Highlights:

- **PDF editing**: text boxes with wrapping, width and height, dragging and snapping, vertical and rotated text, selection across operators, growth direction apart from alignment, Type 3 fonts, text turned into outlines, text inside form XObjects.
- **Images and scans**: search in image text, small print edited enlarged, copying the page's own letters and parts of the image, deleting a line, turned scans, text under a stamp edited after confirming.
- **Adding and rebuilding**: Add text, the formula plugin (ADR 0010), Rebuild page as PDF text (ADR 0012) with a preview first, splitting into objects with layout analysis (ADR 0015), images to searchable PDFs (ADR 0014).
- **Speed**: slow computers detected (ADR 0011), denormal model weights set to 0, font-match and model caches, a slim OpenCV (ADR 0013).
- **Tools**: one computer check for Windows and macOS (`tools/machine-check`).

Current state:

- macOS (Apple Silicon): signed with Developer ID and notarized by Apple.
- Windows x64: opening, editing, OCR and saving tested by hand by the maintainer, though not with the latest version; every release is checked automatically on a GitHub Windows runner before it is published. Unsigned, no installer.
- Not done yet: selecting and moving split-off objects in ReGlyph, end-to-end acceptance with real documents (the quality report covers synthetic data only), an update signing key (so auto-update is not enabled), Windows signing, HEIC, legal review of the licenses. No Intel Mac build for now.
- Planned: better recognition from the user's own data (personal word list, saved corrections, private test set, fine-tuned model) and the user's own glyph library (glyphs from their pages, a font made from them), all kept on the user's computer; the to-do list is in [`personal-data-plan.md`](../personal-data-plan.md) (Traditional Chinese).
