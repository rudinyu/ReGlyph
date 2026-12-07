# ADR 0007：選用的 macOS 核心，以 py2bin 的 compile-capi 建置

[English](../en/adr/0007-macos-core-with-compile-capi.md)

日期：2026-12-07 · 狀態：試行（選用；預設仍是 ADR 0006 的 `freeze`）

## 背景

ADR 0006 以 py2bin 的 `freeze` 模式打包 macOS 核心：把 CPython 和程式原始碼放在一起，作法和 PyInstaller 相同。py2bin 的 `compile-capi` 模式則把程式翻成 C 並編進執行檔。0.9.13 時它編不過核心；作者修好核心碰到的問題之後（下標裡的多重切片、迴圈與方法裡的產生器運算式、lambda、工作行程、pydantic 建立類別時用的 `sys._getframe`、`--keep-source`、被丟掉的套件設定檔），現在可以了。

## 決定

- `REGLYPH_SIDECAR=capi packaging/build_app.sh`（或 `release.sh`、`build_sidecar.sh`）以 `packaging/build_sidecar_capi.sh` 建置核心。沒有設定變數時完全不變，仍用 `freeze`。
- 成品是 `reglyph-core/`：啟動腳本 `reglyph-core`、`Core.app`（編進核心的執行檔、CPython 框架、鎖定的套件）、`models/` 與 `fonts/`。裡面沒有核心自己的原始碼。
- py2bin 取自作者的程式庫，固定在一個 commit，並以每個檔案的雜湊固定（`packaging/py2bin.sh`）：PyPI 的 wheel（0.9.13，Windows 仍用它）早於這些修正，而程式庫的版本號一直沒變。
- 只打包核心會匯入的鎖定 wheel，從已驗證雜湊的下載安裝到專屬的資料夾。
- 啟動腳本在啟動執行檔前清掉所有 `PYTHON*` 環境變數，並設定 `PYTHONSAFEPATH` 與 `PYTHONNOUSERSITE`。這種執行檔沒有自己的 `-E -s -P`：直接啟動時若設了 `PYTHONPATH` 或 `PYTHONUSERBASE`，它會從那裡匯入。ReGlyph 啟動的一切都經過啟動腳本；工作行程繼承已清理的環境。
- Tauri 複製資源時不保留符號連結，會破壞 `Core.app` 裡的框架（Apple 第一次提交被拒：框架與執行檔的「The signature of the binary is invalid」）。所以 `build_app.sh` 在 Tauri 建完後以 `rsync -a` 把資料夾放回去，再重新封裝 App。
- py2bin 的 `Python.framework` 只有一個二進位檔；建置時補上框架的結構（`Info.plist`、`Current`）讓 `codesign` 接受，並以強化執行階段簽署每個 Mach-O 檔、框架與 `Core.app`，同時把框架安裝名稱和標準函式庫記錄的建置變數裡的建置機器資料夾換掉。

## 實測（Apple Silicon，2026-12-07，py2bin commit 08fff04）

- 建置約 80 秒；資料夾 522 MB（`freeze` 為 523 MB，單是 `Core.app` 為 337 MB），App 552 MB（538 MB）。
- 冷啟動到 `core.ready` 約 0.3–1.4 秒，對照 0.7–1.5 秒。
- 0.1.5 的攻擊測試（96 項）在簽章 App 內的核心上全過；以工作資料夾和 `PYTHON*` 變數劫持模組、動態函式庫注入、竄改偵測的表現與 `freeze` 相同。
- 核心花時間的地方沒有變快。MuPDF 渲染約快 12%；numpy 與 onnxruntime 呼叫相同；整數運算約快 25%；但屬性讀取（1.7 倍）、方法呼叫（2.9 倍）與建立物件（2.1 倍）比較慢，因為每一次都是完整的 C-API 呼叫，而 CPython 3.12 會依呼叫位置快取查找結果。選取文字和送出編輯正是由這些組成，約慢 2 倍（150 次選取：69 ms 對 31 ms）。

- 公證（2026-12-07）：保留符號連結後，簽章的 App 放進簽章的 DMG，Apple 接受、已釘上憑單、Gatekeeper 通過（「Notarized Developer ID」），從掛載的 DMG 執行也能啟動核心。

## 尚未驗證

- Windows；Intel Mac；經瀏覽器下載並被隔離標記的副本第一次啟動。
- 這個工具很新、變動很快：到目前為止每個版本都修了核心碰到的問題。新版 py2bin 要重新跑完整的攻擊測試與公證。

## 影響

- 選用的代價是要固定下載一個不在 PyPI 的程式庫，以及多維護一條建置路徑。
- 把預設改成 `capi` 只需改 `packaging/build_sidecar.sh` 一行，要等試過公證和發行候選版之後才做。
