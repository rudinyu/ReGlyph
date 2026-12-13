# 如何建置 ReGlyph

[English](en/building.md)

ReGlyph 有兩個平台的建置。**macOS** 在 Mac 上直接建置。**Windows** 不在 Windows 上建置：免安裝資料夾是在 Mac 上交叉建置，或在 Linux 容器裡建置（ADR 0005），任何有容器引擎的機器都能跑容器版。先做「共同步驟」，再依平台看對應章節。

| 想要 | 在哪建置 | 指令 | 產物 |
| --- | --- | --- | --- |
| macOS App | Mac | `packaging/build_app.sh` | `ReGlyph.app` |
| macOS 發行檔（DMG、原始碼、授權文件） | Mac | `packaging/release.sh` | `release/vX.Y.Z/` |
| Windows x64 免安裝 zip | Mac 或任何有容器引擎的機器 | `packaging/build_windows_in_docker.sh --accept-microsoft-license` | `release/docker/ReGlyph-windows-x64-portable.zip` |

Windows 只有 x64，交叉建置也是。macOS 建置的是執行它的那台 Mac 的架構（Apple Silicon 或 Intel），不能跨架構。

## 共同步驟

每個工作目錄做一次，不分平台。

1. **工具。** 安裝 [uv](https://docs.astral.sh/uv/)、pnpm、Node.js 與 Rust（rustup）。用 Homebrew：

   ```bash
   brew install uv pnpm node rustup
   rustup default stable
   ```

   Python 3.12 由 uv 安裝，Python 端不需要別的設定。

2. **OCR 模型。** 模型不在 git 裡（約 190 MB）。下載並轉換產品內建的兩個；下載固定在某個版本，並以 `models/manifest.json` 驗證：

   ```bash
   cd tools/convert_models
   uv sync
   uv run python -I convert.py --models PP-OCRv5_mobile_det PP-OCRv5_server_rec
   cd ../..
   ```

   會產生 `models/PP-OCRv5_mobile_det.onnx`、`models/PP-OCRv5_server_rec.onnx` 與 `models/PP-OCRv5_server_rec.dict.txt`。不加 `--models` 會轉換全部四個 PP-OCRv5 模型，另外兩個不會內建。

3. **內建字型。** 建置腳本會自動下載（`tools/fetch_fonts.py`，約 104 MB，驗證 SHA-256）。想先自己下載：`python3 tools/fetch_fonts.py`。

4. **建置前先檢查（建議）。** `tools/check.sh --no-report` 會跑核心測試、schema 檢查、介面型別檢查與測試、介面建置、Rust 靜態檢查與測試、授權稽核，離線執行且不開視窗。它需要三個測試字型放在 `~/Library/Fonts`（`TW-Sung-98_1.ttf`、`SourceHanSansTC-Regular.otf`、`SourceHanSansSC-Regular.otf`），或放在 `REGLYPH_TEST_FONT_DIR` 指定的資料夾；見[依賴文件](dependencies.md)。不加 `--no-report` 時，它還會把結果當成 commit status 回報到 GitHub，只有已推送、工作目錄乾淨的 commit 才能回報。

## macOS

需要裝有 Xcode 命令列工具（`xcode-select --install`）的 Mac，以及共同步驟的工具。

### 建置 App

```bash
(cd ui && pnpm install --frozen-lockfile)
packaging/build_app.sh
```

腳本依序：下載內建字型、用 py2bin 組裝 Python 核心（內附的 CPython 加上鎖定的 macOS wheel；ADR 0006）並以 JSON-RPC 做冒煙測試、建置介面與 Tauri 外殼、簽章、檢查簽章，並檢查沒有任何檔案含你的家目錄路徑。

App 在 `src-tauri/target/release/bundle/macos/ReGlyph.app`（約 540 MB）。用 `open src-tauri/target/release/bundle/macos/ReGlyph.app` 啟動。

沒有簽章身分時使用 ad-hoc 簽章：可在建置它的 Mac 上執行，但其他電腦會被 Gatekeeper 擋下。要用 Developer ID 憑證簽章，先設定身分；外殼與 sidecar 裡每個二進位檔都會以強化執行階段簽署：

```bash
APPLE_SIGNING_IDENTITY="Developer ID Application: 你的名字 (TEAMID)" packaging/build_app.sh
```

只建置核心 sidecar 並做冒煙測試：`packaging/build_sidecar.sh`。

想試用以 py2bin 的 compile-capi 編譯的核心（ADR 0007，試行）：`REGLYPH_SIDECAR=capi packaging/build_app.sh`。它會從作者的程式庫下載固定 commit 的 py2bin。

### 建置發行版

```bash
packaging/release.sh
```

在乾淨的工作目錄執行（原始碼壓縮檔由 git 產生；`--allow-dirty` 可略過）。它先如上建置 App，再寫入 `release/vX.Y.Z/`，`X.Y.Z` 是 `tools/version.py` 的版本：

- `ReGlyph-X.Y.Z-macos-arm64.dmg`（Intel Mac 為 `x64`）
- `ReGlyph-X.Y.Z-source.tar.gz`，對應的原始碼（AGPL）
- `ReGlyph-X.Y.Z.cdx.json`（SBOM）、`LICENSE`、`THIRD_PARTY_NOTICES.md`、`THIRD_PARTY_LICENSES.txt`
- `SHA256SUMS`

設定了憑證時，DMG 會公證並釘上憑單，沒有就略過這一步。憑證二選一：用 `xcrun notarytool store-credentials` 建立一次的鑰匙圈設定檔，並把名稱放在 `REGLYPH_NOTARY_PROFILE`；或設定 `APPLE_ID`、`APPLE_PASSWORD`（App 專用密碼）與 `APPLE_TEAM_ID`。公證也需要 `APPLE_SIGNING_IDENTITY`；腳本不會檢查，若設定了公證憑證卻沒有簽章身分，Apple 會拒絕 ad-hoc 簽章的 DMG，`release.sh` 會在寫出原始碼壓縮檔與 `SHA256SUMS` 之前停止。腳本不會上傳任何東西，請自行發布該資料夾（見[打包文件](packaging.md)的「發布」）。

## Windows

Windows 版從 Mac 或容器建置。有兩種做法；發行用的是容器版，因為它與你自己的檔案和家目錄分開建置。

兩種都會下載 Microsoft 的 Windows SDK 與 C 執行階段（經由 `cargo-xwin`），受 Microsoft 授權條款約束。容器腳本必須加 `--accept-microsoft-license` 才會執行，表示你接受這些條款。免安裝資料夾也附帶 Microsoft 的 Visual C++ 執行階段 DLL；公開發行前請確認你持有允許這麼做的授權（ADR 0005）。

### 用容器（建議）

安裝 Apple 的 [`container`](https://github.com/apple/container) 並啟動一次（`container system start`），或安裝 Docker。目前只實際跑過 Apple `container`；腳本支援 Docker，但未測試。確認 `models/` 已有共同步驟的 OCR 模型，然後：

```bash
packaging/build_windows_in_docker.sh --accept-microsoft-license
```

- 映像由 `packaging/docker/windows.Dockerfile` 建立。專案以唯讀掛載，除了 `release/docker/` 之外不會寫入你的任何檔案。
- 有安裝 Apple `container` 就用它，否則用 Docker；`REGLYPH_CONTAINER_ENGINE=container|docker` 可指定。建置用的 VM 給 8 核心與 16 GB，可用 `REGLYPH_BUILD_CPUS` 與 `REGLYPH_BUILD_MEMORY` 調整。
- Microsoft SDK 只存在本機的 `reglyph-windows-cache` 磁碟區。不要把這個磁碟區或含有它的映像放到任何公開的地方。
- 第一次建置約 7 分鐘，之後會重用快取。
- 產物：`release/docker/ReGlyph-windows-x64-portable.zip`（約 290 MB）。
- 這個腳本只建 ReGlyph。要用同樣方式替其他專案（Rust／Tauri、C／C++、Python、Electron）建 Windows 版，請用獨立的 [windows-cross](https://github.com/rudinyu/windows-cross)。Python 程式在那裡有兩條路：`wincross-pyapp`（embeddable CPython + wheels + 自己的啟動程式），以及 `wincross-py2bin`（py2bin `freeze`，和 ReGlyph 一樣把 py2bin 的啟動程式換掉，multiprocessing 才能用）。它的映像與磁碟區（`windows-cross`、`wincross-*`）與這裡的 `reglyph-windows-*` 各自獨立。

### 直接在 macOS 上

先安裝一次交叉建置工具：

```bash
brew install llvm lld
rustup target add x86_64-pc-windows-msvc
cargo install --locked cargo-xwin --version 0.24.2
```

然後：

```bash
packaging/build_windows_on_mac.sh
```

它會自己安裝介面相依套件、取得鎖定版本的 Windows wheel、用 py2bin 以 python.org 的嵌入式 Python 組裝核心（以雜湊固定並在沙箱中執行），再用 `cargo-xwin` 建置外殼。產物：資料夾 `release/ReGlyph-windows-x64-portable/` 與 `release/ReGlyph-windows-x64-portable.zip`。

### py2bin（不用手動安裝）

[py2bin](https://pypi.org/project/python-to-binary/)（PyPI 套件名稱 `python-to-binary`，MIT）負責兩個平台的核心組裝：Windows 版把 python.org 的嵌入式 CPython 與鎖定的 Windows wheel 組合起來，macOS 版則是 uv 管理的 CPython 加上鎖定的 macOS wheel（ADR 0006）。它只是建置工具，不隨產品發行。

你不需要自己安裝。`build_sidecar.sh`（macOS）、`build_windows_on_mac.sh` 與容器腳本每次執行都會經由 `packaging/py2bin.sh` 自動處理：

1. 從 PyPI 下載 `python_to_binary-0.9.13`，只用這個版本；
2. 用腳本內固定的 SHA-256（`PY2BIN_SHA`）驗證，不符就停止；
3. 解開到建置資料夾，並用 uv 管理的 Python 3.12 執行（由 `uv` 安裝，見共同步驟）。在 macOS 上它在 `sandbox-exec` 內執行，只能讀取該直譯器與建置資料夾、只能寫入建置資料夾；在容器裡則以容器為界線。

它只動建置資料夾：不會寫進你的 site-packages、`PATH` 或家目錄。需要網路：在 Mac 上，`build_sidecar.sh` 與 `build_windows_on_mac.sh` 之後會重用 `packaging/build/macos/` 與 `packaging/build/windows/` 裡已驗證的下載；容器每次都從一份新的原始碼副本開始建置，所以每次都會重新下載 py2bin。想手動試用：`uv run --no-project --python 3.12 --with python-to-binary==0.9.13 py2bin --help`；手動安裝不會做雜湊驗證，也不是建置使用的方式。

要更新版本，先審查新版，再同時修改 `packaging/py2bin.sh` 內的 `PY2BIN_VERSION` 與 `PY2BIN_SHA`（ADR 0005、0006）。

### 執行與測試成品

Mac 無法執行它，所以要在 Windows 上測：

1. 把整個壓縮檔解壓縮（不要在 zip 裡面直接執行），再啟動 `ReGlyph\reglyph.exe`。系統需要安裝 Microsoft Edge WebView2 執行階段，缺少時程式會說明。這個建置沒有簽章，SmartScreen 會警告。
2. 只啟動核心：這個腳本不在 zip 裡，所以 Windows 電腦上需要一份 ReGlyph 原始碼與 Python 3。在原始碼資料夾執行 `python packaging\smoke_sidecar.py <解壓縮的資料夾>\ReGlyph\reglyph-core`。它在中文名稱的資料夾裡改一份 PDF 與一張圖片的數字、用正規表示式搜尋一次、做 OCR、另存並讀回，確認核心的背景程序（正規表示式搜尋的那個也算）都跟著核心結束，再執行命令列的 `find` 與 `info`。
3. 沒有 Windows 電腦時，可在 GitHub 的 Windows 主機上測：把 zip 附到 draft release，再執行 `gh workflow run windows-release-check.yml -f tag=vX.Y.Z`。它會下載該 zip，在 Windows 上跑上一步的冒煙測試、啟動程式，並以這個標籤的原始碼跑核心測試，任何一項失敗就失敗。加上 `-f source=<分支或 commit>` 時，核心測試改用那裡的原始碼，可以拿較新的測試去測已經發布的 zip。通過才公開；只為了檢查而建的 draft 用完請刪除。

`windows` 工作流程（Actions 頁手動執行，或推送到 `build/windows` 分支）在 macOS 執行器上建置資料夾、在 Windows 執行器上測試，不使用容器。

## 建置失敗時

- `missing models/…`：做上面的 OCR 模型步驟。
- Windows 建置出現關於 `libcmt.lib` 或 `libvcruntime.lib` 的連結器警告 `LNK4099`：無害。Microsoft 的函式庫指向你機器上沒有的除錯符號，而且發行版外殼本來就已移除符號。
- `check_local_paths: … name a build folder`：即將發布的檔案含有你的家目錄或專案資料夾路徑。建置會刻意停止，不要發布那份產物。Rust 路徑由 `packaging/remap_paths.sh` 處理，檢查也會讀進 zip 與 tar 封裝裡面。
- `run this on macOS, or … through packaging/build_windows_in_docker.sh`：`build_windows_on_mac.sh` 拒絕其他主機。改用容器腳本。
