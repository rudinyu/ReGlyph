# ADR 0005：在 macOS 上建置 Windows 免安裝版（py2bin）

[English](../en/adr/0005-windows-build-on-macos-with-py2bin.md)

日期：2026-12-04　狀態：試行，產物尚未在 Windows 上驗證

## 背景

架構計畫第 15 節以 PyInstaller 打包核心、在 Windows 主機上建置。專案負責人要求能在 macOS 上建出 Windows 版、解壓即可執行，並指定使用 py2bin。PyInstaller 不能跨平台建置。

## 決定

- 新增 `packaging/build_windows_on_mac.sh`。2026-12-04 專案負責人決定 Windows 版只用這個作法，取消原有的 PyInstaller Windows 建置與 NSIS／MSI 安裝檔（macOS 仍用 PyInstaller）。
- `.github/workflows/windows.yml` 在 macOS 執行器上跑同一支腳本（cargo-xwin 會在執行器上下載 Microsoft 的 Windows SDK／CRT），再把產物交給 Windows 執行器啟動、開 PDF、渲染（冒煙測試）；核心測試另在 Windows 上執行，失敗只回報。
- 發布版（0.1.4 起）：同一建置腳本在 Linux 容器內執行（`packaging/build_windows_in_docker.sh`），只能讀專案（唯讀）；此時隔離邊界是容器。
- 核心：py2bin 0.9.13（MIT，建置工具，雜湊鎖定，在 `sandbox-exec` 中執行）組合 python.org 的 embeddable CPython 與 `core/uv.lock` 鎖定的 Windows 套件。
- 不用 py2bin 產生的啟動程式：它讓每一次啟動直譯器都重跑主程式，多行程的工作行程無法運作。改用 `packaging/windows_cross/sitecustomize.py`。（2026-12-08 查核：py2bin 在 2026-12-05 修了這個問題，但只修 `compile-capi` 模式；`freeze` 的 Windows 套件仍由每次啟動都執行的 `sitecustomize.py` 跑主程式，所以這一條仍然成立。）
- 這種資料夾不是「frozen」程式，模型與內建字型的位置由環境變數 `REGLYPH_BUNDLE_DIR` 指定。
- 外殼：以 `cargo-xwin` 跨平台編譯（需要接受 Microsoft 的 Windows SDK／CRT 授權）；沒有安裝時只建核心。
- 只出免安裝資料夾與 zip，不出安裝檔；也因此 Windows 版沒有自動更新與 `.reglyph` 副檔名登記。

## 後果與限制

- 資料夾附帶 Microsoft Visual C++ 執行階段（`msvcp140.dll`、`msvcp140_1.dll`、`vcruntime140.dll`、`vcruntime140_1.dll`，14.44.35211.0；ONNX Runtime、PyMuPDF 需要，Windows 本身沒有。2026-12-04 使用者在缺少它的電腦上遇到核心無法啟動後決定附帶）。`tools/fetch_vc_runtime.py` 從 Microsoft 下載 `VC_redist.x64.exe`（不執行），安裝檔與取出的檔案都以 SHA-256 固定。
  - 這些檔案不是開源軟體。轉散布權利來自 Visual Studio 授權的 Distributable Code 條款（安裝檔內附的執行階段授權本身不給轉散布權）：公開發行此資料夾者需持有適用的 Visual Studio 授權（個人與開源專案可用 Community 版）並遵守其條款。
  - 與 AGPL-3.0 的關係：視為作業系統／編譯器的 System Libraries（第 1 節）。這是本專案的判斷，不是法律意見。
- 啟動時外殼先檢查核心資料夾、VC++ 執行階段（資料夾內或系統內皆可）與 WebView2（`src-tauri/src/prereqs.rs`）；缺少時以系統訊息視窗說明，經使用者同意才用瀏覽器開啟微軟官方下載網頁。ReGlyph 本身不下載任何東西。
- macOS 上無法執行產物；發行前必須在 Windows 10／11 上實測。
- embeddable CPython 的 SHA-256（`packaging/windows_cross/fetch.lock`）是首次下載時記錄的，python.org 未公布可比對的 SHA-256。
- py2bin 是新的單一作者專案；更新版本時要重新檢視並更新雜湊。
- 資料夾版的命令列只支援 `find`、`edit`、`info`；`-h` 由直譯器本身處理。
