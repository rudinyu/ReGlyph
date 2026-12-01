# CI 規格：第一版（給實作者）

狀態：待實作。依 AGENTS.md，workflow 與腳本須由 GPT-6 Luna Max 撰寫；本文件只描述要做什麼，不含程式碼。

## 目標

讓 PR（目前是 #1 `spike/first-validation`）與推送到 `main` 時自動執行現有的檢查。**不能出現「全部跳過卻顯示綠燈」**：目前 `core/tests` 在找不到測試字型或 OCR 模型時會 `pytest.skip`，在乾淨的 CI 執行器上幾乎所有測試都會被跳過。

範圍是第 15 節管線的第 1 步（每次推送）的最小子集；打包、簽章、公證、黃金影像、效能基準不在此版。

## 觸發與通用設定

- `pull_request`（目標 `main`）與 `push` 到 `main`；同一分支新推送時取消舊的執行（`concurrency`）。
- `permissions: contents: read`。
- 所有第三方 action 以 commit SHA 鎖定版本（第 16 節供應鏈風險）。
- 平台：先用 `macos-14`（arm64）。`windows-latest` 加入矩陣但先標為 `continue-on-error`，因為 Spike 尚未在 Windows 驗證，失敗應可見但不擋合併。

## 工作（jobs）

### 1. `core`（Python）

- 安裝 uv（鎖定版本，與本機一致為 0.13.x），用 `core/.python-version`（3.12）。
- `uv sync --locked`（`core/uv.lock` 不一致即失敗）。
- **測試字型**：從官方來源下載固定版本，逐一比對 SHA-256，放到暫存目錄並設定 `REGLYPH_TEST_FONT_DIR`。只下載、不提交、不打包。
  - `SourceHanSansTC-Regular.otf`、`SourceHanSansSC-Regular.otf`：adobe-fonts/source-han-sans 的 GitHub release（OFL-1.1）。
  - `TW-Sung-98_1.ttf`、`TW-Kai-98_1.ttf`：全字庫官方下載。授權需實作者確認並記入 `docs/dependencies.md`；若授權不允許在 CI 下載使用，改為只在本機執行並在規格中註明。
  - 實際需要的檔名以 `tools/gen_testset/gen_spike_a.py`、`core/tests/conftest.py`、`core/tests/test_ocr.py` 為準。
- **OCR 模型**：OCR 測試需要 `models/PP-OCRv5_server_rec.onnx` 與字典。建議獨立的 `models` job 執行 `tools/convert_models/convert.py`（`uv sync --locked`、`POLYGRAPHY_AUTOINSTALL_DEPS=0`），以 `models/manifest.json` 的雜湊為快取鍵存入 actions cache，`core` job 再取用。轉檔後比對 manifest 中的 SHA-256，不符即失敗。
- 執行 `uv run pytest -q`。**跳過即失敗**：加上檢查（例如 `-rs` 輸出並在有任何 skip 時讓步驟失敗，或在 CI 環境變數下讓 conftest 改為 `pytest.fail`），讓缺資產變成紅燈。允許的跳過若有，要明列。
- 預期結果：與本機相同，49 passed。

### 2. `ui`（前端）

- 安裝 pnpm（鎖定為 `ui/package.json` 或本機的 12.x）與 Node（與本機主版本一致）。
- `pnpm install --frozen-lockfile`、`pnpm typecheck`、`pnpm build`。
- 把 `ui/dist` 上傳為 artifact 供 `tauri` job 使用。

### 3. `tauri`（Rust 外殼）

- 依賴 `ui` job（`tauri::generate_context!` 需要 `ui/dist` 存在）。
- 安裝鎖定版本的 Rust toolchain；快取 `src-tauri/target` 與 cargo registry。
- `cargo check --locked`、`cargo clippy --locked -- -D warnings`（若現有程式碼有警告，先只跑 check，另開議題清除）。
- 不執行 `tauri build`、不開任何 GUI 視窗。

## 不在此版

- ruff／mypy／eslint：專案目前沒有設定檔，先加設定再加入 CI。
- `license_audit.py`、SBOM、RPC schema 與 TypeScript 型別一致性檢查（第 15 節）：對應工具尚未存在。
- Spike B 的 300 頁捲動基準需要 GUI，不在 CI 執行。
- 合成 OCR 準確率基準（`core/bench/bench_spike_c.py`）約 4 分鐘且依賴系統字型，不在每次 PR 執行。

## 完成條件

- PR #1 上出現 `core`、`ui`、`tauri` 三個檢查並通過；Windows 結果可見。
- 刪除任一測試字型或模型時 `core` 變紅，而不是綠燈跳過。
- 新增的 action 與下載來源（含版本、SHA-256、授權）記入 `docs/dependencies.md`。
