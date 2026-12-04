# ReGlyph design review: architecture, protections and limitations

[繁體中文](../design-review.md)

Date: 2026-12-03 · Scope: `main` after merging PR #15 (5b34f5e) · Basis: `docs/architecture-plan.md`, ADR 0001–0003, the code

This document explains three things: how the program is put together, which protections are really written in code, and what it currently cannot do. The last section lists the review findings and recommendations.

## 1. Architecture diagram

```mermaid
flowchart LR
  subgraph UI["UI (Tauri WebView, React + TypeScript)"]
    DV["DocumentView / PageView<br/>shows tile images only, draws no document text"]
    EP["EditPopover (native PDF)<br/>OcrPopover (images, scans)"]
    SP["SearchPanel / HistoryPanel"]
  end

  subgraph Shell["Tauri shell (Rust)"]
    CC["core_client.rs<br/>starts and watches the sidecar, forwards JSON-RPC"]
    OF["open_files.rs, menu.rs"]
    UP["updates.rs<br/>signed updates, fetches version info only"]
  end

  subgraph Core["Python core sidecar (stdio JSON-RPC 2.0)"]
    D["dispatch thread<br/>validates parameters, only small inline work"]
    RQ["request thread pool (4)<br/>open, edit, save, font match, image edit"]
    SCH["tile scheduler"]
    RP["render process pool (spawn)"]
    OP["OCR process pool (spawn)"]
    ES["EditSession<br/>original + edit records, result by replay"]
  end

  subgraph Disk["local disk (nothing uploaded)"]
    SRC[("user's original: read only")]
    WC[("working copy, tile cache, OCR cache")]
    PRJ[(".reglyph project, crash recovery")]
    OUT[("save as new file")]
    FI[("font index SQLite")]
  end

  UI <-->|"invoke / event"| Shell
  CC <-->|"stdin / stdout"| D
  D --> RQ
  D --> SCH --> RP
  RQ --> OP
  RQ --> ES
  ES -->|"read"| SRC
  ES -->|"write"| WC
  ES -->|"write"| PRJ
  ES -->|"write"| OUT
  RQ --> FI
  RP -->|"read working copy, write tiles"| WC
  Shell -->|"read tile files directly"| WC
```

### 1.1 Core modules

| Package | Modules | Responsibility |
| --- | --- | --- |
| `document/` | `opener`, `pdf/editor`, `pdf/content_stream`, `pdf/font_codec`, `pdf/mupdf_backend`, `raster` | Open and classify files; replace text in content streams (keeping embedded font and spacing, filling missing glyphs, writing widths); rewrite and restore image objects in place |
| `fonts/` | `index`, `match`, `embed`, `raster` | Local font index; font matching against OCR boxes (levels 0–4); subset embedding |
| `ocr/` | `pipeline`, `ppocr_onnx`, `seals`, `models` | PP-OCRv5 (ONNX, CPU or Core ML); column splitting, punctuation restoration, widely spaced words; reading text under stamps |
| `render/` | `text_renderer`, `inverse`, `layout`, `raster_edit`, `inpaint`, `patchmatch` | FreeType + HarfBuzz rendering (shared by preview and output); inferring size, width, rotation, blur, colour; image editing and background repair |
| `session/` | `edit_session`, `xmp` | The single editing entry: select, preview, commit, undo, replay, projects, save as |
| `text/` | `numbers`, `normalize`, `script` | Number format preservation; search normalisation; Traditional / Simplified judging and flagging (no automatic conversion) |
| `rpc/` | `server`, `protocol`, `schema` | Method table (Pydantic models generate TypeScript types), threading model, cancel and progress |
| `workers/` | `tiles`, `tile_cache`, `ocr` | Rendering and OCR run in process pools |

### 1.2 Two editing paths

**Native PDF** (text is an object):
1. `edit.select` finds the clicked text operator.
2. `edit.preview` and `edit.commit` go into `PdfEditor.replace`, replacing in the content stream with the original font; missing glyphs filled from local fonts.
3. The page is restored to the original content stream and all enabled edits replayed in order.
4. Save as: ordinary PDFs saved with garbage collection; signed PDFs keep the original revision and append changes incrementally.

**Images and scans** (text is pixels):
1. `ocr.page`, `ocr.at`: stamp colours are made transparent in the image OCR reads; the original is untouched.
2. `fonts.match` chooses a font; `render.fit` infers size, width, rotation, blur, colour.
3. `raster.preview` and `raster.commit` check in order:
   - **Stamp check**: refuse (`stamp`) if the characters to change are under a stamp.
   - **Erase old text**: only changed characters, one by one when the length is the same.
   - **Repair background**, trying in order: plane model plus grain → repair by copying → PatchMatch → refuse if it cannot be done well (`complex_background`).
   - **Draw new text**: characters seen in the same document are taken from the original image first, otherwise rendered with FreeType; multiply blend plus paper grain.
4. The change is written back to the image (image objects in PDFs rewritten in place, original bytes kept for restoring).

## 2. Protections (actually done in code)

| Protection | How | Where |
| --- | --- | --- |
| Never overwrite the original | Editing happens on a working copy, the original is read only; save as resolves symlinks and compares with `samefile` (blocking hard links and case differences on macOS) and cannot save into the working folder; the UI always uses a save as dialog | `session/edit_session.py` `save_as`, `ui/src/App.tsx`; gaps in 4.6 |
| Signed PDFs | `is_signed` marked on open; the first change (single, replace all, image edit) requires confirming a warning; save as keeps the original bytes of the signed revision and appends changes incrementally | `rpc/server.py` (`edit.commit`, `edit.replace_all`, `raster.commit`), `edit_session.py` `save_as`; gaps in 4.6 |
| Text under stamps and seals cannot be changed | Coloured ink in the edit area (not on the blend line from paper to ink colour) returns `stamp`; preview, commit and project replay go through the same check; search and replace all handle native text only | `render/raster_edit.py` `_under_stamp`; gaps in 4.6 |
| No removing or moving seals, no joining security backgrounds | No such features; texture repair not tuned for security patterns; always refused when coloured graphics cover text | ADR 0002, 0003 |
| OCR stamp removal affects only OCR input | Seal ink made transparent only in the image OCR reads; document and saved file unchanged | `ocr/seals.py`; verified by `test_ocr_seals.py` |
| Pixels outside the edit unchanged | Only changed characters erased and drawn; evaluation measures 0 pixels changed outside the edited line | `raster_edit.py`, `core/bench/eval_dataset.py` |
| No guessing | Old edits whose text is not found report conflicts; refusal when background cannot be repaired; uncertain OCR characters underlined with candidates | `edit_session.py`, `inpaint.py`, `ocr/pipeline.py` |
| No automatic Traditional / Simplified conversion | OCR only flags suspected swaps and lists candidates; re-readings that would swap scripts are not adopted; OpenCC not packaged; search folds only width and space, never scripts | `text/script.py`, `ocr/pipeline.py` `_swaps_script`, `text/normalize.py`, `packaging/reglyph-core.spec` |
| Fully offline | No network code in core, UI or shell, except updates: a parameterless GET for version info, no automatic check by default; WebView CSP allows only `ipc:`; ONNX Runtime uses only CPU or Core ML providers | `src-tauri/src/updates.rs`, `src-tauri/tauri.conf.json`, `ocr/models.py` |
| Document text not drawn by the WebView | The UI shows only tile images rendered by the core; preview and output share one renderer | `ui/src/canvas`, `render/text_renderer.py` |
| Heavy work not on UI or dispatch thread | Rendering and OCR in process pools, the rest in the request thread pool; dispatch does only small inline work | `rpc/server.py` |
| Font licensing | Only OFL / Apache fonts bundled; system fonts read only on the user's computer, not packaged | `docs/dependencies.md`, `tools/license_audit.py` |
| Crash recovery | Project saved automatically after every edit; asked whether to restore at next open | `edit_session.py` `_autosave` |
| Edit record | Saving PDF writes a record of modification by ReGlyph in XMP (can be turned off) | `session/xmp.py` |
| License audit | Every local check compares all dependency licenses and produces an SBOM | `tools/license_audit.py`, `tools/check.sh` |

## 3. Limitations

### Native PDF
- Selection and replacement only within one text operator; selections across operators, text in Form XObjects, Type 3 fonts and outlined vector text are not supported and explicitly refused.
- No paragraph reflow or automatic wrapping; text too long after replacement reports overflow, or is adjusted by layout mode (keep start, keep end, decimal alignment, scale into box).
- No vertical Chinese.
- Changing a signed PDF invalidates the signature for the new content; the app can only keep the signed revision and warn, not keep the signature valid.

### Images and scans
- One line per edit; within the line only changed characters are touched.
- Background: plain, gradient and paper texture can be repaired; photos and large blotches as dark as ink are refused. Heavily speckled paper comes out slightly lighter.
- Refused when coloured stamps or graphics cover the characters to change.
- If the original font is not installed the closest one is used and stroke weight may differ slightly; Chinese font matching is less reliable than Latin (section 6).
- Resolution: 300 dpi is best (read-back 98.7%, similarity 94.0%); 150 dpi is clearly worse (94.0%, 69.3%).

### OCR
- Traditional, Simplified, Latin and digits; no vertical, handwritten or curved text (including text around a stamp's ring).
- Reading text under stamps handles only red and blue stamps with an outer ring or frame; black stamps or frameless ones are not handled. Verified only with synthetic stamps so far.

### Performance and environment
- Changing a whole number on textured paper takes about 1.4 s (a single digit under 0.1 s); font matching about 0.6–1.1 s per line.
- No GPU acceleration (CPU or Core ML only), and none needed.
- Still needed before release: notarization (macOS), Windows code signing, update key, legal license review, acceptance testing with real documents.

## 4. Findings and recommendations

In order of severity. "Confirmed" means the code was read and the exact place found.

### 4.1 All image edits of a page are rerun every time (confirmed, performance; fixed in PR #19)

**Problem**: `EditSession._apply_records` (`session/edit_session.py`), on every commit, undo or toggle, restores the page to the original image and reruns all image edits of the page in order. Each rerun runs `raster_edit.apply` in full, including glyph library, erase and background repair; up to about 1.4 s per edit on textured paper.

**Impact**: after 10 edits on a page, one more takes about 14 s. Time over a session grows quadratically with the number of edits.

**Recommendation**: cache the page pixels after each image edit, keyed by a hash of the record prefix. Only edits after the change point need rerunning; earlier ones come from the cache.

### 4.2 A started image preview cannot be cancelled and previews queue up (confirmed, feel; fixed in PR #19)

**Problem**:
- `rpc_raster_preview` checks cancellation only once before starting; `raster_edit.apply` and PatchMatch do not check while running.
- The document lock (`editor.lock`) is held during preview.

**Impact**: when the user types continuously every started preview runs to completion, later ones queue on the lock, and the screen lags several seconds.

**Recommendation**: pass the `cancelled` callback into `apply` and `patchmatch.fill`, checking between rings and refinement rounds (font matching already does).

### 4.3 Font matching and image editing run in threads of the main process (confirmed, low to medium risk)

**Problem**: rendering and OCR run in separate processes, but font matching, inverse rendering and image editing run in request threads sharing the GIL with dispatch. NumPy mostly releases the GIL, but pure Python loops (such as PatchMatch's per-ring processing) slow the response of inline methods (`view.set_visible`, `ping`).

**Recommendation**: measure inline method latency during heavy work. Above about 50 ms, move `raster.*` and `fonts.match` into a process pool.

### 4.4 Replaying an old project in a new version may give different image results (confirmed, low impact)

**Problem**: projects store only edit parameters, not the algorithm version. Improvements such as PatchMatch make the same `.reglyph` replay to different pixels in a new version. The result is still deterministic and confined to the edit area, but not exactly what was seen then.

**Recommendation**: add the image algorithm version to edit records; when versions differ mark "regenerated with a newer version" in the history panel.

### 4.5 The stamp check and OCR stamp detection are two sets of rules (confirmed, low impact)

**Problem**:
- The editing check `_under_stamp`: refuses when more than 3% of the edit area are saturated pixels off the paper-to-ink blend line, any colour.
- OCR's `seals.find`: recognises only large red and blue shapes with an outer ring or frame.

Their purposes differ (one prefers blocking more, the other touching less), but scattered rules easily diverge when only one side is changed.

**Recommendation**: document the difference in both functions and add a test: whenever OCR makes a stamp transparent, editing must be blocked by `_under_stamp`.

### 4.6 Rule compliance audit (independent review; main items confirmed by reading code)

Another independent reviewer checked the project's hard rules one by one. Items marked "confirmed" I also verified by reading the code; the rest come from that review, with locations given.

**The rules themselves are largely met:**
- Not overwriting the original, signed PDF confirmation and incremental save, offline, no Traditional / Simplified conversion, core not importing UI, only OFL / Apache fonts bundled, and PDF user space coordinates all have actual code.
- The stamp check also covers project replay.

**Gaps, by severity:**

| # | Severity | Problem | Scenario | Location |
| --- | --- | --- | --- | --- |
| 1 | High (confirmed, fixed in PR #17) | A file with the same content at a different path replaced an open session | Open a.pdf and edit, then open the byte-identical b.pdf: a's session was replaced, unsaved edits unreachable, both sharing one recovery file | `rpc/server.py` `rpc_session_open`, `_recovery_path` |
| 2 | High (confirmed, fixed in PR #17) | Closing a document did not take the document lock | Close while an edit, replay or save as is running: the MuPDF document was closed and the running operation failed or wrote an incomplete file | `rpc/server.py` `rpc_session_close`, `edit_session.py` `close` |
| 3 | High (confirmed, fixed in PR #17) | `bench.write_report` could write to any path without checking whether it is the original | A method for benchmarks, but the shell forwards any method name; pointing it at the original would overwrite it | `rpc/server.py` `rpc_bench_write_report`, `src-tauri/src/main.rs` |
| 4 | Medium (confirmed) | The signed-warning acknowledgement is taken from the project file | Open a `.reglyph` with `signature_warning_acknowledged: true`: edits apply to the signed PDF without asking, then and later | `rpc/server.py` `project.open`, `project.recover`; `edit_session.py` `load_records` |
| 5 | Medium (confirmed) | The stamp check passes when there is little ink | With fewer than 20 ink pixels in a line (very short faint text) `_line_ink_color` returns None and `_under_stamp` concludes there is no stamp | `render/raster_edit.py` `_line_ink_color`, `_under_stamp` |
| 6 | Medium | The stamp check looks only at the erased area, not where new text is drawn | New text longer than old (when overflow is allowed) may draw onto a stamp beside the line; replay always allows overflow | `raster_edit.py`, `edit_session.py` `_apply_records` |
| 7 | Medium | First load of a page image is unlocked | Two threads load the same page, the later write overwrites the earlier, the working copy may show unmodified pixels | `rpc/server.py` `_raster_fit`, `edit_session.py` `page_image` |
| 8 | Medium | Writing images back drops `/SMask`, `/Decode`, ICC or CMYK colour space; shared image objects change on all pages | Scanned PDFs with CMYK or masked images, or one image on several pages | `document/raster.py` `write_back` |
| 9 | Medium | Memory per session is unbounded | Long scanned PDF: two full-resolution arrays and fit results kept per page, never released | `edit_session.py` `_images`, `fits` |
| 10 | Low | Signedness judged only by `/SigFlags` | A signed PDF with wrong `/SigFlags` is treated as unsigned and rewritten | `edit_session.py` `is_signed`, `document/opener.py` |
| 11 | Low | Save as of a signed PDF rereads the original without comparing the open-time hash | If another program changed the original after opening, changes are appended to different content | `edit_session.py` `save_as` |
| 12 | Low | Temporary files left beside the output when save as fails | Disk full and similar errors | `edit_session.py` `save_as` |
| 13 | Low | `fonts.status` opens SQLite on the dispatch thread (waits up to 30 s); may stall dispatch during an index rebuild | Querying status while rebuilding the font index | `fonts/index.py` |
| 14 | Low | Recovery files and OCR cache store document text in plain text and are not cleared | Shared computers | `rpc/server.py` (recovery, OCR cache) |
| 15 | Low | SQLite connections not closed after use; internal error messages (possibly with file paths) returned to the UI | — | `fonts/index.py`, `rpc/server.py` |

In addition, OCR lexicon correction (such as 「騰」 to 「謄」) changes the characters read. This is not Traditional / Simplified conversion: corrected characters are flagged, confidence capped at 0.79, and visible to the user.

## 5. Suggested order of work

1. **4.6 #1–#3**: session replacement, close race, `bench.write_report` writing arbitrary paths. Fixed in PR #17: each file is its own document, closing waits for work in progress, the benchmark report writes only to the file given at startup.
2. **4.6 #4–#6**: do not inherit the signature acknowledgement from project files; refuse rather than pass in the stamp check when ink is insufficient; also check where new text is drawn.
3. **4.1, 4.2**: image edit cache and cancellable preview. Fixed in PR #19: edits rerun only what follows the change, commit after preview uses the preview result directly (on textured paper commits 4–6 went from 1.3–2.4 s to 0.1 s, undo from 1.3 s to 0.1 s, saved images identical); previews stop midway when the text changes, and a draft is shown first while typing.
4. Other medium and low items are scheduled before version 2.
