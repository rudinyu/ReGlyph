# 第三方相依套件與授權

[English](en/dependencies.md)

本專案採 AGPL-3.0-or-later。每新增一個相依套件，都要在這裡記錄版本、授權與用途；與 AGPL-3.0 不相容（例如只限 GPL-2.0）的套件不得引入。

最後更新：2026-12-02（第 9 階段）

發行的每個元件（Python、Rust、JavaScript、模型）由 `tools/license_audit.py` 依第 16 節的相容表自動檢查，並產生 CycloneDX SBOM；`tools/check.sh` 每次都會執行。下表只列直接相依與重要的間接相依，完整清單見 SBOM。

## core/（Python 3.12，uv 管理）

### 執行期相依（會隨產品發行）

| 套件 | 版本 | 授權 | 用途 | 引入方式 |
| --- | --- | --- | --- | --- |
| pymupdf | 2.2（MuPDF 1.28.6） | AGPL-3.0 或 Artifex 商業授權 | PDF 渲染、texttrace、內容串流讀寫、存檔 | 直接 |
| fonttools | 4.69.1 | MIT | 讀取嵌入字型程式、檢查字形外框；產生器中做子集化 | 直接 |
| numpy | 2.5.5 | BSD-3-Clause（含 0BSD、MIT、Zlib、CC0-1.0 元件） | 影像陣列 | 直接 |
| onnxruntime | 1.32.0 | MIT | PP-OCRv5 推論（只允許 CPU 與 Core ML 執行器，不使用內含的 Azure 雲端執行器）；PyMuPDF 2.x 也依賴它 | 直接（Spike C 起） |
| ziamath、ziafont | 0.13、0.11 | MIT | 公式排版。**只在公式外掛檔內**，主程式不含（ADR 0010）；純 Python，不連網。ziamath 附帶字型 STIX Two Math（OFL-1.1） | 直接 |
| latex2mathml | 3.81.1 | MIT | 將 LaTeX 轉成 MathML 供 ziamath 使用 | 直接 |
| opencv-python-headless | 5.1.0.95 | Apache-2.0（內含 libjpeg-turbo、libpng、libtiff、libwebp、OpenJPEG、zlib、clapack；x86-64 另有 Intel IPPICV，採 Intel Simplified Software License；arm64 另有 KleidiCV、carotene） | OCR 影像前處理、影像修補。開發與測試用這個 wheel；發行版改用同一版 OpenCV 原始碼自行建置、只含用到模組的版本（ADR 0013），內附的第三方程式庫相同，授權文字仍隨 wheel 的 dist-info 附上 | 直接 |
| networkx | 3.7 | BSD-3-Clause | PyMuPDF 2.x 的相依 | 間接 |
| psutil | 7.2.2 | BSD-3-Clause | PyMuPDF 2.x 的相依；效能量測腳本也用它量記憶體 | 間接 |
| pyyaml | 6.0.4 | MIT | PyMuPDF 2.x 的相依 | 間接 |
| tabulate | 0.10.0 | MIT | PyMuPDF 2.x 的相依 | 間接 |
| protobuf | 7.36.2 | BSD-3-Clause | onnxruntime 的相依 | 間接 |
| flatbuffers | 25.12.19 | Apache-2.0 | onnxruntime 的相依 | 間接 |
| packaging | 26.4 | Apache-2.0 或 BSD-2-Clause | onnxruntime 的相依 | 間接 |
| pymupdf-layout、pymupdf4llm | 2.2 | 空殼套件 | PyMuPDF 2.x 為了避免 pip 升級問題而保留，2.x 起不含程式碼 | 間接 |
| pydantic | 2.14.4 | MIT | JSON-RPC 參數與結果的模型、驗證與 JSON Schema（第 10 節） | 直接（第 1 階段） |
| pydantic-core | 2.50.5 | MIT | pydantic 的核心 | 間接 |
| annotated-types、typing-inspection | 0.8.0、0.4.5 | MIT | pydantic 的相依 | 間接 |
| typing-extensions | 4.16.0 | PSF-2.0 | pydantic 的相依 | 間接 |
| uharfbuzz | 0.57.0 | Apache-2.0（內含 HarfBuzz，Old MIT） | 圖片文字的排字（第 5 階段渲染器） | 直接 |
| freetype-py | 2.5.1 | BSD-3-Clause（內含 FreeType 2.13.2，採 FTL 授權） | 圖片文字的光柵化（第 5 階段渲染器）。FreeType 為 FTL／GPLv2 雙授權，本專案採 FTL；FSF 認定 FTL 與 GPLv3（因此與 AGPLv3）相容。FTL 要求在文件中致謝，見 `THIRD_PARTY_NOTICES.md` | 直接 |

字型索引使用 Python 內建的 sqlite3；字型子集化與輪廓讀取使用既有的 fontTools。

**sidecar 實際打包的內容**（`packaging/build_sidecar.sh`，ADR 0006）：以 py2bin 組裝的 CPython 3.12 與鎖定的執行期套件，加上 OCR 模型（行動版偵測、伺服器版辨識與字典）、版面分析模型（只有 macOS，ADR 0015）與內建字型。組裝後移除：PyMuPDF wheel 附帶的 `pymupdf/layout` 目錄（約 49 MB 的版面分析模型）、`mupdf-devel` 標頭檔、pymupdf4llm、ONNX Runtime 的 `tools`、`transformers` 與 `quantization`、networkx、psutil、PyYAML 與 tabulate；OpenCV 的 `cv2` 換成 `tools/build_opencv.py` 建置的單一模組（ADR 0013）。Windows 版（`packaging/build_windows_on_mac.sh`）移除相同的套件，另外移除 Python 的 `_ssl.pyd` 與 `libssl-3.dll`（完全離線，不開 TLS 連線）。

**繁簡字表** `core/src/reglyph_core/text/script_tables.json`：由 `tools/gen_script_tables/gen_script_tables.py` 從 OpenCC（Apache-2.0）的 TSCharacters／STCharacters 字典產生，移除兩種書寫系統都使用的字；只用來判定書寫系統與標記 OCR 結果，不做轉換。OpenCC 的程式只在建置時使用，產品不依賴它。

**繁簡轉換詞典** `core/src/reglyph_core/text/conversion.txt.gz`：同一支工具從 OpenCC 1.4.2（Apache-2.0，授權文字在同資料夾的 `LICENSE-OpenCC.txt`）的詞典轉成，只用於使用者自己按下的繁簡轉換（`text/conversion.py`）。

### 開發與測試用（不隨產品發行）

| 套件 | 版本 | 授權 | 用途 |
| --- | --- | --- | --- |
| pytest | 9.2.0 | MIT | 測試 |
| reportlab | 5.1.2 | BSD | `tools/gen_testset` 產生 TrueType 子集 PDF |
| pillow | 13.0.0 | MIT-CMU | ReportLab 的相依；產生器用來產生測試圖片 |
| pypdfium2 | 5.15.2 | Apache-2.0 / BSD-3-Clause | 用第二個渲染器與文字抽取器交叉驗證匯出檔 |
| charset-normalizer、iniconfig、pluggy、pygments | — | MIT / MIT / MIT / BSD-2-Clause | pytest 與 ReportLab 的相依 |
| opencc | 1.4.2 | Apache-2.0 | 只用於建置字表與詞典、產生平行的簡體測試文字、量測繁簡互換，以及測試核對轉換結果；不隨產品附上 |

### 打包用（只在建置時使用）

macOS 與 Windows 的核心都以 py2bin（python-to-binary 0.9.13，MIT）組裝，由 `packaging/py2bin.sh` 依雜湊取得（ADR 0005、0006）；它列在下方的建置工具，不隨產品發行。

## ui/（React + TypeScript，pnpm 管理）

| 套件 | 版本 | 授權 | 用途 | 類型 |
| --- | --- | --- | --- | --- |
| react、react-dom | 19.3.1 | MIT | 介面框架 | 執行期 |
| @tanstack/react-virtual | 3.14.31 | MIT | 虛擬化頁面清單 | 執行期 |
| @tauri-apps/api | 2.13.0 | Apache-2.0 或 MIT | 呼叫 Rust 指令 | 執行期 |
| @tauri-apps/plugin-dialog | 2.9.0 | Apache-2.0 或 MIT | 開啟檔案對話框 | 執行期（第 1 階段） |
| vitest | 5.1.2 | MIT | 前端單元測試 | 開發（第 1 階段） |
| vite | 8.4.0 | MIT | 開發伺服器與打包 | 開發 |
| @vitejs/plugin-react | 6.3.0 | MIT | Vite 的 React 外掛 | 開發 |
| typescript | 7.0.2 | Apache-2.0 | 型別檢查 | 開發 |
| @types/react、@types/react-dom | 19.3.x | MIT | 型別定義 | 開發 |
| @tauri-apps/cli | 2.13.0 | Apache-2.0 或 MIT | Tauri 命令列工具 | 開發 |

間接相依的完整授權清單會在第 15 節的 `license_audit.py` 中自動產生，目前尚未做。

## src-tauri/（Rust，cargo 管理）

| crate | 版本 | 授權 | 用途 |
| --- | --- | --- | --- |
| tauri | 2.13.0 | Apache-2.0 或 MIT | 桌面外殼、WebView、自訂協定 |
| tauri-build | 2.x | Apache-2.0 或 MIT | 建置腳本 |
| serde、serde_json | 1.0.229、1.0.154 | Apache-2.0 或 MIT | JSON-RPC 訊息 |
| tauri-plugin-dialog | 2.9.0 | Apache-2.0 或 MIT | 開啟檔案對話框（第 1 階段） |
| tauri-plugin-fs | 2.8.0 | Apache-2.0 或 MIT | tauri-plugin-dialog 的相依（未授予前端任何 fs 權限） |
| rfd | 0.18.0 | MIT | tauri-plugin-dialog 使用的原生對話框 |
| tauri-plugin-updater | 2.14.1 | Apache-2.0 或 MIT | 簽章驗證的自動更新（第 9 階段）；只有發行腳本建置、帶公鑰的版本才啟用 |
| minisign-verify、reqwest、rustls、zip 等 | 依 Cargo.lock | MIT／Apache-2.0／ISC 等 | tauri-plugin-updater 的相依（下載與驗證更新包） |
| tauri-plugin-single-instance | 2.5.5 | Apache-2.0 或 MIT | Windows／Linux：第二次啟動把檔案交給已開啟的視窗（第 9 階段；macOS 不使用） |

pnpm 設定 `allowBuilds: esbuild: false`（`ui/pnpm-workspace.yaml`）：不執行 esbuild 的 postinstall 腳本，其二進位檔由 `@esbuild/<平台>` 套件提供。

## tools/convert_models/（只在建置時使用，不隨產品發行）

| 套件 | 版本 | 授權 | 用途 |
| --- | --- | --- | --- |
| paddlepaddle | 3.3.1 | Apache-2.0 | 載入 Paddle 推論模型（只在轉檔時使用） |
| paddle2onnx | 2.1.0 | Apache-2.0 | Paddle → ONNX 轉換 |
| onnx | 1.17.0 | Apache-2.0 | paddle2onnx 2.1.0 要求的版本範圍是 1.16.1–1.17.0 |
| onnxruntime | 1.32.0 | MIT | 轉檔時的常數折疊與 `verify.py` 比對 |
| onnx-graphsurgeon | 0.6.1 | Apache-2.0 | paddle2onnx／Polygraphy 的最佳化步驟 |
| sympy | 1.14.0 | BSD-3-Clause | 同上 |
| pyyaml、packaging | — | MIT、Apache-2.0 或 BSD-2-Clause | 讀取模型設定；paddle2onnx 沒有宣告卻會用到的相依 |

## 模型（`models/`，不提交；來源、版本、SHA-256 記錄在 `models/manifest.json`）

| 模型 | 授權 | 來源 |
| --- | --- | --- |
| PP-OCRv5_server_rec、PP-OCRv5_mobile_rec | Apache-2.0 | huggingface.co/PaddlePaddle |
| PP-OCRv5_server_det、PP-OCRv5_mobile_det | Apache-2.0 | huggingface.co/PaddlePaddle |
| PP-DocLayout_plus-L（版面分析，ADR 0015；macOS 內建，Windows 在版面分析外掛裡） | Apache-2.0 | huggingface.co/PaddlePaddle |

## 內建字型（`fonts/bundled/`，不提交；來源、版本、SHA-256 記錄在 `fonts/manifest.json`，由 `tools/fetch_fonts.py` 下載，隨安裝檔散布）

| 字型 | 授權 | 用途 |
| --- | --- | --- |
| Liberation Serif／Sans／Mono 2.1.5 | SIL OFL 1.1 | 代替 Times New Roman、Arial、Courier |
| Noto Serif CJK TC 2.003（Regular、Bold） | SIL OFL 1.1 | 代替 SimSun |
| Noto Sans CJK TC 2.004（Light、Regular、Bold） | SIL OFL 1.1 | 代替 SimHei；Light 代替華文細黑 |
| Courier Prime 3.018（Regular、Bold、Italic、Bold Italic） | SIL OFL 1.1 | 打字機字體：圖片上字距固定（打字機、傳真）的行重畫時一起比對；Windows 沒有接近打字機的字型 |

## 測試字型（只在本機讀取，不提交、不打包）

| 字型 | 授權 | 用途 |
| --- | --- | --- |
| 思源黑體 TC／SC（Source Han Sans） | SIL OFL 1.1 | CID-keyed CFF／Identity-H 測試文件 |
| TW-Sung、TW-Kai（全字庫宋體、楷體） | 授權條款尚未確認，所以只在本機產生測試檔，不散布 | TrueType 子集測試文件、OCR 測試行 |
| 黑體 TC／SC、冬青黑體簡體中文（Heiti、Hiragino Sans GB） | Apple 系統字型，不可散布 | 只在本機產生 OCR 測試行 |

## 開發工具

| 工具 | 授權 | 備註 |
| --- | --- | --- |
| python-to-binary（py2bin）0.9.13 | MIT | 組裝 macOS 與 Windows 核心（ADR 0005、0006），雜湊鎖定，不隨產品發行。選用的 compile-capi 建置（ADR 0007）使用作者程式庫的固定 commit |
| cargo-xwin 0.24.2 | MIT | 在 macOS 編譯 Windows 外殼，不隨產品發行；下載的 Windows SDK／CRT 受 Microsoft 授權條款約束 |
| LLVM、lld 23.1.7（Homebrew） | Apache-2.0 WITH LLVM-exception | 同上 |
| CMake 4.5.1、Ninja 1.13.2（PyPI，經 uv 執行） | BSD-3-Clause、Apache-2.0 | 建置發行版的 OpenCV 模組（`tools/build_opencv.py`，ADR 0013），不隨產品發行 |
| OpenCV 5.1.0 原始碼 | Apache-2.0（內附第三方程式庫各自的授權） | 同上，依雜湊取得；建置時 OpenCV 的 CMake 依其固定雜湊下載 IPPICV（x86-64）與 KleidiCV（arm64） |
| NuGet 套件 python 3.12.10 | PSF-2.0 | 只取標頭檔與 `python312.lib` 來編譯 Windows 版的 OpenCV 模組，依雜湊取得，不隨產品發行 |
| CPython 3.12.10 embeddable（Windows） | PSF-2.0 | 隨 macOS 建出的 Windows 版散布，授權文字附在 `licenses/` |
| uv | Apache-2.0 / MIT | 以 Homebrew 安裝，不隨產品發行 |
| rustup、Rust 1.100.1 | Apache-2.0 / MIT | 以 Homebrew 的 rustup 安裝，未修改 shell 設定檔 |
| pnpm 12.23.0 | MIT | 以 Homebrew 安裝 |

## Windows 免安裝資料夾附帶的 Microsoft 執行階段（ADR 0005）

| 元件 | 版本 | 授權 | 用途 |
| --- | --- | --- | --- |
| Microsoft Visual C++ Runtime（msvcp140、msvcp140_1、vcruntime140、vcruntime140_1） | 14.44.35211.0 | Microsoft 專有授權；依 Visual Studio 的 Distributable Code 條款轉散布，不是 AGPL | PyMuPDF、ONNX Runtime 載入所需 |
