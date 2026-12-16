# ReGlyph Python 原始碼說明

[English](en/README.md)

**第一次看，請從[導讀](guide.md)開始。**

涵蓋版本庫中全部 100 個 Python 檔案、959 個函式與方法、157 個類別。整體設計見 [架構規劃](../architecture-plan.md)。

## 怎麼讀

- 每個檔案先說明用途，再逐一列出類別、函式與方法：簽名、功能、以及它呼叫的專案內函式。
- 「呼叫」由原始碼語法樹自動整理，只列專案內的函式與類別（`模組.名稱` 表示來自其他模組，`self.名稱` 表示同一類別的方法），也包含當作參數傳出去的函式（例如交給執行緒或行程池）。標準函式庫與第三方套件不列；透過一般物件呼叫的方法（如 `session.save_as()`）無法從語法判斷型別，因此也不列。
- 座標：影像子系統以外一律是 PDF 使用者空間（pt，原點左下）。
- 這是版本 0.1.4 的快照；程式改動後需要一併更新。

## 主要流程

1. **啟動**：介面（Tauri）啟動 sidecar，`rpc.server.main` → `serve` 讀 stdin 的 JSON-RPC 請求，交給 `Server` 依方法類型在派送執行緒、執行緒池或圖磚行程池處理。
2. **開啟與顯示**：`session.open` 建立 `EditSession`；`page.render_tile` 排入優先序佇列，由 `workers.tiles.render_tile` 在行程中渲染，只回傳快取檔路徑。
3. **原生 PDF 文字編輯**：`edit.select` → `edit.preview` → `edit.commit`，由 `EditSession` 呼叫 `document.pdf.editor.PdfEditor` 改內容串流；缺字時用 `fonts.embed.FallbackFonts` 嵌入替代字型。
4. **掃描／影像文字編輯**：`ocr.at`／`ocr.page`（`workers.ocr` → `ocr.pipeline`）→ `fonts.match` 比對字型 → `render.fit`（`render.inverse`）→ `raster.preview`／`raster.commit`（`render.raster_edit.apply`：`inpaint` 抹舊字、`text_renderer` 畫新字）。
5. **存檔**：`session.save_as` 另存新檔（絕不覆寫原檔），可附 XMP 紀錄；專案檔保存編輯以便重播。

## 目錄

### [套件入口、命令列與 JSON-RPC 伺服器](rpc.md)

| 檔案 | 用途 |
| --- | --- |
| [`core/src/reglyph_core/__init__.py`](rpc.md#coresrcreglyph_core__init__py) | 套件入口，只定義版本號 `__version__`（由 `tools/version.py` 統一改寫）。 |
| [`core/src/reglyph_core/cli.py`](rpc.md#coresrcreglyph_coreclipy) | 命令列介面 `reglyph find / edit / info`。與桌面版用同一核心但沒有視窗；`edit` 絕不寫入輸入檔，先檢查每一筆符合結果，至少一筆可取代才輸出。結束碼：0 全部成功、2 有略過、1 錯誤。 |
| [`core/src/reglyph_core/model.py`](rpc.md#coresrcreglyph_coremodelpy) | 早期驗證階段（Spike A）使用的核心資料模型；座標一律為 PDF 使用者空間（pt，原點左下）。 |
| [`core/src/reglyph_core/rpc/__init__.py`](rpc.md#coresrcreglyph_corerpc__init__py) | 空的套件標記。 |
| [`core/src/reglyph_core/rpc/__main__.py`](rpc.md#coresrcreglyph_corerpc__main__py) | `python -m reglyph_core.rpc` 的入口，呼叫 `server.main()`。 |
| [`core/src/reglyph_core/rpc/protocol.py`](rpc.md#coresrcreglyph_corerpcprotocolpy) | 核心與介面共用的 JSON-RPC 方法目錄。每個方法的參數與結果用 Pydantic 模型只宣告一次；伺服器用它驗證輸入，`schema.py` 用它產生 TypeScript 型別。`METHODS` 列出所有方法及其執行類型（inline／thread／tile），`NOTIFICATIONS` 列出核心主動送出的通知。 |
| [`core/src/reglyph_core/rpc/schema.py`](rpc.md#coresrcreglyph_corerpcschemapy) | 由 `protocol.METHODS` 產生介面端的 TypeScript 型別檔；`--check` 可檢查檔案是否過期。遇到不支援的 JSON Schema 寫法會直接失敗。 |
| [`core/src/reglyph_core/rpc/server.py`](rpc.md#coresrcreglyph_corerpcserverpy) | 以換行分隔的 JSON-RPC 2.0 stdio 伺服器，作為 Tauri sidecar。主執行緒只讀取、驗證、分派；`thread` 方法在請求執行緒池執行（可回報進度、可取消）；圖磚由排程執行緒送進渲染行程池；OCR 在獨立行程池。stdout 只放 JSON-RPC，記錄寫到 stderr。 |

### [編輯工作階段](session.md)

| 檔案 | 用途 |
| --- | --- |
| [`core/src/reglyph_core/session/__init__.py`](session.md#coresrcreglyph_coresession__init__py) | 空的套件標記。 |
| [`core/src/reglyph_core/session/verify.py`](session.md#coresrcreglyph_coresessionverifypy) | 比對另存的檔案與原檔：修改所改變的區域以外的改變，以及沒有照修改改變的文字。 |
| [`core/src/reglyph_core/session/edit_session.py`](session.md#coresrcreglyph_coresessionedit_sessionpy) | `EditSession` 是介面做編輯的唯一入口。狀態是「原始文件＋有序的編輯紀錄」：任何變動都先把受影響頁面還原成原始內容，再依序重放已啟用的編輯，所以結果與操作路徑無關。原始檔永不寫入；渲染行程讀工作副本，頁面版本號告訴介面哪些圖磚要重抓。 |
| [`core/src/reglyph_core/session/xmp.py`](session.md#coresrcreglyph_coresessionxmppy) | 匯出檔的 XMP 編輯紀錄：只記版本、編輯次數與時間，不含文件內容；使用自有命名空間。 |

### [文件開啟、PDF 原生編輯與影像文件](document.md)

| 檔案 | 用途 |
| --- | --- |
| [`core/src/reglyph_core/document/__init__.py`](document.md#coresrcreglyph_coredocument__init__py) | 空的套件標記。 |
| [`core/src/reglyph_core/document/opener.py`](document.md#coresrcreglyph_coredocumentopenerpy) | 把檔案開成可檢視文件（PDF 或影像）。在請求執行緒池執行，因為大檔雜湊需要時間。 |
| [`core/src/reglyph_core/document/pdf/__init__.py`](document.md#coresrcreglyph_coredocumentpdf__init__py) | 空的套件標記。 |
| [`core/src/reglyph_core/document/pdf/content_stream.py`](document.md#coresrcreglyph_coredocumentpdfcontent_streampy) | 精簡的 PDF 內容串流斷詞器：找出文字繪製運算子（Tj、TJ、'、"）的字串運算元、精確位元組範圍與當時文字狀態，讓編輯器只改幾個位元組。 |
| [`core/src/reglyph_core/document/pdf/editor.py`](document.md#coresrcreglyph_coredocumentpdfeditorpy) | 原生 PDF 文字編輯。單位是一個文字繪製運算子：改寫其中一段連續字形，未改的字串保留原位元組，用 TJ 字距依版面模式定位。寧可拒絕也不猜：串流與 texttrace 不一致、缺字、超出可用空間。 |
| [`core/src/reglyph_core/document/pdf/font_codec.py`](document.md#coresrcreglyph_coredocumentpdffont_codecpy) | 每個字型的編碼輔助：位元組↔字碼↔Unicode、字形是否存在、寬度。支援簡單 TrueType、Type0 Identity、嵌入 CFF 的 Type1、未嵌入的標準拉丁字型；其他一律拒絕。 |
| [`core/src/reglyph_core/document/pdf/forms.py`](document.md#coresrcreglyph_coredocumentpdfformspy) | 把 Form XObject 裡的文字變成頁面自己的文字，外觀不變，讓它可以編輯。 |
| [`core/src/reglyph_core/document/pdf/mupdf_backend.py`](document.md#coresrcreglyph_coredocumentpdfmupdf_backendpy) | 早期驗證階段的 PyMuPDF 後端：點擊→字元與字型→改一個字→另存。只改一個字串運算元的位元組，不用 redaction。 |
| [`core/src/reglyph_core/document/raster.py`](document.md#coresrcreglyph_coredocumentrasterpy) | 存取頁面背後影像的像素（影像文件或掃描 PDF）。在影像原解析度上編輯；PDF 保留原影像物件位元組以便完全還原。 |

### [字型索引、比對、替代與嵌入](fonts.md)

| 檔案 | 用途 |
| --- | --- |
| [`core/src/reglyph_core/fonts/__init__.py`](fonts.md#coresrcreglyph_corefonts__init__py) | 空的套件標記。 |
| [`core/src/reglyph_core/fonts/embed.py`](fonts.md#coresrcreglyph_corefontsembedpy) | 為 PDF 子集字型缺少的字形，從完整安裝字型另做子集嵌入（Type0／Identity-H，保留 glyph ID），原子集不動；授權（fsType）不允許時拒絕。 |
| [`core/src/reglyph_core/fonts/index.py`](fonts.md#coresrcreglyph_corefontsindexpy) | 本機字型索引（SQLite）：就地讀取已安裝字型、絕不複製；增量重建；記錄名稱、字重、嵌入權限、度量與涵蓋字元。 |
| [`core/src/reglyph_core/fonts/match.py`](fonts.md#coresrcreglyph_corefontsmatchpy) | 掃描或影像文字的字型比對（層級 1–3）：硬性過濾→少量字快速比較→全部字元比分（SSIM 與 Chamfer 距離）；拉丁文行改以整詞比較。回傳前五名與第一、二名差距。 |
| [`core/src/reglyph_core/fonts/raster.py`](fonts.md#coresrcreglyph_corefontsrasterpy) | 字型比對用的小型單字渲染器（FreeType）。文件文字的預覽與匯出不用它。 |
| [`core/src/reglyph_core/fonts/shape.py`](fonts.md#coresrcreglyph_corefontsshapepy) | 量測字形輪廓，讓替代字型看起來像原字型：字級縮放、基線位移、以及是明體（橫細直粗）還是黑體。 |
| [`core/src/reglyph_core/fonts/substitute.py`](fonts.md#coresrcreglyph_corefontssubstitutepy) | 原字型未安裝或缺字時挑替代字型：同類別（明／黑／楷；serif／sans／等寬）、同字重、含全部字元且允許嵌入的知名內文字型；只依已安裝字型決定，重播編輯結果一致。 |

### [OCR](ocr.md)

| 檔案 | 用途 |
| --- | --- |
| [`core/src/reglyph_core/ocr/__init__.py`](ocr.md#coresrcreglyph_coreocr__init__py) | 空的套件標記。 |
| [`core/src/reglyph_core/ocr/models.py`](ocr.md#coresrcreglyph_coreocrmodelspy) | OCR 模型位置與執行後端：依序找 `REGLYPH_MODEL_DIR`、打包資料夾、原始碼樹的 `models/`；macOS 的辨識模型用 Core ML，其他用 CPU。 |
| [`core/src/reglyph_core/ocr/pipeline.py`](ocr.md#coresrcreglyph_coreocrpipelinepy) | PP-OCRv5 偵測＋辨識流程：影像進、文字行出（四邊形、文字、信心、逐字框，皆為影像像素）。含表格欄切分、半尺寸重讀、遺漏標點與千分位逗號還原、形近字詞庫修正；直書不辨識。 |
| [`core/src/reglyph_core/ocr/ppocr_onnx.py`](ocr.md#coresrcreglyph_coreocrppocr_onnxpy) | 以 ONNX Runtime 執行 PP-OCRv5 辨識與偵測；只允許 CPU 與 Core ML（拒絕雲端 provider）。輸出看到的字形，不做繁簡轉換。 |
| [`core/src/reglyph_core/ocr/seals.py`](ocr.md#coresrcreglyph_coreocrsealspy) | 讓 OCR 讀得到紅／藍印章下的文字（只改 OCR 輸入影像，不改文件），並判斷點到的是否為印章本身內容。 |

### [影像文字渲染、修補與編輯](render.md)

| 檔案 | 用途 |
| --- | --- |
| [`core/src/reglyph_core/render/__init__.py`](render.md#coresrcreglyph_corerender__init__py) | 空的套件標記。 |
| [`core/src/reglyph_core/render/inpaint.py`](render.md#coresrcreglyph_corerenderinpaintpy) | 把舊文字從背景移除：純色／漸層背景用逐通道平面模型加同分布雜訊；紋理背景用仿製印章（clone stamp），不行再用 PatchMatch；仍接不上紋理就拒絕。表格線與底線受保護。 |
| [`core/src/reglyph_core/render/interrupt.py`](render.md#coresrcreglyph_corerenderinterruptpy) | 影像編輯的中途取消與草稿品質（以執行緒為範圍）：打字時取消舊預覽；提交與重播一律全品質。 |
| [`core/src/reglyph_core/render/inverse.py`](render.md#coresrcreglyph_corerenderinversepy) | 反向渲染：找出能重現影像中某行字的參數。直接量顏色、旋轉、模糊、位置；再以 Nelder-Mead 最佳化字級、水平縮放、字距；最後選字重並以灰階誤差重排候選。 |
| [`core/src/reglyph_core/render/layout.py`](render.md#coresrcreglyph_corerenderlayoutpy) | 決定新文字放哪裡：靠左、靠右、置中、對齊小數點或塞進原寬度；超出可用空間時回報 `overflow_px`。 |
| [`core/src/reglyph_core/render/patchmatch.py`](render.md#coresrcreglyph_corerenderpatchmatchpy) | 以 PatchMatch 做範例式補洞（content-aware fill），純 NumPy／OpenCV、同種子結果相同；只改洞內像素。 |
| [`core/src/reglyph_core/render/raster_edit.py`](render.md#coresrcreglyph_corerenderraster_editpy) | 影像中單行文字的替換：抹舊字、決定位置、畫新字。只動有變的字元；同字數的數字修改逐格替換；優先從本行／本頁複製字形；印章文字或章下文字拒絕。結果可重現。 |
| [`core/src/reglyph_core/render/text_renderer.py`](render.md#coresrcreglyph_corerendertext_rendererpy) | 影像／掃描文字唯一的渲染器：HarfBuzz 排版、FreeType 光柵化（4 倍超取樣、無 hinting）；預覽與匯出共用。原生 PDF 文字不在此畫。 |

### [工作行程與文字處理](workers-text.md)

| 檔案 | 用途 |
| --- | --- |
| [`core/src/reglyph_core/text/__init__.py`](workers-text.md#coresrcreglyph_coretext__init__py) | 空的套件標記。 |
| [`core/src/reglyph_core/text/normalize.py`](workers-text.md#coresrcreglyph_coretextnormalizepy) | 搜尋用正規化：一對一字元對映（不間斷空白、各式連字號、全形），位置不變；只用於比對，不改儲存內容。 |
| [`core/src/reglyph_core/text/pattern.py`](workers-text.md#coresrcreglyph_coretextpatternpy) | 在正規化文字上做規則運算式搜尋；取代範本以原始文字填入。 |
| [`core/src/reglyph_core/text/regex_worker.py`](workers-text.md#coresrcreglyph_coretextregex_workerpy) | 在有時間限制的子行程中做規則運算式搜尋，無止盡回溯的樣式不會讓核心卡住。 |
| [`core/src/reglyph_core/text/numbers.py`](workers-text.md#coresrcreglyph_coretextnumberspy) | 數字編輯模式：沿用原數字的寫法（千分位、小數位、貨幣符號、百分比、負號樣式、全形）；不默默四捨五入。 |
| [`core/src/reglyph_core/text/script.py`](workers-text.md#coresrcreglyph_coretextscriptpy) | 判斷文字是繁體或簡體，並把另一字體的字標為低信心（附對應字）；不做任何轉換。 |
| [`core/src/reglyph_core/workers/__init__.py`](workers-text.md#coresrcreglyph_coreworkers__init__py) | 空的套件標記。 |
| [`core/src/reglyph_core/workers/ocr.py`](workers-text.md#coresrcreglyph_coreworkersocrpy) | OCR 工作行程：每個 worker 載一次模型；渲染指定頁面區域、辨識，座標轉回 PDF user space。 |
| [`core/src/reglyph_core/workers/tile_cache.py`](workers-text.md#coresrcreglyph_coreworkerstile_cachepy) | 有容量上限的圖磚快取目錄，依最近使用時間（mtime）淘汰。 |
| [`core/src/reglyph_core/workers/tiles.py`](workers-text.md#coresrcreglyph_coreworkerstilespy) | 圖磚渲染 worker：PyMuPDF 非執行緒安全，各行程自開文件；結果寫到快取目錄，RPC 只回路徑。 |

### [工具與打包腳本](tools.md)

| 檔案 | 用途 |
| --- | --- |
| [`packaging/reglyph_core_main.py`](tools.md#packagingreglyph_core_mainpy) | macOS 打包版 core 的進入點（由 `packaging/macos/reglyph-core.sh` 以內附的 CPython 啟動）：無參數是 JSON-RPC sidecar，帶 `cli.COMMANDS` 中的子命令是命令列工具。 |
| [`packaging/smoke_sidecar.py`](tools.md#packagingsmoke_sidecarpy) | 建好的 sidecar 冒煙測試：在中文名稱的資料夾改 PDF 與圖片、OCR、另存並讀回、確認 core 結束後沒有殘留的工作程序、執行命令列。只用標準函式庫。 |
| [`packaging/windows_cross/entry.py`](tools.md#packagingwindows_crossentrypy) | 空檔：供 py2bin 分析用；實際啟動由 sitecustomize.py 負責。 |
| [`packaging/windows_cross/sitecustomize.py`](tools.md#packagingwindows_crosssitecustomizepy) | 在 macOS 組出的 Windows 資料夾中啟動 core（ADR 0005）：嵌入式 Python 啟動時匯入此檔；worker 行程則照常當一般 Python。 |
| [`tools/bench.py`](tools.md#toolsbenchpy) | core 熱點效能基準（圖磚、反向渲染、中文與拉丁字型比對）；可存本機基準，慢超過 15% 回傳 3。 |
| [`tools/check_local_paths.py`](tools.md#toolscheck_local_pathspy) | 發佈檔若含建置機器的家目錄或專案路徑就失敗；會看資料夾、zip 與 tar.gz 內部。 |
| [`tools/convert_models/convert.py`](tools.md#toolsconvert_modelsconvertpy) | 建置期：下載 PP-OCRv5 Paddle 模型並轉 ONNX，寫入 manifest（來源、版本、SHA-256、授權）。 |
| [`tools/convert_models/verify.py`](tools.md#toolsconvert_modelsverifypy) | 腳本（無函式）：用隨機輸入比較 Paddle 與 ONNX 輸出差異。 |
| [`tools/fetch_fonts.py`](tools.md#toolsfetch_fontspy) | 下載隨程式附帶的開放授權字型到 `fonts/bundled/`，依 manifest 固定的 SHA-256 驗證。 |
| [`tools/fetch_vc_runtime.py`](tools.md#toolsfetch_vc_runtimepy) | 從微軟可轉散發安裝檔取出 VC++ 執行庫 DLL（不執行安裝檔，雜湊固定），供 macOS 組 Windows 版。 |
| [`tools/gen_script_tables/gen_script_tables.py`](tools.md#toolsgen_script_tablesgen_script_tablespy) | 由 OpenCC 字表產生繁／簡專用字對照 `script_tables.json`（只用於偵測，不轉換）。 |
| [`tools/gen_testset/gen_dataset.py`](tools.md#toolsgen_testsetgen_datasetpy) | 產生第 10 階段合成測試資料集（掃描行、原生 PDF、理想編輯結果與標註）。 |
| [`tools/gen_testset/gen_spike_a.py`](tools.md#toolsgen_testsetgen_spike_apy) | Spike A 用合成 PDF：同內容兩種字型嵌入方式（TrueType 簡單字型、CFF Identity-H），刻意不含數字 9。 |
| [`tools/gen_testset/gen_spike_b.py`](tools.md#toolsgen_testsetgen_spike_bpy) | Spike B 用 300 頁合成 PDF（文字、表格、向量圖、圖片）。 |
| [`tools/gen_testset/gen_spike_c.py`](tools.md#toolsgen_testsetgen_spike_cpy) | Spike C 用合成文字行影像（繁／簡、多字型、多 dpi、可劣化），供 OCR 準確度測試。 |
| [`tools/gen_testset/gen_spike_d.py`](tools.md#toolsgen_testsetgen_spike_dpy) | Spike D 用合成掃描頁與標準答案：繁中報價單（表格、印章）、英文信（標誌）、花紋紙上的繳費通知。 |
| [`tools/license_audit.py`](tools.md#toolslicense_auditpy) | 授權稽核與 SBOM：收集 Python、Rust、JS、模型等出貨元件，檢查是否與 AGPL-3.0 相容，並產生第三方授權文字。 |
| [`tools/updater_manifest.py`](tools.md#toolsupdater_manifestpy) | 寫更新清單 latest.json（每平台一筆下載網址與簽章）。 |
| [`tools/version.py`](tools.md#toolsversionpy) | 全專案單一版本號：檢查一致或一次寫入所有檔案。 |

### [效能與準確度評估](bench.md)

| 檔案 | 用途 |
| --- | --- |
| [`core/bench/bench_spike_a.py`](bench.md#corebenchbench_spike_apy) | Spike A 計時：命中測試、記憶體內編輯與區域預覽、匯出。 |
| [`core/bench/bench_spike_c.py`](bench.md#corebenchbench_spike_cpy) | Spike C：PP-OCRv5 ONNX 辨識準確度（CER、繁簡互換）與速度。 |
| [`core/bench/eval_dataset.py`](bench.md#corebencheval_datasetpy) | 第 10 階段評估：用產品本身的程式路徑量 OCR CER、繁簡互換、框 IoU、字型辨識、版面不變性、影像編輯結果與物件保存。 |
| [`core/bench/spike_d_rebuild.py`](bench.md#corebenchspike_d_rebuildpy) | Spike D：把掃描頁拆成背景與文字物件，重建成分層 PDF（原像素／字型）與 SVG，並和對照組比較外觀與文字。 |

### [測試](tests.md)

| 檔案 | 用途 |
| --- | --- |
| [`core/tests/__init__.py`](tests.md#coretests__init__py) | 空的套件標記。 |
| [`core/tests/conftest.py`](tests.md#coretestsconftestpy) | pytest 共用 fixture：產生 Spike A 測試 PDF。 |
| [`core/tests/dotmatrix.py`](tests.md#coretestsdotmatrixpy) | 測試輔助：合成點陣印表機輸出的照片。 |
| [`core/tests/test_cli_entry.py`](tests.md#coreteststest_cli_entrypy) | 打包版 core 對每個子命令都執行命令列。 |
| [`core/tests/test_content_stream.py`](tests.md#coreteststest_content_streampy) | 內容串流 tokenizer 與字型編碼解析。 |
| [`core/tests/test_dot_matrix.py`](tests.md#coreteststest_dot_matrixpy) | 細字／點陣字：向同頁借字並匹配筆畫粗細與濃度。 |
| [`core/tests/test_edit_rpc.py`](tests.md#coreteststest_edit_rpcpy) | 原生 PDF 編輯的 JSON-RPC 流程。 |
| [`core/tests/test_edit_session.py`](tests.md#coreteststest_edit_sessionpy) | EditSession 的原生 PDF 編輯行為。 |
| [`core/tests/test_fonts_phase4.py`](tests.md#coreteststest_fonts_phase4py) | 字型索引、缺字替代嵌入、字型比對。 |
| [`core/tests/test_fuzz.py`](tests.md#coreteststest_fuzzpy) | 模糊測試。 |
| [`core/tests/test_line_trim.py`](tests.md#coreteststest_line_trimpy) | OCR 框吃到旁邊符號的裁切、墨色加深、漢字搬用等。 |
| [`core/tests/test_local_paths.py`](tests.md#coreteststest_local_pathspy) | 發佈檔路徑檢查。 |
| [`core/tests/test_numbers.py`](tests.md#coreteststest_numberspy) | 數字格式保留。 |
| [`core/tests/test_ocr.py`](tests.md#coreteststest_ocrpy) | PP-OCRv5 辨識器：繁簡照原樣讀。 |
| [`core/tests/test_ocr_commas.py`](tests.md#coreteststest_ocr_commaspy) | 千分位逗號還原。 |
| [`core/tests/test_ocr_phase3.py`](tests.md#coreteststest_ocr_phase3py) | OCR pipeline、繁簡旗標與 ocr.* RPC。 |
| [`core/tests/test_ocr_seals.py`](tests.md#coreteststest_ocr_sealspy) | 讀印章下的文字。 |
| [`core/tests/test_page_cache.py`](tests.md#coreteststest_page_cachepy) | 頁面解析快取上限。 |
| [`core/tests/test_page_glyphs.py`](tests.md#coreteststest_page_glyphspy) | 借用本頁字形、全形字元、取字品質、印章與彩色底。 |
| [`core/tests/test_phase1_core.py`](tests.md#coreteststest_phase1_corepy) | 協定驗證、開檔錯誤、取消、圖磚快取上限、行程生命週期。 |
| [`core/tests/test_picture_edit.py`](tests.md#coreteststest_picture_editpy) | 原生頁上的圖片（網頁 logo）改字：寫回自己的影像物件、各種色彩空間、不能就地修改的原因。 |
| [`core/tests/test_raster_phase6.py`](tests.md#coreteststest_raster_phase6py) | 影像與掃描 PDF 的文字編輯。 |
| [`core/tests/test_raster_replay_cache.py`](tests.md#coreteststest_raster_replay_cachepy) | 重播快取、預覽中途取消、草稿不影響存檔。 |
| [`core/tests/test_release_tools.py`](tests.md#coreteststest_release_toolspy) | 發佈工具。 |
| [`core/tests/test_render_phase5.py`](tests.md#coreteststest_render_phase5py) | 文字渲染、反向渲染、版面、重排名。 |
| [`core/tests/test_rpc.py`](tests.md#coreteststest_rpcpy) | sidecar 的 JSON-RPC 與不阻塞派送。 |
| [`core/tests/test_script.py`](tests.md#coreteststest_scriptpy) | 繁簡判定。 |
| [`core/tests/test_search_phase7.py`](tests.md#coreteststest_search_phase7py) | 搜尋、批次取代、CLI。 |
| [`core/tests/test_session_safety.py`](tests.md#coreteststest_session_safetypy) | 編輯安全：同檔副本、關閉等待、RPC 不可覆寫文件。 |
| [`core/tests/test_spike_a_edit.py`](tests.md#coreteststest_spike_a_editpy) | Spike A：點擊、換一個數字、另存。 |
| [`core/tests/test_stdio_encoding.py`](tests.md#coreteststest_stdio_encodingpy) | stdio 一律 UTF-8。 |
| [`core/tests/test_type1_fonts.py`](tests.md#coreteststest_type1_fontspy) | Type 1 字型編輯、替代字型、字型偏好、尺寸匹配。 |
| [`core/tests/test_type3_fonts.py`](tests.md#coreteststest_type3_fontspy) | Type3 字型（Chrome 寫入）：讀取、頁上其他文字不被擋、用字型自己的字形編輯、缺字說明。 |
| [`core/tests/test_windows_startup.py`](tests.md#coreteststest_windows_startuppy) | Windows 資料夾啟動方式（以本機直譯器模擬）。 |
| [`core/tests/test_worker_exit.py`](tests.md#coreteststest_worker_exitpy) | core 以 `os._exit` 結束時，渲染與 OCR 工作程序也跟著結束。 |
| [`core/tests/test_word_pdf.py`](tests.md#coreteststest_word_pdfpy) | Word 匯出的 PDF（無 ToUnicode、寬度 0）。 |
