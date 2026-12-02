# 打包、簽章與公證

對應架構計畫書第 15 節。目前在 macOS（Apple Silicon）上驗證過；Windows 的打包步驟已寫進設定，但尚未在 Windows 上執行。

## 結構

```
ReGlyph.app/Contents/
├── MacOS/reglyph                 Tauri 外殼（Rust）
└── Resources/reglyph-core/       Python 核心 sidecar（PyInstaller onedir）
    ├── reglyph-core              入口（stdio 上的 JSON-RPC）
    └── _internal/                Python 執行環境、PyMuPDF 等
```

外殼啟動時依序尋找核心（`src-tauri/src/core_client.rs` 的 `CoreCommand::resolve`）：

1. 環境變數 `REGLYPH_CORE_CMD`（開發與除錯用）。
2. App 資源目錄中的 `reglyph-core/reglyph-core`（正式版）。
3. 只在 debug 建置：以 `uv run` 從原始碼執行 `core/`。

核心的 stderr 寫入 App 的記錄目錄（macOS：`~/Library/Logs/org.reglyph.app/core.log`），超過 5 MB 時輪替一次。核心意外結束時，外殼在一分鐘內最多自動重啟 3 次，並通知介面重新開啟文件。

## 建置

```bash
packaging/build_sidecar.sh    # 只建 sidecar，並以 JSON-RPC 冒煙測試
packaging/build_app.sh        # sidecar + ReGlyph.app，並檢查簽章
```

- 預設只產生 `.app`。產生 DMG 時，Tauri 會用 AppleScript 操作 Finder 並開啟視窗，所以需要時另外執行 `pnpm tauri build --bundles dmg --config tauri.release.conf.json`（在 `src-tauri/` 目錄）。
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

OpenCV 只用到少數函式（縮放、輪廓、透視轉換），之後可評估改用更小的組建（第 8 階段）。

## 簽章與公證（macOS）

**需要專案負責人提供 Apple Developer ID**，目前尚未取得，所以本機建置一律使用 ad-hoc 簽章：可在本機執行，但不能公證，其他電腦會被 Gatekeeper 擋下。

取得憑證後設定以下環境變數再執行 `packaging/build_app.sh`：

| 變數 | 用途 |
| --- | --- |
| `APPLE_SIGNING_IDENTITY` | 「Developer ID Application: …」。外殼與 sidecar 都用它簽章（sidecar 讀 `REGLYPH_CODESIGN_IDENTITY`，未設定時沿用此值） |
| `APPLE_ID`、`APPLE_PASSWORD`（App 專用密碼）、`APPLE_TEAM_ID` | Tauri 打包時送交 notarytool 公證 |

sidecar 裡的每一個 Mach-O 檔都必須以 hardened runtime 簽章，否則公證會失敗（第 15 節）。`packaging/macos/sign_sidecar.sh` 會由內而外逐一簽章；入口執行檔使用 `packaging/macos/entitlements.plist`（允許 Python 執行環境需要的 unsigned executable memory）。

## Windows（尚未驗證）

`tauri.release.conf.json` 已設定 WebView2 bootstrapper。待辦：

- 在 Windows 上執行 `packaging/build_sidecar.sh` 的對應步驟（PyInstaller 產生 `reglyph-core.exe`）。
- `bundle.targets` 加入 `nsis`、`msi`；Authenticode 簽章（SignPath 或 Azure Trusted Signing，第 15 節）。
- 這些需要一台 Windows 電腦與簽章憑證，由專案負責人提供。
