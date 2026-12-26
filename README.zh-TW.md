# ReGlyph

[English](README.md)

跨平台（macOS／Windows）的 PDF 與圖片文字編輯器：開啟檔案、點擊文字或數字、輸入新內容，系統自動匹配原本的字型與排版，預覽後另存新檔。全部在本機離線執行。

> **Open → Click → Edit → Preview → Save**

*English: ReGlyph edits text in PDFs, scans and images while matching the original font and layout. It runs fully offline on macOS and Windows. Licensed AGPL-3.0-or-later. Documentation in English: [README](README.md) and [Python core reading guide](docs/python/en/guide.md).*

目前版本：**0.1.62（公開預覽版）**。各版的變更見 [`CHANGELOG.md`](CHANGELOG.md)。各階段的內容與實測見 [`docs/roadmap.md`](docs/roadmap.md)，品質量測見 [`docs/quality-report.md`](docs/quality-report.md)，完整設計見 [`docs/architecture-plan.md`](docs/architecture-plan.md)。Python 核心的導讀與逐函式說明見 [`docs/python/`](docs/python/guide.md)。

**怎麼用：**[使用說明](docs/user-guide.md)（[简体中文](docs/zh-CN/user-guide.md)、[English](docs/en/user-guide.md)）一步步說明開檔、改字、剪貼、重建本頁、尋找取代、存檔和快速鍵。

## 功能

- **原生 PDF**：直接改寫內容串流中的文字與數字，保留原本的嵌入字型與字距；缺字時自動用本機字型補上，也可以指定偏好的補字字型。數字照輸入的寫；文件的寫法不同時（千分位、小數位數、貨幣符號）會提醒，按一下才套用。可選擇對齊方式。支援 TrueType、CID、Type 1 與 Type 3 字型（Chrome 列印網頁時常把字型寫成 Type 3）；頁面上的註解、表單欄位與假粗體（填色加描邊）文字不會讓整頁無法編輯。
- **掃描檔與圖片**：OCR（PP-OCRv5，繁中／簡中／英文）找到文字，從本機字型中找出最像的字型，以 Inverse Rendering 推算字級、字寬、旋轉、模糊與顏色，修補背景後畫上新文字，其餘像素維持原樣。同一份 PDF 裡原生頁與掃描頁可以混合，每一頁各自判斷。可搜尋的掃描檔（影像上疊一層隱形的 OCR 文字，Acrobat 或掃描器軟體常這樣存）也算掃描頁：改的是影像，隱形文字跟著改，搜尋與複製會得到畫面上的新內容。一般 PDF 頁上的圖片（例如 Chrome 列印網頁時的 logo）裡的文字也能改：在圖片自己的像素上修改，只寫回那張圖片，保留它的色彩空間、位元數與透明度；深色底上的淺色字也行。圖片旋轉、同一張圖也用在其他頁、或遮罩無法保留時，會說明原因。
- **文件字型**：列出 PDF 用到的字型，標出本機沒有安裝的，說明檔案內是否帶有子集、要去下載或購買，並可複製字型名稱；替代字型一律標示為「相似字型，不保證是原字型」。不連網。
- **被蓋住的文字**：被之後畫上的圖片、不透明色塊、粗線條或註解（例如蓋在金額上的白色方塊）遮住的字，點選後可以預覽，再「移到文字後面」，和 Word 的同名指令一樣；只改變繪製順序，其餘不變，也可以復原。註解會變成頁面的一部分，註解本身留在檔案裡但隱藏。
- **尋找與全部取代**：先逐一檢查每一處，只取代可以安全取代的部分，整批算一步 Undo；也有命令列版本。圖片與掃描檔中的文字也能一起找到並另外取代：每一行改完會重新辨識，讀不出新字的就不改，讀法不確定的也略過。
- **安全**：永遠另存新檔，不覆蓋原檔；有密碼的 PDF 輸入密碼後開啟，另存的檔案用同一個密碼加密，原檔「禁止修改」時只能檢視（見 [ADR 0017](docs/adr/0017-password-protected-pdfs.md)）；有數位簽章的 PDF 先警告；未儲存的編輯在當機或強制結束後可以還原；匯出的 PDF 在 XMP 中繼資料記錄修改。
- **繁簡不互換**：OCR 讀成另一種書寫系統的字會標示出來讓使用者確認，絕不靜默轉換。
- **個人詞庫**：一個文字檔，一行一個詞（公司名、品名、料號）。辨識讀錯一兩個字時改成詞庫的寫法，改過的字會標出來；在「外掛」面板開啟，或在辨識文字框按「加入詞庫」。詞庫只在你的電腦上。見 [ADR 0016](docs/adr/0016-user-word-list.md)。
- **修正辨識**：改掃描檔一行辨識出的文字，不改圖片；搜尋、複製和可搜尋 PDF 都用修正後的文字。可選的修正記錄會把修正過的行和圖片留在你的電腦，用來測試、日後訓練辨識；`tools/private-eval/private_eval.py` 用它們量 ReGlyph 讀得多準（[私人測試集](docs/private-testset.md)）。見 [ADR 0018](docs/adr/0018-ocr-corrections.md)。
- **複製頁面上自己的字**：在掃描檔上逐字取代時，新字可以從同一頁複製，不用字型畫，所以保留原本印出來的字形、粗細與灰階。等寬的傳真機、打字機行依等距格線排列；其他行（漢字旁接數字、比例字體、數字間距只有 1 px）逐字量測，只擦掉被改的字自己的墨跡，不會切到旁邊的字。
- **字形庫**：逐字取代時頁面上沒有的字，可以從你其他同樣字樣的掃描檔和傳真複製過來；字形依字樣分組，只存在你的電腦，獨立的「ReGlyph 字形庫」App（macOS、Windows，自帶辨識，不用裝 ReGlyph）或 `tools/glyph-library/` 可以一次讀進整個資料夾的舊文件。數字、英文和標點夠多的字樣可以做成字型檔，字型比對會用它（[字形庫](docs/glyph-library.md)、[ADR 0019](docs/adr/0019-glyph-library.md)、[ADR 0020](docs/adr/0020-personal-fonts.md)）。
- **新增文字與公式**：在頁面空白處加上文字；另外安裝公式外掛後，可以加入數學、物理、化學公式。外掛有自己的版本號碼（寫在檔名裡，例如 `ReGlyph-formula-1.0.0.rgplugin`），Windows 和 macOS 共用同一個檔案；請從與你的 ReGlyph 相同版本的下載頁下載。安裝、使用與版本對照見 [`docs/plugins.md`](docs/plugins.md)。
- **圖片轉成 PDF**：圖片另存成 PDF 時，辨識出的文字會以看不見的文字層放在原位置，PDF 可以搜尋與複製（繁體、簡體照原樣，不轉換）。慢的電腦（沒有 AVX2 或只有 2 個 CPU）存檔時不辨識，要先按「文字框」讀這一頁。圖片要新增文字或重建本頁時，會先轉成一份 PDF 副本再編輯，原圖不變。見 [ADR 0014](docs/adr/0014-images-to-pdf.md)。
- **重建本頁先預覽**：重建完先顯示結果，按「套用」保留，按「取消」回到原狀，也可以切換「看原本的」對照。
- **拆成物件**：重建本頁時可以把文字以外的部分拆開：表格線變成向量線，標誌、照片、印章、簽名各自變成獨立的圖片（紙張透明），頁面變成白紙；之後點一下物件就能拖曳或用方向鍵移動、按 Delete 刪除，都能復原。macOS 內建版面分析模型，讓照片、圖表與印章各自保持成一個物件；Windows 要另外安裝版面分析外掛（約 130 MB），沒有時依筆畫遠近分組。見 [ADR 0015](docs/adr/0015-split-into-objects.md)。
- **複製、剪下、貼上、擦掉一塊**：在任何一頁框出一塊，「複製」(⌘C / Ctrl+C) 或「剪下」(⌘X)，把指標移到這一頁或別頁的新位置再「貼上」(⌘V)；按 Delete 直接擦掉，好幾行、表格的一格或一個印章一步就能拿掉。掃描頁上貼的是像素，擦掉時照紙色修補。PDF 文字頁上擦掉時，框內的字、註解、表單欄位與印章會刪除，線條與圖形保留；從 PDF 文字頁貼上時，線條與圖片保持清晰，字型有安裝的字可以再編輯。旋轉過的頁面照顯示的方向處理，跨頁剪下一步就能復原。
- 介面提供繁體中文、簡體中文與英文。

## 安裝

從 [GitHub Releases](https://github.com/rudinyu/ReGlyph/releases) 下載。目前是預覽版，沒有自動更新：

- macOS（Apple Silicon）：DMG，已用 Developer ID 簽章並經 Apple 公證。沒有 Intel 版：PyMuPDF 2.x 與 onnxruntime 新版已不提供 Intel Mac 版本。
- Windows x64：未簽章的免安裝 zip，完整解壓後執行 `ReGlyph\reglyph.exe`（需要 WebView2；見 [ADR 0005](docs/adr/0005-windows-build-on-macos-with-py2bin.md)）。每次發行都用發行的這個 zip 在 GitHub 的 Windows 執行器上檢查：核心在中文名稱的資料夾裡編輯 PDF、正規表示式搜尋、編輯圖片、OCR、另存新檔與命令列，App 能啟動核心，並在 Windows 上執行該版原始碼的核心測試（需要維護者測試字型的測試略過）；結果寫在每一版的發行說明。維護者曾在 Windows 上手動測過開檔、編輯、OCR 與存檔，但不是在最新版上。Windows on ARM 透過 Windows 內建的模擬執行這個 x64 版；2026-12-05 在 Windows 11 ARM64 執行器上只確認過啟動核心、渲染頁面、OCR 與啟動程式。沒有原生 ARM64 版。

也可依下方說明從原始碼建置。

## 隱私

- 文件只在本機處理，不上傳、不收集任何文件內容或使用資料。
- 檢查更新預設關閉；開啟後每天最多一次，只下載 GitHub 上的版本檔（不送出任何資料）。
- 字型只讀取電腦上已安裝的字型；不內附任何作業系統專有字型。

## 限制

無法每一份文件都改得看不出痕跡。ReGlyph 會在做不好時告知（信心度、標示、匯出報告），不會輸出看似成功但有瑕疵的結果。主要限制（詳見計畫書第 17 節與品質報告）：

- 中文字少於 5 個字、或掃描低於 200 dpi 時，相近的黑體或宋體無法可靠區分。
- 原字型不在本機時，替代字型的中文字面與筆畫風格可能看得出差異。
- 單色、漸層與一般紙張紋理背景可以修補；照片或雜亂背景上的文字會拒絕修改。印章或印鑑覆蓋的文字預設不修改；若判斷有誤，使用者可確認後照常修改（[ADR 0004](docs/adr/0004-user-override-of-stamp-check.md)）。
- 圖片與掃描檔的直排中文可以在一欄之內修改，還不能移動或縮放整欄；文字變長時可以推到同一段的下一行。表格結構屬第 2 版範圍。PDF 的直排與旋轉文字、單一文字框內的自動換行、轉成外框的文字已經可以修改。
- 修改有數位簽章的 PDF 必然使簽章失效（這是簽章的用途）。

## 命令列

核心可以不開視窗使用（開發環境：`uv run --project core reglyph …`；打包後：App 內的 `reglyph-core` 執行檔帶子指令）：

```bash
reglyph find  報價單.pdf "NT$"
reglyph edit  報價單.pdf --find "12,345.67" --replace "12,500.00" -o 報價單-修改.pdf --dry-run
reglyph edit  報價單.pdf --find "12,345.67" --replace "12,500.00" -o 報價單-修改.pdf
reglyph edit  報價單.pdf --regex --find "A-(\d{4})(\d{4})" --replace "A-\2\1" -o 報價單-修改.pdf
reglyph edit  報價單資料夾 --find "2025" --replace "2026" -o 修改後資料夾 --verify
reglyph compare 報價單.pdf 報價單-修改.pdf
reglyph covers 報價單.pdf
reglyph send-behind 報價單.pdf --text "12,500" -o 報價單-露出.pdf --verify
```

`edit` 不會覆蓋原檔，先檢查每一處，只取代可以安全取代的部分；結束碼 0 = 全部取代，2 = 有略過或找不到，1 = 錯誤。`--regex` 以 Python 的規則運算式搜尋，取代文字中的 `\1`、`\g<名稱>` 會填入對應群組。給多個檔案或資料夾（資料夾內直接的 PDF）時是批次：每個輸出沿用原檔名寫到 `-o` 資料夾，一個檔案失敗不影響其他檔案。目前只處理 PDF 本身的文字；可搜尋掃描檔上的隱形 OCR 文字不會只改文字層而讓圖片留著舊字，會略過並說明原因（請在 App 裡點那一行改圖片）。`--verify` 會把寫出的檔案讀回來比對：修改的文字以外若有改變，或修改的文字沒有改變，結束碼為 1。`compare` 逐頁列出兩個檔案渲染不同的地方。`covers` 列出蓋住文字的圖片、色塊、線條與註解；`send-behind` 把蓋住 `--text` 那段字的東西移到文字後面（或用 `--all` 全部移，可再以 `--kind`、`--page` 縮小範圍；全部移也可能露出原本刻意遮住的內容，所以兩者必須擇一）。App 在另存之後也會自動做同樣的檢查，結果顯示在存檔訊息中。

## 從原始碼建置

macOS 與 Windows 的逐步說明見[如何建置](docs/building.md)。簡述如下：

需要 [uv](https://docs.astral.sh/uv/)、pnpm、Node.js、Rust（rustup）。OCR 模型與測試字型的取得方式見 [`docs/dependencies.md`](docs/dependencies.md)。

```bash
python3 tools/fetch_fonts.py   # 下載內建的開源字型（約 104 MB，驗證 SHA-256）
tools/check.sh                 # 本機檢查（核心、介面、外殼、版本、授權），並把結果回報到 GitHub
packaging/build_app.sh         # 建置 App（macOS：ReGlyph.app）
packaging/release.sh           # 發行用的安裝檔、SBOM、授權文件與原始碼壓縮檔
```

品質量測：`tools/gen_testset/gen_dataset.py` 產生合成測試資料集，`core/bench/eval_dataset.py` 依計畫書第 14 節的指標評估（見品質報告）。

## 技術

| 項目 | 選擇 |
| --- | --- |
| 介面 | Tauri 2 + React + TypeScript |
| 核心 | Python 3.12，以 Tauri sidecar 執行，JSON-RPC 2.0 溝通 |
| PDF | PyMuPDF（MuPDF） |
| 文字渲染 | FreeType + HarfBuzz，預覽與匯出共用 |
| OCR | PaddleOCR PP-OCRv5 → ONNX Runtime |
| 字型 | fontTools、FreeType 與 SQLite 本機字型索引 |

## 參與與授權

歡迎參與，請先讀 [`CONTRIBUTING.md`](CONTRIBUTING.md)（採 DCO，不使用 CLA）。安全問題請依 [`SECURITY.md`](SECURITY.md) 私下回報。

本專案以 GNU Affero General Public License v3.0 或更新版本發布（見 `LICENSE`）；內含的第三方元件與授權見 `THIRD_PARTY_NOTICES.md`，安裝檔另附完整授權文字（`THIRD_PARTY_LICENSES.txt`）。
