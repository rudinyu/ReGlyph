# ReGlyph 設計審查：架構、保護與限制

[English](en/design-review.md)

日期：2026-12-03 · 範圍：`main` 於 PR #15 合併後（5b34f5e）· 依據：`docs/architecture-plan.md`、ADR 0001–0003、程式碼

這份文件說明三件事：程式怎麼組成、哪些保護真的寫在程式裡、目前做不到什麼。最後一節是審查發現的問題與建議。

## 1. 架構圖

```mermaid
flowchart LR
  subgraph UI["介面（Tauri WebView，React + TypeScript）"]
    DV["DocumentView / PageView<br/>只顯示磚塊圖片，不畫文件文字"]
    EP["EditPopover（原生 PDF）<br/>OcrPopover（圖片、掃描檔）"]
    SP["SearchPanel / HistoryPanel"]
  end

  subgraph Shell["Tauri 外殼（Rust）"]
    CC["core_client.rs<br/>啟動並監看 sidecar、轉送 JSON-RPC"]
    OF["open_files.rs、menu.rs"]
    UP["updates.rs<br/>簽章更新，只取版本資訊"]
  end

  subgraph Core["Python 核心 sidecar（stdio JSON-RPC 2.0）"]
    D["dispatch 執行緒<br/>驗證參數，只做 inline 小事"]
    RQ["request 執行緒池（4）<br/>開檔、編輯、存檔、字型比對、影像修改"]
    SCH["tile 排程器"]
    RP["渲染程序池（spawn）"]
    OP["OCR 程序池（spawn）"]
    ES["EditSession<br/>原檔＋修改紀錄，重播得到結果"]
  end

  subgraph Disk["本機磁碟（不上傳）"]
    SRC[("使用者原檔：唯讀")]
    WC[("工作副本、磚塊快取、OCR 快取")]
    PRJ[(".reglyph 專案、當機復原")]
    OUT[("另存新檔")]
    FI[("字型索引 SQLite")]
  end

  UI <-->|"invoke / event"| Shell
  CC <-->|"stdin / stdout"| D
  D --> RQ
  D --> SCH --> RP
  RQ --> OP
  RQ --> ES
  ES -->|"讀"| SRC
  ES -->|"寫"| WC
  ES -->|"寫"| PRJ
  ES -->|"寫"| OUT
  RQ --> FI
  RP -->|"讀工作副本，寫磚塊"| WC
  Shell -->|"直接讀磚塊檔"| WC
```

### 1.1 核心模組

| 套件 | 模組 | 職責 |
| --- | --- | --- |
| `document/` | `opener`、`pdf/editor`、`pdf/content_stream`、`pdf/font_codec`、`pdf/mupdf_backend`、`raster` | 開檔與判斷類型；在內容串流中替換文字（保留內嵌字型與字距、補缺字、寫入寬度）；影像物件原地改寫與還原 |
| `fonts/` | `index`、`match`、`embed`、`raster` | 本機字型索引；依 OCR 字框比對字型（第 0–4 級）；嵌入子集 |
| `ocr/` | `pipeline`、`ppocr_onnx`、`seals`、`models` | PP-OCRv5（ONNX，CPU 或 Core ML）；欄位切分、標點還原、字距拉開的詞；讀印章下的字 |
| `render/` | `text_renderer`、`inverse`、`layout`、`raster_edit`、`inpaint`、`patchmatch` | FreeType＋HarfBuzz 渲染（預覽與輸出共用）；反推字級、字寬、旋轉、模糊、顏色；影像改字與背景修補 |
| `session/` | `edit_session`、`xmp` | 唯一的編輯入口：選取、預覽、提交、復原、重播、專案、另存 |
| `text/` | `numbers`、`normalize`、`script` | 數字格式保留；搜尋正規化；繁簡判斷與標示（不自動轉換） |
| `rpc/` | `server`、`protocol`、`schema` | 方法表（Pydantic 模型產生 TypeScript 型別）、執行緒模型、取消與進度 |
| `workers/` | `tiles`、`tile_cache`、`ocr` | 程序池內執行的渲染與 OCR |

### 1.2 兩條修改路徑

**原生 PDF**（文字是物件）：
1. `edit.select` 找出點到的文字運算子。
2. `edit.preview`、`edit.commit` 進入 `PdfEditor.replace`，在內容串流中替換，沿用原字型；缺字改用本機字型補位。
3. 頁面還原成原始內容串流，再依序重播所有啟用的修改。
4. 另存：一般 PDF 用 garbage collect 存檔；已簽章的 PDF 保留原修訂，以增量方式附加修改。

**圖片與掃描檔**（文字是像素）：
1. `ocr.page`、`ocr.at`：OCR 讀取的影像會先把印章顏色變透明，原檔不動。
2. `fonts.match` 選字型，`render.fit` 反推字級、字寬、旋轉、模糊、顏色。
3. `raster.preview` 與 `raster.commit` 依序檢查：
   - **印章檢查**：要改的字在印章下就拒絕（`stamp`）。
   - **擦除舊字**：只擦改變的字，相同長度時逐字擦除。
   - **補背景**，依序嘗試：平面模型加顆粒 → 複製修補 → PatchMatch → 補不好就拒絕（`complex_background`）。
   - **畫新字**：同一文件裡出現過的字優先取自原圖，否則用 FreeType 渲染；以色彩增值混合，並加上紙張顆粒。
4. 修改寫回影像（PDF 內的影像物件原地改寫，原始位元組保留以便還原）。

## 2. 保護（程式碼裡實際做到的）

| 保護 | 做法 | 位置 |
| --- | --- | --- |
| 不覆寫原檔 | 編輯都在工作副本上進行，原檔只讀；另存時解析符號連結並以 `samefile` 比對（硬連結、macOS 大小寫不同都擋下），也不能存進工作資料夾；介面一律用另存新檔對話框 | `session/edit_session.py` `save_as`、`ui/src/App.tsx`；缺口見 4.6 |
| 已簽章 PDF | 開檔時標示 `is_signed`；第一次修改（單筆、全部取代、影像修改）前必須確認警告；另存時保留簽章修訂的原始位元組，修改以增量方式附加 | `rpc/server.py`（`edit.commit`、`edit.replace_all`、`raster.commit`）、`edit_session.py` `save_as`；缺口見 4.6 |
| 印章、印鑑下的字不可修改 | 修改範圍有彩色印泥（不在紙色到墨色的混色線上）時回傳 `stamp`；預覽、提交、專案重播都經過同一個檢查；搜尋與全部取代只處理原生文字 | `render/raster_edit.py` `_under_stamp`；缺口見 4.6 |
| 不提供去章、搬章、接續防偽底紋 | 沒有這些功能；紋理修補不針對防偽圖案調校；彩色圖形壓在字上時一律拒絕 | ADR 0002、0003 |
| OCR 去除印章只影響 OCR 輸入 | 只在 OCR 讀取的影像中把印泥變透明，文件與存檔不變 | `ocr/seals.py`；`test_ocr_seals.py` 驗證 |
| 修改範圍外的像素不變 | 只擦、只畫改變的字；評估量測修改行以外 0 個像素改變 | `raster_edit.py`、`core/bench/eval_dataset.py` |
| 不猜測 | 舊修改找不到原文字時回報衝突；背景補不好時拒絕；OCR 不確定的字加底線並列出候選字 | `edit_session.py`、`inpaint.py`、`ocr/pipeline.py` |
| 繁簡不自動轉換 | OCR 只標示疑似繁簡互換並列出候選，不轉換；會造成繁簡互換的重讀結果不採用；OpenCC 不打包；搜尋只折疊全半形與空白，不折疊繁簡 | `text/script.py`、`ocr/pipeline.py` `_swaps_script`、`text/normalize.py`、`packaging/reglyph-core.spec` |
| 完全離線 | 核心、介面、外殼都沒有網路程式碼，唯一例外是更新：不帶參數的 GET 取得版本資訊，預設不自動檢查；WebView 的 CSP 只允許 `ipc:`；ONNX Runtime 只用 CPU 或 Core ML 執行器 | `src-tauri/src/updates.rs`、`src-tauri/tauri.conf.json`、`ocr/models.py` |
| 文件文字不由 WebView 繪製 | 介面只顯示核心渲染的磚塊圖片；預覽與輸出共用同一個渲染器 | `ui/src/canvas`、`render/text_renderer.py` |
| 重工作不在介面或 dispatch 執行緒 | 渲染與 OCR 在程序池，其餘在 request 執行緒池；dispatch 只做 inline 的小事 | `rpc/server.py` |
| 字型授權 | 只附帶 OFL／Apache 字型；系統字型只在使用者電腦上讀取，不打包 | `docs/dependencies.md`、`tools/license_audit.py` |
| 當機復原 | 每次修改後自動存專案，下次開檔時詢問是否恢復 | `edit_session.py` `_autosave` |
| 修改紀錄 | 另存 PDF 時在 XMP 寫入由 ReGlyph 修改的紀錄（可關閉） | `session/xmp.py` |
| 授權稽核 | 每次本機檢查都比對所有相依套件的授權，並產生 SBOM | `tools/license_audit.py`、`tools/check.sh` |

## 3. 限制

### 原生 PDF
- 只能在同一個文字運算子內選取與替換；跨運算子的選取、Form XObject 裡的文字、Type 3 字型、向量外框文字不支援，會明確拒絕。
- 不支援段落重排與自動換行；替換後太長會回報超出，或依版面模式調整（保留開頭、保留結尾、小數點對齊、縮放到框內）。
- 不支援直排中文。
- 修改已簽章的 PDF 會讓原簽章對新內容失效；App 只能保留原簽章修訂並提出警告，無法讓簽章繼續有效。

### 圖片與掃描檔
- 一次修改一行；同一行內只動改變的字。
- 背景：素色、漸層、紙張紋理可以修補；照片、和墨水一樣深的大塊色斑會拒絕。斑紋很重的紙張補出來會稍微偏亮。
- 彩色印章或圖形壓在要改的字上時拒絕修改。
- 原字型沒有安裝時改用最接近的字型，筆畫粗細可能和原字略有不同；中文字型比對比拉丁字型不可靠（第 6 節）。
- 解析度：300 dpi 最好（讀回 98.7%、相似度 94.0%），150 dpi 明顯較差（94.0%、69.3%）。

### OCR
- 支援繁中、簡中、英數；不支援直排、手寫、彎曲文字（包括印章外圈的字）。
- 讀印章下的字只處理紅色與藍色、有外圈或外框的印章；黑色印章或沒有外框的印章不處理。目前只用合成的印章驗證過。

### 效能與環境
- 紋理紙上改一個完整數字約 1.4 秒（只改一位數不到 0.1 秒）；字型比對每行約 0.6–1.1 秒。
- 沒有 GPU 加速（只用 CPU 或 Core ML），也不需要。
- 發行前仍需：公證（macOS）、Windows 程式碼簽章、更新金鑰、律師授權審閱、真實文件驗收測試。

## 4. 審查發現與建議

依嚴重程度排列。「已確認」表示讀過程式碼並找到具體位置。

### 4.1 同一頁的影像修改每次都全部重跑（已確認，影響效能；PR #19 已修）

**問題**：`EditSession._apply_records`（`session/edit_session.py`）每次提交、復原或切換一個修改，都會把該頁還原成原圖，再依序重跑該頁所有的影像修改。每次重跑都要完整執行 `raster_edit.apply`，包括字型字庫、擦除與背景修補；紋理紙上每個修改最多約 1.4 秒。

**影響**：同一頁改 10 處後，再改一處就要約 14 秒。整個工作階段的時間隨修改數平方成長。

**建議**：快取每個影像修改套用後的頁面像素，以「修改紀錄的前綴雜湊」為鍵。只有改動點之後的修改需要重跑，前面的直接取快取。

### 4.2 影像預覽開始執行後無法取消，而且會排隊（已確認，影響手感；PR #19 已修）

**問題**：
- `rpc_raster_preview` 只在開始前檢查一次取消；`raster_edit.apply` 與 PatchMatch 執行中不會檢查。
- 預覽期間持有文件鎖（`editor.lock`）。

**影響**：使用者連續打字時，每個已經開始的預覽都會跑完，後面的預覽在鎖上排隊，畫面會落後好幾秒。

**建議**：把 `cancelled` 回呼傳進 `apply` 和 `patchmatch.fill`，在每一圈與每輪細修之間檢查（字型比對已經這樣做）。

### 4.3 字型比對與影像修改在主程序的執行緒中執行（已確認，風險中低）

**問題**：渲染和 OCR 都在獨立程序，但字型比對、反推與影像修改在 request 執行緒中執行，跟 dispatch 共用 GIL。NumPy 多半會釋放 GIL，但純 Python 迴圈（例如 PatchMatch 的每圈處理）會讓 inline 方法（`view.set_visible`、`ping`）回應變慢。

**建議**：量測重工作期間 inline 方法的延遲。超過約 50 ms，就把 `raster.*` 與 `fonts.match` 移到程序池。

### 4.4 舊專案在新版本重播時，影像結果可能不同（已確認，影響低）

**問題**：專案只存修改參數，不存演算法版本。PatchMatch 這類改進會讓同一份 `.reglyph` 在新版本重播出不同的像素。結果仍然固定，也只影響修改範圍內，但和當初看到的不完全一樣。

**建議**：修改紀錄加上影像演算法版本；版本不同時在歷史面板標示「以新版本重新產生」。

### 4.5 印章檢查與 OCR 印章偵測是兩套規則（已確認，影響低）

**問題**：
- 修改時的檢查 `_under_stamp`：修改範圍內，偏離紙色到墨色混色線的飽和像素超過 3% 就拒絕，任何顏色都算。
- OCR 的 `seals.find`：只認紅色和藍色、有外圈或外框的大形狀。

兩者目的不同（一個寧可多擋，一個寧可少動），但規則分散，容易在只改一邊時不一致。

**建議**：兩個函式的說明互相註明這個差異，並加測試：OCR 會把印章變透明的情況，修改時一定會被 `_under_stamp` 擋下。

### 4.6 規則落實稽核（獨立審查，主要項目已讀程式碼確認）

另一個獨立的審查者逐條檢查 專案的硬性規則。標「已確認」的項目，我也讀過程式碼確認；其餘來自該審查，位置都有標出。

**規則本身大致做到了：**
- 不覆寫原檔、已簽章 PDF 確認與增量儲存、離線、繁簡不轉換、core 不引用介面、只附帶 OFL／Apache 字型、座標使用 PDF 使用者空間，都有實際的程式碼。
- 印章檢查也涵蓋了專案重播。

**缺口，依嚴重程度：**

| # | 嚴重度 | 問題 | 情境 | 位置 |
| --- | --- | --- | --- | --- |
| 1 | 高（已確認，PR #17 已修） | 同內容、不同路徑的檔案會頂替已開啟的工作階段 | 開啟 a.pdf 並修改，再開一份位元組相同的 b.pdf：a 的工作階段被取代，沒存的修改無法再取得，兩者共用同一個復原檔 | `rpc/server.py` `rpc_session_open`、`_recovery_path` |
| 2 | 高（已確認，PR #17 已修） | 關閉文件時沒有取得文件鎖 | 修改、重播或另存還在執行時關閉文件：MuPDF 文件已被關閉，進行中的操作會出錯或寫出不完整的檔案 | `rpc/server.py` `rpc_session_close`、`edit_session.py` `close` |
| 3 | 高（已確認，PR #17 已修） | `bench.write_report` 可寫入任何路徑，不檢查是否為原檔 | 這是效能測試用的方法，但外殼會轉送任何方法名稱；指向原檔就會覆寫原檔 | `rpc/server.py` `rpc_bench_write_report`、`src-tauri/src/main.rs` |
| 4 | 中（已確認） | 已簽章警告的確認狀態取自專案檔 | 開啟一份 `signature_warning_acknowledged: true` 的 `.reglyph`：修改直接套用到已簽章的 PDF，不再詢問，之後的修改也不詢問 | `rpc/server.py` `project.open`、`project.recover`；`edit_session.py` `load_records` |
| 5 | 中（已確認） | 印章檢查在墨水很少時放行 | 一行的墨水像素少於 20 個（例如很短、很淡的字）時，`_line_ink_color` 回傳 None，`_under_stamp` 直接判定沒有印章 | `render/raster_edit.py` `_line_ink_color`、`_under_stamp` |
| 6 | 中 | 印章檢查只看擦除的範圍，不看新字畫到的範圍 | 新字比舊字長（允許超出時），可能畫到行旁邊的印章上；重播一律允許超出 | `raster_edit.py`、`edit_session.py` `_apply_records` |
| 7 | 中 | 同一頁影像第一次載入時沒有上鎖 | 兩個執行緒同時載入同一頁，後寫入的覆蓋前一個，工作副本可能顯示未修改的像素 | `rpc/server.py` `_raster_fit`、`edit_session.py` `page_image` |
| 8 | 中 | 影像寫回時丟掉 `/SMask`、`/Decode`、ICC 或 CMYK 色彩空間；共用的影像物件會在所有頁面一起改變 | 掃描 PDF 用 CMYK 或遮罩影像，或同一張圖出現在多頁 | `document/raster.py` `write_back` |
| 9 | 中 | 每個工作階段的記憶體沒有上限 | 長的掃描 PDF：每頁保留兩份全解析度陣列與擬合結果，不會釋放 | `edit_session.py` `_images`、`fits` |
| 10 | 低 | 只用 `/SigFlags` 判斷是否已簽章 | 有簽章、但 `/SigFlags` 不正確的 PDF 會被當成未簽章，整份重寫 | `edit_session.py` `is_signed`、`document/opener.py` |
| 11 | 低 | 另存已簽章 PDF 時重新讀取原檔，沒有比對開檔時的雜湊 | 開檔後原檔被別的程式改過，修改會附加到不同的內容上 | `edit_session.py` `save_as` |
| 12 | 低 | 另存失敗時，暫存檔留在輸出位置旁邊 | 磁碟已滿等錯誤 | `edit_session.py` `save_as` |
| 13 | 低 | `fonts.status` 在 dispatch 執行緒上開 SQLite（等待最多 30 秒）；字型索引重建期間可能卡住 dispatch | 重建字型索引的同時查詢狀態 | `fonts/index.py` |
| 14 | 低 | 復原檔與 OCR 快取以明文保存文件文字，且不會清除 | 共用電腦 | `rpc/server.py`（recovery、OCR 快取） |
| 15 | 低 | SQLite 連線用完沒有關閉；內部錯誤訊息（可能含檔案路徑）回傳給介面 | — | `fonts/index.py`、`rpc/server.py` |

另外，OCR 的詞庫校正（例如「騰」改為「謄」）會改變讀到的字。這不是繁簡轉換：改過的字有標示，信心值上限 0.79，使用者看得到。

## 5. 建議的處理順序

1. **4.6 的 #1–#3**：工作階段頂替、關閉競態、`bench.write_report` 寫入任意路徑。已在 PR #17 修正：每個檔案各自是一份文件，關閉時等進行中的工作完成，效能報告只寫入啟動時指定的檔案。
2. **4.6 的 #4–#6**：簽章確認不從專案檔繼承；印章檢查在墨水不足時拒絕，而不是放行；新字畫到的範圍也要檢查。
3. **4.1、4.2**：影像修改快取與可取消的預覽。已在 PR #19 修正：修改只重跑改變之後的部分，預覽後提交直接用預覽結果（紋理紙上第 4–6 次提交從 1.3–2.4 秒降到 0.1 秒，復原從 1.3 秒降到 0.1 秒，存出的影像完全相同）；預覽在文字改變時中途停止，打字時先顯示草稿。
4. 其餘中低項目排入第 2 版前處理。
