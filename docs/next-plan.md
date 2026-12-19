# 下一階段計畫與設計：跨運算子選取、圖片文字搜尋、更新簽章

狀態：草案（2026-12-07；2026-12-16 更新）。設計 A（跨運算子選取）已於 2026-12-16 實作，與本文件的差異見 `architecture-plan.md`「跨運算子的文字」；設計 B 的「只搜尋」也已實作（改用 `ocr.find`，沒有另做 `ocr.index`），見「圖片文字搜尋」；圖片文字取代於 2026-12-20 實作（`raster.replace_all`，另加讀回檢查），見「圖片文字的批次取代」；更新簽章尚未完成；調查時發現的現有問題已在 PR 53 修正（見各節）。程式碼位置以 0.1.9 為準。

三項功能互不相依，可以分開開發與發行。本文件先列工作計畫與需要決定的事，再分別說明設計。

## 工作計畫

| 順序 | 項目 | 版本 | 規模 | 誰 |
| --- | --- | --- | --- | --- |
| 1 | 決定更新端點：**已決定 B**（固定的 `updater` 發行項），PR 53 已實作 | — | — | 維護者 |
| 2 | 更新簽章：發行腳本與文件已完成（PR 53）；尚餘 `.gitignore` 金鑰規則、`updater_manifest.py --base-url`、以拋棄式金鑰完整測試一次更新 | 0.1.10 | S | 程式＋維護者 |
| 3 | 產生正式金鑰、存入鑰匙圈並備份，提交 `packaging/updater.pub`；建立 `updater` 發行項；第一個簽章版本 | 0.1.10 | — | 維護者 |
| 4 | **已實作（2026-12-16）** 跨運算子選取：內容串流資訊、Run、改寫、紀錄格式 2、尋找與全部取代 | 0.2.0 | L | 程式 |
| 5 | **已實作（2026-12-16）** 圖片文字搜尋（只搜尋）：OCR 快取改版、逐頁分類、背景辨識、搜尋面板 | 0.2.x | M–L | 程式 |
| 6 | 圖片文字取代：沿用影像修改流程，逐處檢查，整批一步 Undo | 之後 | L | 程式 |
| 7 | Windows 自動更新（NSIS 安裝檔，需修訂 ADR 0005 與 Authenticode） | 之後 | L | 程式＋維護者 |

先做更新簽章的原因：程式改動小；而目前已安裝的 0.1.x 都沒有公鑰，越晚開始，要手動重裝的使用者越多。跨運算子選取排在圖片搜尋之前，因為它同時解決編輯與原生 PDF 搜尋兩個限制，也是實際文件最常碰到的。

## 需要決定的事

1. **更新端點：已決定 B（2026-12-08）。** 版本以預覽版發布，而 GitHub 的 `releases/latest` 會略過預覽版（原端點 `releases/latest/download/latest.json` 回 404）。端點改為固定的發行項 `updater`：`releases/download/updater/latest.json`，每個版本公開後以 `gh release upload updater … --clobber` 更新。PR 53 已改 `packaging/release.sh` 與文件；`updater` 發行項尚未建立。
2. **Windows 自動更新。** Tauri updater 只能安裝 NSIS／MSI，免安裝 zip 無法自我更新。建議先只做 macOS，Windows 維持「到 GitHub Releases 下載」的提示。
3. **圖片文字取代的範圍。** 建議先發行「只搜尋」，取代在下一步做。
4. **跨運算子選取的第一版範圍。** 建議只合併緊鄰（字距小於約半個空白寬）的運算子；以「虛擬空白」把分開的字詞連成片語留待之後。

## 設計 A：跨運算子選取

### 現況

一處選取或搜尋結果只能在一個文字顯示運算子（Tj／TJ）內。逐字或逐詞定位的 PDF 因此無法修改跨運算子的字詞或數字。限制寫在：

- `Anchor` 只有一個 `op`（`document/pdf/editor.py:81-87`）；`resolve` 在一個運算子內找，再往前後 4 個運算子找（約 303-327 行）；`replace` 只建構、量測、寫入一個運算子（約 346-479 行）。
- `EditRecord`、`Selection` 只有 `op/start/end`（`session/edit_session.py:81-118`）；`select` 只在 `op_text(g.op)` 內延伸；`find` 逐運算子搜尋（607-641 行）。
- `content_stream.text_ops` 只追蹤 q/Q/Tf/Tc/Tw/Ts/Tz，運算子之間的 BT/ET、Td、Tm、cm、顏色、Tr 都沒有保留。

### Run：可以合併的連續運算子

`PageModel` 新增 `Run`（延遲計算，隨頁面模型快取）：依序的運算子編號、攤平的字形、合併的文字，以及每個運算子在文字中的起點。運算子 `j` 只有在全部符合下列條件時，才接到前一個非空運算子的 Run：

- 都是 `Tj`／`TJ`（`'`、`"` 一律單獨成 Run），在同一個內容串流內。
- `TextState` 相同：字型、字級、Tc、Tw、Tz、Ts；`span_of` 的顏色相同。
- 中間只有白名單運算子：Td、TD、T*、TL、BT、ET、線性部分相同的 Tm、不改變狀態的狀態運算子、顏色相同的填色運算子。q、Q、cm、gs、Tr、Do、BDC／EMC、路徑與裁切都會斷開。
- 幾何：方向為水平 (1,0)；基線差小於 0.05 × 字級；前一個運算子的筆位置到下一個字形起點的距離介於 −0.15 em 與約 0.5 × 空白寬（`span_of` 需多保留 `spacewidth`）。距離太大、重疊或倒退（例如偏移重畫的假粗體）都會斷開。

`text_ops` 為此在 `TextOp` 加入 `prelude`（與前一個顯示運算子之間的運算子名稱）、`bt`（文字物件編號）、`tm`（線性部分）。`Anchor` 加入 `end_op: int | None = None`；`start` 仍是 `op` 內的字形索引，`end` 沿 Run 的字形序列計算，所以現有的 `end − start == len(text)` 不變。

### 改寫：新文字放進第一個運算子，每個運算子的前進量不變

Run 為運算子 k..n，A_j 為運算子 j 被選取字形的前進量（含 Tc／Tw 與內部字距，沿用現有的 `adv`），G 為選取的幾何寬度。

1. `pre`、`post`、`gap` 照現在的方式計算，但 `old_w := G`，所以保持起點／終點／中心與縮入原寬度都不變。小數點對齊改以小數點字形的實際位置計算。
2. 運算子 k：放入新文字，`post` 加上 `G − A_k`，使 k 的總前進量不變。
3. 運算子 k+1..n−1：移除字形，以 `[-A_j] TJ` 取代。
4. 運算子 n：被選取的前導字形換成一個 `-A_n` 字距，其餘字形不動。

每個改寫過的運算子都保持自己的前進量，Td／TD／Tm／BT 完全不動，所以選取範圍外的字形位置不變；運算子數量不變，編號仍是穩定的錨點。新增 `_write_many`，由後往前套用，每個內容串流只呼叫一次 `update_stream`。補位字型：先寫 n..k+1，再以調整後的 `post` 對運算子 k 呼叫現有的 `_replace_with_fallback`。改寫後新文字全在運算子 k 內，結果的錨點是單一運算子，「修改已修改的文字」照常運作。

子代理以記憶體中的 PDF 驗證過這個做法：逐字 `Tj` 的「Total 12,345 due」改成 123,456 後，`get_text` 讀到「Total 123,456 due」，「due」的位置不變，`page_model` 正常載入。

### 紀錄格式與相容性

- `EditRecord`、`Selection` 與 RPC 模型加入 `end_op`，重新產生 `protocol.gen.ts`。
- 舊的單一運算子紀錄走現在的程式路徑，輸出位元組不變；只有設了 `end_op` 才走新路徑。多運算子錨點的 `resolve` 先檢查原位置，再找同一個 Run 內唯一的結果，再找前後 4 個運算子內的 Run。
- 專案檔：舊版讀取時會丟掉不認得的欄位（`read_project`），會把多運算子紀錄當成單一運算子並可能套到錯的文字。因此只有含 `end_op` 的專案寫成 `format_version: 2`；新版讀 1 與 2，舊版會以現有訊息拒絕格式 2，不會猜。

### 尋找與全部取代

`find` 在每個 Run 的合併文字中搜尋（`for_matching` 是一對一，位置可直接對回字形）；結果落在單一運算子內時 `end_op=None`，現有 PDF 的結果完全相同。`select`／`_expand` 與數字模式改用 Run 文字。`replace_all` 的套用順序改為 `(page, -op, -start)`，由頁尾往前，避免前一處改寫運算子 n 後移動後一處。

### 仍須拒絕的情況

字型、字級、Tc／Tw／Tz／Ts 或顏色不同；中間有 q／Q／cm／gs／Tr／標記內容；線性部分不同的 Tm；旋轉或直排；重疊或倒退；`'`／`"`；跨內容串流；以及整頁檢查拒絕的頁面。缺字與超出維持現有狀態。

### 測試

以內建 base-14 字型在記憶體中建立 PDF，不需要本機字型：逐字 Tj（含與不含 Td、±0.3 pt 抖動）、數字中間切開的逐詞、跨運算子的 TJ 字距、每個字獨立 BT…ET（比例相同合併、不同不合併）、各種應斷開的情況（搜尋不到）、把現有 CID 與 TrueType 測試檔「炸開」成逐字 Tj 的對照測試（渲染相同、同一修改的 `get_text` 相同）、補位字型、專案格式 1／2、同一個 Run 內兩處的全部取代、模糊測試加入逐字串流。

### 風險

- 前後來回的大字距可能影響其他閱讀器的文字擷取；每個測試檔都要檢查 `get_text`。
- Tagged PDF 每個字外面包著 BDC／EMC，第一版不會合併。
- 字距門檻需要以真實檔案調整。
- 單一運算子的輸出位元組不能改變（以現有測試保證）。

## 設計 B：圖片文字搜尋

### 現況

- `EditSession.find` 對圖片文件直接回傳空結果（`edit_session.py:613`），PDF 也只搜原生文字；搜尋面板顯示 `searchNativeOnly`。
- `ocr.page` 把結果存成 `<快取>/ocr/<sha1>.json`，鍵為檔案雜湊＋頁碼＋修改標記＋模型＋`PIPELINE_VERSION`（`rpc/server.py:932-942`）。未修改的頁面跨工作階段保留；修改過的頁面鍵中有工作階段代碼與版本號，每次重播（含 Undo）都會變，所以只在單一工作階段有效。
- `ocr/` 資料夾沒有大小上限，也從不清理（PR 53：上限 256 MB，先刪最久沒用到的）。

### 現有程式中順便發現的問題（PR 53 已修正）

- `_wait` 的註解說「取消後結果到達時仍會快取」（`server.py:930`），實際上取消時例外在寫入快取前就離開了 `_ocr_page_to`，結果會丟掉。
- OCR worker 只回傳字、四邊形與信心度，管線的 `lexicon`、`restored_punctuation` 標示與候選字被丟掉，只有繁簡不一致的候選字送到介面。
- `scanned` 只看第 1 頁（`document/opener.py:67-69`），而 `_raster_fit` 依這個旗標拒絕，所以第 1 頁是原生文字的混合 PDF，後面的掃描頁不能做影像修改。

### 背景辨識與快取

- **哪些頁要辨識：** 沒有原生文字、且影像修改會接受的頁面（一張影像佔頁面至少 50%）；圖片文件一律要。逐頁判斷，取代只看第 1 頁的 `scanned`（同時修正上面的混合 PDF 問題）。
- **新 RPC `ocr.index`：** 從目前頁開始，辨識還沒有快取的頁面；以 `rpc.progress` 回報進度（`Progress` 加上 `item` 告知剛完成哪一頁，讓結果可以逐頁出現），可用 `rpc.cancel` 取消。一次只送一頁給 OCR 池，點擊時的 `ocr.at` 最多等一頁；取消時，進行中的那一頁完成後仍寫入快取。
- **成本：** 密集頁約 6 秒（Core ML），50 頁的掃描檔約 5 分鐘；快取估計每頁 100–200 KB（未量測）。
- **快取鍵：** 修改過的頁面改用 `EditSession._chain` 的雜湊（原檔雜湊＋修改內容，已是內容定址），同樣的像素跨工作階段、Undo／Redo 後都得到同一個鍵。加入大小上限與 LRU 清理（仿 `TileCache`），以及「清除 OCR 快取」。快取內是辨識出的文字（可能是戶政資料），只存在本機，文件中要寫明位置。

### 比對

- 新增純函式模組 `text/ocr_search.py`（不需要模型，容易測試）：在 OCR 行內比對，與原生搜尋「一個運算子」的限制對應。
- 使用 `for_matching`，OCR 端另外忽略空白並保留位置對照（OCR 不輸出跨書寫系統的空格）。
- 每個結果附最低信心度與標示（低信心、繁簡不一致）。**不做繁簡轉換。** 選項「包含不確定的讀法」（預設關閉）可讓查詢字比對到被標示字的候選字，結果標為「讀作 X」；這需要 worker 回傳完整的標示與候選字（快取格式升版）。
- 標示框：字數與文字長度一致時用逐字四邊形，否則依比例切分行框；`rect` 為使用者空間的外接矩形，沿用現有的標示層。
- 直排的行目前回傳空文字，搜尋不到。

### 取代（第二步）

- 擴充 `edit.replace_all` 接受 OCR 結果，原生與影像紀錄放進同一個 `batch`，混合文件也是一步 Undo。
- 逐行：由右往左套用多處取代、`_raster_fit` 擬合（依行快取）、加入其他行的字形、乾跑檢查。每處狀態：可取代、超出、背景太複雜、印章、印章文字，另加「不確定」（被標示或模糊比對的結果，預設略過）、「已過期」（搜尋後頁面已改）、「擬合失敗」。批次取代不提供略過印章檢查。
- 只重畫改變的字，所以同一行其他地方的 OCR 誤讀不會寫進影像。
- 速度：擬合每行約 1–3 秒，套用 0.2–0.4 秒；同一頁只做一次 `fonts.match` 並把排名傳下去。

### 介面

`searchNativeOnly` 提示改為「OCR n／N 頁」與取消按鈕；兩個勾選：「搜尋圖片中的文字」「包含不確定的讀法」；每個 OCR 結果有「OCR 87%」標章、被標示的字加底線、模糊比對結果顯示「讀作」；點結果開啟該行的 OCR 視窗。`edit.find` 以新增欄位回傳 `ocr_matches`、`ocr_pending`，舊介面不受影響。已有隱形文字層的掃描 PDF 只做原生搜尋，避免重複。

### 測試

不需模型的單元測試（`ocr_search` 的正規化、空白、位置對照、四邊形退回、繁簡不互配、快取鍵在 Undo／Redo 與第二個工作階段穩定、修改後改變）；需要模型的 RPC 測試（多頁掃描 PDF、混合 PDF、PNG；辨識進度、取消、續作、第二個工作階段命中快取）；以 `tools/gen_testset` 拼成頁面，在品質報告加入 150／200／300 dpi 的搜尋召回率。

## 設計 C：更新簽章

### 現況

- 外殼（`src-tauri/src/updates.rs`）只在 `plugins.updater.pubkey` 非空時啟用；沒有公鑰時，手動檢查顯示 `updatesNotConfigured`（請使用者到 GitHub Releases 下載）。自動檢查預設關閉，開啟後每天最多一次。
- `packaging/release.sh:49-68`：有 `packaging/updater.pub` 時寫入額外設定（`createUpdaterArtifacts`、公鑰、端點、`requireSignedVersion: true`），要求 `TAURI_SIGNING_PRIVATE_KEY`；`tools/updater_manifest.py` 產生 `latest.json`，下載網址為 `releases/download/v{版本}/…`（預覽版可用）。PR 53 之後：不再用 `createUpdaterArtifacts`，改由 `packaging/sign_update.sh` 打包簽章；端點改為 `updater` 發行項；私鑰也可用 `TAURI_SIGNING_PRIVATE_KEY_PATH`。
- 缺少：公鑰與私鑰、可用的端點、`.gitignore` 對金鑰檔的規則、檢查簽章是否綁定版本、Windows 的更新途徑。

### 金鑰（維護者）

- `cd ui && pnpm tauri signer generate -w ~/.tauri/reglyph-updater.key`，在提示時輸入密碼（不要用 `-p`，會留在 shell 紀錄），`chmod 600`。
- 私鑰放在 repo 之外；密碼存在 macOS 鑰匙圈，發行時讀入 `TAURI_SIGNING_PRIVATE_KEY_PASSWORD`。金鑰檔與密碼分別備份在兩個地方。只把公鑰提交為 `packaging/updater.pub`。
- **遺失私鑰：** 所有已安裝的版本再也無法更新，使用者只能手動重裝。**私鑰外洩：** 攻擊者還需要控制 GitHub 端點；換鑰時以舊鑰簽一個帶新公鑰的版本。
- 現有 0.1.0–0.1.9 都沒有公鑰，第一個簽章版本必須手動安裝，發行說明要寫明。

### 建置

- **macOS 更新包與 DMG 內的 App 可能不同（PR 53 已修正，`packaging/sign_update.sh`）：** Tauri 在 `tauri build` 中產生 `.app.tar.gz`，但 `packaging/build_app.sh:34-50` 之後還會修改 `.app`（沒有 Developer ID 時改為 ad-hoc 簽章；capi 模式以 rsync 放回框架並重新簽章）。改為：建置時不產生更新包，在 `build_app.sh` 之後自行打包（`COPYFILE_DISABLE=1 tar --no-mac-metadata`，避免擴充屬性破壞簽章），再以 `tauri signer sign --app-version "$VERSION"` 簽章，並在簽章檔不含 `version:$VERSION` 時讓建置失敗。私鑰因此不會出現在 pnpm、cargo 與核心建置的環境中。
- 公證：目前只裝訂 DMG；更新包內的 `.app` 也要先裝訂再打包（待確認）。
- 端點為 `releases/download/updater/latest.json`（「需要決定的事」第 1 點）。Windows 建置維持沒有公鑰，顯示「到 Releases 下載」。

### 測試

以拋棄式金鑰在本機建置版本 N（測試用設定：測試公鑰、`http://127.0.0.1:8000/latest.json`、只在測試中使用 `dangerousInsecureTransportProtocol`），再建 N+1 並以 `python3 -m http.server` 提供（`updater_manifest.py` 需加 `--base-url`）。情況：正常更新並重新啟動、核心可用；版本不比較新時顯示「已是最新版」；版本號被竄改（`SignedVersionMismatch`）；更新包被改一個位元組或以別的金鑰簽章（驗證失敗、原 App 不變）；簽章沒有綁定版本（`MissingSignedVersion`）；端點 404（手動檢查顯示錯誤、自動檢查不打擾）；從唯讀 DMG 執行時給明確錯誤。真正的「舊版更新到新版」要從第二個簽章版本才能在實際環境驗證。

### 發行流程的變更

`docs/release-checklist.md`（兩種語言）：一次性準備加入金鑰、鑰匙圈、備份、公鑰、端點、`.gitignore`；每次發行加入檢查簽章綁定版本、`latest.json` 的平台、先公開版本再更新端點、以 `curl -L` 確認端點版本；從第二個簽章版本起，以上一個簽章版本實際執行「檢查更新…」並安裝。另修正 checklist 一次性準備中仍寫「在 Windows 上完成第一次 `packaging/release.sh`」（Windows 版現在在 Linux 容器中建置），以及 `docs/packaging.md` 的更新章節。
