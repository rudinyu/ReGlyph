# 打包、簽章與公證

[English](en/packaging.md)

在 macOS 與 Windows 上建置的逐步說明見[如何建置](building.md)；本頁說明套件如何製作、簽章與發布。

對應架構計畫書第 15 節。目前在 macOS（Apple Silicon）上驗證過。Windows 免安裝 zip 在 macOS 或容器裡建置，並在 GitHub 的 Windows 主機上做冒煙測試（`windows-release-check.yml`）。

## 結構

```
ReGlyph.app/Contents/
├── MacOS/reglyph                 Tauri 外殼（Rust）
└── Resources/reglyph-core/       Python 核心 sidecar（以 py2bin 組裝，ADR 0006）
    ├── reglyph-core              入口（stdio 上的 JSON-RPC）：啟動 runtime/bin/python3
    ├── reglyph_core_main.py      它執行的程式
    ├── runtime/                  CPython 3.12
    ├── site-packages/            reglyph_core、PyMuPDF 等
    └── models/、fonts/           OCR 模型與內建字型
```

外殼啟動時依序尋找核心（`src-tauri/src/core_client.rs` 的 `CoreCommand::resolve`）：

1. 環境變數 `REGLYPH_CORE_CMD`（只有除錯版讀取；發行版忽略它，避免能替使用者的 App 設定環境變數的人讓 ReGlyph 執行別的程式）。
2. App 資源目錄中的 `reglyph-core/reglyph-core`（正式版）。
3. 只在 debug 建置：以 `uv run` 從原始碼執行 `core/`。

核心的 stderr 寫入 App 的記錄目錄（macOS：`~/Library/Logs/org.reglyph.app/core.log`），超過 5 MB 時輪替一次。核心意外結束時，外殼在一分鐘內最多自動重啟 3 次，並通知介面重新開啟文件。

### 字形庫工具（ADR 0019）

`ReGlyph Glyph Library.app`（Windows：`ReGlyph-Glyph-Library\reglyph-glyphs.exe`）是獨立的字形庫工具：同一個外殼和核心，用 `src-tauri/tauri.glyphs.conf.json` 疊在發行設定上建出（名稱、`mainBinaryName` `reglyph-glyphs`、識別碼 `org.reglyph.glyphs`、視窗載入 `ui/glyphs.html`、沒有檔案關聯與自動更新）。外殼以識別碼判斷（`is_glyph_tool`）：選單用工具的名稱、不放更新項目、不開文件。每個工具都帶自己的一份核心，不需要另外安裝 ReGlyph。`packaging/build_app.sh` 在 ReGlyph 之後建它，`packaging/release.sh` 另做一個 DMG 並公證；Windows 由 `packaging/build_windows_on_mac.sh` 另組一個免安裝 zip。

## 建置

```bash
packaging/build_sidecar.sh    # 只建 sidecar，並以 JSON-RPC 冒煙測試
packaging/build_app.sh        # sidecar + ReGlyph.app，並檢查簽章
```

- 只產生 `.app`；DMG 由 `packaging/macos/make_dmg.sh` 以 `hdiutil` 製作（Tauri 內建的 DMG 步驟會用 AppleScript 操作 Finder 並開啟視窗）。
- 發行時執行 `packaging/release.sh`，見下方「發行」。
- 發行設定（bundle、資源）放在 `src-tauri/tauri.release.conf.json`，只在打包時合併；平常的 `cargo check` 與開發模式不需要先建好 sidecar。

### 第 1 階段量測（2026-12-02，Apple M5 Pro）

| 項目 | 數值 |
| --- | --- |
| sidecar（onedir，未壓縮） | 77 MB；壓縮後 37 MB |
| 其中 PyMuPDF／MuPDF | 47 MB |
| 其中 Python 執行環境 | 17 MB |
| ReGlyph.app（未壓縮） | 118 MB |
| sidecar 冷啟動到 `core.ready` | 0.5–0.8 s |

排除 PyMuPDF 內附的 `layout` 模型（49 MB）與 PIL、pyyaml、psutil 等未使用的選用套件後，sidecar 從 147 MB 降到 77 MB。

### 第 3 階段（加入 OCR，2026-12-02）

| 項目 | 數值 |
| --- | --- |
| sidecar（onedir，未壓縮） | 310 MB；壓縮後 162 MB |
| 其中 OCR 模型 | 85 MB（行動版偵測＋伺服器版辨識） |
| 其中 ONNX Runtime | 75 MB |
| 其中 OpenCV headless | 64 MB |
| sidecar 冷啟動到 `core.ready` | 約 2.5 s（第一次執行；之後約 1 s） |

OpenCV 只用到少數函式（縮放、輪廓、透視轉換）；發行版改用只含用到模組的自建版本（ADR 0013）。

### 選用：compile-capi（2026-12-07，ADR 0007）

`REGLYPH_SIDECAR=capi` 把 `Resources/reglyph-core/` 建成：啟動腳本、`Core.app`（編進核心的執行檔、CPython 框架、套件）、`models/` 與 `fonts/`。大小與預設相同（資料夾 522 MB、App 552 MB）；啟動腳本會先清掉 `PYTHON*` 變數。細節與實測見 ADR。

### 以 py2bin 取代 PyInstaller（2026-12-06，ADR 0006）

| 項目 | 數值 |
| --- | --- |
| sidecar（未壓縮） | 523 MB（PyInstaller 版為 417 MB） |
| 其中 CPython 執行環境 | 59 MB |
| ReGlyph.app（未壓縮） | 538 MB |
| sidecar 冷啟動到 `core.ready` | 0.7–1.5 秒 |

py2bin 複製整個套件（原始碼與位元組碼），PyInstaller 只保留實際 import 的模組的位元組碼。

## 簽章與公證（macOS）

**需要專案負責人提供 Apple Developer ID**，目前尚未取得，所以本機建置一律使用 ad-hoc 簽章：可在本機執行，但不能公證，其他電腦會被 Gatekeeper 擋下。

取得憑證後設定以下環境變數再執行 `packaging/build_app.sh`：

| 變數 | 用途 |
| --- | --- |
| `APPLE_SIGNING_IDENTITY` | 「Developer ID Application: …」。外殼與 sidecar 都用它簽章（sidecar 讀 `REGLYPH_CODESIGN_IDENTITY`，未設定時沿用此值） |
| `APPLE_ID`、`APPLE_PASSWORD`（App 專用密碼）、`APPLE_TEAM_ID` | Tauri 打包時送交 notarytool 公證 |

sidecar 裡的每一個 Mach-O 檔都必須以 hardened runtime 簽章，否則公證會失敗（第 15 節）。`packaging/macos/sign_sidecar.sh` 會由內而外逐一簽章；入口執行檔使用 `packaging/macos/entitlements.plist`（允許 Python 執行環境需要的 unsigned executable memory）。

## Windows（免安裝版，ADR 0005）

Windows 版是一個解壓即可執行的資料夾（執行 `ReGlyph\reglyph.exe`，整個資料夾需放在一起，系統需有 WebView2），不用 PyInstaller，也不出安裝檔；未簽章，SmartScreen 會警告。2026-12-04 已確認可在一台 Windows 電腦上開啟檔案，編輯、OCR、存檔尚未在 Windows 上驗證。沒有原生 ARM64 版：PyMuPDF 2.2、uharfbuzz 與 freetype-py 都沒有發布 Windows ARM64 的 wheel。x64 zip 透過模擬在 Windows 11 ARM64 上執行；2026-12-05 在 GitHub 的 `windows-11-arm` 執行器上，`windows-release-check` 的步驟（核心冒煙測試、渲染、OCR、啟動程式）通過。

GitHub Actions 的 `windows` 工作流程（Actions 頁手動執行，或推送到 `build/windows` 分支）在 macOS 執行器上跑下面的腳本，產物是 `ReGlyph-windows-x64-portable`；再於 Windows 執行器上做冒煙測試與核心測試。

### 在 macOS 上建置

```bash
packaging/build_windows_on_mac.sh
```

核心由 py2bin 組裝；外殼需要 `brew install llvm lld`、`rustup target add x86_64-pc-windows-msvc`、`cargo install cargo-xwin`（首次使用會下載 Microsoft 的 Windows SDK，表示接受其授權）。輸出在 `release/ReGlyph-windows-x64-portable/`。

資料夾附帶 Microsoft Visual C++ 執行階段 DLL（`tools/fetch_vc_runtime.py` 下載並以雜湊固定）。公開發行前請確認持有適用的 Visual Studio 授權並符合其 Distributable Code 條款（ADR 0005）。

容器版（不必在本機安裝上述工具）：`packaging/build_windows_in_docker.sh --accept-microsoft-license`。有 Apple 的 `container` 就用它，否則用 Docker（`REGLYPH_CONTAINER_ENGINE` 可指定）；預設 8 核心、16 GB（`REGLYPH_BUILD_CPUS`、`REGLYPH_BUILD_MEMORY`）。專案以唯讀掛載，結果放在 `release/docker/`；Microsoft SDK 只存在本機的 `reglyph-windows-cache` volume，不要放進映像檔或分享出去。Apple `container` 1.6.1 首次建置約 7 分鐘（2026-12-04），檔案清單與 macOS 直接建置相同；Docker 尚未實際執行過。替其他專案建 Windows 版的通用版本是獨立的 [windows-cross](https://github.com/rudinyu/windows-cross)。

發布用的 Windows zip 由容器版建置，附在 draft release 上，先以 `gh workflow run windows-release-check.yml -f tag=vX.Y.Z` 在 GitHub 的 Windows 主機啟動驗證，通過才公開。

發布檔不得含建置機器的家目錄路徑：`packaging/remap_paths.sh` 改寫 Rust 原始碼路徑，`tools/check_local_paths.py` 在建置時檢查（含 zip 與 tar 內部），發現即失敗。

## 檔案關聯（第 9 階段）

- **macOS**（`src-tauri/tauri.macos.conf.json`）：PDF 與圖片登記為「替代」編輯器（`LSHandlerRank = Alternate`），出現在「打開方式」中，但不會搶走使用者預設的 PDF 檢視器；`.reglyph` 專案檔由 ReGlyph 擁有，並匯出 UTI `org.reglyph.project`。Finder 雙擊、「打開方式」、`open -a ReGlyph 檔案` 都由 `RunEvent::Opened` 收到。
- **Windows**：免安裝版不登記任何副檔名；使用者可用「開啟檔案 → 選擇其他應用程式」。檔案路徑由命令列傳入；ReGlyph 已開啟時，第二次啟動由 single-instance 外掛把路徑交給原本的視窗。
- 外殼先把要開啟的檔案排隊，等介面就緒（`take_open_requests`）再交出；之後以 `app://open-file` 事件送達。有未儲存的編輯時，開啟其他檔案（任何方式）都會先詢問。

## 自動更新（第 9 階段）

依第 15 節第 5 點使用 Tauri 的 updater 外掛：

- **只有發行版能自我更新**。`packaging/release.sh` 在 `packaging/updater.pub` 存在時，把公鑰、更新端點（GitHub 上固定名為 `updater` 的發行項中的 `latest.json`）與 `requireSignedVersion`（拒絕以舊版簽章冒充新版的降級攻擊）加入建置設定。其他建置沒有這些設定，「檢查更新…」會說明此版本無法自動更新。
- **隱私**：檢查更新只下載一個 JSON 檔，請求不帶任何參數或文件資料。自動檢查預設關閉（產品可完全離線使用），使用者可在選單勾選「自動檢查更新」，之後每天最多檢查一次；手動「檢查更新…」隨時可用。設定存在 App 設定目錄的 `settings.json`。
- **安裝**：更新包以公鑰驗證後才安裝，完成後 App 重新啟動；有未儲存的編輯時先詢問。
- **端點**：`https://github.com/rudinyu/ReGlyph/releases/download/updater/latest.json`。版本以預覽版發布，而 GitHub 的 `releases/latest` 會略過預覽版（回 404），所以另設一個只放 `latest.json` 的固定發行項 `updater`。這個網址寫在每個已安裝的版本裡，不能更改。`latest.json` 內的下載網址指向各版本自己的發行項（`releases/download/vX.Y.Z/`），所以要等該版本公開（不是草稿）後才更新 `updater` 中的 `latest.json`。
- **只有 macOS**：Windows 版是免安裝 zip，Tauri 的更新功能只能安裝 NSIS／MSI，所以 Windows 版不帶公鑰，「檢查更新…」會請使用者到 GitHub Releases 下載。

### 產生更新簽章金鑰（專案負責人，一次）

```bash
cd ui && pnpm tauri signer generate -w ~/.tauri/reglyph-updater.key
```

- 依提示設定密碼。私鑰（`~/.tauri/reglyph-updater.key`）**不可提交**，請另外備份；遺失後已安裝的版本將無法再更新。
- 把產生的公鑰（`.key.pub` 的內容）存成 `packaging/updater.pub` 並提交。
- 發行時設定 `TAURI_SIGNING_PRIVATE_KEY_PATH`（私鑰檔案；或以 `TAURI_SIGNING_PRIVATE_KEY` 給私鑰內容）與 `TAURI_SIGNING_PRIVATE_KEY_PASSWORD`。建置本身不會讀到私鑰：`packaging/build_app.sh` 完成（App 最後一次封簽）後，`packaging/sign_update.sh` 才把 App 打包成更新包並簽章，簽章綁定版本號，沒有綁定就失敗。所以更新包內的 App 與 DMG 內的完全相同。

## 發行

```bash
python3 tools/version.py --set 0.2.0   # 所有元件同一個版本號（tools/check.sh 會檢查）
packaging/release.sh                    # 在每個 macOS 平台各執行一次，輸出到 release/v0.2.0/
gh release create v0.2.0 release/v0.2.0/* --draft --title "ReGlyph 0.2.0"
```

`release/vX.Y.Z/` 包含：DMG（macOS，`hdiutil` 製作；有憑證時簽章並公證，`packaging/macos/notarize.sh`）、更新包與 `.sig`、合併各平台的 `latest.json`（`tools/updater_manifest.py`）、CycloneDX SBOM、AGPL 要求的對應原始碼壓縮檔（`git archive`）、`LICENSE`、`THIRD_PARTY_NOTICES.md`、`THIRD_PARTY_LICENSES.txt`（每個元件的授權全文，也打包在 App 的 `Resources/licenses/`）與 `SHA256SUMS`。腳本不會上傳任何檔案；工作目錄有未提交的變更時拒絕執行（原始碼壓縮檔必須與建置一致）。

公證可用 `xcrun notarytool store-credentials` 建立的鑰匙圈設定檔（`REGLYPH_NOTARY_PROFILE`），或 `APPLE_ID`、`APPLE_PASSWORD`、`APPLE_TEAM_ID`。

### 尚待專案負責人

- Apple Developer ID 憑證與公證帳號（macOS 簽章、公證）。
- Windows 版的 Authenticode 簽章（SignPath 或 Azure Trusted Signing），以及在 Windows 上完整實測。
- macOS Intel（x86_64）版：暫不發行。2026-12-08 檢查鎖定的套件，PyMuPDF 2.2（Intel Mac 只出到 1.28.2）與 onnxruntime 1.32.0（只出到 1.23.2）沒有 macOS x86_64 的 wheel，其他套件都有。要出 Intel 版需自行從原始碼交叉編譯這兩個套件，或在 Intel 版改用舊版（行為會不同）。`build_sidecar.sh` 仍依 Mac 本身的架構選 `darwin-x86_64`。
- 更新簽章金鑰（上一節）。

