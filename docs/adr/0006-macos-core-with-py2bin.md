# ADR 0006：macOS 核心改用 py2bin 打包，取代 PyInstaller

[English](../en/adr/0006-macos-core-with-py2bin.md)

日期：2026-12-06 · 狀態：已採用

## 背景

macOS 核心原本用 PyInstaller 凍結，Windows 核心自 ADR 0005 起用 py2bin 組裝。專案負責人要求 macOS 也改用 py2bin，讓兩個平台由同一個工具打包。先試了 py2bin 的 `compile-capi`（把 Python 翻成 C），它編不過核心：0.9.13 版無法轉譯含多個切片的下標（`a[:, :n]`），而核心用了約 180 處。Windows 已在用的 `freeze` 模式則可行。

## 決定

- `packaging/build_sidecar.sh` 以鎖定的 macOS wheel 執行 `py2bin freeze`，目標為 `darwin-arm64`（Intel Mac 為 `darwin-x86_64`）。py2bin 以雜湊固定，在 `sandbox-exec` 內執行，經由與 Windows 建置共用的 `packaging/py2bin.sh`。
- 執行環境是執行 py2bin 的那份 uv 管理的 CPython 3.12（python-build-standalone，靜態連結）。沒有任何東西載入的 `libpython3.12.dylib` 會移除，建置變數裡的建置機器 uv 資料夾路徑會被替換，發布檔因此不含該路徑。
- 核心資料夾包含 `runtime/`、`site-packages/`、`models/`、`fonts/`、`reglyph_core_main.py` 與啟動程式 `reglyph-core`；後者是一個 shell 腳本，以 `-E -s -P -B` 執行內附的直譯器。不使用 py2bin 自己的啟動程式與 bootstrap。工作行程是同一個直譯器，由 `multiprocessing` 傳入 `site-packages`。
- 位元組碼事先編譯（unchecked hash），因為簽章後的 App 是唯讀的。
- 每個 Mach-O 檔都以強化執行階段簽章；直譯器帶有 `packaging/macos/entitlements.plist` 的權限。
- 移除 PyInstaller、它的 spec 檔與 `packaging` 相依群組。

## 影響

- 兩個平台用同一個打包工具；不再附帶 PyInstaller 的 bootloader。
- 核心資料夾變大：523 MB，PyInstaller 版為 417 MB，因為 py2bin 複製整個套件（原始碼與位元組碼），不像 PyInstaller 只收實際 import 的模組。凍結後會移除部分未使用的套件（PyMuPDF 的 `layout` 與 LLM 輔助、ONNX Runtime 的模型工具、networkx、psutil、PyYAML、tabulate）。
- 在 Apple Silicon 上實測（2026-12-06）：JSON-RPC 冒煙測試通過（冷啟動約 0.7–1.5 秒，OCR 走 CoreML），Developer ID 簽章的 App 能啟動核心，0.1.5 攻擊測試的 96 項全部通過。
- Python 版本跟著 uv 的最新 3.12（撰寫時為 3.12.16），而不是固定某個修補版。
- py2bin 是單一作者的專案：更新版本時要重新審查，並修改 `packaging/py2bin.sh` 的 `PY2BIN_VERSION` 與 `PY2BIN_SHA`。
