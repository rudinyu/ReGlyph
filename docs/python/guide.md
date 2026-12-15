# 導讀：從哪裡開始看

[← 回索引](README.md) | [English](en/guide.md)

這份導讀帶你按「使用者做了什麼 → 程式怎麼走」讀 Python 核心。函式名稱連到說明文件，後面的 [src] 連到原始碼。

## 1. 全貌

介面（React／Tauri，`ui/`、`src-tauri/`）不碰文件內容，只透過 JSON-RPC 呼叫 Python 核心。

```mermaid
flowchart TD
    UI["介面 ui/ + src-tauri/"] -->|"JSON-RPC（stdin / stdout）"| S["rpc.server.Server"]
    CLI["cli.py"] --> E
    S --> E["session.EditSession<br/>原始文件 + 編輯紀錄"]
    S -->|"圖磚行程池"| T["workers.tiles"]
    S -->|"OCR 行程池"| O["workers.ocr → ocr.pipeline"]
    S --> F["fonts：索引與比對"]
    E --> P["document.pdf.editor<br/>原生 PDF 文字"]
    E --> R["render.raster_edit<br/>掃描檔與圖片"]
    P --> FE["fonts.embed / substitute"]
    R --> RR["render：inverse、inpaint、text_renderer"]
```

## 2. 建議閱讀順序

| 順序 | 讀什麼 | 看懂什麼 |
| --- | --- | --- |
| 1 | [`rpc/protocol.py`](rpc.md#coresrcreglyph_corerpcprotocolpy)（[src](../../core/src/reglyph_core/rpc/protocol.py)） | 核心對外提供哪些方法、參數與結果長什麼樣 |
| 2 | [`rpc/server.py`](rpc.md#coresrcreglyph_corerpcserverpy)（[src](../../core/src/reglyph_core/rpc/server.py)） | 請求如何分派到執行緒、行程 |
| 3 | [`session/edit_session.py`](session.md#coresrcreglyph_coresessionedit_sessionpy)（[src](../../core/src/reglyph_core/session/edit_session.py)） | 編輯的狀態模型：原始文件＋編輯紀錄、重放、復原、存檔 |
| 4 | [`document/pdf/editor.py`](document.md#coresrcreglyph_coredocumentpdfeditorpy)（[src](../../core/src/reglyph_core/document/pdf/editor.py)） | 原生 PDF 如何只改幾個位元組 |
| 5 | [`render/raster_edit.py`](render.md#coresrcreglyph_corerenderraster_editpy)（[src](../../core/src/reglyph_core/render/raster_edit.py)） | 掃描檔與圖片如何抹掉舊字、畫上新字 |
| 6 | [`ocr/pipeline.py`](ocr.md#coresrcreglyph_coreocrpipelinepy)（[src](../../core/src/reglyph_core/ocr/pipeline.py)） | 影像中的文字如何被找出來與讀出來 |
| 7 | [`fonts/match.py`](fonts.md#coresrcreglyph_corefontsmatchpy)（[src](../../core/src/reglyph_core/fonts/match.py)） | 如何從本機字型挑出最像的 |

只想快速了解，讀 1–3 即可。要改某一類功能，直接看第 4 節。

## 3. 主要流程

### 3.1 啟動

1. [`server.main`](rpc.md#main-2)（[src](../../core/src/reglyph_core/rpc/server.py#L1159)）：把 JSON-RPC 用的 stdin／stdout 移到私有描述元，避免其他輸出污染。
2. [`Server.__init__`](rpc.md#server__init__)（[src](../../core/src/reglyph_core/rpc/server.py#L115)）：建快取、字型索引（背景掃描）、行程池、排程執行緒。
3. [`Server.serve`](rpc.md#serverserve)（[src](../../core/src/reglyph_core/rpc/server.py#L180)）：送出 `core.ready`，逐行讀請求。
4. [`Server.dispatch`](rpc.md#serverdispatch)（[src](../../core/src/reglyph_core/rpc/server.py#L203)）：驗證參數後直接執行或丟到執行緒池。

### 3.2 開檔與顯示

1. `session.open` → [`Server.rpc_session_open`](rpc.md#serverrpc_session_open)（[src](../../core/src/reglyph_core/rpc/server.py#L319)）
2. [`opener.probe`](document.md#probe)（[src](../../core/src/reglyph_core/document/opener.py#L37)） 檢查類型、密碼、簽章；[`opener.content_key`](document.md#content_key)（[src](../../core/src/reglyph_core/document/opener.py#L20)） 算內容雜湊。
3. `page.render_tile` → [`Server.rpc_page_render_tile`](rpc.md#serverrpc_page_render_tile)（[src](../../core/src/reglyph_core/rpc/server.py#L298)）：快取命中就回，否則排隊。
4. [`Server._schedule`](rpc.md#server_schedule)（[src](../../core/src/reglyph_core/rpc/server.py#L1037)） 依距可見範圍的遠近送進行程池。
5. [`tiles.render_tile`](workers-text.md#render_tile)（[src](../../core/src/reglyph_core/workers/tiles.py#L74)） 渲染並寫檔；容量由 [`TileCache.evict`](workers-text.md#tilecacheevict)（[src](../../core/src/reglyph_core/workers/tile_cache.py#L74)） 控制。

### 3.3 原生 PDF 改字

使用者點在 PDF 的文字上。

1. `edit.select` → [`Server.rpc_edit_select`](rpc.md#serverrpc_edit_select)（[src](../../core/src/reglyph_core/rpc/server.py#L412)） → [`EditSession.select`](session.md#editsessionselect)（[src](../../core/src/reglyph_core/session/edit_session.py#L360)）。選不到原生文字時，介面改走 3.4。
2. [`PdfEditor.page_model`](document.md#pdfeditorpage_model)（[src](../../core/src/reglyph_core/document/pdf/editor.py#L148)） 把內容串流（[`content_stream.text_ops`](document.md#text_ops)（[src](../../core/src/reglyph_core/document/pdf/content_stream.py#L267)））與畫面上的字形配對。
3. `edit.preview` → [`EditSession.preview`](session.md#editsessionpreview)（[src](../../core/src/reglyph_core/session/edit_session.py#L447)）：暫時套用、渲染、還原。
4. `edit.commit` → [`EditSession.commit`](session.md#editsessioncommit)（[src](../../core/src/reglyph_core/session/edit_session.py#L491)）
5. [`EditSession._replay`](session.md#editsession_replay)（[src](../../core/src/reglyph_core/session/edit_session.py#L735)）：還原受影響頁面，依序重放全部編輯，寫工作副本。
6. [`PdfEditor.replace`](document.md#pdfeditorreplace)（[src](../../core/src/reglyph_core/document/pdf/editor.py#L287)）：實際改寫。字能否使用由 [`FontCodec.code_for`](document.md#fontcodeccode_for)（[src](../../core/src/reglyph_core/document/pdf/font_codec.py#L147)） 判斷。
7. 原字型缺字時：[`FallbackFonts.choose`](fonts.md#fallbackfontschoose)（[src](../../core/src/reglyph_core/fonts/embed.py#L140)） 挑字型（必要時用 [`substitute.substitute`](fonts.md#substitute)（[src](../../core/src/reglyph_core/fonts/substitute.py#L91)）），[`FallbackFonts.prepare`](fonts.md#fallbackfontsprepare)（[src](../../core/src/reglyph_core/fonts/embed.py#L170)） 嵌入。

### 3.4 掃描檔與圖片改字

1. `ocr.at` → [`Server.rpc_ocr_at`](rpc.md#serverrpc_ocr_at)（[src](../../core/src/reglyph_core/rpc/server.py#L947)） → OCR 行程的 [`ocr.run`](workers-text.md#run)（[src](../../core/src/reglyph_core/workers/ocr.py#L135)）。
2. OCR：[`OcrPipeline.prepare`](ocr.md#ocrpipelineprepare)（[src](../../core/src/reglyph_core/ocr/pipeline.py#L635)）（[`seals.see_through`](ocr.md#see_through)（[src](../../core/src/reglyph_core/ocr/seals.py#L96)） 讓印章下的字可讀）→ [`OcrPipeline.detect`](ocr.md#ocrpipelinedetect)（[src](../../core/src/reglyph_core/ocr/pipeline.py#L576)） → [`OcrPipeline.recognize_quads`](ocr.md#ocrpipelinerecognize_quads)（[src](../../core/src/reglyph_core/ocr/pipeline.py#L582)）。
3. [`Server._flag`](rpc.md#server_flag)（[src](../../core/src/reglyph_core/rpc/server.py#L878)） 標出可疑的繁簡異體字（只標示，不轉換）。
4. `fonts.match` → [`Server.rpc_fonts_match`](rpc.md#serverrpc_fonts_match)（[src](../../core/src/reglyph_core/rpc/server.py#L795)） → [`match.match`](fonts.md#match)（[src](../../core/src/reglyph_core/fonts/match.py#L520)） 列出相近字型。
5. `render.fit`（重現原行）→ [`Server.rpc_render_fit`](rpc.md#serverrpc_render_fit)（[src](../../core/src/reglyph_core/rpc/server.py#L657)） → [`inverse.rerank`](render.md#rerank)（[src](../../core/src/reglyph_core/render/inverse.py#L421)） 推算字級、字寬、旋轉、模糊、顏色。
6. `raster.preview`／`raster.commit` → [`Server.rpc_raster_preview`](rpc.md#serverrpc_raster_preview)（[src](../../core/src/reglyph_core/rpc/server.py#L763)）、[`Server.rpc_raster_commit`](rpc.md#serverrpc_raster_commit)（[src](../../core/src/reglyph_core/rpc/server.py#L779)）；兩者先經 [`Server._raster_fit`](rpc.md#server_raster_fit)（[src](../../core/src/reglyph_core/rpc/server.py#L590)） 擬合，缺字向同頁借（[`Server._with_donors`](rpc.md#server_with_donors)（[src](../../core/src/reglyph_core/rpc/server.py#L721)））。
7. [`EditSession.raster_preview`](session.md#editsessionraster_preview)（[src](../../core/src/reglyph_core/session/edit_session.py#L284)）／[`EditSession.raster_commit`](session.md#editsessionraster_commit)（[src](../../core/src/reglyph_core/session/edit_session.py#L311)） → [`raster_edit.apply`](render.md#apply)（[src](../../core/src/reglyph_core/render/raster_edit.py#L1142)）：
   - [`seals.seal_content`](ocr.md#seal_content)（[src](../../core/src/reglyph_core/ocr/seals.py#L194)）：印章本身不改。
   - [`layout.place`](render.md#place)（[src](../../core/src/reglyph_core/render/layout.py#L32)）：決定新字位置。
   - [`inpaint.erase`](render.md#erase)（[src](../../core/src/reglyph_core/render/inpaint.py#L88)）：抹掉舊字、補背景（紋理用 [`patchmatch.fill`](render.md#fill-1)（[src](../../core/src/reglyph_core/render/patchmatch.py#L117)））。
   - [`text_renderer.render`](render.md#render)（[src](../../core/src/reglyph_core/render/text_renderer.py#L137)）：畫新字；能從原圖複製的字形優先複製（[`raster_edit.donor_glyphs`](render.md#donor_glyphs)（[src](../../core/src/reglyph_core/render/raster_edit.py#L494)））。
8. 可搜尋掃描頁（影像上疊隱形 OCR 文字層）也走這條路：[`opener.page_is_scan`](document.md#page_is_scan) 把它算成掃描頁，[`EditSession.select`](session.md#editsessionselect) 不選隱形文字，[`EditSession._text_layer_edit`](session.md#editsession_text_layer_edit) 讓隱形文字跟著影像改。
9. 原生頁上的圖片（例如 Chrome 列印網頁中的 logo）也走這條路：[`EditSession.picture_at`](session.md#editsessionpicture_at) 以 [`raster.find_picture`](document.md#find_picture) 找出那一行底下的影像物件，不能就地修改時說明原因；在圖片自己的像素上編輯（[`raster.load_picture`](document.md#load_picture)），[`raster._write_picture`](document.md#_write_picture) 只把它寫回那個影像物件，保留色彩空間、位元數與軟遮罩。深色底上的淺色字在負片上編輯（[`inverse.light_text`](render.md#light_text)）。彈出視窗開啟時先以 `raster.check`（[`Server.rpc_raster_check`](rpc.md#serverrpc_raster_check)）詢問能否修改；不能時顯示翻譯過的原因（`ui/src/edit/rasterErrors.ts`），編輯框改為唯讀，複製仍可用。

### 3.5 尋找與全部取代

1. [`EditSession.find`](session.md#editsessionfind)（[src](../../core/src/reglyph_core/session/edit_session.py#L571)）：逐頁搜尋，比對前用 [`normalize.for_matching`](workers-text.md#for_matching)（[src](../../core/src/reglyph_core/text/normalize.py#L26)） 正規化。
2. [`EditSession.replace_all`](session.md#editsessionreplace_all)（[src](../../core/src/reglyph_core/session/edit_session.py#L608)）：先逐筆試做，通過的併成一步 Undo；壓在影像上的隱形文字不改（[`EditSession._hidden_reason`](session.md#editsession_hidden_reason)）。
3. 命令列走同一套：[`cli.cmd_edit`](rpc.md#cmd_edit)（[src](../../core/src/reglyph_core/cli.py#L89)）。

### 3.6 存檔、專案與當機復原

1. [`EditSession.save_as`](session.md#editsessionsave_as)（[src](../../core/src/reglyph_core/session/edit_session.py#L791)）：只能另存；簽章 PDF 用增量更新；紀錄寫入 XMP（[`xmp.add_edit_record`](session.md#add_edit_record)（[src](../../core/src/reglyph_core/session/xmp.py#L32)））。
2. [`EditSession.save_project`](session.md#editsessionsave_project)（[src](../../core/src/reglyph_core/session/edit_session.py#L873)）／[`EditSession.load_records`](session.md#editsessionload_records)（[src](../../core/src/reglyph_core/session/edit_session.py#L902)）：`.reglyph` 專案存讀與重放。
3. [`EditSession._autosave`](session.md#editsession_autosave)（[src](../../core/src/reglyph_core/session/edit_session.py#L744)） 寫復原檔；下次開檔由 [`Server.rpc_project_recover`](rpc.md#serverrpc_project_recover)（[src](../../core/src/reglyph_core/rpc/server.py#L375)） 取回。

## 4. 想改某個功能，看哪裡

| 想改的事 | 看這些檔案 |
| --- | --- |
| 新增或修改 RPC 方法 | [`rpc/protocol.py`](rpc.md#coresrcreglyph_corerpcprotocolpy)（[src](../../core/src/reglyph_core/rpc/protocol.py)）、[`rpc/server.py`](rpc.md#coresrcreglyph_corerpcserverpy)（[src](../../core/src/reglyph_core/rpc/server.py)）、[`rpc/schema.py`](rpc.md#coresrcreglyph_corerpcschemapy)（[src](../../core/src/reglyph_core/rpc/schema.py)） |
| 數字格式（千分位、貨幣） | [`text/numbers.py`](workers-text.md#coresrcreglyph_coretextnumberspy)（[src](../../core/src/reglyph_core/text/numbers.py)） |
| 繁簡判定 | [`text/script.py`](workers-text.md#coresrcreglyph_coretextscriptpy)（[src](../../core/src/reglyph_core/text/script.py)） |
| OCR 讀錯、漏標點 | [`ocr/pipeline.py`](ocr.md#coresrcreglyph_coreocrpipelinepy)（[src](../../core/src/reglyph_core/ocr/pipeline.py)）、[`ocr/ppocr_onnx.py`](ocr.md#coresrcreglyph_coreocrppocr_onnxpy)（[src](../../core/src/reglyph_core/ocr/ppocr_onnx.py)） |
| 印章相關 | [`ocr/seals.py`](ocr.md#coresrcreglyph_coreocrsealspy)（[src](../../core/src/reglyph_core/ocr/seals.py)） |
| 替代字型挑選 | [`fonts/substitute.py`](fonts.md#coresrcreglyph_corefontssubstitutepy)（[src](../../core/src/reglyph_core/fonts/substitute.py)）、[`fonts/shape.py`](fonts.md#coresrcreglyph_corefontsshapepy)（[src](../../core/src/reglyph_core/fonts/shape.py)） |
| 字型掃描與索引 | [`fonts/index.py`](fonts.md#coresrcreglyph_corefontsindexpy)（[src](../../core/src/reglyph_core/fonts/index.py)） |
| 影像上新字的外觀（粗細、模糊、顆粒） | [`render/raster_edit.py`](render.md#coresrcreglyph_corerenderraster_editpy)（[src](../../core/src/reglyph_core/render/raster_edit.py)）、[`render/inverse.py`](render.md#coresrcreglyph_corerenderinversepy)（[src](../../core/src/reglyph_core/render/inverse.py)） |
| 背景修補 | [`render/inpaint.py`](render.md#coresrcreglyph_corerenderinpaintpy)（[src](../../core/src/reglyph_core/render/inpaint.py)）、[`render/patchmatch.py`](render.md#coresrcreglyph_corerenderpatchmatchpy)（[src](../../core/src/reglyph_core/render/patchmatch.py)） |
| 掃描 PDF 的影像讀寫 | [`document/raster.py`](document.md#coresrcreglyph_coredocumentrasterpy)（[src](../../core/src/reglyph_core/document/raster.py)） |
| 版本號、授權稽核、發佈檢查 | [`tools/version.py`](tools.md#toolsversionpy)（[src](../../tools/version.py)）、[`tools/license_audit.py`](tools.md#toolslicense_auditpy)（[src](../../tools/license_audit.py)）、[`tools/check_local_paths.py`](tools.md#toolscheck_local_pathspy)（[src](../../tools/check_local_paths.py)） |
| Windows 資料夾版的啟動 | [`packaging/windows_cross/sitecustomize.py`](tools.md#packagingwindows_crosssitecustomizepy)（[src](../../packaging/windows_cross/sitecustomize.py)） |

## 5. 讀程式前要知道的規則

- **不覆寫原檔**：所有輸出都是另存。
- **狀態可重播**：編輯是紀錄，不是直接累積在文件上；任何變動都從原始頁面重放。
- **座標**：影像子系統以外用 PDF 使用者空間（pt，原點左下）；`render/` 與 `ocr/` 內部用影像像素。
- **重工作不在派送執行緒**：渲染與 OCR 在行程池；長工作可取消（[`interrupt.check`](render.md#check)（[src](../../core/src/reglyph_core/render/interrupt.py#L36)））。
- **單一渲染器**：影像文字的預覽與匯出共用 [`render/text_renderer.py`](render.md#coresrcreglyph_corerendertext_rendererpy)（[src](../../core/src/reglyph_core/render/text_renderer.py)）。
- **離線**：OCR 只用 CPU 或 Core ML（[`ppocr_onnx._session`](ocr.md#_session)（[src](../../core/src/reglyph_core/ocr/ppocr_onnx.py#L53)））。

## 6. 用測試當範例

| 領域 | 測試 |
| --- | --- |
| RPC 與行程 | [`core/tests/test_rpc.py`](tests.md#coreteststest_rpcpy)（[src](../../core/tests/test_rpc.py)）、[`core/tests/test_phase1_core.py`](tests.md#coreteststest_phase1_corepy)（[src](../../core/tests/test_phase1_core.py)） |
| 原生 PDF 編輯 | [`core/tests/test_spike_a_edit.py`](tests.md#coreteststest_spike_a_editpy)（[src](../../core/tests/test_spike_a_edit.py)）、[`core/tests/test_edit_session.py`](tests.md#coreteststest_edit_sessionpy)（[src](../../core/tests/test_edit_session.py)）、[`core/tests/test_type1_fonts.py`](tests.md#coreteststest_type1_fontspy)（[src](../../core/tests/test_type1_fonts.py)） |
| 字型 | [`core/tests/test_fonts_phase4.py`](tests.md#coreteststest_fonts_phase4py)（[src](../../core/tests/test_fonts_phase4.py)） |
| OCR | [`core/tests/test_ocr_phase3.py`](tests.md#coreteststest_ocr_phase3py)（[src](../../core/tests/test_ocr_phase3.py)）、[`core/tests/test_ocr_seals.py`](tests.md#coreteststest_ocr_sealspy)（[src](../../core/tests/test_ocr_seals.py)） |
| 影像編輯 | [`core/tests/test_raster_phase6.py`](tests.md#coreteststest_raster_phase6py)（[src](../../core/tests/test_raster_phase6.py)）、[`core/tests/test_page_glyphs.py`](tests.md#coreteststest_page_glyphspy)（[src](../../core/tests/test_page_glyphs.py)）、[`core/tests/test_render_phase5.py`](tests.md#coreteststest_render_phase5py)（[src](../../core/tests/test_render_phase5.py)） |
| 安全（不遺失、不覆寫） | [`core/tests/test_session_safety.py`](tests.md#coreteststest_session_safetypy)（[src](../../core/tests/test_session_safety.py)） |
