# 智慧型 PDF 與圖片文字編輯器：第一階段技術審查與架構設計

[English](en/architecture-plan.md)

Dec 1, 2026 · @rudin yu

## 執行摘要

**結論：可以做，但原生 PDF 編輯與圖片/掃描檔編輯其實是兩個不同的產品難度。** 原生 PDF 的文字與數字修改在 5–6 個月內可達商用品質；圖片與掃描檔的「看不出修改痕跡」只能在單色或淡紋理背景、解析度 ≥ 200 dpi 的條件下穩定做到，複雜背景與中文字型精準辨識仍屬「盡力而為」。

**推薦架構（AGPL-3.0 開源）：** 介面用 Tauri 2 + React，核心是 Python 3.12 獨立 process，兩者以 JSON-RPC 溝通。PDF 以 PyMuPDF（MuPDF）渲染與改寫；圖片與掃描檔的新文字由**自建的 FreeType + HarfBuzz 管線**渲染，預覽與匯出共用。OCR 以 PaddleOCR PP-OCRv5 匯出 ONNX 後在 ONNX Runtime 執行。效能熱點在量測後才以 Rust 重寫，放進 Tauri 的 Rust 層。

### 需求中必須修正的 10 點

1. **採 AGPL 開源後，可以直接用 PyMuPDF。** MuPDF 已具備內容串流存取、文字塗銷與字型嵌入，可省下約 3–4 人月的自建 PDF 編輯層。代價是日後若要閉源商用，必須持有全部程式碼的著作權（貢獻者簽 CLA），並另購 Artifex 商業授權。
2. **預覽不能用 GUI 框架或瀏覽器的文字渲染。** Qt 與 WebView 在 macOS 走 Core Text、Windows 走 DirectWrite，字形、hinting、抗鋸齒都不同。所見即所得的前提是預覽與匯出走同一條 FreeType + HarfBuzz 管線。
3. **不要把 PaddlePaddle 框架打包進安裝檔。** 框架體積大且在 Apple Silicon 無 GPU 加速。應將 PP-OCRv5 模型轉成 ONNX，只帶 ONNX Runtime。
4. **Inverse Rendering 15 個參數一起做黑箱最佳化不可行。** 多數參數（基線、旋轉、顏色、模糊）可直接量測，只剩 3–5 個參數需要最佳化，詳見第 7 節。
5. **「修改 PDF 文字」不等於改字串。** 原生 PDF 沒有段落與行的概念，只有字形繪製指令。正確作法是移除原字形指令、以同字型（或補字子集）寫入新的文字物件，多行重排只能啟發式處理。
6. **字型子集缺字時，不能把字「補進」原子集。** 原子集只含已用字形；應保留舊子集給未修改文字，另嵌入一個新子集（來自本機完整字型）給新文字。
7. **掃描檔的最佳字型來源往往是文件本身。** 同一文件中已出現的同字型字元（例如另一處的「8」）比任何系統字型都像，應建立「文件內字形庫」作為第一優先候選。
8. **HEIC 不要用 pillow-heif 打包解碼器。** 其內含的編碼器涉及 GPL 與 HEVC 專利；改用 macOS ImageIO 與 Windows WIC 系統解碼器。
9. **LaMa 模型權重有授權疑慮。** 程式碼為 Apache-2.0，但預訓練權重使用的 Places 資料集條款偏研究用途，商用前須法務確認；文件背景多為單色或紙紋，傳統修補演算法通常已足夠。
10. **Windows ARM64 先不原生支援。** 先以 x64 版本在 Prism 模擬下執行，待 PyMuPDF、OpenCV、ONNX Runtime 的 ARM64 套件全部驗證後再出原生版。

## 1. 技術可行性分析

下表 17 項功能中，8 項可達商用品質，7 項只在限定條件下可靠，2 項目前技術無法保證。可行度定義：**高** = 已有成熟元件、主要是工程整合；**中** = 可做但需大量調校與資料集，並有已知失敗情境；**低** = 研究級問題，只能做輔助功能。

| 功能 | 可行度 | 關鍵依據與風險 |
| --- | --- | --- |
| 開啟與渲染 PDF／圖片 | 高 | PDFium、Pillow、系統影像解碼器皆成熟 |
| 文件類型偵測（以區域為單位） | 高 | 由內容串流判斷：文字指令、圖片 XObject、向量路徑；不需 AI |
| 原生 PDF 點擊選字 | 高 | 取 Tj/TJ 指令的字形位置；缺 ToUnicode 時以 OCR 補正 |
| 原生 PDF 改字（字型內有字） | 高 | 沿用原字型與文字矩陣，品質可與原檔無差異 |
| 原生 PDF 改字（子集缺字） | 中 | 需在本機找到同 PostScript 名稱的完整字型；找不到就只能替代字型 |
| 數字編輯模式與格式保留 | 高 | 規則式解析（ICU 數字格式）＋小數點對齊 |
| 繁簡中文＋英文 OCR | 高 | PP-OCRv5 單一模型涵蓋繁簡英；低解析度與直排準確率會下降 |
| 直排中文編輯 | 中 | 需 HarfBuzz vert/vrt2 特性與直排標點處理，測試成本高 |
| 拉丁字型視覺匹配 | 中 | 常見字型可達 Top-5 高命中；Arial 與 Helvetica 等近似字型無法可靠區分 |
| 中文字型視覺匹配 | 中／低 | 選取字數少時資訊量不足；黑體家族之間差異極小 |
| 文件內字形庫（同文件借字） | 高 | 掃描文件換數字的最佳方法，比系統字型更像原文 |
| Inverse Rendering | 中 | 分段估計可行；全參數聯合最佳化不可行 |
| 單色／漸層背景修復 | 高 | OpenCV 傳統修補即可 |
| 紋理、照片、防偽底紋背景修復 | 低 | 生成式修補會產生可見瑕疵，且結果不穩定；紙張紋理改以傳統範例式修補處理（ADR 0003），防偽底紋不在範圍內 |
| 表格儲存格編輯 | 中 | 需表格線偵測，保護線條不被修補覆蓋 |
| 段落自動重排 | 中 | PDF 無段落結構，只能依行距、縮排啟發式推斷 |
| 數位簽章保留 | 低 | 任何修改都會讓原簽章失效，只能警告與使用增量儲存 |

效能面沒有阻礙：單頁渲染 < 200 ms、單次區域 OCR < 300 ms（CPU）、候選字型粗篩 < 100 ms 都在可達範圍，前提是 OCR 與字型搜尋在背景 process 執行。

## 2. 推薦的跨平台架構

**五層架構，關鍵是三個邊界：介面不碰引擎、文件文字不由瀏覽器渲染、重運算不在介面 process。** 這三個邊界分別解決了可測試性、所見即所得，以及介面不卡頓。介面與核心分屬兩個 process，以 JSON-RPC 溝通。

&#91;embedded content: 系統分層架構 · 5 層、8 個引擎\]

- **IME 的處理方式**：編輯時在頁面圖片上疊一個 HTML 輸入框，由作業系統與 WebView 處理注音、倉頡、拼音組字（`compositionend` 事件後）才把文字送給 `preview`。瀏覽器的輸入法支援比自行在畫布上實作成熟得多。
- **渲染路徑**：原生 PDF 的預覽是把修改套用到記憶體中的文件副本，再由 MuPDF 重繪該區域，所以預覽就是匯出結果。圖片與掃描檔的新文字由自建 FreeType + HarfBuzz 渲染器疊加，匯出時使用同一個渲染器。
- **頁面圖片傳輸**：大圖不放進 JSON。核心把頁面磚塊寫進本機快取，透過 Tauri 的自訂協定（如 `tile://`）讓前端載入；JSON-RPC 只傳座標、文字與狀態。前端以 `view.set_visible` 回報可見頁範圍，核心依「與可見範圍的距離」排序磚塊工作，並丟棄已離開範圍的工作；被丟棄的請求由 `tile://` 回傳 HTTP 410，前端只要磚塊仍掛載就重試。每頁先以低解析度縮圖墊底，再疊上 1024 px 的清晰磚塊，縮放比例量化為 0.25 的倍數以提高快取命中（Spike B）。
- **行程模型**：介面（Tauri）與 Python 核心各一個 process；核心內再有兩個工作 process 池：渲染池（約 4 個 process，Spike B 顯示再多只會增加記憶體）與 OCR／字型匹配池（常駐載入 OCR 模型與字型快取），讓背景 OCR 不會拖慢捲動。核心當機時介面可自動重啟它，並從專案檔恢復。
- **快取**：頁面磚塊（依頁碼、縮放、編輯版本為鍵）、OCR 結果（依影像雜湊）、字型匹配結果（依文字列）三級快取，存在使用者快取目錄。磚塊快取要有容量上限並以 LRU 清理：Spike B 中一份 300 頁文件就用了約 235 MB。

## 3. 技術方案比較

**採用方案 E：Tauri 2 介面 + Python 核心，熱點再下放 Rust。** 它是方案 C（Tauri）與 D（Python + Rust 熱點）的組合：介面用網頁技術做得快、輸入法成熟，核心保留 Python 的 CV／OCR 生態。原先對 Tauri 的主要疑慮是 WebView 文字渲染各平台不同；但文件文字一律由核心渲染成圖片，這個問題就不存在。專案採 AGPL-3.0，所以 Qt 的 LGPL 本來也沒有授權障礙；不用 Qt 的理由是開發速度、安裝檔大小與貢獻者門檻。

### 為什麼選 Tauri：使用者體驗與 AI 開發

開發由 AI 代理完成，所以「兩種語言、人力較多」不再是主要成本，選擇以使用者體驗為準。

| 體驗項目 | PySide6／Qt | Tauri 2 + React |
| --- | --- | --- |
| 中文輸入法 | 好，需用疊加的輸入元件 | 最好，就是瀏覽器的輸入框 |
| 介面視覺與動畫 | 偏傳統桌面軟體，要做得現代需大量自訂 | 現代介面元件庫豐富，深淺色、動畫容易做好 |
| 安裝檔下載 | 約 200–300 MB | 約 150–250 MB |
| 大型 PDF 捲動與縮放 | 最流暢（原生繪圖） | 流暢，需磚塊懶載入與虛擬化清單 |
| 原生選單、檔案對話框、拖放 | 有 | 有（Tauri 提供） |

AI 代理的角度也站在 Tauri 這邊：React 是 AI 最熟悉的介面技術，而且前端可以單獨在瀏覽器打開，讓代理用 Playwright 截圖自行檢查畫面。唯一需要注意的體驗風險是大型 PDF 的捲動，已列入第 1 階段驗收。另外 Python 核心冷啟動約 1–2 秒，介面應先顯示、核心在背景啟動。

### 完整方案比較

評分 1–5，5 為最佳。

| 比較項目 | A. Python + PySide6 | B. C++ + Qt 6 | C. 全 Rust + Tauri | E. Tauri 2 + Python 核心（採用） |
| --- | --- | --- | --- | --- |
| 開發速度 | 5 | 2 | 3 | 4 |
| 跨平台相容性 | 4 | 5 | 4 | 4 |
| 中文輸入法 | 4 | 5 | 5 | 5 |
| 字型渲染一致性 | 4（自建管線） | 5 | 4（核心渲染） | 4（核心渲染） |
| PDF 編輯能力 | 5（PyMuPDF） | 5（MuPDF） | 4（MuPDF 綁定較不成熟） | 5（PyMuPDF） |
| 執行效能 | 3 | 5 | 5 | 4 |
| 記憶體使用量 | 3 | 5 | 5 | 3 |
| 安裝檔大小 | 2（200–300 MB） | 4（80–150 MB） | 5（60–100 MB） | 3（150–250 MB） |
| AGPL 相容性 | 5 | 5 | 5 | 5 |
| 開源貢獻者門檻 | 4 | 2 | 2 | 4 |
| CV／ML 生態 | 5 | 3 | 2 | 5 |

- **E 的主要風險**是兩種語言（TypeScript、Python）加上 process 間通訊。緩解方式是核心只暴露一個 `EditSession` 的 JSON-RPC 介面（第 10 節），並以 JSON Schema 自動產生 TypeScript 型別。
- **A** 仍是可行的備案，而且核心完全相同。若 Tauri 原型在大型 PDF 的捲動流暢度上遇到問題，可以改回 PySide6 而不重寫引擎。
- **C** 最輕、效能最好，但 Rust 的 OCR 後處理、影像演算法與字型工具生態遠不如 Python，演算法試錯會慢很多。適合在 1.0 之後逐步把熱點搬過去，而不是一開始就全部用 Rust。
- **B** 效能與一致性最佳，但 C++ 對開源貢獻者門檻最高，CV 演算法開發也最慢。

## 4. PDF 編輯引擎選擇及授權分析

**採用 PyMuPDF（MuPDF，AGPL-3.0）作為唯一的 PDF 引擎，搭配 fontTools 處理字型。** 專案採 AGPL 後，MuPDF 是開源世界中編輯能力最完整的選擇：渲染、字元級座標、內容串流讀寫、文字塗銷、字型嵌入與子集化、增量儲存都在同一個函式庫內。「精準地只替換幾個字形、其他不動」這一層仍需自己寫，但工作量比自建在 qpdf 上少很多。

| 函式庫 | 授權 | 本專案用途 | 與 AGPL 專案相容 |
| --- | --- | --- | --- |
| PyMuPDF（MuPDF） | AGPL-3.0 | 渲染、字元座標、內容串流改寫、塗銷、字型嵌入、增量儲存、簽章欄位讀取 | 是 |
| fontTools | MIT | 字型索引、讀取 cmap／OS2／fsType、變形字型實例化 | 是 |
| pikepdf（備用） | MPL-2.0 | MuPDF 修復不了的損毀檔、少數低階物件操作 | 是 |
| pypdfium2（交叉驗證） | Apache-2.0 / BSD-3 | 測試時以第二個渲染器檢查匯出檔，不隨產品發行 | 是 |
| Poppler | GPL | 不使用，功能與 MuPDF 重疊 | 不需要，略過評估 |

### 原生 PDF 改字流程

1. MuPDF 的 `get_texttrace()` 取得被點擊位置的字元、字形 ID、字型、顏色、字級與所屬文字段。
2. 以自建的內容串流直譯器解析該頁內容，定位對應的 `BT…ET` 區塊與 `Tj`／`TJ` 運算元，記錄文字矩陣、字型資源、`Tc`／`Tw`／`Tz`／`Ts` 狀態與填色。直譯器須遞迴進入 Form XObject；texttrace 與內容串流的字元數對不上時拒絕編輯，不猜測（Spike A 發現 7）。
3. 判斷原字型能否編碼新文字，「字形存在」須同時滿足三項：ToUnicode 或 cmap 可反查出編碼、字型程式中有該字形槽位、且該字形有外框。子集字型常保留空的字形槽位，只看 cmap 會誤判（Spike A 發現 4）。字形存在就直接改寫字串位元組。掃描軟體描出來的字型裡，同一個字常有很多個字形，有的描錯或認錯：沒改的字沿用自己原本的編碼，新打的字先用選取範圍裡、再用這一頁最常用的那個編碼（2026-12-30，`editor._codes_for`）。一個字形可以代表好幾個字（連字「fi」、掃描時黏在一起的字）：`page_model` 把它拆成並排的幾個字（`GlyphInfo.part`／`of`，`index` 數的是字、不是字形），沒動到就沿用原字形；只改其中一個字時，`replace` 把範圍擴大到整個字形，其他的字重寫。字型裡沒有那些字單獨的字形時，從合在一起的字形切出來（切在墨最少的地方），和這個詞的其他字做成一個小字型內嵌（`fonts/own_shapes.py`），不改用別的字型。直排、或傾斜超過 `SHAPE_SLOPE` 的文字不拆，維持不能改。
4. 字形不存在時：以 PostScript 名稱（去掉 `ABCDEF+` 前綴）在本機字型索引找完整字型，加入為新字型資源，匯出時只子集化新字型，舊子集保持原樣。**新子集一律用 fontTools 產生，不依賴 MuPDF 的 `subset_fonts()`**：MuPDF 1.28.6 子集化思源黑體 TC 失敗時不報錯、直接嵌入完整字型。嵌入後檢查 BaseFont 子集前綴、檔案大小，以及 CID 字型的 /W 陣列是否與內容串流使用同一套編號（CID 而非 GID；可用 `retain_gids` 或自行寫出 /W）（Spike A 發現 1、2）。
5. 將原文字段切成「修改前／修改後／被替換」三段，保留未修改部分的原始指令，僅替換中間段。新舊字寬不同時，在 `TJ` 陣列中修改後的字形之後插入補償值（−Δ寬 × 1000 ÷ 字級），讓同一運算元內後續字形維持原位；這也是「保留字級」排版模式的基礎（Spike A 發現 6）。**不用 MuPDF 的塗銷（redaction）來刪字**：塗銷會整個重寫頁面內容，可能改動鄰近圖片與向量物件。塗銷只用在使用者明確要「刪除並蓋住」的情況。
6. 依排版模式計算新寬度；超出原框時回報介面而非直接覆蓋鄰字。
7. 預設全量寫出新檔（開啟 garbage collection 與字型子集化）；已簽章文件改用增量儲存並警告。

**第 2 階段實作（2026-12-02）**：編輯單位是一個文字顯示運算子，選取範圍限於同一個運算子內，運算子不增不減，因此「頁、運算子序號、字形範圍、原文字」可作為修改的穩定錨點；Undo／Redo 與逐項停用都以「還原原始內容串流＋依序重播」實作。尚未支援、會明確拒絕的情況：跨運算子的選取、Form XObject 內的文字、Type 3 字型、缺 ToUnicode 的文字；子集缺字的本機字型補位（步驟 4）依賴第 4 階段的字型索引。已簽章文件的「另存新檔」是複製原檔後以增量儲存附加修改。

**替代字型（2026-12-03）**：步驟 4 找不到同名完整字型（或它不可嵌入、也缺字）時，由 `fonts/substitute.py` 從本機已安裝且允許嵌入的字型中，依原字型名稱推定類別（名稱看不出來的常見字型，如等線、Segoe UI、Aptos，另有對照表；明體、黑體、楷體；襯線、無襯線、等寬）與粗細，在固定的偏好清單內選一個涵蓋全部新字的字型，介面註明為替代字型。中文明體類優先 SimSun、黑體類優先 SimHei；但會量頁面上原字的直筆粗細，清單中第一個有相近粗細（差 15% 以內）字面的字型家族才入選，都不相近時取最接近的（2026-12-23）；阿拉伯數字與金額（只含數字、標點、符號與空白）依原字類別選（2026-12-29）：明體、楷體與看不出類別的字型，依序優先 Times New Roman、華文細黑（STXihei，macOS 上為 STHeiti Light）、SimHei，之後才用原類別清單；黑體與無襯線字型只從無襯線的清單選（中文黑體依序為華文細黑、SimHei、Arial；西文先用 Arial），並以原字型的數字量筆畫粗細，取第一個相近的；等寬字型先用等寬字型。圖片改字可由使用者指定新字的字型（只套用指定字面，不用其他行的字形；同行已有的字仍取自原圖）。上述商業字型只讀取本機已安裝者，不隨程式附帶。安裝檔另附 OFL 授權的替代字型：Noto Serif CJK TC（代 SimSun）、Noto Sans CJK TC（代 SimHei，Light 代華文細黑）與 Liberation（代 Times New Roman、Arial、Courier），約 104 MB，來源與 SHA-256 固定於 `fonts/manifest.json`，建置時由 `tools/fetch_fonts.py` 下載，不提交版本庫。

**替代字型的字級與基線（2026-12-04）**：以原內嵌字型中同類字元（漢字、數字或英文字母）與替代字型同一字元的字面高度取中位數，按比例調整替代字型的 `Tf` 字級（限 0.75–1.25），以 `Ts` 補回基線。非全形字的前進寬度按同一比例縮放；全形字保留原字距，字形置中。字型名稱判斷不出類別時，以原字形的直橫筆畫粗細比（≥1.6 視為明體／襯線）判斷；楷體仍只依名稱判斷。介面也可列出涵蓋新文字且允許嵌入的本機字型，讓使用者設定全域偏好；偏好會隨每筆 PDF 編輯記錄保存，重播時仍依序優先使用同名完整字型、該偏好字型，再使用既有自動替代清單。清單外的字型不會被自動選用；仍沒有時拒絕並說明原因。

**改字後的字距（2026-12-31）**：有些 PDF 不用 `Tc`，而是在 `TJ` 陣列的每個字之間寫數字來拉開字距。改字時，原本相鄰、改後仍相鄰的字保留兩者之間的數字；新字旁邊用這個詞共同的字距（`document/pdf/spacing.py`：至少四分之三的間隔相差不超過 30/1000 em 才算有共同字距，否則視為個別字對的 kerning，不套用到新字）。比共同字距多出 200/1000 em 以上的視為詞間空白，改字後仍保留。加字後放不下時，先把字距平均縮小到剛好放得下，仍放不下才回報超出。

**Type 1 字型（2026-12-03）**：支援內嵌 CFF（FontFile3 `/Type1C`、`/OpenType`）的 Type 1 字型，以及**未內嵌**的 12 個拉丁標準字型（Times、Helvetica、Courier 各四種字重）。未內嵌時，字形存在與否及字寬取自 MuPDF 繪製該字型所用的內建替代字型（PyMuPDF 內含，無新增相依套件），存檔仍不內嵌任何字型。Symbol、ZapfDingbats、其他未內嵌的 Type 1 字型，以及內嵌傳統 PFB（FontFile）程式的字型仍明確拒絕。

**改字時換顏色；寬度表以參照寫的字型（2026-12-21）**：改字框可以選文字顏色（`TextStyle.color`，RGB），預設照原本的顏色（`Selection.color`，取自 MuPDF 畫出的顏色）。選了顏色時走 `_replace_styled`：新字前寫 `rg`，新字後寫回原本的填色運算子（`PdfEditor._fill_before`：從頁面內容依 `q/Q` 追蹤 `cs`、`sc/scn`、`g/rg/k`，沒設過就是預設黑色），同一行其他的字顏色不變。有些製作程式把 CID 字型的寬度寫成 `/W [ 0 45 0 R ]`（寬度陣列是另一個物件）；以前把參照當成數字讀（CID 0–45 寬 0），改字時量錯寬度、把後面的字推出頁外，現在 `_resolve` 會把參照的陣列讀進來。

### 要特別處理的 PDF 情況

- **Identity-H 編碼且缺 ToUnicode**：中文公文 PDF 常見，抽出的文字是亂碼。改用局部渲染＋OCR 取得文字，再以字形 ID 對應。
- **Type 3 字型**：字形本身是繪圖指令，無法以系統字型替換，改走「向量外框文字」流程。
- **向量外框文字**：以區域內路徑物件的邊界框聚合成字元，刪除後插入新路徑或文字物件。
- **特別色（Separation／DeviceN）與 CMYK**：新文字必須沿用原色彩空間，不可轉成 RGB。
- **Tagged PDF**：修改後結構樹的實際內容（ActualText）要同步更新，否則可搜尋文字與無障礙朗讀會與畫面不一致。

## 5. 繁簡中文 OCR 模型選擇

**主引擎：PaddleOCR PP-OCRv5（偵測＋辨識）轉成 ONNX，在 ONNX Runtime 執行。** PP-OCRv5 以單一辨識模型同時涵蓋簡體、繁體與英文，輸出保留原字形，不會強制轉簡；授權為 Apache-2.0。版本與準確率仍應在自建測試集上驗證後定版。

| 引擎 | 繁簡中文 | 部署 | 角色 |
| --- | --- | --- | --- |
| PP-OCRv5 → ONNX | 同一模型支援繁簡英 | ONNX Runtime；Core ML／DirectML／CUDA 執行器 | 預設主引擎：行動版偵測（4.8 MB）＋伺服器版辨識（84.5 MB），共約 89 MB；低規格電腦可改用行動版辨識（16.6 MB）（Spike C） |
| PP-Structure（表格） | 同上 | ONNX | 表格儲存格結構，第 2 版再加 |
| Apple Vision | zh-Hant、zh-Hans | macOS 系統內建，零體積 | macOS 可選後端與交叉驗證 |
| Windows.Media.Ocr | 需安裝對應語言包 | Windows 內建 | 僅作備援，中文品質不如 PP-OCR |
| Tesseract 5 | chi\_tra、chi\_sim | 可離線 | 不建議，中文與低解析度表現較差 |

### 設計要點

- **不帶 PaddlePaddle 框架**：以 paddle2onnx 在建置時轉檔，安裝檔只帶 .onnx 檔。開源專案 RapidOCR 已提供同系列的 ONNX 版本可參考。
- **原生 PDF 不跑 OCR**：有正確 ToUnicode 的文字直接讀文字層；OCR 只用在掃描區域、圖片與編碼損壞的文字。
- **按需辨識**：點擊時只辨識點擊附近區域；全頁 OCR 在背景佇列執行並快取。
- **直排與旋轉**：偵測模型可得到任意方向多邊形；直排列先旋轉 90 度或逐字切割再辨識，需專門測試集。（2026-12-23 實作：兩種讀法合併，見 [ADR 0022](adr/0022-vertical-text-and-reflow-in-scans.md)）
- **繁簡詞彙修正**：對信心度低的字元，依文件判定的語言（繁／簡）提供候選字清單，而不是自動替換。
- **字形一致性檢查**：模型本身會把外觀相近的繁簡字看錯（Spike C 約 0.05% 字元，如「營」→「营」、「戶」→「户」），這不是程式轉換，但結果一樣違反「繁簡不可靜默互換」。因此先判定文件或區域的書寫系統，辨識結果中屬於另一個書寫系統的字一律標為低信心，並在介面列出兩種候選字，不直接寫入文件。2026-12-27 起（ADR 0025），圖上的證據足夠時（另一個寫法的機率 ≥ 0.02）改用模型自己的下一個候選字，同樣標為低信心並列出原讀法；日文依自己的字形判斷。
- **執行器白名單**：只允許 CPU 與各平台的 GPU 加速執行器（macOS 為 Core ML），由程式明確指定並拒絕其他執行器。ONNX Runtime 的 macOS 套件內含會連線雲端的 `AzureExecutionProvider`，違反離線規則（Spike C）。
- **Core ML 使用時機**：只對伺服器版模型啟用（辨識快約 1.9 倍、偵測快約 3.6 倍）；首次載入加編譯約 1.7 秒，需在背景預熱。行動版模型在 Core ML 上反而較慢，維持 CPU。
- **繁簡轉換**：OpenCC（Apache-2.0）預設關閉；台灣用詞使用 s2twp／ tw2sp 等含詞彙的設定檔。轉換後字元數可能改變（如「軟體」↔「软件」），必須進入排版模式檢查。
- **統一介面**：所有引擎輸出相同的 `OcrResult`（第 9 節），含每字元的多邊形與信心度，字型匹配依賴逐字元切割。
- **第 3 階段實作（2026-12-02）**：點擊時只偵測點擊處上下各 1 吋，並只辨識點擊的那一行（約 150–200 ms）；整頁辨識在獨立的 OCR process 池執行並依頁面版本快取。繁簡字表由 OpenCC 字典在建置時產生，排除兩種書寫系統都使用的字（如后、乾），只用於判定與標記。例外（2026-12-27）：价、适、种、确等 17 字雖然也是繁體的罕用字（不在 Big5 常用字內，對應字則在），現代繁體文件幾乎不用，所以確定是繁體的文件裡照簡體字處理；「拮据」和仍用於人名地名的字（筱、璇、涂、淀）不列入，也不作為判定書寫系統的依據。細節見 `docs/roadmap.md`。

## 6. 中英文字型匹配演算法

**採用四級漏斗：先用便宜的結構特徵把數百個字型篩到 20 個，再用渲染比對排出前 5 名，最後只對前 3 名做參數最佳化。** 全部字型都做渲染比對，單次就需數秒，無法即時。

### 第 0 級：文件內的確定資訊（優先於一切猜測）

- 原生 PDF：嵌入字型的 PostScript 名稱、FontDescriptor（StemV、CapHeight、Flags）直接決定字型，無需視覺比對。
- 掃描檔：同一頁已辨識的字元形成「文件內字形庫」。新文字中的字元若已在同一字型的文字列中出現，直接以該字形的影像為素材。數字表格的 10 個數字幾乎總是都找得到。

**逐字取代：每個字在哪裡（2026-12-20）**：`render/glyph_copy.py` 逐字改掃描檔的一行，每個新字都從頁面上複製。打字機與傳真機印的行是等寬的，格子仍是依墨跡擬合的等距格線，與以前相同。只有在格線合得上（每個字的墨跡偏離格線不超過四分之一字距）、每一格都框得到該字的全部墨跡、而且擦掉一格不會碰到旁邊的字時，才這樣處理：擦除框會外擴 1 px，修補範圍再外擴 1 px，`inpaint.erase` 還會帶走至少 2 px 的柔邊。其他行（全形漢字旁邊接半形數字、比例字體、19 位數帳號字距只有 1 px）改為實際量測：把這一行的墨跡（表格線除外）用一個小的動態規劃在各欄之間切給每個字，切線盡量穿過最少的墨跡、每個字都分到墨跡、寬度接近 OCR 的估計、可以略過 OCR 沒讀到的墨跡（例如括號），其他條件相同時則靠近 OCR 的位置。OCR 的字元框來自 CTC 影格，會漂移，在收據 5 px 寬的數字上可偏移整整一個字，所以不能只在它附近找切點。擦除時只擦被改的字自己的墨跡，旁邊字的墨跡交給修補程序當作不可改變的像素。新字對齊舊字墨跡的中心；兩者都是落在基線上的字母或數字時，也對齊舊字的底部（歪斜的傳真行並不水平）；只有新增或刪除的格子才依字距排在鄰字旁。比同類字（半形或全形）寬很多的格子不拿來當複製來源。（2026-12-23 補充）這一行沒有的字向本頁其他行借時，只借印法相同的行（`raster_edit.line_print`、`_same_print`）。比的是整行對整行，不是單一個字：口比號矮、聯的筆畫比較細，單看一個字會誤判。兩行都有同類字（數字或漢字）時，墨高要在 20% 內，筆畫寬數字在 12%、漢字在 17% 內（或 0.4 px）；任一行不同的漢字少於 5 個時量不準粗細，放寬到 40%，但只在沒有更確定的行時才借。沒有同類字可比時，行高在 40%、筆畫寬在 20% 內才借，同樣排在後面。標題的粗體字、附註的小字因此通常不會被拿來補字，改由字型畫；只有一兩個漢字的粗體行仍可能被借。使用者框選的字照用。

**剪貼圖片改成剪貼簿的用法；擦掉一塊（2026-12-21）**：剪貼工具（`ui/src/edit/ClipTool.tsx`）照剪貼簿的方式操作：框出一塊後「複製」（⌘C / Ctrl+C）或「剪下」（⌘X），複本跟著指標移動，在指標的位置「貼上」（⌘V 或按一下），先看預覽，可以拖曳或用方向鍵微調，按 Enter 套用。複製的可以一再貼上；剪下的只貼一次，等於搬移。Delete 或 Backspace 擦掉框起來的部分：`raster.clip_preview`、`raster.clip_commit` 接受 `erase`，`render.raster_edit.paste_clip` 只把那一塊照周圍的紙色補上、不貼任何東西，所以好幾行、表格的一格或一個印章可以一步擦掉，也能一步復原。剪下而還沒貼上時，預覽中原處已是空白；不貼上就按「完成」會擦掉它，按 Esc 則什麼都不改。這些按鍵只在剪貼工具裡有作用（`clipKey`），在輸入框裡打字或輸入法選字時不作用。跨頁以及在 PDF 文字頁上，貼上的是貼上當時頁面顯示的那一塊的圖，存在修改本身（`session/clipboard.py`；`raster.clip_*` 接受 `from_page`），所以之後再改來源頁不會影響它：在掃描頁上是 `piece` 點陣修改（深色優先），在 PDF 文字頁上是 `paste` 修改，一張紙色透明的圖，畫在頁面內容之上、新增文字之下。擦掉 PDF 文字頁的一塊時，中心落在框內的每一段字都以一筆 PDF 文字修改刪除（同一行其餘的字留在原位），框內的圖片照紙色補上；線條與圖形預設保留，表格的框線不會消失；勾選「剪下、刪除時連線條一起」（`lines`）時，完全在框內的線條與圖形也拿掉（`clipboard.hide_lines`：頁面內容裡畫它們的運算子改成 `n`，路徑不畫、它設的裁切照舊，運算子數目不變，文字修改的錨點不受影響；記在 `drop` 修改的 `lines`）。工具名稱改為「剪貼」（2026-12-21）。從 PDF 文字頁貼到 PDF 文字頁時不是圖：同一字型、大小的每一行字，在字型有安裝時，以新增文字（ADR 0009）寫回原來的位置，可以再編輯；其餘的（線條、圖形、圖片、沒安裝字型的字）來自存在修改裡的來源頁單頁 PDF（去掉那些字），以裁到該範圍的 form 畫上。擦掉一塊時，完全在框內的註解、表單欄位、印章，以及只有這一頁畫的 form（印鑑、標誌）也一併拿掉；多頁共用的 form 保留。剪下是貼上與擦掉原處合成一個 batch，一步復原，跨頁也一樣。旋轉過的頁面照顯示的方向處理：貼上的那一塊保持複製時看到的樣子。可搜尋的掃描檔（圖片上有一層看不見的 OCR 文字）：以像素貼上的一塊，框內看不見的字也一起帶到貼上的位置，仍然看不見（點陣修改或 `paste` 修改的 `hidden`：來源頁的單頁 PDF 只留那些字，以裁到該範圍的 form 畫上，同一頁或跨頁都一樣，再複製一次也會跟著走）；從掃描頁剪下或擦掉一塊時，框內看不見的字也刪掉（`hidden_drop`），所以搜尋和複製文字找到的是頁面現在顯示的內容。「貼上」按鈕（指標不在頁面上）貼在原處正下方，跨頁時貼在同樣的位置，不用指標最後離開頁面的位置（那會落在面板底下）；跟著指標的複本顯示複製的那一塊。掃描頁上另外畫了東西（掃描圖上的字被擦掉、再以 PDF 文字寫在圖上的頁面，別的程式重建或改過的；或貼上的簽名、線條）時，頁面仍是一張掃描圖，但框內有這些東西的那一塊不走只讀掃描像素的 `clip`（掃描像素在那裡是空白的紙；`Clipboard.drawn_over`），而照頁面的兩層貼上：掃描本身的像素（`piece`），以及畫在掃描上的東西（`over`：來源頁去掉掃描圖、框外的東西，以裁到該範圍的 form 畫上，字仍是字、可以搜尋，線條與圖片保持清晰）。畫在掃描上的字若字型有安裝（PDF 製作程式的 `*Family-Style-1234` 這類名稱也對應得到），寫成可以再編輯的新增文字，與 PDF 文字頁貼上相同；剪下或擦掉時，框內畫在掃描上的字一起刪掉（`hidden_drop`），框內的其他圖片照紙色補上。

**移走上層、搬回去、仍要修改（2026-12-28）**：剪貼工具可以把蓋在文字上的印章、浮水印、圖片移走並留下文字（掃描頁分離彩色墨，`render/lift.py`；PDF 文字頁拿掉物件，`session/clipboard.py`），在修改紀錄搬回去；是不是印章由使用者決定（`edit.set_seal`）。畫面品質造成的拒絕可以用 `force` 解除。印章本身的字、防偽底紋上的字、印章放回改過的文字上，三項鎖定，原因寫在 `render/locked.py`。PDF 裡重複畫的字一起改。設計見 [ADR 0026](adr/0026-lifting-the-upper-layer.md)。

### 第 1 級：硬條件篩選（約 1 ms）

- 字元覆蓋：字型必須包含新舊文字的全部 Unicode 碼位（SQLite 索引中的 cmap 位元圖）。
- 語言地區：繁中文字只考慮有 TC／HK 字形的字型，或支援 OpenType `locl` 語言標籤 `ZHT` 的多地區字型（如 OTC 格式的思源）。
- 嵌入權限：匯出為 PDF 時排除 OS/2 fsType 為「限制授權」的字型。

### 第 2 級：結構特徵粗篩（< 50 ms）

從影像量測、與索引中預先計算的值比對：

- 拉丁／數字：x 高度與大寫高度比、筆畫粗細與字高比、粗細對比（襲線體／無襲線）、字寬比例、數字是否等寬（tabular figures）。
- 中文：橫竪筆畫寬度比（宋體類 ≫ 1、黑體類 ≈ 1）、筆畫末端形狀（楷體類較不規則）、字面大小佔字身比例、重心高度。
- 以這些特徵計算加權距離，取前 20 名。

### 第 3 級：渲染比對（約 100–300 ms）

1. 用 FreeType＋HarfBuzz 把 OCR 結果以候選字型渲染，字高與基線先依影像量測值對齊。
2. 逐字元對齊（以 OCR 切割框對齊質心），避免字距誤差放大成整列不匹配。
3. 計算兩種互補分數，組合成排名：

```latex
S = w_1 \cdot \mathrm{SSIM}(I, R) + w_2 \cdot \left(1 - \frac{\mathrm{Chamfer}(E_I, E_R)}{d_{\max}}\right)
```

其中 I 為二值化的原圖、R 為候選渲染、E 為邊緣。預設 w1 = 0.4、w2 = 0.6，以測試集調校。

| 方法 | 準確度 | 運算成本 | 建議 |
| --- | --- | --- | --- |
| SSIM | 中，對對位誤差敏感 | 低 | 主分數之一 |
| 正規化互相關 NCC | 中，對光照較穩 | 低 | 做對位搜尋，不做排名 |
| Chamfer／距離轉換 | 高，對小偏移與筆寬容忍 | 中 | 主分數之一 |
| 邊緣相似度 | 中 | 低 | 已含於 Chamfer |
| 字形輪廓相似度 | 高，但依賴乾淨切割 | 高 | 只用在高解析度原生向量文字 |
| 特徵嵌入（CNN） | 拉丁高、中文待驗證 | 訓練高、推論低 | 第 2 版，以合成資料訓練 |

### 第 4 級：前 3 名做 Inverse Rendering（第 7 節）

最佳化後的殘差重新排名，信心度取第 1 名與第 2 名分數的差距而非絕對值：差距小代表「幾個字型一樣像」，UI 應顯示「接近」而非假裝確定。

**第 10 階段後修正（2026-12-02）**：排名改用擬合後的灰階重現誤差（顏色與模糊擬合完成後，墨水周圍的平方差除以對比），不再用最佳化時的遮罩距離殘差。掃描模糊後，明體的細橫筆低於二值化門檻，遮罩看起來像黑體，黑體反而殘差較小；灰階比較仍看得到細筆畫。殘差仍用於最佳化與品質分級。拉丁文行的第 2、3 級改以整個單字比對：每個字以字型本身的字距與 kerning 渲染，縮放到影像量到的高度並模糊到與影像相同，同樣以 SSIM＋Chamfer 計分。高對比與襯線字型的髮線在掃描後斷開，字母之間沒有空白欄可切，但字間空白可靠。拉丁文行不套用 x-height 篩選（依賴字母裁切與 OS/2 數值，實測有字形相同但數值不同的字型）。

**第 4 階段實作（2026-12-02）**：第 1 級的語言地區篩選以字型名稱中的 TC／HK／TW／SC 標記優先，其次才看 OS/2 code page，因為實測有字型宣告錯誤（Songti TC 只宣告簡體 code page）。第 2 級暫以少數有辨識度的字實際渲染比對代替預先計算的結構特徵，拉丁字型多時首次比對需數秒，第 8 階段改用預先計算的特徵。OCR 的字元框在比對前會對齊到字間空白，否則裁切會切到鄰字。細節見 `docs/roadmap.md`。

### 中文字型的實際限制

中文不應追求「辨識出是哪一個字型」，而是「渲染結果與原圖沒有可見差異」。微軟正黑體、蘋方、思源黑體在 12 pt 掃描檔上往往無法區分，只要字重與字面大小對，選哪個都一樣。所以 Top-1 準確率不是好的中文指標，應以「渲染相似度達標率」衡量（第 14 節）。

## 7. Inverse Rendering 實作方案

**15 個參數中有 10 個可直接量測，只有 5 個需要最佳化，且分兩個階段各自最佳化。** 這樣單一候選字型的調校可在 100–200 ms 內完成；15 維聯合搜尋則容易陷入局部最佳解、耗時數秒。

| 參數 | 估計方式 | 階段 |
| --- | --- | --- |
| 旋轉 | OCR 多邊形方向＋文字列底部點的穩健直線擬合 | 量測 |
| 傾斜（skew） | 垂直筆畫方向直方圖 | 量測 |
| 基線 | 非下伸字元底部的中位數 | 量測 |
| 文字顏色 | 前景像素去除邊緣後的中位數（Lab 色彩空間） | 量測 |
| 背景顏色 | 選取框外圍環帶的中位數 | 量測 |
| 不透明度 | 前景、背景色差與筆畫中心亮度反推 | 量測 |
| 模糊（點擴散） | 邊緣切線剖面的寬度 | 量測 |
| Gamma／抗鋸齒 | 即時以 4 倍解析度渲染＋上列模糊＋縮小，不單獨估計 | 量測 |
| 垂直縮放 | 來自字高，通常等於 1 | 量測 |
| 子像素位置 | NCC 對位的二次曲面插值 | 量測 |
| 字級大小 | 初值取自字高，再最佳化 | 第 1 階段 |
| 水平縮放 | 初值 1.0 | 第 1 階段 |
| 字元間距 | 初值 0 | 第 1 階段 |
| 字重 | 變形字型調 wght 軸；非變形字型在同家族字重之間選擇 | 第 2 階段 |
| Kerning | 先用字型內建的 kern／GPOS；只對殘差大的字對微調 | 第 2 階段 |

### 最佳化策略

1. **目標函數**：影像前景遮罩與渲染結果的距離轉換殘差（比像素 L2 平滑，對小偏移有梯度）。
2. **第 1 階段**（3 維：字級、水平縮放、字距）：先在 1/2 解析度做粗網格（約 5×5×5），再用 Nelder-Mead 或有界 BOBYQA 在全解析度精修。三維問題不需要 SciPy 的大型工具箱，自寫約 100 行，可省下 SciPy 約 40 MB 的安裝體積。
3. **第 2 階段**（離散＋低維）：字重候選逐一評估；kerning 只修正殘差超過閾值的字對。
4. **參數重用**：同一文字列、同一段落的後續修改直接繼承已估計的參數，結果存入專案檔；這也是「不要每次都重新搜尋全部字型」的實作方式。

**第 5 階段實作（2026-12-02）**：基線不單獨量測，而是每次試算以互相關（次像素）對位，因為中文與拉丁字母的字底不在同一條線上。目標函數改為「邊緣距離＋（1 − 重疊比）」，只用填滿遮罩的距離轉換時會以較小字級搭配較寬字寬來補償。模糊以灰階比較選擇，文字顏色在擬合後以最小平方法求解。目前每個候選約 1.5–2.5 秒，未達本節 100–200 ms 的目標，列入第 8 階段。細節見 `docs/roadmap.md`。

**打字機字體（2026-12-21）**：圖片上一行的字距固定（打字機、傳真；字元間距的四分位距不超過中位數的 15%）時，候選字型除了字型比對的前三名與常用的宋體、黑體，還加上已安裝的打字機字體（內附的 Courier Prime、Courier New、Courier，最多 4 個字面），由反向渲染的殘差決定。只看輪廓的比對很少把它們排進前面（打字的字模糊、不均勻），整行重畫時就會用上無關的無襯線字；Windows 沒有接近打字機的字型，所以內附 Courier Prime（SIL OFL 1.1）。

**圖片文字換顏色（2026-12-22）**：圖片改字框也能選文字顏色，只換選取的字（框裡選一個字就換這個字，選整行就換整行；沒有選取就是整行）。字不重畫：每個像素保留它的墨量（對紙的深淺，0–1），只換墨的顏色（像素 + 墨量 ×（新顏色 − 原本的墨色）），所以字形、邊緣和顆粒都不變。字的位置：編輯沒動到的字用 OCR 的字框；編輯畫上的字從改動區域的墨跡找，每個字一段墨（同一個字的幾段合併，黏在一起的字從墨最少處切開）。位置只由編輯後的像素與記錄算出，重播的結果相同（記錄的 `colors`：各段的起訖與 RGB，加上原本那行的框與字框）。以外框畫成的文字、移動或縮放過的行還不能換色。

**右鍵選單（2026-12-22）**：右鍵選單由介面自己畫（`ContextMenu`），WebView 內建的選單（重新載入等）只留在文字輸入欄位裡。頁面上：修改這裡的字、修改整行、只改這個字（PDF；圖片只有修改這一行）、複製這一行的文字、修正辨識與加入詞庫（掃描頁，打開改字框並直接進入那一步）、在這裡新增文字（PDF）、剪貼一塊。圖片改字框：選取的字（或整行）換成黑、紅、藍或其他顏色、恢復原色，在輸入框裡另有剪下、複製、貼上、全選；也能修正辨識、加入詞庫。右鍵會先讀當下的選取（macOS 的右鍵會先選起指標下的字）。剪貼框：複製、剪下、貼在按右鍵的地方、刪除、連線條一起、換到別處、重新框選、套用、完成。PDF 改字框：文字換成黑、紅、藍或其他顏色、恢復原色，在輸入框裡有剪下、複製、貼上、全選，另有刪除這段、選整段文字、套用、取消。選單只是既有按鈕與快速鍵的另一個入口，不增加新的編輯方式。

**拆出的物件可以移動與刪除（2026-12-22）**：重建本頁拆出的圖片與線條（ADR 0015）在沒有文字的地方點一下就選起來（`edit.select` 的 `object`；線條畫在圖片上面，所以先選線條，圖片裡較小的優先）。拖曳或用方向鍵移動（每次 1 pt，Shift 10 pt；連續按鍵停下約半秒後才算一筆修改），Delete 刪除，Esc 完成；右鍵選單也有刪除。`objects.edit` 把移動量（使用者空間 pt）記在拆物件那筆紀錄的 `moved`，刪除的記在 `removed`（`b<n>` 圖片、`r<n>` 線條），以取代紀錄的方式修改，所以一次復原一步。物件仍由目前的像素切出，移動只改畫的位置。有移動或刪除的專案檔寫成 `format_version: 9`：0.1.56 以前的版本不認得這兩個欄位，會把物件畫回原處，所以拒絕開啟。`objects.list` 列出一頁的物件與目前位置。

### 未來選項：可微分渲染

以字形 SDF（符號距離場）寫一個可微分渲染器，可對所有連續參數做梯度下降。它的精度上限較高，但需要 PyTorch 等大型依賴，且 SDF 渲染與 FreeType 的 hinting 結果不完全一致。建議在 1.0 後作為研究項目評估。

## 8. GUI Wireframe

**編輯發生在文件上的原位，而不是在右側面板。** 使用者點擊數字後，選取框標出原文字，內嵌編輯框緊貼在其下方，預覽在使用者輸入時直接疊在頁面上。

&#91;embedded content: 主畫面 wireframe · 簡易模式，編輯一個金額欄位\]

- **五區配置**照需求：上方工具列、左側縮圖、中間畫布、右側屬性、下方狀態列。簡易模式工具列只有 8 個按鈕。
- **確認方式**：Enter 提交、Esc 取消；提交前都只是預覽，不進入修改歷史。
- **超出原框時**：編輯框下方出現黃色提示與三個選項（縮小字級、壓縮字寬、向左延伸），由使用者選擇。
- **信心度的呈現**：簡易模式只用「高／中／低」三級文字；「低」時自動展開候選字型，讓使用者直接點選。
- **批次取代**以對話框列出每一處的頁碼、前後文與縮圖，預設全部勾選、可逐項取消。

## 9. 核心資料結構

**所有座標以 PDF 使用者空間（pt，原點左下）為準，影像座標只在影像子系統內部使用。** 這條規則避免縮放、旋轉頁面與 Retina 倍率造成的換算錯誤，是此類軟體最常見的錯誤來源。和 MuPDF 座標的換算一律用 `document/pdf/page_space.to_mupdf`，不直接用 PyMuPDF 的 `transformation_matrix`：頁面旋轉過時，它不含裁切的位移。所有結構皆為不可變（frozen），編輯以新物件取代舊物件，Undo 因此只需保存參照。

```python
from dataclasses import dataclass, field
from enum import Enum
from typing import Literal

class RegionKind(Enum):
    NATIVE_TEXT = "native_text"        # 有可用文字物件
    BROKEN_TEXT = "broken_text"        # 文字物件存在但缺 ToUnicode
    VECTOR_OUTLINE = "vector_outline"  # 文字已轉外框路徑或 Type 3
    RASTER = "raster"                  # 掃描或圖片中的文字

@dataclass(frozen=True)
class Quad:                     # 任意方向四邊形，支援旋轉與直排
    pts: tuple[tuple[float, float], ...]  # 4 點，使用者空間 pt

@dataclass(frozen=True)
class FontRef:
    source: Literal["embedded", "system", "bundled", "doc_glyph_bank"]
    postscript_name: str
    file_hash: str | None       # 系統或內附字型的 SHA-256
    collection_index: int = 0   # TTC/OTC 子字型
    variation: tuple[tuple[str, float], ...] = ()  # 如 (("wght", 550.0),)
    pdf_resource: str | None = None  # 原 PDF 中的 /F1 等資源名稱

@dataclass(frozen=True)
class TextStyle:
    font: FontRef
    size_pt: float
    fill: tuple[str, tuple[float, ...]]  # (色彩空間名稱, 分量)，保留 CMYK/Separation
    char_spacing: float = 0.0   # Tc
    word_spacing: float = 0.0   # Tw
    h_scale: float = 1.0        # Tz/100
    rise: float = 0.0           # Ts
    matrix: tuple[float, ...] = (1, 0, 0, 1, 0, 0)
    vertical: bool = False
    language: Literal["zh-Hant", "zh-Hans", "en", "und"] = "und"

@dataclass(frozen=True)
class Glyph:
    char: str                   # 已正規化（NFC）的字元
    glyph_id: int | None
    quad: Quad
    confidence: float = 1.0     # 原生文字為 1.0

@dataclass(frozen=True)
class TextRun:                  # 同一樣式的連續字元
    id: str
    page: int
    region_kind: RegionKind
    glyphs: tuple[Glyph, ...]
    style: TextStyle
    baseline: tuple[tuple[float, float], tuple[float, float]]
    content_ref: tuple[int, int] | None = None  # 內容串流中運算元位置

@dataclass(frozen=True)
class OcrResult:
    text: str
    quad: Quad
    glyphs: tuple[Glyph, ...]
    confidence: float
    language: str
    orientation: Literal[0, 90, 180, 270]
    reading_order: int

@dataclass(frozen=True)
class FontCandidate:
    font: FontRef
    score: float
    margin_to_next: float       # 與下一名的分差，用作信心度
    render_params: "RenderParams"

@dataclass(frozen=True)
class RenderParams:
    size_pt: float
    h_scale: float
    char_spacing: float
    rotation_deg: float
    skew_deg: float
    color_rgba: tuple[float, float, float, float]
    blur_sigma_px: float
    variation: tuple[tuple[str, float], ...] = ()

class LayoutMode(Enum):
    PRESERVE_SIZE = "preserve_size"
    FIT_BOX = "fit_box"
    ALIGN_LEFT = "align_left"
    ALIGN_RIGHT = "align_right"
    ALIGN_CENTER = "align_center"
    ALIGN_DECIMAL = "align_decimal"
    EXPAND = "expand"
    WRAP = "wrap"

@dataclass(frozen=True)
class EditOp:                   # 一次使用者修改 = 一筆紀錄
    id: str
    timestamp: str              # ISO 8601
    page: int
    target_run: str
    char_range: tuple[int, int]
    old_text: str
    new_text: str
    style: TextStyle
    layout: LayoutMode
    engine: Literal["pdf_text", "pdf_vector", "raster"]
    mask: Quad | None = None    # 影像修復的允許範圍
    enabled: bool = True        # 逐項取消修改

@dataclass
class Project:
    format_version: int
    source_path: str            # 相對於專案檔：分享的專案不透露製作者電腦的資料夾
    source_sha256: str          # 開啟時驗證原檔未被改動
    edits: list[EditOp] = field(default_factory=list)
    signature_warning_acknowledged: bool = False
```

**專案檔格式**：一個 ZIP 容器（副檔名自訂），內含 `manifest.json`、`edits.jsonl`（每行一筆 EditOp，便於差異比較）、`cache/`（OCR 與字型匹配結果，可刪除重建）、可選的原檔副本。不使用 SQLite 作為專案檔，SQLite 只用於本機字型索引。

## 10. API Interface Design

**核心引擎對 GUI 只暴露一個 `EditSession` 門面；各引擎以 `typing.Protocol` 定義，可個別替換與單獨測試。** 耗時操作一律回傳 `Job`（可取消、可回報進度），在背景 process 執行，GUI 主執行緒不會被阻塞。

**第 1 階段實作（2026-12-02）**：方法目錄在 `core/src/reglyph_core/rpc/protocol.py`，每個方法宣告 Pydantic 參數與結果模型及執行方式（`inline` 在分派執行緒、`thread` 在請求執行緒池、`tile` 進渲染佇列）。`Job` 以 JSON-RPC 本身實作：長時間請求在完成前送出 `rpc.progress` 通知，前端以 `rpc.cancel` 取消，被取消的請求回傳錯誤碼 `CANCELLED`。TypeScript 型別由 `python -m reglyph_core.rpc.schema` 產生到 `ui/src/rpc/protocol.gen.ts`，`tools/check.sh` 檢查兩者一致。核心層不引用任何介面模組，可以無 GUI 執行測試與命令列批次。

```python
from typing import Protocol, Iterable
import numpy as np

class Job[T](Protocol):
    def result(self, timeout: float | None = None) -> T: ...
    def cancel(self) -> None: ...
    def on_progress(self, cb: "Callable[[float], None]") -> None: ...

class DocumentBackend(Protocol):          # PDFium+qpdf 實作；圖片另有實作
    def page_count(self) -> int: ...
    def page_size(self, page: int) -> tuple[float, float]: ...
    def render_tile(self, page: int, rect: tuple[float, float, float, float],
                    scale: float) -> np.ndarray: ...
    def classify_regions(self, page: int) -> list["Region"]: ...
    def text_runs(self, page: int) -> list[TextRun]: ...
    def hit_test(self, page: int, x: float, y: float,
                 mode: "SelectionMode") -> TextRun | None: ...
    def signature_info(self) -> list["SignatureInfo"]: ...

class OcrEngine(Protocol):
    name: str
    def recognize(self, image: np.ndarray,
                  langs: Iterable[str]) -> list[OcrResult]: ...

class FontIndex(Protocol):
    def rebuild(self, dirs: Iterable[str]) -> Job[int]: ...  # 增量，以檔案雜湊跳過未變字型
    def covering(self, text: str, lang: str) -> list[FontRef]: ...
    def by_postscript_name(self, name: str) -> FontRef | None: ...
    def embedding_allowed(self, font: FontRef) -> bool: ...

class TextRenderer(Protocol):            # 唯一的文字渲染入口，預覽與匯出共用
    def shape(self, text: str, style: TextStyle) -> "ShapedText": ...
    def rasterize(self, shaped: "ShapedText", params: RenderParams,
                  supersample: int = 4) -> np.ndarray: ...

class FontMatcher(Protocol):
    def match(self, crop: np.ndarray, ocr: OcrResult,
              hint: FontRef | None, top_k: int = 5) -> Job[list[FontCandidate]]: ...

class InverseRenderer(Protocol):
    def fit(self, crop: np.ndarray, ocr: OcrResult, font: FontRef,
            init: RenderParams | None) -> RenderParams: ...

class Inpainter(Protocol):
    def restore(self, image: np.ndarray, mask: np.ndarray,
                protect: np.ndarray) -> np.ndarray: ...  # protect = 表格線、鄰字

class LayoutEngine(Protocol):
    def fit(self, new_text: str, run: TextRun, mode: LayoutMode) -> "LayoutResult": ...
    # LayoutResult 含 overflow: bool 與建議方案，不會自動覆蓋鄰字

class EditSession(Protocol):             # GUI 唯一使用的入口
    def open(self, path: str) -> Job["DocumentInfo"]: ...
    def select(self, page: int, x: float, y: float, mode: "SelectionMode") -> Job["Selection"]: ...
    def preview(self, sel: "Selection", new_text: str,
                overrides: dict | None = None) -> Job["PreviewImage"]: ...
    def commit(self, sel: "Selection", new_text: str, layout: LayoutMode) -> EditOp: ...
    def undo(self) -> None: ...
    def redo(self) -> None: ...
    def set_enabled(self, edit_id: str, enabled: bool) -> None: ...
    def find(self, query: str, regex: bool = False,
             scope: "Scope" = ...) -> Job[list["Match"]]: ...
    def replace_all(self, matches: list["Match"], new_text: str) -> list[EditOp]: ...
    def save_project(self, path: str) -> None: ...
    def export(self, path: str, fmt: "ExportFormat",
               incremental: bool = False) -> Job["ExportReport"]: ...
```

- **傳輸層**：`EditSession` 的每個方法對應一個 JSON-RPC 2.0 方法，經 Tauri sidecar 的 stdin／stdout 傳送；`Job` 的進度與結果以通知（notification）推給前端。頁面磚塊不走 RPC，由核心寫入快取後以 `tile://` 協定載入。
- **型別同步**：第 9 節的 dataclass 以 Pydantic 匯出 JSON Schema，再自動產生 TypeScript 型別，前後端不會各寫一份。
- **預覽延遲預算**：使用者每打一個字就呼叫 `preview`，舊的預覽 Job 自動取消；原生 PDF 目標 < 50 ms，影像模式 < 150 ms（字型與參數已在選取時完成）。RPC 來回本身約 1–2 ms，不是瓶頸。
- **匯出報告** `ExportReport` 列出使用替代字型的位置、超出框的修改、失效的簽章，讓使用者在匯出後確認。
- **搜尋比對的正規化**：`find` 比對前先把相容字元正規化（如 U+00A0 → 空格、U+2011 與 U+00AD → 連字號、全形與半形數字），只用於比對，不改變儲存與寫回的文字。ToUnicode 常把同一字形對應到這類碼位（Spike A 發現 3）。
- **命令列介面**：同一個核心可無介面執行（`reglyph edit in.pdf --find ... --replace ...`），方便測試，也是開源社群常見的需求。
- **第 7 階段實作（2026-12-02）**：`find` 以一對一的字元對應正規化，所以比對位置即原文位置；`replace_all` 先檢查全部（批次預覽）再只取代通過的部分，合為一步 Undo。CLI 為 `reglyph find／edit／info`，打包後由 sidecar 執行檔帶子指令提供。
- **第 8 階段實作（2026-12-02）**：以 `tools/bench.py` 量測後最佳化，沒有用到 GPU 或 Rust：Inverse Rendering 每個候選約 0.26 秒（接近第 7 節 100–200 ms 的目標；原 1.5–2.7 秒），字型比對改用 FreeType 渲染後一行 0.2–0.7 秒，不需預先計算結構特徵；文字磚塊以灰階 PNG 無損編碼，約快三倍。效能基準依機器保存基準值，退步超過 15% 即報警（第 14 節）。細節見 `docs/roadmap.md`。
- **第 9 階段實作（2026-12-02）**：自動更新依第 15 節第 5 點實作，但**自動檢查預設關閉**、由使用者在選單開啟（產品須可完全離線）；只有發行腳本帶入公鑰的版本能更新，並啟用 `requireSignedVersion` 防降級。Windows 安裝程式只登記 `.reglyph`，不登記 PDF 與圖片（Tauri 的 NSIS 會把登記的副檔名設為預設程式）。第 15 節管線的授權審查改為 `tools/license_audit.py`（同時產生 SBOM），並納入本機檢查。DMG 改以 `hdiutil` 製作。細節見 `docs/roadmap.md` 與 `docs/packaging.md`。
- **第 10 階段實作（2026-12-02）**：第 14 節的指標以合成資料集量測，開發集全部達標，驗證集兩項在門檻邊緣（繁中 300 dpi 錯誤率 2.08%、拉丁字型 Top-5 86.7%）。依資料集調整：OCR 對大字行另以半尺寸辨識（解決台灣字型置中「、」的漏讀），但不採用把字讀成另一書寫系統的結果；行框收緊到墨水；Inverse Rendering 沿基線量測傾斜行並以行寬估計起點；字型比對第 2 級取 5 個拉丁字。繁簡一致性檢查擴大為：文件書寫系統未定時，同一行內繁體與簡體專用字並存者標示少數方。模糊測試修正了內容串流解析器的無窮迴圈。結果見 `docs/quality-report.md`。
- **第 10 階段後修正（2026-12-02）**：補足驗證集未達標的兩項。OCR 以模型本身的證據補回貪婪解碼漏掉的「、。，」（行內某個字距比字元間距寬一整格，且該處標點機率夠高；兩種尺寸的辨識結果都算），並把幾乎被讀成「。」的「·」改回「。」；補回的標點標示為低信心並記錄原讀法。字型比對與 Inverse Rendering 的量測不再把標點計入字高與基線（台灣字型的「、：」置中）。拉丁文字型比對改以單字為單位（第 6 節第 4 級說明），一行約 0.6–1.1 秒，比逐字比對慢約四成。三組資料集（含一組完成後才產生的新驗證集）全部達標，見 `docs/quality-report.md`。
- **影像修改評估與修正（2026-12-03）**：資料集為每個掃描樣本加上「改一個數字或詞」的理想結果，以 App 的 RPC 流程（OCR、字型比對、修改、另存）評估讀回率、修改行外像素與相似度。修正：影像文件原本以約 3 倍放大做 OCR（MuPDF 對圖片文件不列出內嵌影像），改用原始解析度；表格相鄰欄位依欄間空白分開，字距拉開的詞保持完整；影像修改只動改變的字並逐字放回原位，新字以色彩增值混合並加上原字的顆粒，紋理背景以複製修補，印章下的字拒絕修改（ADR 0002）。原生 PDF：Word 匯出的 WinAnsi TrueType 字型沒有 ToUnicode 時由編碼找字，子集中寬度為 0 的字寫入實際寬度。見 `docs/quality-report.md`。
- **OCR 讀出印章下的字（2026-12-03）**：紅色或藍色印章（有外圈或外框的大塊彩色形狀）在 OCR 讀取的影像中依其顏色通道變為透明並校正到紙色，章下的數字可正確讀出，章內文字不再併入該行（`core/src/reglyph_core/ocr/seals.py`）。只影響 OCR 的輸入，文件與存檔不變；印章下的字仍不可修改（ADR 0002）。OCR 快取版本升為 6。

## 11. Repository Directory Structure

**單一 monorepo：Python 核心、React 前端、Tauri 外殼三個子專案，核心不得 import 任何介面模組。** 以 AGPL-3.0 發布，根目錄附 `LICENSE` 與 DCO 說明（不使用 CLA，見第 18 節）。

```
ReGlyph/
├── LICENSE                     # AGPL-3.0 全文
├── CONTRIBUTING.md             # 含 DCO 說明
├── THIRD_PARTY_LICENSES/       # 建置時自動整理
├── core/                       # Python 核心（uv 管理）
│   ├── pyproject.toml
│   └── src/reglyph_core/
│       ├── model/              # 第 9 節資料結構（Pydantic）
│       ├── document/
│       │   ├── pdf/            # mupdf_backend.py, content_stream.py, font_embed.py, signature.py
│       │   ├── image/          # loaders（ImageIO/WIC 橋接）, exporters
│       │   └── classify.py
│       ├── ocr/                # base.py, ppocr_onnx.py, apple_vision.py
│       ├── fonts/              # index/, match/, glyph_bank.py, locale.py
│       ├── render/             # FreeType + HarfBuzz 渲染器
│       ├── inverse/
│       ├── inpaint/
│       ├── layout/
│       ├── text/               # Unicode 正規化、全半形、OpenCC
│       ├── session/            # EditSession、Undo/Redo、專案檔
│       ├── workers/            # process pool、Job、快取
│       ├── rpc/                # JSON-RPC 伺服、schema 匯出
│       └── cli.py              # 命令列介面
├── ui/                         # React + TypeScript 前端（pnpm）
│   ├── src/
│   │   ├── canvas/             # 頁面磚塊檢視、選取、內嵌編輯框
│   │   ├── panels/             # 縮圖、屬性、歷史、搜尋取代
│   │   ├── rpc/                # 自動產生的型別與用戶端
│   │   └── i18n/               # zh-TW.json, zh-CN.json, en-US.json
│   └── tests/                  # 前端單元測試
├── src-tauri/                  # Tauri 2 外殼（Rust）
│   ├── tauri.conf.json         # sidecar、權限、安裝檔設定
│   └── src/                    # sidecar 管理、tile:// 協定、日後的 Rust 熱點
├── models/                     # 模型清單（URL、SHA-256、授權）
├── fonts/                      # 可散布的 OFL 字型清單
├── tools/
│   ├── convert_models.py       # paddle → onnx
│   ├── gen_testset/            # 合成測試文件產生器
│   └── license_audit.py        # 檢查相依授權與 AGPL 相容性
├── tests/
│   ├── unit/  integration/  golden/  bench/
│   └── e2e/                    # 驅動 Tauri 的端對端與截圖測試
├── packaging/                  # py2bin 建置腳本、macOS entitlements
├── docs/                       # ADR、開發者指南、RPC 文件
└── tools/check.sh              # 本機檢查，取代雲端 CI（ADR 0001）
```

## 12. MVP 功能範圍

**MVP 的主角是原生 PDF；圖片與掃描檔只做「單行、單色背景」的修改。** 原生 PDF 是使用者最常見的需求，也是能在第一版就做到「看不出修改」的部分；把圖片模式做滿會讓 MVP 延後約一倍時間。

### 納入 MVP

- macOS（Apple Silicon、Intel）與 Windows 10/11 x64
- 開啟 PDF、PNG、JPEG、TIFF、WebP；匯出 PDF、PNG、JPEG
- 原生 PDF：點擊／雙擊編輯、字元／字詞／整行選取、中英文與數字、原嵌入字型優先、子集缺字時本機字型補位
- 數字編輯模式：千分位、小數位、貨幣符號、百分比、負數、右對齊與小數點對齊
- 繁簡英 OCR（PP-OCRv5，CPU），用於掃描區域與缺 ToUnicode 的 PDF
- 圖片／掃描檔：單行文字、單色或漸層背景、文件內字形庫、前 5 名候選字型、第 1 階段 Inverse Rendering
- 排版模式：保留字級、套入原框、左／右／中對齊；超出時警告
- 單頁與全文件搜尋取代（僅原生文字），含批次預覽
- 多層 Undo／Redo、修改歷史、逐項取消、專案檔、預設另存新檔
- 數位簽章偵測與警告
- Simple Mode 完整；Advanced Mode 只提供字型、字級、顏色、字距、候選字型與信心度
- 繁中、簡中、英文介面（可在 App 內切換，預設跟隨系統），深淺色，High DPI

### 第 2 版以後

- 圖片與掃描檔的直排中文與段落重排（辨識、修改、同一段之內的重排已實作，見 [ADR 0022](adr/0022-vertical-text-and-reflow-in-scans.md)；PDF 原生直排與 90 度旋轉文字、單一選取的文字框與自動換行已實作，見下）
- 表格儲存格模式（設計見 [ADR 0023](adr/0023-table-cells.md)：用框線找格子，不用模型。PDF 和掃描檔改字不越過框線已實作；填表和改整格待做）
- 複雜背景（照片）修復（設計見 [ADR 0024](adr/0024-photo-backgrounds.md)：用傳統方法，不用 AI 模型。補不好就拒絕、擋下防偽底紋已實作；讓照片上的字可以改待做）；紙張紋理已於第 10 階段以複製修補與 PatchMatch 處理（ADR 0002、0003）
- 第 2 階段 Inverse Rendering、特徵嵌入字型辨識
- 向量外框文字與 Type 3 字型編輯
- GPU 加速（Core ML、DirectML、CUDA）
- Windows ARM64 原生版、HEIC、TIFF／WebP 匯出的進階選項
- （正規表示式搜尋、修改前後對照檢視、繁簡轉換已實作，見下）

**修改前後對照檢視（2026-12-23 實作）**：每頁並排畫兩份，左邊是剛開啟時的樣子、右邊是修改後，放在同一個捲動區，所以不需要另外同步；右邊就是平常的頁面，照常可以修改。圖塊的版本 0 固定代表剛開啟時的頁面：`page.render_tile` 對改過的頁面收到 `rev = 0` 時，從原始檔（不是工作副本）繪製，外殼與快取鍵不變；其他舊版本仍回 `STALE`。原始檔在開啟後被換掉、移走或改過時拒絕（`SOURCE_CHANGED`），不把別的內容當成原本的樣子。不同的地方由 `page.differences` 比對兩個畫面算出（`session/verify.changed_areas`，與另存後的檢查共用繪製與門檻），不看是哪一種修改，所以改字、貼上、移動物件、重建都適用；橫向 12 pt、縱向 2 pt 內的差異算同一處；同一行文字（頁面的文字行，或圖片修改記錄的行）裡左右重疊的也算同一處，因為大字上下兩部分的距離比小字的行距還大；座標為 PDF user space。比對在繪製的 process 執行，介面逐頁詢問，目前頁優先。

**繁簡轉換（2026-12-23 實作）**：只在使用者於尋找面板的「繁簡轉換」按下時才轉；方向與是否換用詞由使用者選（`tw2s`、`tw2sp`、`s2tw`、`s2twp`）。`text/conversion.py` 自行套用 OpenCC 的規則（先依詞典切開，再逐步取最長的詞），詞典由 `tools/gen_script_tables` 在建置時轉成 `conversion.txt.gz`（約 0.5 MB），不附原生程式庫，也不以路徑開檔，中文使用者名稱下照常可用；測試逐字和 OpenCC 比對，唯一差別是略去 `TSCharactersExt`（簡體字形幾乎沒有字型收錄）。用詞另有例外（`_KEPT`、`_ADDED`）：OpenCC 照電腦用語換的日常詞（項目、代碼、審核、社區、行程、執行…）保留原詞，只換字形；只會是電腦用語的複合詞（源代码、应用程序、项目经理）照換。`edit.replace_all`、`raster.replace_all` 都回報 `rpc.progress`，還沒改動前可以取消。`edit.find`、`ocr.find` 的 `convert` 列出會變的最小範圍與新字，再走原有的 `edit.replace_all`、`raster.replace_all`（`texts` 每處一個新字串）：先檢查，通過的一次套用，一步復原。圖片中讀法不確定（`low_confidence`、`cross_script`）的字不轉。整頁轉換時每行各自挑的字型會粗細不一，所以同一頁印法相同的行（`raster_edit.printed_alike`）改用其中最多字採用、且含有新字的那個字型；沒有新字時改用同類的字型（楷體配楷體），轉成簡體時優先用為簡體製作的字型。逐字比對多半像楷體的行就用楷體，因為整行擬合常誤選一起試的宋體。整組換用的字型若要糊得多才像原文（`BLUR_TOL`），改試下一個；同組裡擬合大小離群的行改用原本的大小；沒有字型相近的行（手刻的公司章）不轉，回報 `failed`。轉換不向別行借字，因為頁上「已有」的另一種寫法多半是誤讀。漢字換漢字時，中間沒改的標點和數字不重畫，新字對準原字的位置。含假名的日文行不列入。讀回檢查見下方圖片文字的批次取代。

**第 6 階段實作（2026-12-02）**：圖片與掃描檔的修改都在影像原始解析度進行，PDF 影像物件原地改寫並保留原始位元組以便還原；背景以平面模型修補並保護表格線，紋理背景明確拒絕；同一行出現過的字取自原圖（文件內字形庫）。細節見 `docs/roadmap.md`。

**PDF 文字的大小與文字框（2026-12-16 實作）**：`edit.preview`／`edit.commit` 的 `style`（`width`、`height`、`box_width_pt`）讓新文字可調整字寬、字高，或在指定寬度的文字框內自動換行。運算子的拆法與補位字型相同：`Tf`、`Tz` 設定大小，每行一個 `TJ`，以 `Ts` 移到該行，再以字距回到原筆位置，所以文字矩陣不變，選取範圍外的文字不動。斷行規則在 `text/wrap.py`（避頭尾、英數不拆）；行距取附近同字級文字的行距，沒有時為 1.3 倍字級。會蓋到上下行時回報 `overflow`（`overflow_axis: "y"`），只比對文字，不比對圖形與表格線。只支援 `Tj`／`TJ`。比例是相對於編輯當下看到的文字，所以再次調整會另成一筆修改；換行後的各行是獨立的運算子，要一起重排須先復原。含這類修改的專案檔寫成 `format_version: 2`，舊版會拒絕開啟而不會畫錯。

**PDF 直排與旋轉文字（2026-12-16 實作）**：剩餘空間、行距與重疊一律在 `editor.Frame` 的座標計算：`s` 沿文字前進方向，`t` 為換行方向，橫排即 x、y，直排為往下與往左，所以同一套程式處理直排字型（WMode 1）與 90 度旋轉的文字（含 Word 的 `@` 字型）。MuPDF 回報的直排字框寬度為 0，`page_model` 依 `/W2`、`/DW2` 重建。直排換欄需要水平移動筆位置，而直排字型的 `TJ` 只能上下移、`Ts` 也沒有幫助，因此切換到一個橫排字型、只送數字的 `TJ` 來移動，不畫任何字。補位字型另外嵌入一份 `Identity-V`，標點取 GSUB `vert` 字形。`width`、`height` 以螢幕所見為準。非直角的斜字不能縮放、換行或移動；每個直排字各自定位的 PDF 仍只能逐字修改（見 `docs/next-plan.md` 設計 A）。

**各地的數字寫法（2026-12-26 實作）**：**只提醒，不套用（2026-12-27，使用者決定）**：寫進文件的一律是使用者輸入的內容；下面的規則只用來算出 `EditCheck.suggested`，由改字框顯示，使用者按了才填入輸入框。不依地區決定，照文件本身的寫法。`text/numbers.py` 的 `Style`（千分位符號、小數點、是否印度式分組）認得 `1,234.56`、`1.234,56`、`1 234,56`、`1'234.50`、`12,34,567`；`page_style` 由整頁的數字判斷，互相矛盾就當作不知道。原數字看不出來的（小於 1000 的數字變成四位以上；`1.234` 是一千多還是一點多），由 `EditSession._numbers_around` 收集的同欄數字決定，金額（有貨幣或小數）再看同頁；單獨的整數可能是編號，不看同頁。四位數和五位以上分開計，因為西班牙文、波蘭文等從五位才分。都看不出來就照輸入。開頭是 0 的是號碼，不改格式。同欄的數字至少兩個、而且多數的小數位數和原數字不同時（數量、單價：3、10、2.5），小數照輸入，不補零；原數字以 0 結尾（980.00）或有貨幣符號的，仍補到原來的位數（2026-12-27）。圖片文字仍照輸入寫。依據是 Unicode CLDR 的格式資料；台灣《統一發票使用辦法》沒有規定千分位。

**讓位與移動（2026-12-16 實作）**：`style.push` 只在新文字放不下時作用：同一行（欄）上與選取範圍相連（間隔小於 1 em）的文字，往後移動新文字增加的長度，其他文字不動。同一運算子的後半段以字距移動；其他運算子在運算元前後各加一個相反的字距，所以編號與筆的終點不變。移動後仍碰到別的文字或頁緣時回報 `overflow`。介面一律送出 `push`，紀錄只在真的用到時保留。`style.dx_pt`、`dy_pt` 是螢幕方向的位移，移到別處的文字會和所有文字比對重疊。（同日擴充：往左也會讓位。靠右、置中或對齊小數點時，前面相連的文字往前移，`pushed_pt` 為負值。數字靠左而右邊放不下時，session 自動改用靠右，並把改用的版面寫進紀錄。）

**跨運算子的文字（2026-12-16 實作）**：相鄰且畫法相同的運算子組成 `editor.Run`，選取、尋找、全部取代與文字框都以 Run 為單位。「畫法相同」由 `content_stream.Look` 比較實際生效的圖形狀態（矩陣線性部分、顏色、描繪模式、裁切、ExtGState、線條、標記內容），不是檢查中間出現哪些運算子，所以 Word 每段各自 `q … W n … Q` 的寫法也能合併；中間若畫過圖形則不合併。字距上限為半個空白（0.1–0.25 em），全形字之間 0.3 em，旁邊有空白字元時 1 em。修改時先以 `_merge` 把選取的字形移到第一個運算子（以字距保持原位，各運算子的前進量不變，編號不變），之後與一般修改相同；試算在記憶體中的頁面模型進行，不動文件。錨點多一個 `end_op`；含這種修改的專案為格式 4。直排與 90 度旋轉也適用，`'` 與 `"` 運算子、跨內容串流的文字不合併。

**圖片文字搜尋（2026-12-16 實作）**：`ocr.find` 在辨識出的行內搜尋（`text/ocr_search.py`：與原生搜尋相同的正規化，另外忽略空白；不做繁簡轉換）。搜尋範圍為沒有文字層的掃描頁、圖片文件，以及一般頁面上夠大的圖片（只留圖片內、且不是頁面本身文字的行）；已有隱形文字層的掃描檔由原生搜尋處理。還沒辨識的頁列在 `pending`，介面逐頁以 `recognise` 呼叫，所以結果逐頁出現，取消後讀完的頁仍在快取。修改過的頁以「修改內容的雜湊」命名快取（`EditSession.page_state`），Undo／Redo 與下次開啟都能沿用。

**圖片文字的批次取代（2026-12-20 實作）**：`raster.replace_all` 接受 `ocr.find` 的結果與新文字，同一行的多處合成該行的一筆修改（由右往左替換；重疊的略過，回報 `overlap`），每行照單行修改的方式擬合與乾跑檢查，缺字只取先前讀過的頁（`page_glyphs=auto`），不提供略過印章檢查；轉成外框的文字回報 `shapes`，要個別修改。因為沒有人看每一行的預覽，每行另外做「讀回檢查」：在記憶體中套用、切出該行重新辨識，先只讀該行，不夠時再連周圍（上下各 0.6 行高）一起讀；每個改變的字詞要讀得出新的、讀不到舊的，整行有至少 0.8 和預期相同（`_unread`；不計常漏的標點，沒改的字讀錯或讀成另一種寫法不算這次修改的錯），否則回報 `unreadable` 不套用。改的字被讀成另一種寫法（貨讀成货）時，比較畫面上的字比較像新字或舊字（`_drawn_as`）；在一份 200 dpi 的傳真上，三處把字畫壞或把旁邊的字擦掉的修改都因此擋下。通過的修改以一個 `batch` 加入，一步復原；讀法不確定的結果（`uncertain`）預設略過。介面在搜尋面板的圖片結果下方提供「檢查圖片中的取代」與「取代圖片中的 N 處」，可取消，逐處標示狀態；正規表示式搜尋不取代圖片文字。

**個人詞庫（2026-12-20 實作，ADR 0016）**：資料夾裡的 `lexicon.txt` 是使用者用文字編輯器修改的詞庫（一行一個詞；`錯讀 => 正確`；`#` 註解）。`ocr/user_lexicon.py` 在結果送出前套用（讀快取、整頁辨識、點一行；`Server._lexed`），快取只存原始讀法，檔案改過就重讀。四個字以上的詞每四個字最多差一個字，差的字要信心度低於 0.95、在候選字裡或形近（含繁簡對應字）；數字不改成其他數字、不增減空格、不改長單字的一部分。改過的字帶 `lexicon` 標記、原讀法為候選字。RPC：`lexicon.info`、`lexicon.open`、`lexicon.add`。

**修正辨識與修正記錄（2026-12-20 實作，ADR 0018）**：辨識文字框的「修正辨識」改一行的讀法、不改圖片；修正存在資料夾的 `readings.json`（鍵為文件、頁與修改狀態），送出結果時在詞庫之後套用（`Server._served`），只套在框重疊一半以上、而且仍讀成原讀法的地方，所以搜尋、複製與可搜尋 PDF 拿到修正後的文字。修正記錄預設關閉；開啟後另存行圖、前後讀法、字高、頁面種類與解析度（`training/`，上限 500 MB），可匯出成 zip。同一錯讀修正兩次以上，建議加入詞庫。RPC：`ocr.correct`、`corrections.info`、`corrections.set`、`corrections.clear`、`corrections.export`。說明見 `docs/ocr-corrections.md`。

**私人測試集（2026-12-20 實作）**：`tools/private-eval/private_eval.py` 用目前的辨識流程重讀修正記錄（匯出的 zip 或資料夾裡的記錄），量修正時的讀法、現在的讀法、加上詞庫後的字元錯誤率，全部與傳真、掃描、相片分開；`--compare` 與之前的報告逐行比較。報告含使用者的文字，只寫到 repository 之外的資料夾。Windows 與 macOS 都可以雙擊 `tools/private-eval/` 裡的 `.bat`、`.command`，用 ReGlyph 自己的 Python 執行。說明見 `docs/private-testset.md`。

**字形庫（2026-12-20 實作，ADR 0019）**：逐字取代（`render/glyph_copy.py`）在這一行、框選的字、本頁其他行都找不到字時，最後查字形庫（`render/glyph_library.py`）。字形庫預設關閉；打開後，掃描頁與圖片以原始檔案辨識完，就在背景執行緒收信心度 ≥ 0.95、不和旁邊相連的字（灰階 alpha PNG），以同一行數字與大寫字母（中文字則以中文字）的墨高與基線為量尺。依字樣分組：共同字形狀相似（相關係數中位數 ≥ 0.8）、大小 10%、筆畫 15%、清晰度 0.15、等寬行的字距 15% 內；每組每字最多 5 個，全部 100 MB。只用和這一行有共同字且形狀相似的組，依這一行同類字的墨高縮放、放在它們的基線上；貼上的字形連同位置與墨色存進修改記錄，重播不依賴字形庫。批次工具 `tools/glyph-library/` 讀整個資料夾，別台電腦的字形庫可以合併。RPC：`glyphs.info`、`glyphs.set`、`glyphs.clear`、`glyphs.merge`。說明見 `docs/glyph-library.md`。

**用圖形畫的文字（2026-12-16 實作）**：轉成外框的文字沒有字型與字元，由 `document/pdf/outline_text.py` 處理。`read_paints` 讀出頁面內容串流的每個路徑與其圖形狀態；`find_line` 取出 OCR 行框內大小像字的子路徑，依順序與距離（動態規劃）配給辨識出的字，配不出來就拒絕。`fit_face` 以外框尺寸（不是像素）比對候選字型，得出字級、字寬、基線與字距。改字時，不動的字保留原位元組；要移動的字從原路徑取出，緊接在原運算子後以 `q … cm 路徑 f Q` 重畫，所以顏色與裁切不變；行內已有的字複製原形，沒有的字取字型外框（只用允許嵌入的字型）。剩餘空間以頁面上所有圖形、文字與圖片計算，包含表格線。超出裁切範圍時拒絕。紀錄的 `engine` 為 `outline`，專案檔為格式 5。介面沿用 `raster.check／preview／commit`，先認圖形再認圖片。限制：表單物件（Form XObject）內的圖形、整段重疊的字形、OCR 讀錯的字。

**變長的方向（2026-12-17 實作，取代 2026-12-16「數字放不下時自動改用靠右」的規則）**：`layout` 為 null 時由 `EditSession._place` 決定，結果在預覽的 `layout` 回報；使用者指定時照做，沒有空間就回報 `overflow`，不改方向。只有數字會選邊：同頁其他數字的右緣與它對齊（`_in_column`）且左移只帶動符號時，保持右緣；否則右邊沒有文字、表格線、格子邊或圖片（`editor.drawn`，逐個子路徑的外框）就往右長，不然往左長。兩邊都不空時，先推開後面的文字，再考慮推前面的。再次修改同一處時沿用原本的方向；方向不同則另加一筆修改，因為保持的是目前文字的那一端。影像與圖形文字沒有欄位判斷：先往右，超出才往左。

**方向與對齊是兩件事（2026-12-17 實作）**：`session/placing.py` 的 `Place` 分成 `grow`（放不下時框往哪邊延伸；null 為自動）與 `align`（框比文字寬時文字靠哪邊；null 為自動）。框與文字等長時兩者無法區分，編輯器的 `Layout` 一次表示兩者，所以 `Place.candidates(longer)` 把設定換成依序嘗試的 `Layout`：變長看 `grow`，變短看 `align`，「縮入原寬度」則不變長。有自動換行的框寬度由使用者決定，`Layout` 決定框的位置，`TextStyle.align` 決定各行靠哪邊；兩者不同時專案檔為格式 6。RPC 的 `layout` 保留給不分這兩者的呼叫端（命令列、舊介面），給了就以它為準。

**影像中的小字（2026-12-17 實作）**：行高小於 32 像素（`WEIGHT_MIN_LINE_PX`）時，筆畫只有 1–2 像素寬，切字、量粗細與擦除都不可靠。`raster_edit._apply_enlarged` 把該行附近以三次內插放大 3 倍，照大字的流程修改，再取每個原像素中心的值寫回「改變量」，所以沒改到的像素完全不變。放大不會增加細節，因此筆畫粗細仍照小字的方式估計（`_measures_strokes`），擦除的邊緣則加寬（`_margin`）；漢字依量到的柔邊繪製，且不少於一個原像素的柔邊（`_han_blur`），否則縮回時細筆畫會斷；並沿著筆畫擦到行框外。放大後被判為背景太複雜時，改回原本的作法。紀錄中的 `fine` 為真才使用，舊專案的修改維持原樣。

**漏讀的字（2026-12-26 實作）**：橫排的行裡，辨識漏掉的字不再被擦掉或蓋住。`render/unread.py` 找出不屬於任何讀到的字的墨水，記在紀錄的 `unread`；修改時從那裡切開，有變的段落各自修改，其餘整段平移像素。打回去的字不會重複；放哪裡說不準時狀態是 `unread`，請使用者先修正辨識。整行都讀到時不記錄，結果與之前逐像素相同。見 ADR 0002。

**移動文字（2026-12-17）**：`TextObject` 加上握把、外圍 8 px 可抓範圍、方向鍵微調與 Shift 單向；`snap.ts` 讓左、中、右與上、中、下緣對齊 `edit.objects` 的其他文字框（5 px 內），也對齊原本的位置。拖曳時編輯視窗變淡且不接收點擊。

**圖片文字的移動與縮放（2026-12-16 實作）**：`raster.preview`／`raster.commit` 也接受 `style` 的 `width`、`height`、`dx_pt`、`dy_pt`，換算成影像像素後存在紀錄的 `raster.transform`。`render/raster_move.py` 取出該行筆畫的透光度、修補原處紙面，再以相乘方式放到新位置；只移動時像素不變，縮放以筆畫左緣與底線為錨點。文字變長時先移動再改字（只需要新位置有空間），變短時先改字再移動。移到有墨水的地方或超出影像回報 `overflow`。掃描檔隱藏文字層的位置不會跟著移動。含這類修改的專案檔寫成 `format_version: 3`，0.1.26 以前的版本會拒絕開啟。介面的拖曳操作由 `TextObject.tsx` 供 PDF 與圖片共用。

## 13. 開發時間及技術難度估算

**以 4 人團隊估算：MVP 約 20 人月，約 5–6 個月；1.0 正式版約 44 人月，約 12–14 個月（含約 10% 緩衝）。** 改用 PyMuPDF 後，第 2 階段從 7 人月降到 4.5 人月。團隊組成假設：PDF／字型工程師 1、電腦視覺工程師 1、前端（React + Tauri）工程師 1、測試與 DevOps 1。開源社群貢獻不計入估算。

與需求中的時程相比有兩項調整：Undo／Redo 與專案檔必須在第 2 階段就以指令模式建立，事後加入等於重寫編輯層；安裝檔、簽章與公證應從第 1 階段就放進 CI，而非到第 9 階段才做。

| 階段 | 內容 | 人月 | 難度 | 主要風險 | MVP |
| --- | --- | --- | --- | --- | --- |
| 1 | Tauri 外殼、Python sidecar、JSON-RPC、頁面磚塊渲染、打包與簽章流程 | 3 | 中 | 大型 PDF 捲動流暢度、sidecar 簽章 | 是 |
| 2 | 原生 PDF 文字與數字編輯（PyMuPDF）、Undo/Redo、專案檔 | 4.5 | 高 | 內容串流邊界情況、字型子集 | 是 |
| 3 | 繁簡英 OCR（ONNX） | 2 | 中 | 低解析度準確率 | 是 |
| 4 | 字型索引與自動匹配 | 4 | 高 | 中文候選可區分度低 | 是（簡化版） |
| 5 | Inverse Rendering、排版模式 | 3 | 高 | 參數不收斂 | 第 1 階段 |
| 6 | 圖片文字編輯、背景修復 | 4 | 高 | 紋理背景瑕疵 | 單色背景 |
| 7 | 搜尋取代、批次預覽、命令列介面 | 1.5 | 低 | — | 是 |
| — | 第 2 版功能：直排、表格、向量文字、複雜背景 | 10 | 高 | 測試資料集不足 | 否 |
| 8 | 效能最佳化、GPU、Rust 熱點 | 3 | 中 | 各平台執行器相容性 | 否 |
| 9 | 安裝程式完善、自動更新 | 1.5 | 中 | macOS 公證、防毒軟體誤判 | 基本版 |
| 10 | 測試資料集、授權審查、發行 | 4 | 中 | 字型授權問題 | 部分 |
| — | 緩衝 | 3–4 | — | — | — |

## 14. 測試計畫

**測試資料集以程式合成為主：每份文件都帶有已知的字型、字級、位置與文字，才能自動計算準確率。** 真實掃描檔只用來做少量的端對端驗收，且必須是自行製作或取得授權的文件。

### 合成資料產生器（`tools/gen_testset`）

1. 以 ReportLab（BSD）或自建渲染器產生 PDF，涵蓋：繁簡英混排、字型子集、缺 ToUnicode、向量外框、旋轉、直排、表格、全半形、變形字型、CMYK、已簽章。
2. 將同一批 PDF 以 72–600 dpi 點陣化，加入模糊、雜訊、傾斜、0.5–2 度旋轉、JPEG 品質 50–95，模擬掃描與翻拍。
3. 每個樣本輸出一份 JSON 標註：文字、字型、字級、顏色、每個字元的四邊形。
4. 字型以 OFL／Apache 字型為主；系統字型只在對應平台的 CI 執行器上產生，結果不提交至版本庫。
5. 台灣公文、戶政與地政用字專用測試集（謄、戶、籍、繳、釐等）。Spike C 中伺服器版辨識的錯誤有 44% 來自「謄」一個字。比對時另行統計全形與半形標點、拉丁大小寫的差異，避免它們掩蓋真正的錯字。

### 指標與驗收門檻

以下門檻為初始目標，在第 4 階段結束時依實測資料重新校正。

| 指標 | 計算方式 | MVP 門檻 |
| --- | --- | --- |
| OCR 字元錯誤率 CER（300 dpi） | 編輯距離 ÷ 總字數 | 繁中 ≤ 2%、簡中 ≤ 2%、英數 ≤ 1% |
| OCR 字元錯誤率（150 dpi） | 同上 | ≤ 6% |
| 拉丁字型 Top-1／Top-5 | 合成樣本，近似字型組視為同一類 | ≥ 70%／≥ 92% |
| 中文渲染相似度達標率 | 最佳候選的 SSIM ≥ 0.9 的樣本比例 | ≥ 85% |
| 邊界框準確度 | 與標註的 IoU | 平均 ≥ 0.9 |
| 版面保留 | 未修改區域匯出前後的像素差異 | 0 個像素變動 |
| 原生 PDF 物件保留 | 書籤、連結、圖片串流位元組比對 | 100% |
| 預覽延遲（P95） | 按鍵到畫面更新 | 原生 < 80 ms、影像 < 200 ms |
| 點擊到可編輯（P95） | 點擊到編輯框出現 | 原生 < 150 ms、影像 < 1.5 s |
| 記憶體 | 300 頁文件開啟後的常駐量 | < 1.5 GB |
| 捲動流暢度（300 頁） | 閱讀與瀏覽速度下的畫格時間；空白頁畫格比例 | p95 ≤ 20 ms；空白 0% |
| 跳頁後變清晰（P95） | 跳到任意頁到清晰磚塊顯示 | < 300 ms |
| OCR 繁簡互換 | 辨識結果中被換成另一書寫系統的字元，且未被字形一致性檢查攔下 | 0 |
| 跨平台渲染一致性 | 同一編輯在 macOS、Windows 匯出的像素差異 | 文字渲染位元相同；影像修復區每像素差 ≤ 1 灰階 |

### 測試層級

- **單元測試**（pytest）：內容串流解析與改寫、數字格式、Unicode 正規化、字型索引。核心層覆蓋率 ≥ 80%。
- **整合測試**：「開啟→選取→修改→匯出→重新開啟→抽出文字」，驗證新文字可搜尋、舊文字已消失。
- **黃金影像測試**：匯出結果與預期影像比對。因為渲染器是內附的 FreeType，要求跨平台位元相同，而不是「容許誤差」。
- **視覺回歸測試**（WebdriverIO 或 Playwright 驅動 Tauri）：主要畫面在 1×、2× 縮放、深淺色下的截圖，允許小幅差異。
- **模糊測試**：以損毀、異常的 PDF 樣本測試解析器不會當機或無限迴圈。
- **效能基準**：每次合併記錄上表延遲與記憶體，退步超過 15% 即報警。

## 15. 安裝程式與跨平台 CI/CD

**Tauri 的打包工具負責安裝檔與簽章，macOS 的 Python 核心先用 py2bin 組裝成 sidecar 再放進去（ADR 0006；Windows 見 ADR 0005）。macOS 分別建置 arm64 與 x86\_64 兩個安裝檔，而非 universal2。** onedir 啟動快、不會在暫存目錄解壓，防毒軟體誤判較少。sidecar 內的每個可執行檔與動態函式庫都必須先簽章，否則 macOS 公證會失敗，這是此架構最容易卡住的一步，應在第 1 階段就打通。

| 建置目標 | GitHub Actions 執行器 | 安裝檔 | 簽章 |
| --- | --- | --- | --- |
| macOS arm64 | macos-14 或更新（Apple Silicon） | DMG | Developer ID（含 sidecar 內所有二進位檔）+ notarytool 公證 |
| macOS x86\_64 | Intel 執行器（需確認仍提供） | DMG | 同上 |
| Windows ARM64 | 第 2 版 | — | — |
| Windows x64（ADR 0005） | macOS 建置、windows-latest 冒煙測試 | 免安裝資料夾（py2bin 組裝核心、cargo-xwin 編譯外殼），不用 PyInstaller、不出安裝檔 | 尚無 |
| Linux（開源加碼） | ubuntu-latest | AppImage、deb | 第 2 版評估 |

GitHub 的 Intel macOS 執行器正逐步淘汰，若已無法使用，可改在 Apple Silicon 上以 Rosetta 建置，或自架一台 Intel Mac 執行器。

### 管線

目前以本機檢查取代雲端 CI（ADR 0001，規格見 `docs/ci-spec.md`）；下列步驟 1–2 改在開發者電腦執行，步驟 3 發行前再決定。

1. **每次推送**：Python（ruff、mypy、pytest）與前端（eslint、tsc、vitest）在三平台矩陣執行；檢查 RPC schema 與自動產生的 TypeScript 型別一致。
2. **每次合併至主幹**：整合測試、黃金影像測試、效能基準、`license_audit.py`（發現與 AGPL-3.0 不相容的授權即失敗）、端對端截圖測試、產生未簽章的測試安裝檔。
3. **發行標籤**：py2bin 組裝 sidecar → 簽章 sidecar → `tauri build` → 簽章與公證 → 乾淨虛擬機安裝冒煙測試（開啟、修改、匯出一份樣本）→ 產生 SBOM（CycloneDX）與第三方授權清單 → 發布到 GitHub Releases，附對應的原始碼壓縮檔（AGPL 要求）。
4. **模型與字型**：模型轉換在獨立環境（`tools/convert_models/`）執行，鎖定所有相依（含 onnx-graphsurgeon、sympy），並設定 `POLYGRAPHY_AUTOINSTALL_DEPS=0`；否則 paddle2onnx 與 Polygraphy 會在缺少套件時於執行中用 pip 上網安裝（Spike C）。OCR 模型預設內附於安裝檔（約 89 MB），滿足離線要求；Noto CJK 字型包以可選下載或離線擴充包提供。所有下載以 SHA-256 驗證。
5. **自動更新**：用 Tauri 的 updater 外掛（更新包有簽章驗證）；更新檢查只傳送版本號，可關閉。

### 安裝檔體積預估

Tauri 外殼與前端約 10–15 MB（使用系統 WebView，Windows 10/11 已內建 WebView2）、Python 執行環境約 15 MB、PyMuPDF 約 20–30 MB（壓縮後；PyMuPDF 2.x 必定帶入 onnxruntime，與 OCR 共用同一份，兩者版本須一起鎖定）、OpenCV headless 約 40–60 MB、ONNX Runtime 約 20–60 MB、OCR 模型約 89 MB（行動版偵測＋伺服器版辨識；fp16 可望降到約 45 MB，尚未驗證準確率）。壓縮後安裝檔約 150–250 MB。再瘦身的方向是不帶 SciPy、用 OpenCV 的 headless 版本，以及把較大的 OCR 模型改為首次使用時下載（仍保留離線安裝包）。

**第 1 階段實測（macOS arm64，尚無 OCR）**：sidecar 77 MB（壓縮後 37 MB），其中 PyMuPDF 47 MB、Python 執行環境 17 MB；ReGlyph.app 共 118 MB。PyMuPDF wheel 內附約 49 MB 的 `layout` 版面分析模型，產品不使用，打包時排除。細節見 `docs/packaging.md`。

## 16. 開源發行及第三方授權風險

**建議的元件都可以併入 AGPL-3.0 專案；要注意的只有三件事：FreeType 要選 GPL 授權選項、不引入只限 GPL-2.0 的元件、不上架 Mac App Store。** 以下是工程面的授權判讀，不是法律意見；正式發行前應由熟悉開源授權的律師複核。

### 各授權與 AGPL-3.0 的相容性

| 授權 | 可否併入 AGPL-3.0 專案 | 本專案中的元件 |
| --- | --- | --- |
| AGPL-3.0 | 可 | PyMuPDF（MuPDF） |
| GPL-3.0（含「或更新版本」） | 可，GPLv3 第 13 條允許與 AGPLv3 結合 | FreeType（選 GPL-2.0-or-later 選項，即可升級為 GPLv3） |
| 只限 GPL-2.0 | 不可 | 避免引入；`license_audit.py` 應攞截 |
| LGPL-2.1+／3.0 | 可 | libheif 等（若日後使用） |
| MPL-2.0 | 可 | pikepdf |
| Apache-2.0 | 可（與 GPLv3 系列相容，但與 GPLv2 不相容） | PaddleOCR、OpenCV、OpenCC、Tauri（雙授權） |
| MIT／BSD | 可 | React、fontTools、ONNX Runtime、NumPy、HarfBuzz |
| SIL OFL 1.1 | 可內附，字型維持自己的 OFL 授權 | 思源／Noto CJK、Inter、Liberation |
| GPL + 例外條款 | 可 | （目前沒有；PyInstaller 啟動程式在 ADR 0006 後已不再附帶） |

### 字型授權

- **系統字型不可打包**：微軟正黑體、新細明體、蘋方、Helvetica、Calibri、Aptos 等皆隨作業系統授權，只能讀取使用者電腦上已安裝的版本。需求中已寫明，這點正確。
- **DIN 系列通常是商業字型**，不在系統中；只能在使用者自行安裝時使用。
- **嵌入權限**：匯出 PDF 前檢查 OS/2 fsType。「限制授權」的字型不嵌入，改用最接近的可嵌入字型並在匯出報告中說明。
- **蘋方等 Apple 字型**的授權條款限定在 Apple 平台使用，嵌入到將在 Windows 上開啟的 PDF 是否合規需法務確認。
- **PDF 內原有的嵌入字型**只在同一份文件中重用，不抽出存入本機字型庫，也不在其他文件中使用。

### 其他發行風險

- **日後的商業選項取決於 CLA**：專案若從第一天就要求貢獻者簽 CLA（或採 DCO 加著作權讓與），日後仍可以推出商業授權版本；但閉源版本還是要另向 Artifex 購買 MuPDF 授權。沒有 CLA 的話，專案將永久只能是 AGPL。（2026-12-02 已決定：採 DCO、不使用 CLA，見第 18 節。）
- **AGPL 的義務**：發行安裝檔時要同時提供對應版本的完整原始碼（包括建置腳本）。桌面軟體不涉及 AGPL 的「網路服務」條款，但若日後做線上版本，該版本也必須公開原始碼。
- **Mac App Store**：App Store 的使用條款與 GPL／AGPL 已知有衝突，建議只以 DMG 與 GitHub Releases 發行。
- **HEVC 專利**：自行打包 HEIC 解碼器會產生專利問題，使用系統解碼器則由作業系統廠商處理。
- **模型權重**：每個內附的 OCR／修補模型都要在 `models/` 清單記錄來源、授權與訓練資料條款。PP-OCR 模型為 Apache-2.0；LaMa 預訓練權重的訓練資料條款仍需確認。
- **文件偽造的濾用風險**：開源後任何人都能拿掉內建的保護措施，所以程式碼層面的限制不具強制力。仍建議預設在匯出檔寫入修改紀錄（PDF 的 XMP 中繼資料、圖片可選 C2PA），並在 README 與使用說明中明定專案用途，這也有助於程式託管平台與簽章服務的審核。

## 17. 目前無法可靠實現的功能與限制

**「像改 Word 一樣簡單」可以做到操作層面，但不能保證每一份文件的結果都看不出修改。** 產品要在無法做好時誠實告知（信心度、匯出報告），而非輸出一個看似成功但有瑕疵的結果。

- **中文字型精準辨識**：少於 5 個字、或掃描解析度低於 200 dpi 時，同類黑體或宋體字型無法區分。
- **原字型不在本機時的完美匹配**：替代字型對數字與英文通常可接受，對中文的字面大小與筆畫風格往往可見不同。
- **複雜背景**：照片、防偽底紋、網點印刷、浮水印上的文字，修復後通常仍有可見痕跡。
- **低解析度與重壓縮圖片**：低於 150 dpi 或 JPEG 品質低於 60 時，新文字的壓縮雜訊特徵與周圍不一致。
- **手寫文字與簽名**：不在範圍內。
- **數位簽章**：任何修改都會使原簽章對新版本失效，這是簽章的設計目的，無法也不應繞過。
- **段落重排**：PDF 沒有段落結構，跨行、跨欄、兩端對齊段落的重排只能啟發式，遇到複雜版面會失敗。
- **加密與權限限制的 PDF**：無開啟密碼無法開啟（有密碼時輸入後開啟，另存時以同一個密碼加密，見 ADR 0017）；設有「禁止修改」權限的文件應預設尊重，不提供破解（用開啟密碼打開時只能檢視與搜尋）。
- **XFA 動態表單**：PDFium 與 qpdf 皆無完整支援，只能顯示靜態層。
- **直排中文的標點與橫向數字（縱中橫）**：可做但邊界情況多，第一版不承諾。
- **Windows 內建 OCR 的中文品質**：取決於使用者安裝的語言包，不可作為主引擎。
- **完全一致的跨平台 GPU 結果**：Core ML、DirectML、CUDA 的浮點誤差會讓 OCR 結果在極少數情況下不同，CPU 是結果一致的基準。

## 18. 待決策事項與下一步

已定案：AGPL-3.0 開源、PyMuPDF 為 PDF 引擎、Tauri 2 + React 介面、Python 核心、由 AI 代理開發。原本待決的 4 項已於 2026-12-02 決定：

- [x] **不簽 CLA，改用 DCO**：貢獻者在 commit 加上 `Signed-off-by`，專案維持純 AGPL。日後若要推出商業授權，須取得所有貢獻者同意。
- [x] **圖片／掃描檔編輯維持第 12 節的範圍**：單行、單色或漸層背景、前 5 名候選字型、第 1 階段 Inverse Rendering；紋理背景等留到第 2 版。（2026-12-03 修訂：只動改變的字、紋理背景以複製修補、印章下的字不修改，見 ADR 0002。）
- [x] **修改紀錄：XMP 預設開啟，C2PA 延後**：匯出檔寫入 XMP，記錄「由 ReGlyph 修改」、版本與修改時間，不含文件內容；使用者可在設定中關閉。C2PA 簽章留到第 2 版。
- [x] **台灣與中國大陸並重**：介面預設語言依作業系統地區設定；字型優先順序依文件或區域判定的書寫系統（繁／簡）；測試文件繁簡各半，另加第 14 節的台灣公文用字測試集。

**下一步是 2–3 週的技術驗證（spike）**：用 PyMuPDF 在 20 份真實中文 PDF 上完成「點擊一個數字→改值→匯出」的最短路徑；用 Tauri + React 做出可捲動 300 頁 PDF 的頁面檢視，並打通 Python sidecar 的簽章與公證；把 PP-OCRv5 ONNX 跑在 M 系列 Mac 與一台無 GPU 的 Windows 筆電上。

**技術驗證進度（2026-12-01，M 系列 Mac）**：三項 spike 的報告在 `docs/spikes/`，結論都是架構可行，修正已併入第 2、4、5、10、14、15 節。尚未完成的部分：20 份真實中文 PDF（Spike A 只用合成檔）、sidecar 的 PyInstaller 打包與簽章公證（Spike B）、無 GPU 的 Windows 筆電量測與真實掃描檔驗收（Spike C）、OCR 偵測後處理與字形一致性檢查的實作。
