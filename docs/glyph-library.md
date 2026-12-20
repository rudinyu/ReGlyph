# 字形庫：設計、程式流程與程式碼解說

[English](en/glyph-library.md)｜決策紀錄：[ADR 0019](adr/0019-glyph-library.md)、[ADR 0020（字型檔）](adr/0020-personal-fonts.md)｜計畫：[個人資料計畫 B1、B2](personal-data-plan.md)

狀態：2026-12-20 實作。

## 1. 設計

### 使用者看到的

- 「外掛」面板有「字形庫」一段：開關「保留掃描頁上的字形」（預設關閉）、字樣數、字數、字形數、來自幾頁、大小與上限、資料夾位置，以及三個按鈕：「合併其他電腦的字形庫…」、「重新整理」、「全部刪除」（會先確認）。
- 打開後照常使用 ReGlyph。每辨識一頁掃描頁或圖片，ReGlyph 就在背景保留辨識有把握的字。
- 用「從頁面複製字」改圖片上的文字時，如果新文字有這一頁沒有的字，ReGlyph 會到字形庫找同樣字樣的字。預覽下方寫「『7』取自字形庫」，滑鼠停在上面會說明這些字從你其他頁面同樣字樣的字複製而來。
- 字形庫關閉時找不到字，訊息是「頁面上找不到可以複製的「7」：請用「從頁面取用」框一個，或在「外掛」面板打開字形庫」。
- 同一段的「從舊文件收字」：「加入資料夾…」（可一次選多個，清單會記住，存在字形庫的 `settings.json`）、每個資料夾旁的「移除」、「找檔案」（列出幾個檔案有掃描頁、幾頁還沒收，以及略過的文字 PDF、要密碼的 PDF、太小的圖片、讀不了的檔案；可展開檔案清單）、「開始收字（N 頁）」。找檔案和收字都有進度條和「停止」；停止或關掉面板時，已收的字保留，下次從還沒讀的頁繼續。收字時 App 照常可用：辨識排在使用者點選之後。
- 獨立的工具 App「ReGlyph 字形庫」（macOS `ReGlyph Glyph Library.app`、Windows `reglyph-glyphs.exe`）：自帶辨識程式，不用安裝 ReGlyph。視窗上方是字形庫的摘要（字樣、不同的字、字形、來源頁數、容量），下面是「收字來源」（加入資料夾、找檔案、找到的檔案表、開始收字、進度與剩餘時間、停止）和「字形庫」（在 ReGlyph 裡使用的開關、存放位置、合併、全部刪除）。介面是 `ui/src/glyphtool/GlyphsApp.tsx`，打包見 `docs/packaging.md`。
- 批次工具 `tools/glyph-library/`：把一整個資料夾的舊傳真、掃描檔一次收進字形庫。可以在別台電腦（例如公司的 Windows 電腦）執行，再把 `glyphs` 資料夾拷過來合併。

### 存在哪裡

| 檔案 | 內容 |
| --- | --- |
| `glyphs/settings.json` | `{"enabled": true/false}` |
| `glyphs/index.json` | 各組的樣式、行數、每個字的樣本（檔名、墨高、量尺、離基線、信心度、大小）、最近使用時間；已收過的頁（最多 20000 頁） |
| `glyphs/<組代號>/<代號>.png` | 一個字形：灰階 alpha，0 = 紙、255 = 那一行最深的墨色 |

位置在 ReGlyph 的資料夾（macOS `~/Library/Application Support/ReGlyph/`，Windows `%LOCALAPPDATA%\ReGlyph\`）；批次工具可以用 `--library` 指定別的資料夾。

### 原則

- **只從原始檔案收字**：頁面改過後不收，不會收回自己貼上去的字。
- **頁面上的字優先**：這一行、框選的字、本頁其他行都找過，才問字形庫。
- **寧缺勿錯**：字形庫的某一組要和這一行有共同的字，而且形狀、大小、粗細、清晰度都相近才用；沒把握就請使用者框一個字。
- **修改記錄自帶字形**：重播不依賴字形庫。
- **只在這台電腦**：不上傳，不進 repository 或發行檔。

## 2. 程式流程

### 收字（App）

```
rpc_ocr_page / _ocr_page_to 拿到一頁「原始狀態」的辨識結果
  └─ Server._collect_glyphs(d, page, res)
       ├─ 字形庫關閉、或這頁收過（page_key(d.key, page)）→ 不做
       ├─ 不是掃描頁（_image_page）→ 不做
       └─ _glyph_pool（一條背景執行緒）：
            collect_page(lib, 鍵, d.path, page, 行)
              ├─ lines_in_pixels：打開原始檔案，raster.load 取原始像素，
              │     把 OCR 的行與字（PDF 使用者空間）換成像素
              ├─ cut_samples：每一行切出有把握、不相連的字，量樣式與量尺
              └─ GlyphLibrary.add(鍵, 各行)：分組、留最好的 5 個、超過上限刪最舊的組
```

已有快取的頁在 `ocr.page` 再被讀到時也會收（打開字形庫之前讀過的頁）。

### 切字（`cut_samples`）

1. 一行要：每格一個字、橫排、行高 ≥ 12 px、紙比墨亮（淺字深底的行跳過）、信心度 ≥ 0.95 的字至少 3 個。
2. `donor_glyphs(..., min_conf=0.95, ink_box=True)` 切出每個字的 alpha 與它在頁面上的墨框（每個字取信心度最高的那一個）。
3. 量尺（`references`）：這一行數字與大寫字母的墨高中位數與墨底中位數（"A"），中文字的（"H"）。
4. 排除：墨框左右緊鄰的欄有墨（`_touches`，和旁邊的字相連）；數字或大寫字母的墨高和量尺差 25% 以上。
5. 每個字記下 `ref`（"A" 或 "H"）、`ref_h`、`drop`（墨底離基線，以 `ref_h` 為單位）、`ink_h`、`line_h`、`conf`。
6. 行的樣式 `Style`：行高、筆畫粗細（`_stroke_width`）、等寬時的字距、清晰度（字形 `softness` 的中位數）。

### 分組（`GlyphLibrary._group_for`）

```
對每一組：
  _measure(組, 這一行的字)：共同的字母或數字 → 形狀相似度中位數（< 0.8 → 不是這組）、
                            大小比（這一行的墨高 / 組裡同一個字的墨高）
  樣式距離：行高換成「組的行高 × 大小比」後比較（大小 10%、粗細 15% 或 0.75 px、清晰度 0.15、等寬字距 15%）
選距離最小的組；都不行 → 同一頁其他行加入的組中樣式相近的；再不行 → 新的一組
組的樣式以加權平均跟著新加入的行調整（權重最多 20 行）
```

### 補字（逐字取代）

```
raster.preview / raster.commit（copy_glyphs）
  └─ Server._glyph_rec
       ├─ library = glyphs.lookup（字形庫打開時）
       ├─ 第一次 glyph_plan：本頁還沒讀過就先不問字形庫
       ├─ MissingGlyphs → 讀整頁，再 glyph_plan（這次會問字形庫）
       └─ 還是缺 → 錯誤訊息（字形庫關閉時加上「或在『外掛』面板打開字形庫」）
glyph_copy.plan
  ├─ 這一行 → 框選的字 → 本頁其他行
  └─ 還缺的字：style = line_style(這一行)、glyphs = line_glyphs(這一行)
       library(缺的字, style, glyphs) → 每個字 {png, scale, bottom}
       paste += {png: 縮放後的 alpha, to: 位置, ink: 這一行的墨色}
       ops["library"] = 取自字形庫的字
apply_ops：png 的貼法 = 255 − alpha × (255 − 墨色)，深的蓋淺的
```

`lookup`：只看樣式相近、形狀相似（`_measure`）的組；能補最多缺字的組優先，其次相似度高的。縮放比 = 這一行同類字的墨高 / 樣本的 `ref_h`；墨底 = 這一行同類字的基線 + `drop` × 這一行的量尺高。這一行沒有那一類的字（例如要補中文字，但這一行沒有中文字），就不補。

### 批次工具

```
build_glyphs.py 資料夾… | --saved [--find] [--library 資料夾] [--merge 別的字形庫] [--list]
  資料夾加進字形庫的資料夾清單（--saved 讀這份清單，和「外掛」面板共用）
  find_documents → 列出要讀的檔案與略過的原因（--find 到此為止）
  collect_documents，每頁用 workers.ocr.run（和 App 相同的辨識流程）
  最後列出各組（代號、行高、粗細、行數、字形數、字）
```

### 從舊文件收字（App）

```
外掛面板「找檔案」→ glyphs.find(folders)（請求執行緒，進度 "find"，可取消）
  find_documents：走資料夾（略過隱藏資料夾、.app 等套件、glyphs）
    每個 PDF／圖片 → scanned_pages：掃描頁的頁碼，或略過原因
      native（文字 PDF）、locked（要密碼）、small（圖片短邊 < 600 px）、unreadable
    new = 還沒收過的頁數（page_key(doc_key(檔案), 頁)，和 App 自動收字同一個鍵）
「開始收字」→ glyphs.scan(有新頁的檔案)（OCR 請求執行緒，進度 "ocr"，可取消）
  collect_documents：每頁送進核心的 OCR 佇列，優先度 BACKGROUND（排在點選與頁面之後）
    → collect_page；一頁失敗只計數，不停下；取消在頁與頁之間生效
  回傳讀了幾頁、收了幾個字、失敗幾頁與最新的 GlyphsInfo；面板再找一次檔案，更新「還沒收」
```

### 字型檔

一個字樣的數字、英文和標點夠多（至少 16 字）時，可以在字形庫工具 App 或「外掛」面板的「字型檔」做成 .ttf（2026-12-21，ADR 0020）。字型比對會把它當成一般字型。

```
glyphs.make_font {group}
  → glyph_font.build_font(字形庫, group, fonts/personal)
      每個字：_alike 排除切錯的樣本 → median_shape 縮放到同一量尺、取中位數、二值化
            → outlines 取外框與洞 → glyph_outline 轉角當曲線上的點、其他當二次曲線控制點
      度量：大寫 700/1000；等寬字樣同一字寬（W、M 撐破字距時改用比例字寬）
      FontBuilder → ReGlyphPersonal-<組代號>.ttf（暫存檔再換名）
  → 字型索引重建（fonts/personal 是它讀的資料夾之一）
  回傳 GlyphsFonts：每個字樣的字數與能不能做、做好的字型
```

字型檔在 ReGlyph 資料夾的 `fonts/personal/`，只在這台電腦。原本若是商用字型，做出的字型只供自己使用，不要分享。

## 3. 程式碼解說

### `core/src/reglyph_core/render/glyph_font.py`（新，字型檔）

- `readiness`：數字、大寫、小寫的字數，夠不夠做字型。
- `_alike`、`median_shape`：選樣本、取中位數影像。
- `outlines`、`glyph_outline`、`_draw`：描輪廓、決定方向、轉成 TrueType 的二次曲線。
- `build_font`：度量、名稱表、OS/2 與 post 表，寫檔。`personal_fonts` 列出做好的字型。

### `core/src/reglyph_core/render/glyph_library.py`（新）

- `Style` 與 `Style.distance`：樣式與距離；不同樣式時傳回 None。
- `line_style`、`line_ink`：一行的樣式與墨色。
- `softness`、`similarity`：清晰度與形狀相似度（裁到墨框、等高 24 px、高斯模糊後的相關係數；寬高比差四分之一以上視為不同形狀）。
- `kind`、`_is_ref`、`references`：字的類別（中文為 "H"，其他為 "A"）與一行的量尺。
- `cut_samples`、`line_glyphs`、`lines_in_pixels`、`collect_page`：切字、這一行的字、OCR 行換成像素、收一頁。
- `GlyphLibrary`：設定、`index.json`（另一個程式改過時自動重讀）、`info`、`groups`、`clear`、`seen`、`add`、`_group_for`、`_measure`、`_keep`（每字 5 個）、`_trim`（100 MB）、`merge`、`lookup`。
- `scaled_piece`：依 `scale` 縮放樣本，傳回墨框。
- `page_key`：一頁的鍵，App 和批次工具共用。
- `find_documents`、`scanned_pages`、`doc_key`、`collect_documents`：找檔案與批次收字，App（`glyphs.find`／`glyphs.scan`）和批次工具共用。`collect_documents` 由呼叫端提供讀頁的函式：App 用 OCR 佇列，批次工具直接呼叫 `workers.ocr.run`。
- `GlyphLibrary.settings()` 有 `enabled` 與 `folders`；`set_folders` 去重複、保留順序。

### `core/src/reglyph_core/render/glyph_copy.py`

- `plan(..., library=None)`：本頁都找不到的字，最後問字形庫，貼上的是 PNG 而不是頁面上的一塊。
- `apply_ops`：多了 `png` 的貼法；舊的修改記錄沒有 `png`，結果不變。
- `MissingGlyphs.library_hint()`：字形庫關閉時的訊息。

### `core/src/reglyph_core/render/raster_edit.py`

- `donor_glyphs(..., ink_box=False)`：多了 `ink_box`，傳回每個字在頁面上的墨框與信心度，供字形庫用；預設不變。

### `core/src/reglyph_core/rpc/protocol.py`、`server.py`、`session/edit_session.py`

- `GlyphsInfo`（含 `folders`）、`GlyphsSetParams`（`enabled`、`folders` 都可省略）、`GlyphsMergeParams`、`GlyphsFindParams`／`GlyphsFindResult`（`GlyphsFile`、`GlyphsSkipped`）、`GlyphsScanParams`／`GlyphsScanResult`；`RasterPreviewResult.library`。
- `Server.glyphs`、`_glyph_pool`、`_collect_glyphs`、`rpc_glyphs_info/set/clear/merge/find/scan`（`glyphs.scan` 在 `WAITS_FOR_OCR`，資料夾不存在時 `glyphs.find` 回 NOT_FOUND）；`_glyph_rec` 在最後一次規劃才傳入字形庫。
- `EditSession.glyph_plan(..., library)`、`glyph_preview` 回傳 `library`。

### 介面

- `ui/src/edit/PluginsPanel.tsx`：`GlyphLibrary` 一段；`GlyphFolders`：資料夾清單、找檔案、收字、進度與停止（`AbortController` → `rpc.cancel`；面板關閉時也會停止）。
- `ui/src/edit/OcrPopover.tsx`：預覽下方「『…』取自字形庫」。
- `ui/src/i18n/*.json`、`ui/src/i18n/core/*.json`：三種語言的字串與新的錯誤訊息。

### 工具：`tools/glyph-library/`

- `build_glyphs.py`：批次收字（`--find` 只列出、`--saved` 讀已記住的資料夾）、合併、列出。字形庫不能放在 ReGlyph 的原始碼資料夾裡。
- `glyph-library.bat`（Windows）：把資料夾拖到檔案上，或雙擊後輸入或拖入資料夾。
- `glyph-library.command`（macOS）：雙擊後選資料夾。
- `使用說明.txt`、`HOW-TO-USE.txt`。

### 測試

- `core/tests/test_glyph_library.py`：
  - 字型檔：一個字樣做成字型，字碼、同一字寬、名稱與 fsType 正確，畫出的字和原本的字相似；字不夠或組代號不對時拒絕；透過 RPC 做字型、字型索引多一個字型、刪除後恢復。
  - 有把握的字連同基線一起保留；沒把握的字和淺字深底的行不收。
  - 同一樣式一組，換大小就另一組；同一頁只收一次。
  - 每字最多 5 個；超過上限時刪最久沒用的組。
  - 只有同一字樣才查得到；沒有共同的字不查；不同字型（Hershey Simplex 與 Triplex）不混用。
  - 大小與基線依字而不是行框。
  - 缺的數字從字形庫補，刪掉字形庫後重播結果相同；本頁有的字優先。
  - 找檔案：子資料夾、隱藏資料夾、文字 PDF、要密碼的 PDF、太小的圖片、已收過的頁；透過 RPC 記住資料夾、找檔案、收字，第二次沒有新頁。
  - 設定、刪除與合併；透過 RPC 的完整流程（關閉不收、打開後收、跨文件補字、關閉後恢復原本的錯誤）。
- `.github/workflows/windows-release-check.yml`：用 zip 內附的 Python 執行 `glyph-library.bat`，讀兩張圖片和一份掃描 PDF，檢查收到的頁數、組數與字形數，再執行一次確認不重複收字。
