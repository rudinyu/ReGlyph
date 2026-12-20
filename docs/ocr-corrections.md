# 修正辨識與修正記錄：設計、程式流程與程式碼解說

[English](en/ocr-corrections.md)｜決策紀錄：[ADR 0018](adr/0018-ocr-corrections.md)｜計畫：[個人資料計畫 A2](personal-data-plan.md)

狀態：2026-12-20 實作。

## 1. 設計

### 使用者看到的

- 點掃描檔或圖片上的一行，辨識文字框裡有「修正辨識」。按下去出現一個輸入框，內容是目前讀到的文字；改好按「儲存」（Enter），按「取消」（Esc）放棄。
- 存好後這一行立刻顯示正確的文字，文字框下方寫「這一行的讀法是你修正過的，圖片沒有改」。搜尋、複製和「轉成可搜尋 PDF」都用修正後的文字。
- 想改回來：再按「修正辨識」，把文字改回原本讀到的樣子。
- 第一次修正時，文字框詢問「要把修正過的行（含圖片）留在這台電腦，日後用來測試和改進辨識嗎？」。選「保留」才會開始存行圖。
- 同一個錯讀改了兩次以上，文字框提示「『Prepald』已經修正成『Prepaid』2 次，要加入詞庫嗎？」，按「加入」就加進個人詞庫，以後自動改。
- 「外掛」面板的「修正記錄」一段：開關、行數與大小（上限 500 MB）、修正過的讀法筆數、資料夾位置、「匯出…」（zip）、「全部刪除」（會先確認）。

### 存在哪裡

資料夾：macOS `~/Library/Application Support/ReGlyph/`，Windows `%LOCALAPPDATA%\ReGlyph\`。

| 檔案 | 內容 | 何時寫 |
| --- | --- | --- |
| `readings.json` | 修正過的讀法：`{鍵: [{quad, read, text, time}]}` | 每次修正（一定保留） |
| `training/settings.json` | `{enabled, asked}` | 開關或回答詢問時 |
| `training/index.jsonl` | 一行一筆：`id`、`time`、`read`、`text`、`height_px`、`kind`、`dpi`、`file`、`page` | 記錄開啟時每次修正 |
| `training/lines/<id>.png` | 那一行的圖片 | 同上 |

鍵是 `sha1(文件鍵|頁|修改狀態)` 的前 20 碼，檔名與內容都不會出現在鍵裡。

### 原則

- 不改圖片、不改 OCR 快取；修正是「送出結果時」才套用的一層。
- 修正只套在「同一個位置、而且那裡還讀成原本的文字」：讀法變了就不套，寧可不改也不改錯。
- 行圖只在使用者同意時存；全部只在本機，匯出由使用者自己選位置。

## 2. 程式流程

### 修正一行

```
OcrPopover「修正辨識」→ 輸入 → 儲存
  └─ RPC ocr.correct {doc_id, page, line（目前顯示的行）, text}
       Server.rpc_ocr_correct
         ├─ 鍵 = _cache_keys[_ocr_cache_path(d, page, models)][0]（頁面目前狀態）
         ├─ Corrections.correct(鍵, line.quad, line.text, text) → readings.json
         ├─ 新的行 = apply_line(line, [這筆修正])
         ├─ 記錄開啟時：_line_picture() 切出行圖 → Corrections.record()
         └─ Corrections.suggestions(讀法, 正確, 詞庫已有的) → 建議加入詞庫
  └─ OcrCorrectResult {line, recorded, ask_record, suggestions}
App：ocr.line = 新的行（文字框重新顯示），頁面行框的文字也更新
```

### 送出辨識結果

```
任何 OCR 結果（讀快取 / 整頁辨識 / 點一行）
  └─ Server._served(res, cache)
       ├─ apply_lexicon(res, 詞庫)              （ADR 0016）
       └─ apply_corrections(res, 這頁的修正)
             鍵 = _cache_keys[cache]：頁面目前狀態，頁面改過時再加上「原本的頁面」
```

`_ocr_cache_path` 算快取檔名時，同時把這頁的修正鍵記在 `_cache_keys[快取檔]`；所有讀結果的地方都經過快取檔名，所以不必改每個呼叫的參數。

### 套用一筆修正（`apply_line`）

1. 在這一行的文字裡找原本的讀法（找不到就找修正後的文字，找到表示已套用過，跳過）。
2. 找到的那段字，框要和修正記下的框重疊一半以上（IoU ≥ 0.5），才是同一行。
3. 把那段字換成正確的文字：新字平均分配在那段字的左右邊之間，帶 `corrected` 標記、信心度 1、沒有候選字。

### 再改一次、改回原狀（`Corrections.correct`）

- 新的讀法（目前顯示的）等於舊修正的正確文字 → 這是「修正的修正」，沿用舊修正的原讀法，舊的那筆刪掉。
- 同一位置、同一原讀法的舊修正 → 刪掉（被新的取代）。
- 正確文字等於原讀法 → 不新增，等於改回原狀。

## 3. 程式碼解說

### `core/src/reglyph_core/ocr/corrections.py`（新）

- **常數**：`FLAG = "corrected"`、`LIMIT_BYTES = 500 MB`、`SUGGEST_AFTER = 2`、`MIN_SPAN_IOU = 0.5`。
- **`_bbox`、`_iou`**：框的外接矩形與重疊比例。
- **`_split(left, right, n)`**：在左邊緣與右邊緣之間平均切出 `n` 個字框（傾斜的行也照著邊緣走）。
- **`_best_span(line, fix)`**：找原讀法在行裡的位置，取和修正框重疊最多的一處；找到的是修正後的文字就回 `None`（已套用）。
- **`apply_line(line, fixes)`**：逐筆套用，沒有變化就回同一個物件（呼叫端靠這點判斷要不要複製）。字數和字元數不一致的行不動。
- **`apply(res, fixes)`**：整份結果；有改才回新的 dict。
- **`misreadings(read, right)`**：比較兩段文字，有空格時以單字為單位，沒有空格（中文）時取改到的字、前後各多一字。
- **`Corrections`**：
  - `fixes(key)`、`correct(key, quad, read, text)`：讀寫 `readings.json`（先寫暫存檔再 `os.replace`）。
  - `suggestions(read, text, known)`：用所有修正累計同一錯讀的次數，達到 2 次而且詞庫寫得出來、還沒有的才建議。
  - `settings()`、`set_enabled()`：`training/settings.json`；`set_enabled` 也記下「問過了」。
  - `record(...)`：記錄關閉時回 `None`；開啟時寫 PNG 與一行 `index.jsonl`，再 `_prune()`。
  - `_prune()`：總大小超過上限時從最舊的刪起，重寫 `index.jsonl`。
  - `info()`、`clear()`（保留開關）、`export(out)`（不准寫進 ReGlyph 自己的資料夾；先寫暫存再換名）。
  - 全部操作在一個 `RLock` 裡，RPC 的工作執行緒可以同時呼叫。

### `core/src/reglyph_core/rpc/protocol.py`

- `OcrChar.flags` 多了 `corrected`。
- `OcrCorrectParams`（`line` 是目前顯示的整行，`text` 最長 2000 字）、`OcrCorrectResult`、`WordListSuggestion`、`CorrectionsInfo`、`CorrectionsSetParams`、`CorrectionsExportParams`、`CorrectionsExportResult`。
- 方法：`ocr.correct`、`corrections.info`、`corrections.set`、`corrections.clear`、`corrections.export`，都在工作執行緒執行。

### `core/src/reglyph_core/rpc/server.py`

- **`__init__`**：`self.corrections = Corrections(資料夾)`（測試時在快取旁邊）、`self._cache_keys`。
- **`_ocr_cache_path`**：多記 `_cache_keys[快取檔] = _reading_keys(d, page, edit_tag)`；超過 4096 筆清空重來。
- **`_reading_keys`**：頁面目前狀態的鍵；頁面改過時再加上原本頁面的鍵。
- **`_served(res, cache)`**：取代原本的 `_lexed`，先詞庫、後修正。`_read_ocr_cache`、`_ocr_page_to` 與 `rpc_ocr_at` 都改用它。
- **`rpc_ocr_correct`**：見「程式流程」。空白的讀法會被拒絕（要刪掉一行的字請用修改）；記錄失敗只寫 log，修正本身仍然保留。
- **`_line_picture(d, page, quad)`**：把行框從 PDF 使用者座標換到 MuPDF 頁面座標，上下左右留字高 15% 的邊，用辨識時的比例（圖片檔用原解析度，PDF 用 300 dpi）切出 PNG；同時判斷頁面種類與解析度（PDF 看頁面上最大那張圖的寬度與 `bpc`）。
- **`rpc_corrections_info / set / clear / export`**：包裝 `Corrections`，寫檔失敗回 `REFUSED`，匯出位置不對回 `INVALID_PARAMS`。

### `ui/src/edit/OcrPopover.tsx`

- 新的 props：`onCorrected(r)`、`corrected`（上一次修正的回覆，用來顯示詢問與建議）。
- 狀態：`reading`（輸入中的讀法）、`askRecord`、`offered`。
- `flagged` 不算 `corrected`：修正過的字不畫成「不確定」。
- 「修正辨識」輸入框：Enter 儲存、Esc 取消，輸入法組字中不處理按鍵。

### `ui/src/App.tsx`

- `ocr` 狀態多了 `corrected`；`onCorrected` 換成新的行，並更新頁面行框的文字。

### `ui/src/edit/PluginsPanel.tsx`

- `CorrectionRecord`：開關、數量、資料夾、「匯出…」（系統的儲存視窗）、「全部刪除」（先確認）。

### 測試：`core/tests/test_ocr_corrections.py`

- 套用：標記與位置、不同長度、位置或讀法不同時不套用、套用一次、沒有變化時不複製。
- `misreadings`、再改一次與改回原狀、存檔後重讀、建議加入詞庫。
- 記錄：關閉時不存、開啟後的欄位、超過上限刪最舊、匯出與全部刪除。
- 經過核心（需要 OCR 模型與測試字型）：修正後搜尋得到新字、搜尋不到舊字；開啟記錄後存了行圖（種類、解析度、圖寬高）；同一錯讀第二次時建議 `777 => 778`；改回原狀後讀回原本的文字。
