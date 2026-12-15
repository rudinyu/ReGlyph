# Reading guide: where to start

[← Index](README.md) | [中文](../guide.md)

This guide walks through the Python core in the order "what the user did → how the code runs". Function names link to the reference pages; **src** links to the source.

## 1. The big picture

The UI (React / Tauri, `ui/`, `src-tauri/`) never touches document content; it only calls the Python core over JSON-RPC.

```mermaid
flowchart TD
    UI["UI: ui/ + src-tauri/"] -->|"JSON-RPC (stdin / stdout)"| S["rpc.server.Server"]
    CLI["cli.py"] --> E
    S --> E["session.EditSession<br/>original document + edit records"]
    S -->|"tile process pool"| T["workers.tiles"]
    S -->|"OCR process pool"| O["workers.ocr → ocr.pipeline"]
    S --> F["fonts: index and matching"]
    E --> P["document.pdf.editor<br/>native PDF text"]
    E --> R["render.raster_edit<br/>scans and images"]
    P --> FE["fonts.embed / substitute"]
    R --> RR["render: inverse, inpaint, text_renderer"]
```

## 2. Suggested reading order

| Order | Read | What you learn |
| --- | --- | --- |
| 1 | [`rpc/protocol.py`](rpc.md#coresrcreglyph_corerpcprotocolpy) ([src](../../../core/src/reglyph_core/rpc/protocol.py)) | Which methods the core offers and what their parameters and results look like |
| 2 | [`rpc/server.py`](rpc.md#coresrcreglyph_corerpcserverpy) ([src](../../../core/src/reglyph_core/rpc/server.py)) | How requests are dispatched to threads and processes |
| 3 | [`session/edit_session.py`](session.md#coresrcreglyph_coresessionedit_sessionpy) ([src](../../../core/src/reglyph_core/session/edit_session.py)) | The editing state model: original + records, replay, undo, saving |
| 4 | [`document/pdf/editor.py`](document.md#coresrcreglyph_coredocumentpdfeditorpy) ([src](../../../core/src/reglyph_core/document/pdf/editor.py)) | How native PDF editing changes only a few bytes |
| 5 | [`render/raster_edit.py`](render.md#coresrcreglyph_corerenderraster_editpy) ([src](../../../core/src/reglyph_core/render/raster_edit.py)) | How scans and images get old text erased and new text drawn |
| 6 | [`ocr/pipeline.py`](ocr.md#coresrcreglyph_coreocrpipelinepy) ([src](../../../core/src/reglyph_core/ocr/pipeline.py)) | How text in images is found and read |
| 7 | [`fonts/match.py`](fonts.md#coresrcreglyph_corefontsmatchpy) ([src](../../../core/src/reglyph_core/fonts/match.py)) | How the closest local font is chosen |

For a quick overview read 1–3. To change a particular feature, go to section 4.

## 3. Main flows

### 3.1 Startup

1. [`server.main`](rpc.md#main-2) ([src](../../../core/src/reglyph_core/rpc/server.py#L1159)): moves the JSON-RPC stdin / stdout to private descriptors so nothing else can pollute them.
2. [`Server.__init__`](rpc.md#server__init__) ([src](../../../core/src/reglyph_core/rpc/server.py#L115)): creates cache, font index (scanned in the background), process pools, scheduler thread.
3. [`Server.serve`](rpc.md#serverserve) ([src](../../../core/src/reglyph_core/rpc/server.py#L180)): sends `core.ready` and reads requests line by line.
4. [`Server.dispatch`](rpc.md#serverdispatch) ([src](../../../core/src/reglyph_core/rpc/server.py#L203)): validates parameters, then runs directly or hands to the thread pool.

### 3.2 Open and display

1. `session.open` → [`Server.rpc_session_open`](rpc.md#serverrpc_session_open) ([src](../../../core/src/reglyph_core/rpc/server.py#L319))
2. [`opener.probe`](document.md#probe) ([src](../../../core/src/reglyph_core/document/opener.py#L37)) checks type, password and signatures; [`opener.content_key`](document.md#content_key) ([src](../../../core/src/reglyph_core/document/opener.py#L20)) hashes the content.
3. `page.render_tile` → [`Server.rpc_page_render_tile`](rpc.md#serverrpc_page_render_tile) ([src](../../../core/src/reglyph_core/rpc/server.py#L298)): replies on a cache hit, else queues.
4. [`Server._schedule`](rpc.md#server_schedule) ([src](../../../core/src/reglyph_core/rpc/server.py#L1037)) feeds the process pool, nearest to the visible range first.
5. [`tiles.render_tile`](workers-text.md#render_tile) ([src](../../../core/src/reglyph_core/workers/tiles.py#L74)) renders and writes the file; [`TileCache.evict`](workers-text.md#tilecacheevict) ([src](../../../core/src/reglyph_core/workers/tile_cache.py#L74)) bounds the cache.

### 3.3 Editing native PDF text

The user clicks text in a PDF.

1. `edit.select` → [`Server.rpc_edit_select`](rpc.md#serverrpc_edit_select) ([src](../../../core/src/reglyph_core/rpc/server.py#L412)) → [`EditSession.select`](session.md#editsessionselect) ([src](../../../core/src/reglyph_core/session/edit_session.py#L360)). If there is no native text there, the UI continues with 3.4.
2. [`PdfEditor.page_model`](document.md#pdfeditorpage_model) ([src](../../../core/src/reglyph_core/document/pdf/editor.py#L148)) pairs the content stream ([`content_stream.text_ops`](document.md#text_ops) ([src](../../../core/src/reglyph_core/document/pdf/content_stream.py#L267))) with the glyphs on screen.
3. `edit.preview` → [`EditSession.preview`](session.md#editsessionpreview) ([src](../../../core/src/reglyph_core/session/edit_session.py#L447)): apply temporarily, render, restore.
4. `edit.commit` → [`EditSession.commit`](session.md#editsessioncommit) ([src](../../../core/src/reglyph_core/session/edit_session.py#L491))
5. [`EditSession._replay`](session.md#editsession_replay) ([src](../../../core/src/reglyph_core/session/edit_session.py#L735)): restores affected pages, replays all edits in order, writes the working copy.
6. [`PdfEditor.replace`](document.md#pdfeditorreplace) ([src](../../../core/src/reglyph_core/document/pdf/editor.py#L287)): the actual rewrite. [`FontCodec.code_for`](document.md#fontcodeccode_for) ([src](../../../core/src/reglyph_core/document/pdf/font_codec.py#L147)) decides whether a character can be used.
7. When the original font lacks a character: [`FallbackFonts.choose`](fonts.md#fallbackfontschoose) ([src](../../../core/src/reglyph_core/fonts/embed.py#L140)) picks a font (using [`substitute.substitute`](fonts.md#substitute) ([src](../../../core/src/reglyph_core/fonts/substitute.py#L91)) if needed) and [`FallbackFonts.prepare`](fonts.md#fallbackfontsprepare) ([src](../../../core/src/reglyph_core/fonts/embed.py#L170)) embeds it.

### 3.4 Editing text in scans and images

1. `ocr.at` → [`Server.rpc_ocr_at`](rpc.md#serverrpc_ocr_at) ([src](../../../core/src/reglyph_core/rpc/server.py#L947)) → [`ocr.run`](workers-text.md#run) ([src](../../../core/src/reglyph_core/workers/ocr.py#L135)) in the OCR process.
2. OCR: [`OcrPipeline.prepare`](ocr.md#ocrpipelineprepare) ([src](../../../core/src/reglyph_core/ocr/pipeline.py#L635)) ([`seals.see_through`](ocr.md#see_through) ([src](../../../core/src/reglyph_core/ocr/seals.py#L96)) makes text under seals readable) → [`OcrPipeline.detect`](ocr.md#ocrpipelinedetect) ([src](../../../core/src/reglyph_core/ocr/pipeline.py#L576)) → [`OcrPipeline.recognize_quads`](ocr.md#ocrpipelinerecognize_quads) ([src](../../../core/src/reglyph_core/ocr/pipeline.py#L582)).
3. [`Server._flag`](rpc.md#server_flag) ([src](../../../core/src/reglyph_core/rpc/server.py#L878)) flags suspicious Traditional / Simplified variants (flags only, never converts).
4. `fonts.match` → [`Server.rpc_fonts_match`](rpc.md#serverrpc_fonts_match) ([src](../../../core/src/reglyph_core/rpc/server.py#L795)) → [`match.match`](fonts.md#match) ([src](../../../core/src/reglyph_core/fonts/match.py#L520)) lists similar fonts.
5. `render.fit` (reproduce the original line) → [`Server.rpc_render_fit`](rpc.md#serverrpc_render_fit) ([src](../../../core/src/reglyph_core/rpc/server.py#L657)) → [`inverse.rerank`](render.md#rerank) ([src](../../../core/src/reglyph_core/render/inverse.py#L421)) estimates size, width, rotation, blur and colour.
6. `raster.preview` / `raster.commit` → [`Server.rpc_raster_preview`](rpc.md#serverrpc_raster_preview) ([src](../../../core/src/reglyph_core/rpc/server.py#L763)), [`Server.rpc_raster_commit`](rpc.md#serverrpc_raster_commit) ([src](../../../core/src/reglyph_core/rpc/server.py#L779)); both fit first with [`Server._raster_fit`](rpc.md#server_raster_fit) ([src](../../../core/src/reglyph_core/rpc/server.py#L590)) and borrow missing glyphs from the page ([`Server._with_donors`](rpc.md#server_with_donors) ([src](../../../core/src/reglyph_core/rpc/server.py#L721))).
7. [`EditSession.raster_preview`](session.md#editsessionraster_preview) ([src](../../../core/src/reglyph_core/session/edit_session.py#L284)) / [`EditSession.raster_commit`](session.md#editsessionraster_commit) ([src](../../../core/src/reglyph_core/session/edit_session.py#L311)) → [`raster_edit.apply`](render.md#apply) ([src](../../../core/src/reglyph_core/render/raster_edit.py#L1142)):
   - [`seals.seal_content`](ocr.md#seal_content) ([src](../../../core/src/reglyph_core/ocr/seals.py#L194)): seals themselves are not edited.
   - [`layout.place`](render.md#place) ([src](../../../core/src/reglyph_core/render/layout.py#L32)): decides where the new text goes.
   - [`inpaint.erase`](render.md#erase) ([src](../../../core/src/reglyph_core/render/inpaint.py#L88)): erases old text and repairs the background (textures use [`patchmatch.fill`](render.md#fill-1) ([src](../../../core/src/reglyph_core/render/patchmatch.py#L117))).
   - [`text_renderer.render`](render.md#render) ([src](../../../core/src/reglyph_core/render/text_renderer.py#L137)): draws new text; glyphs that can be copied from the image are preferred ([`raster_edit.donor_glyphs`](render.md#donor_glyphs) ([src](../../../core/src/reglyph_core/render/raster_edit.py#L494))).
8. Searchable scans (an invisible OCR text layer over an image) take this path too: [`opener.page_is_scan`](document.md#page_is_scan) counts them as scans, [`EditSession.select`](session.md#editsessionselect) does not select the invisible text, and [`EditSession._text_layer_edit`](session.md#editsession_text_layer_edit) keeps it in step with the image.
9. Pictures on native pages (a logo in a web page Chrome printed, say) take this path too: [`EditSession.picture_at`](session.md#editsessionpicture_at) finds the image object under the line with [`raster.find_picture`](document.md#find_picture), or says why it cannot be edited in place; the edit runs on the picture's own pixels ([`raster.load_picture`](document.md#load_picture)) and [`raster._write_picture`](document.md#_write_picture) writes them back to that image object alone, keeping its colour space, bits per component and soft mask. Light text on a dark ground is edited on the negative ([`inverse.light_text`](render.md#light_text)). When the popup opens it asks `raster.check` ([`Server.rpc_raster_check`](rpc.md#serverrpc_raster_check)) whether the line can be edited; when not, it shows the reason translated (`ui/src/edit/rasterErrors.ts`) and makes the edit box read-only, while Copy still works.

### 3.5 Find and replace all

1. [`EditSession.find`](session.md#editsessionfind) ([src](../../../core/src/reglyph_core/session/edit_session.py#L571)): searches page by page, normalising with [`normalize.for_matching`](workers-text.md#for_matching) ([src](../../../core/src/reglyph_core/text/normalize.py#L26)).
2. [`EditSession.replace_all`](session.md#editsessionreplace_all) ([src](../../../core/src/reglyph_core/session/edit_session.py#L608)): tries each first; those that pass become one undo step. Invisible text over an image is not edited ([`EditSession._hidden_reason`](session.md#editsession_hidden_reason)).
3. The command line uses the same path: [`cli.cmd_edit`](rpc.md#cmd_edit) ([src](../../../core/src/reglyph_core/cli.py#L89)).

### 3.6 Saving, projects and crash recovery

1. [`EditSession.save_as`](session.md#editsessionsave_as) ([src](../../../core/src/reglyph_core/session/edit_session.py#L791)): save as only; signed PDFs use an incremental update; the record goes into XMP ([`xmp.add_edit_record`](session.md#add_edit_record) ([src](../../../core/src/reglyph_core/session/xmp.py#L32))).
2. [`EditSession.save_project`](session.md#editsessionsave_project) ([src](../../../core/src/reglyph_core/session/edit_session.py#L873)) / [`EditSession.load_records`](session.md#editsessionload_records) ([src](../../../core/src/reglyph_core/session/edit_session.py#L902)): write, read and replay `.reglyph` projects.
3. [`EditSession._autosave`](session.md#editsession_autosave) ([src](../../../core/src/reglyph_core/session/edit_session.py#L744)) writes the recovery file; [`Server.rpc_project_recover`](rpc.md#serverrpc_project_recover) ([src](../../../core/src/reglyph_core/rpc/server.py#L375)) brings it back at the next open.

## 4. Where to look to change a feature

| To change | Look at |
| --- | --- |
| Add or change an RPC method | [`rpc/protocol.py`](rpc.md#coresrcreglyph_corerpcprotocolpy) ([src](../../../core/src/reglyph_core/rpc/protocol.py)), [`rpc/server.py`](rpc.md#coresrcreglyph_corerpcserverpy) ([src](../../../core/src/reglyph_core/rpc/server.py)), [`rpc/schema.py`](rpc.md#coresrcreglyph_corerpcschemapy) ([src](../../../core/src/reglyph_core/rpc/schema.py)) |
| Number formats (separators, currency) | [`text/numbers.py`](workers-text.md#coresrcreglyph_coretextnumberspy) ([src](../../../core/src/reglyph_core/text/numbers.py)) |
| Traditional / Simplified detection | [`text/script.py`](workers-text.md#coresrcreglyph_coretextscriptpy) ([src](../../../core/src/reglyph_core/text/script.py)) |
| OCR misreadings, dropped punctuation | [`ocr/pipeline.py`](ocr.md#coresrcreglyph_coreocrpipelinepy) ([src](../../../core/src/reglyph_core/ocr/pipeline.py)), [`ocr/ppocr_onnx.py`](ocr.md#coresrcreglyph_coreocrppocr_onnxpy) ([src](../../../core/src/reglyph_core/ocr/ppocr_onnx.py)) |
| Seals | [`ocr/seals.py`](ocr.md#coresrcreglyph_coreocrsealspy) ([src](../../../core/src/reglyph_core/ocr/seals.py)) |
| Substitute font choice | [`fonts/substitute.py`](fonts.md#coresrcreglyph_corefontssubstitutepy) ([src](../../../core/src/reglyph_core/fonts/substitute.py)), [`fonts/shape.py`](fonts.md#coresrcreglyph_corefontsshapepy) ([src](../../../core/src/reglyph_core/fonts/shape.py)) |
| Font scanning and index | [`fonts/index.py`](fonts.md#coresrcreglyph_corefontsindexpy) ([src](../../../core/src/reglyph_core/fonts/index.py)) |
| Look of new text on images (weight, blur, grain) | [`render/raster_edit.py`](render.md#coresrcreglyph_corerenderraster_editpy) ([src](../../../core/src/reglyph_core/render/raster_edit.py)), [`render/inverse.py`](render.md#coresrcreglyph_corerenderinversepy) ([src](../../../core/src/reglyph_core/render/inverse.py)) |
| Background repair | [`render/inpaint.py`](render.md#coresrcreglyph_corerenderinpaintpy) ([src](../../../core/src/reglyph_core/render/inpaint.py)), [`render/patchmatch.py`](render.md#coresrcreglyph_corerenderpatchmatchpy) ([src](../../../core/src/reglyph_core/render/patchmatch.py)) |
| Reading / writing images of scanned PDFs | [`document/raster.py`](document.md#coresrcreglyph_coredocumentrasterpy) ([src](../../../core/src/reglyph_core/document/raster.py)) |
| Version, license audit, release checks | [`tools/version.py`](tools.md#toolsversionpy) ([src](../../../tools/version.py)), [`tools/license_audit.py`](tools.md#toolslicense_auditpy) ([src](../../../tools/license_audit.py)), [`tools/check_local_paths.py`](tools.md#toolscheck_local_pathspy) ([src](../../../tools/check_local_paths.py)) |
| Startup of the Windows folder build | [`packaging/windows_cross/sitecustomize.py`](tools.md#packagingwindows_crosssitecustomizepy) ([src](../../../packaging/windows_cross/sitecustomize.py)) |

## 5. Rules to know before reading

- **The original is never overwritten**: all output is save-as.
- **State is replayable**: edits are records, not accumulated on the document; every change replays from the original page.
- **Coordinates**: PDF user space (pt, origin bottom-left) outside the imaging subsystem; image pixels inside `render/` and `ocr/`.
- **Heavy work stays off the dispatch thread**: rendering and OCR run in process pools; long work is cancellable ([`interrupt.check`](render.md#check) ([src](../../../core/src/reglyph_core/render/interrupt.py#L36))).
- **One renderer**: preview and export of image text share [`render/text_renderer.py`](render.md#coresrcreglyph_corerendertext_rendererpy) ([src](../../../core/src/reglyph_core/render/text_renderer.py)).
- **Offline**: OCR uses only CPU or Core ML ([`ppocr_onnx._session`](ocr.md#_session) ([src](../../../core/src/reglyph_core/ocr/ppocr_onnx.py#L53))).

## 6. Tests as examples

| Area | Tests |
| --- | --- |
| RPC and processes | [`core/tests/test_rpc.py`](tests.md#coreteststest_rpcpy) ([src](../../../core/tests/test_rpc.py)), [`core/tests/test_phase1_core.py`](tests.md#coreteststest_phase1_corepy) ([src](../../../core/tests/test_phase1_core.py)) |
| Native PDF editing | [`core/tests/test_spike_a_edit.py`](tests.md#coreteststest_spike_a_editpy) ([src](../../../core/tests/test_spike_a_edit.py)), [`core/tests/test_edit_session.py`](tests.md#coreteststest_edit_sessionpy) ([src](../../../core/tests/test_edit_session.py)), [`core/tests/test_type1_fonts.py`](tests.md#coreteststest_type1_fontspy) ([src](../../../core/tests/test_type1_fonts.py)) |
| Fonts | [`core/tests/test_fonts_phase4.py`](tests.md#coreteststest_fonts_phase4py) ([src](../../../core/tests/test_fonts_phase4.py)) |
| OCR | [`core/tests/test_ocr_phase3.py`](tests.md#coreteststest_ocr_phase3py) ([src](../../../core/tests/test_ocr_phase3.py)), [`core/tests/test_ocr_seals.py`](tests.md#coreteststest_ocr_sealspy) ([src](../../../core/tests/test_ocr_seals.py)) |
| Image editing | [`core/tests/test_raster_phase6.py`](tests.md#coreteststest_raster_phase6py) ([src](../../../core/tests/test_raster_phase6.py)), [`core/tests/test_page_glyphs.py`](tests.md#coreteststest_page_glyphspy) ([src](../../../core/tests/test_page_glyphs.py)), [`core/tests/test_render_phase5.py`](tests.md#coreteststest_render_phase5py) ([src](../../../core/tests/test_render_phase5.py)) |
| Safety (no lost edits, no overwrite) | [`core/tests/test_session_safety.py`](tests.md#coreteststest_session_safetypy) ([src](../../../core/tests/test_session_safety.py)) |
