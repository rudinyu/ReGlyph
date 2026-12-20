# 私人測試集：設計、程式流程與程式碼解說

[English](en/private-testset.md)｜計畫：[個人資料計畫 A3](personal-data-plan.md)｜資料來源：[修正辨識與修正記錄](ocr-corrections.md)（ADR 0018）

狀態：2026-12-20 實作。

## 1. 設計

### 用途

公開的品質量測（`docs/quality-report.md`）用合成的測試資料，量不到你自己文件上的錯：傳真的字型、公司名、料號。私人測試集用你在 App 裡修正過的行來量：

- 每一行都有圖片和你打的正確文字，所以可以拿目前的辨識流程重讀，算字元錯誤率。
- 改了辨識相關的程式、換了模型（A4 微調）或改了詞庫之後，再跑一次，就知道你的文件是變好還是變差。

### 資料從哪裡來

- 修正記錄（A2）開啟時，每次修正會保存一行圖片和前後兩種讀法。
- 在「外掛」面板按「匯出…」得到一個 zip（`index.jsonl` 與 `lines/`），或直接讀 ReGlyph 資料夾裡的記錄（不指定資料時的預設）。

### 量什麼

每一行有三種讀法，都和你打的正確文字比較：

| 欄位 | 意思 |
| --- | --- |
| 修正時的讀法（Recorded） | 你修正那時 OCR 讀到的，一定有錯（所以才修正） |
| 現在（Now） | 目前的辨識流程重讀的結果 |
| 加上詞庫（With word list） | 「現在」再套用個人詞庫，也就是 App 會顯示的文字 |

- 字元錯誤率 = 編輯距離 ÷ 正確文字的字數，空白不算（OCR 在不同文字之間常少讀空白，版面會補回）。
- 全部，以及傳真、掃描、相片分開各算一次。
- 也算「完全讀對」的行數，以及每一行的中位數時間。
- 加 `--compare` 時，逐行和上一次的報告比較：變好、變差、相同、新增，並列出變差的行。

### 原則

- **報告只寫到你指定的資料夾**，而且這個資料夾必須在 repository 之外；選了 repository 裡的位置時，工具會拒絕。報告裡有你自己的文字。
- `.gitignore` 擋住常用的檔名（`reglyph-corrections*.zip`、`private-eval-*/`、`index.jsonl`、`readings.json`、`lexicon.txt`），避免誤提交。
- 完全離線，不上傳任何東西。
- 用和 App 相同的辨識流程（相同的模型、前處理、偵測與辨識），而且只需要 `reglyph_core`、OpenCV 與 NumPy，所以可以用 ReGlyph 自己的 Python 執行，不需要開發環境。

## 2. 使用方式（how to use）

工具在 `tools/private-eval/`，可以整個資料夾打包給使用者，和電腦檢查工具一樣用 ReGlyph 自己的 Python 執行，不需要另外安裝。給使用者的說明是資料夾裡的 `使用說明.txt`（英文 `HOW-TO-USE.txt`）。

| 檔案 | 用途 |
| --- | --- |
| `private-eval.bat` | Windows：雙擊。把解壓後的 ReGlyph 資料夾放在同一個資料夾裡；可以把匯出的 zip 拖到它上面 |
| `private-eval.command` | macOS：雙擊。用同一個資料夾裡的 ReGlyph.app，沒有就用 /Applications/ReGlyph.app |
| `private_eval.py` | 主程式（也可以在命令列直接執行） |
| `使用說明.txt`、`HOW-TO-USE.txt` | 給使用者的說明 |

### 步驟

1. **累積修正記錄**：ReGlyph 的「外掛」面板 →「修正記錄」→ 勾選「保留修正過的行和圖片」。之後在辨識文字框按「修正辨識」改正讀錯的行，每一行都會存下圖片和前後讀法。建議幾十行以上。
2. **準備工具資料夾**：把 `tools/private-eval/` 的檔案放到一個資料夾（例如桌面的 `ReGlyph-private-eval`）。Windows 要把解壓後的 ReGlyph 資料夾也放進來。
3. **執行**：Windows 雙擊 `private-eval.bat`，macOS 雙擊 `private-eval.command`。
   - 預設讀這台電腦 ReGlyph 資料夾裡的記錄（macOS `~/Library/Application Support/ReGlyph/training`，Windows `%LOCALAPPDATA%\ReGlyph\training`）。
   - 要量別台電腦的記錄：在那台按「匯出…」，把 `reglyph-corrections.zip` 放進工具資料夾，或在 Windows 拖到 `.bat` 上。
4. **看結果**：工具資料夾裡多一個 `private-eval-日期-時間` 資料夾，`report.md` 是表格，`report.json` 是全部數字。第二次以後自動和上一次比較。

### 在命令列執行

開發環境（repository 根目錄），報告寫到 repository 之外：

```bash
uv run --offline --project core python tools/private-eval/private_eval.py ~/Desktop/reglyph-corrections.zip --out ~/Desktop/private-eval
```

| 選項 | 用途 |
| --- | --- |
| `資料`（可省略） | 匯出的 zip，或含 `index.jsonl` 與 `lines/` 的資料夾 |
| `--out 資料夾` | 寫 `report.json` 與 `report.md` |
| `--reports 資料夾` | 每次在裡面新增一個 `private-eval-日期-時間`，自動和上一次比較；沒指定資料時，先用裡面最新的 `reglyph-corrections*.zip`（雙擊工具用的就是這個） |
| `--lexicon 檔案` | 用指定的詞庫；預設用 ReGlyph 資料夾裡的 `lexicon.txt` |
| `--no-lexicon` | 不套用詞庫 |
| `--compare report.json` | 和指定的報告逐行比較 |

`--out` 與 `--reports` 擇一。`--out` 在 repository 裡時拒絕執行；`--reports` 在 repository 裡時，改寫到「文件」裡的 `ReGlyph private test set`。

建議：每次改辨識相關的程式，除了公開的品質量測，也跑一次私人測試集。

### 已測試

- macOS：開發環境與 App 的 Python（雙擊 `.command`，第二次自動比較）。
- Windows：GitHub 的 Windows 執行器用 Windows 版 zip 裡的 Python 執行 `.bat`（拖入 zip、再雙擊；中文資料夾名稱），見 `.github/workflows/windows-release-check.yml`。

## 3. 程式流程

1. **檢查輸出位置**（`check_out`）：用 `git rev-parse --show-toplevel` 找出這份程式所在的 repository；`--out` 在它裡面時結束並說明原因。
2. **讓 `reglyph_core` 可以載入**（`bootstrap`）：用 App 的 Python 執行時，把 App 裡的 `site-packages` 加進路徑，做法和 App 自己的 `reglyph_core_main.py` 相同。
3. **讀資料**（`load`）：zip 或資料夾都讀 `index.jsonl` 與 `lines/<id>.png`；沒有圖片或沒有正確文字的行略過；不認得的種類當作掃描。
4. **讀詞庫**（`load_lexicon`）：用 App 的 `user_lexicon.parse`，規則完全相同。
5. **重讀每一行**（`read_line`）：用 `OcrPipeline.run`（前處理、偵測、辨識）讀圖片；什麼都沒偵測到時，把整張圖當成一行辨識。讀到的片段由左到右排好，用空白接起來。
6. **套用詞庫**：每個片段轉成 App 收到的格式（`as_dict`），用 `user_lexicon.apply_line` 套用。
7. **計分**（`evaluate`）：三種讀法各算編輯距離，累加到「全部」和該行的種類。
8. **比較**（`compare`）：用行的 id 對照上一次報告「加上詞庫」的錯字數。
9. **寫報告**：`report.json`（全部數字和每一行）與 `report.md`（表格，以及最多 50 行還讀錯的行）。

## 4. 程式碼解說

### `tools/private-eval/private_eval.py`（新）

| 函式 | 做什麼 |
| --- | --- |
| `levenshtein`、`squash`、`edits` | 編輯距離；去掉所有空白後再比較 |
| `bootstrap` | 用 App 的 Python 執行時讓 `reglyph_core` 可以載入 |
| `default_record` | ReGlyph 資料夾裡的 `training/`（修正記錄） |
| `load` | 讀 zip 或資料夾，回傳 `Entry`（id、正確文字、修正時的讀法、種類、dpi、圖片） |
| `load_lexicon` | 讀詞庫檔；沒有檔案時是空詞庫 |
| `as_dict` | `OcrLine` 轉成 OCR worker 交給 App 的格式（詞庫在這個格式上運作） |
| `read_line` | 重讀一張行圖，回傳由左到右的片段 |
| `evaluate` | 三種讀法的錯誤率、完全讀對的行數、每行時間的中位數 |
| `compare` | 與之前的報告逐行比較 |
| `markdown` | 產生 `report.md` |
| `repo_root`、`inside`、`check_out` | 找出 repository，拒絕把報告寫進去 |
| `reports_home`、`last_report`、`newest_export` | `--reports`：報告放哪裡（在 repository 裡時改放「文件」）、上一次的報告、資料夾裡最新的匯出檔 |
| `main` | 命令列 |

### `private-eval.bat`、`private-eval.command`（新）

- `.bat`：在自己的資料夾裡找 `reglyph-core.exe`（Windows 版 ReGlyph 內附的 Python），用環境變數把資料夾與拖入的 zip 傳進去（路徑裡有引號或中文也不會出錯），以 `runpy` 執行 `private_eval.py --reports 資料夾`。
- `.command`：在自己的資料夾裡找 `ReGlyph.app` 的 Python，沒有就用 /Applications 的，執行 `private_eval.py --reports 資料夾`。

### `.github/workflows/windows-release-check.yml`

發布前的 Windows 檢查多一步：用 zip 自己的 Python 做出三行修正記錄並匯出，把工具和 ReGlyph 放在中文名稱的資料夾，先拖入 zip、再直接執行 `.bat`，檢查有兩份報告、錯誤率合理、第二次和第一次相同。

### `.gitignore`

加上匯出檔、報告資料夾、詞庫與修正讀法的常用檔名。

### 測試：`core/tests/test_private_eval.py`

- 錯誤率忽略空白；zip 與資料夾讀到相同的行；沒有圖片的行略過；沒有 `index.jsonl` 時報錯。
- 報告不能寫進 repository。
- 逐行比較的計數。
- 用假的辨識流程檢查分類與詞庫：只錯一個字的 `Nippon Palnt` 套用詞庫後變成 `Nippon Paint`。
- 有模型時用真正的辨識流程跑一次完整的命令列，再用 `--compare` 比較。
- `--reports`：每次一個新資料夾、自動和上一次比較、先用資料夾裡的匯出檔；在 repository 裡時改放「文件」。
