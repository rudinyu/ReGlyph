# Spike A：PyMuPDF 原生 PDF 改數字最短路徑

[English](../en/spikes/spike-a-pymupdf-edit.md)

日期：2026-12-01 · 環境：Apple M5 Pro、macOS（Darwin 27.2）、Python 3.12.16、PyMuPDF 2.2／MuPDF 1.28.6

## 結論

**最短路徑可行，整體架構不需要改，但第 4 節的改字流程要補 4 條規則。** 流程是：點擊座標 → 取得字元、字形 ID、字型、字級與顏色 → 改寫內容串流中該字元的 1 至 2 個位元組 → 另存新檔。兩種常見的嵌入方式都跑通了：TrueType 簡單字型子集，以及 CID-keyed CFF／Identity-H 子集。測試確認匯出後的新文字可以被兩個不同的解析器抽出，而且修改字形以外的像素在兩個渲染器下都是 0 變動。

延遲遠低於第 10、14 節的預算。點擊到可編輯最慢 97 ms（冷啟動），預算是 150 ms。改字加局部預覽約 4 ms，預算是 50 ms。

要補的 4 條規則：

1. 新字型的子集化改用 fontTools，並檢查子集化是否真的成功。
2. 判斷「字形存在」要看外框，不能只看 cmap 或 ToUnicode。
3. 新嵌入的 CID 字型，/W 陣列必須與內容串流用同一套編號。
4. 字寬改變時，要用 TJ 字距補償，讓同一運算元內後續的字形保持原位。

## 做了什麼

| 檔案 | 內容 |
| --- | --- |
| `core/pyproject.toml` | uv 專案，鎖定 Python 3.12，套件名稱為 `reglyph_core` |
| `core/src/reglyph_core/model.py` | 第 9 節資料結構中 Spike A 需要的部分：`Quad`、`FontRef`、`TextStyle`、`HitResult`、`EditResult` 等 |
| `core/src/reglyph_core/document/pdf/content_stream.py` | 內容串流 tokenizer，處理字面字串跳脫、十六進位字串、`TJ` 陣列、inline image、`q`／`Q` 與 `Tf` 狀態，回傳每個字串運算元的確切位元組範圍 |
| `core/src/reglyph_core/document/pdf/font_codec.py` | 字型編解碼：碼長、ToUnicode 解析、/W 與 /Widths、用嵌入字型程式檢查字形外框。支援 OTF、TTF 與裸 CFF |
| `core/src/reglyph_core/document/pdf/mupdf_backend.py` | `PdfDocument`：`hit_test`、`replace_char`、`render_clip`、`save_as`（拒絕覆寫原檔） |
| `tools/gen_testset/gen_spike_a.py` | 合成測試 PDF 與 JSON 標註（每字元的四邊形，使用者空間座標） |
| `core/tests/` | 38 個 pytest 測試 |
| `core/bench/bench_spike_a.py` | 效能量測 |
| `docs/dependencies.md` | 相依套件與授權清單 |

### 改字的方法

1. `page.get_texttrace()` 找出點擊位置的字元，取得 Unicode、字形 ID、字型、字級、顏色空間與顏色。
2. tokenizer 依繪製順序列出頁面所有文字繪製字串，再依字型的碼長切成逐字元的槽位。texttrace 的第 N 個字元就是第 N 個槽位。兩邊總數不一致時（例如文字放在 Form XObject 內），直接拒絕編輯，不做猜測。比對時也用 ToUnicode 逐字檢查。
3. 用 ToUnicode 反查新字元的編碼，再用 fontTools 確認嵌入字型程式中那個字形**真的有外框**。
4. 比較新舊字形的寬度。新字形較寬時回報 `OVERFLOW` 而不套用，缺字時回報 `MISSING_GLYPH`。
5. 只替換那一個字串運算元的位元組，並保留原本的字面或十六進位寫法，再呼叫 `update_stream`。
6. `save_as`：`garbage=3, deflate=True`，**不重新子集化**，原有字型與圖片串流都維持原樣。

全程沒有用塗銷（redaction）。

## 測試結果：38 個全部通過

```bash
cd core && uv run pytest -q
```

| 驗證項目 | TrueType 簡單字型 | CFF Identity-H |
| --- | --- | --- |
| 點擊數字、中文、拉丁字母、符號都回傳正確字元、字型、字級（12 pt）、顏色 | 通過 | 通過 |
| 簡體行不被轉成繁體，並使用 SC 字型 | 通過 | 通過 |
| `12,345.67` 改成 `12,545.67`，PyMuPDF 與 pdfium 都抽得到新文字、舊文字已消失 | 通過 | 通過 |
| 新字形與頁面上原有的「5」字形 ID 相同，沒有新增字型資源 | 通過 | 通過 |
| 未修改區域在 144 dpi 下 0 像素變動（MuPDF 與 pdfium 都驗證，容許修改字形框外 2 px 的反鋸齒） | 通過 | 通過 |
| 其他頁的渲染與內容串流位元組完全相同 | 通過 | 通過 |
| 內容串流只有被改的字串運算元範圍內的位元組改變 | 通過 | 通過 |
| 圖片串流與字型程式位元組完全相同 | 通過 | 通過 |
| 子集缺字（「9」）回報 `MISSING_GLYPH`，文件不變 | 不適用（見發現 5） | 通過 |
| 子集保留了空的字形槽位時不誤判為有字 | — | 通過 |
| 較寬的字形（「金」1000 對「3」555 單位）回報 `OVERFLOW`，寬度差 5.34 pt，未套用 | — | 通過 |
| 拒絕覆寫原檔 | 通過 | 通過 |

另有 8 個 tokenizer 與 ToUnicode 解析的單元測試。

## 量測數字

```bash
cd core && uv run python bench/bench_spike_a.py
```

| 項目 | TrueType 簡單字型 | CFF Identity-H | 架構預算 |
| --- | --- | --- | --- |
| 開檔 | 1.1 ms | 0.7 ms | — |
| 點擊（冷：首次建立頁面索引與載入字型程式） | 13 ms | 97 ms | 點擊到可編輯 < 150 ms |
| 點擊（熱）p50／p95 | 0.52／0.58 ms | 0.62／0.72 ms | — |
| 點擊＋改字＋重繪該行（192 dpi）p50／p95 | 2.7／3.2 ms | 3.9／4.3 ms | 預覽 < 50 ms（原生） |
| 另存新檔（3 頁） | 0.7 ms | 1.1 ms | — |
| 300 頁：開檔／第 300 頁冷點擊／改字／另存新檔 | 0.8／11／0.3／15 ms | 1.1／92／0.4／137 ms | — |
| 300 頁開檔加編輯後的常駐記憶體增量 | 約 0 MB | +15 MB | 300 頁 < 1.5 GB |

- 冷點擊的時間主要花在 fontTools 載入嵌入字型程式。測試用的 CFF 子集為了讓 CID 等於 GID 而保留了約 6.5 萬個空槽位，比一般子集大。真實文件應該更快，而且可以在開檔後於背景預先載入。
- 整頁渲染（144 dpi，1190×1684）中位數約 6 ms、首次約 10 ms。但測試頁面內容稀疏，不代表真實文件，整頁渲染的效能留給 Spike B 用真實文件量。

## 發現

1. **MuPDF 1.28.6 的 `subset_fonts()` 無法子集化思源黑體 TC。** 它印出 `Reserved charstring byte c=0x0`，然後靜默地嵌入整個字型，3 頁測試檔變成 14 MB。同一份文件中的思源黑體 SC 卻子集化成功。這對第 4 節第 4 步「另外嵌入新子集給新文字」有直接影響。
2. **PyMuPDF 插入 CID ≠ GID 的 CID-keyed CFF 字型時，寫出的 /W 陣列是以 GID 為鍵，內容串流卻用 CID。** 結果寬度表錯位，texttrace 回報寬度為 0 的字元框。產生器改用 fontTools 子集化並加上 `retain_gids` 才解決。用 PyMuPDF 嵌入補字子集時一定會遇到同樣的問題。
3. **ToUnicode 的一對多問題。** PyMuPDF 產生的 ToUnicode 把空格對應到 U+00A0、連字號對應到 U+2011，因為它從字型 cmap 反查時取第一個符合的碼位。真實 PDF 也常有類似的對應。抽出文字時，「A-2025」會變成「A‑2025」。
4. **子集字型可能保留空的字形槽位。** MuPDF 的 TrueType 子集化和 fontTools 的 `retain_gids` 都會留下沒有外框的槽位，所以「cmap 或 ToUnicode 有這個字」不等於「字形存在」。目前用外框邊界判斷，並有測試涵蓋。
5. **ReportLab 的第一個子集一定包含全部 ASCII 字形**，所以這類文件中任何數字都能改。是否缺字完全取決於產生文件的工具，必須逐份檢查，不能假設。
6. **字寬變化會推動同一運算元內的後續字形。** 兩套測試字型的數字都是等寬，所以這次沒有發生位移。比例寬度的數字（很多西文字型）改字後，同一個 `Tj` 中後面的字會跟著移動。
7. **texttrace 與內容串流的全域順序對應**在頁面層級的內容上很可靠，但不會進入 Form XObject。遇到不一致時目前會拒絕編輯，不會改錯字。
8. **PyMuPDF 2.x 必定安裝 onnxruntime**（約 81 MB），另外還有 networkx、pyyaml、tabulate、psutil。授權都相容，onnxruntime 本來就要用在 OCR，但兩邊的版本必須一起鎖定。PyMuPDF 本體約 105 MB（未壓縮）。

## 架構是否需要修改

整體架構維持不變：PyMuPDF 為唯一 PDF 引擎、不用塗銷、只改運算元位元組，這幾點都得到驗證。以下建議已於 2026-12-01 寫入 `docs/architecture-plan.md`（第 4 節第 2–5 步、第 10 節、第 15 節）：

| 位置 | 建議 | 依據 |
| --- | --- | --- |
| 第 4 節第 3 步 | 「字形存在」改為三個條件：ToUnicode 或 cmap 可反查、字形槽位存在、而且有外框 | 發現 4 |
| 第 4 節第 4 步 | 新子集一律用 fontTools 產生，不依賴 MuPDF 的 `subset_fonts()`；嵌入後檢查 BaseFont 前綴、檔案大小與 /W 一致性；CID 字型使用 `retain_gids` 或自行寫出以 CID 為鍵的 /W | 發現 1、2 |
| 第 4 節第 5 步 | 字寬改變時，在 `TJ` 陣列中修改後的字形後面插入補償值（−Δ×1000／字級），讓後續字形保持原位；這個方法也是「保留字級」排版模式的基礎 | 發現 6 |
| 第 4 節第 2 步 | 自建內容串流直譯器（追蹤 `Tc`／`Tw`／`Tz`／`Ts`、`Tm`，並遞迴進入 Form XObject），不只依賴 texttrace 的全域順序 | 發現 7 |
| 第 6、10 節（搜尋取代與 `find`） | 比對前先把 U+00A0、U+2011 等相容字元正規化，但只用於比對，不改變儲存的文字 | 發現 3 |
| 第 15 節安裝檔體積 | 加註 PyMuPDF 2.x 會帶入 onnxruntime；與 OCR 共用同一份，版本要一起鎖定 | 發現 8 |

## 尚未涵蓋

- **真實文件**：第 18 節要求在 20 份真實中文 PDF 上驗證，這次只用合成檔。真實文件需要你提供或授權，這是下一個要補的缺口。
- **編碼與字型類型**：Form XObject 內的文字、Type 3 字型、非 Identity 的 CMap（例如 UniCNS-UCS2-H）、缺 ToUnicode 的文件、直排、旋轉頁面。座標換算使用了 `transformation_matrix`，但沒有對旋轉頁面做測試。
- **編輯範圍**：一次修改多個字元、跨運算元的修改、缺字時從本機嵌入補字子集。
- **存檔與結構**：已簽章文件的增量儲存、Tagged PDF 的 ActualText 同步。
- **平台**：Windows 尚未測試。

## 重現方式

```bash
brew install uv
uv python install 3.12
cd core && uv sync
uv run pytest -q
uv run python bench/bench_spike_a.py
```

測試字型預設從 `~/Library/Fonts` 讀取（需要思源黑體 TC／SC Regular 和 TW-Sung），也可以用環境變數 `REGLYPH_TEST_FONT_DIR` 指定其他目錄；缺字型時測試會自動略過。產生的 PDF 只放在 pytest 的暫存目錄，不會提交到版本庫。
