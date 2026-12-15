# 本機檢查規格：第一版（給實作者）

[English](en/ci-spec.md)

狀態：已實作於 `tools/check.sh`（2026-12-01）。這支腳本由 AI 代理撰寫，依使用者對專案模型規則的明確覆寫，範圍僅限此腳本；之後的修改回到 專案的規則。

## 決定

**檢查在開發者的電腦上執行，不使用 GitHub Actions 等雲端 CI。** 原因：雲端執行器常因環境因素失敗（網路、執行器映像變動、缺少本機字型），而本專案的測試依賴本機的測試字型與 OCR 模型。第 15 節的雲端建置管線（打包、簽章、公證、跨平台）留待發行前再評估。

## 目標

一個指令就能跑完 PR 合併前需要的檢查，結果明確（成功或失敗），且：

- **不能出現「全部跳過卻顯示成功」**：目前 `core/tests` 在找不到測試字型或 OCR 模型時會 `pytest.skip`。本機檢查模式下，任何跳過都要讓檢查失敗，並說明缺了什麼、怎麼補。
- **不干擾使用者操作**：不開任何 GUI 視窗、不搶焦點；耗時工作以較低優先權執行（例如 `nice`），平行度有上限，不把 CPU 佔滿。
- **檢查本身不連網**：缺少的字型或模型只提示取得方式（`tools/convert_models/convert.py`、字型下載來源），不自動下載。唯一的連網動作是下方「回報到 GitHub」，只傳送狀態與摘要文字。
- **不修改原始碼**：只讀取與建置，不自動格式化或改寫檔案。

## 入口

- 一支腳本，例如 `tools/check.sh`（macOS）；Windows 版（PowerShell）可之後再加。
- 選項：`--fast`（只跑 Python 測試與型別檢查，略過 Rust）、預設為完整檢查。
- 結束碼：全部通過為 0，否則非 0；最後印出每個步驟的結果與耗時摘要。
- `--no-report`：只在本機執行，不回報到 GitHub。
- 可選的 git `pre-push` hook：由使用者自行啟用（例如 `git config core.hooksPath`），預設不安裝。

## 步驟

1. **環境前置檢查**：確認 uv、pnpm、Node、cargo（rustup 路徑 `/opt/homebrew/opt/rustup/bin`）存在且版本符合鎖定；確認測試字型（`REGLYPH_TEST_FONT_DIR`，預設 `~/Library/Fonts`）與 `models/` 下的模型與字典存在。模型存在時比對 `models/manifest.json` 的 SHA-256。缺任何一項就失敗並列出補救指令。
2. **versions**：`python3 tools/version.py --check`，外殼、介面、核心與 lockfile 的版本號不一致即失敗。**core**：`uv sync --locked`；`uv run pytest -q`，有任何 skip 即失敗（解析 JUnit 報告）。接著 **schema**：`python -m reglyph_core.rpc.schema ../ui/src/rpc/protocol.gen.ts --check`，產生的 TypeScript 型別過期即失敗（第 15 節「RPC schema 與 TypeScript 型別一致」）。
3. **ui**：`node_modules/.pnpm/lock.yaml` 與 `pnpm-lock.yaml` 相同時略過安裝；否則 `pnpm install --frozen-lockfile --offline`（pnpm 12 的供應鏈檢查在離線且快取不足時會失敗，此時提示改用一般安裝）、`pnpm typecheck`、`pnpm test`（vitest）、`pnpm build`。
4. **tauri**：`cargo clippy --locked --all-targets -- -D warnings`（需要步驟 3 產生的 `ui/dist`）與 `cargo test --locked -- --test-threads=1`（部分測試會改環境變數，須循序執行）。不執行 `tauri build`、不啟動 App；打包另由 `packaging/build_app.sh` 執行。接著 **licenses**：`python3 tools/license_audit.py --quiet`，安裝檔內任何元件的授權與 AGPL-3.0 不相容或無法判讀即失敗（第 16 節；例外寫在 `tools/license_overrides.json`）。

5. **回報到 GitHub**：見下節。

## 回報到 GitHub（commit status）

檢查結果要自動出現在 PR 上，做法是用 `gh api` 對受檢的 commit 設定 commit status（`POST /repos/{owner}/{repo}/statuses/{sha}`）。

- **context**：固定為 `reglyph/local-check`（`--fast` 時為 `reglyph/local-check-fast`，避免快速檢查被當成完整檢查）。
- **時機**：開始時設為 `pending`，結束時設為 `success` 或 `failure`；腳本被中斷（Ctrl-C、錯誤）時設為 `error`。
- **description**：140 字元內的摘要，例如「core 49 passed · ui ok · tauri ok · 3m12s · macOS arm64」；失敗時寫第一個失敗的步驟。只寫步驟結果，絕不包含檔案內容、文件文字或本機路徑以外的個人資訊（第 16 節離線與隱私原則）。
- **只回報乾淨的 commit**：工作目錄有未提交的修改、或有未追蹤但未忽略的檔案時，結果不代表該 commit，因此不回報（只在本機顯示並提示）。
- **commit 尚未推送**：GitHub 只接受已存在於遠端的 commit。若 `HEAD` 還不在 `origin`，把結果存到 `.git/reglyph-check/<sha>.json`，並在下次執行腳本、或執行 `tools/check.sh --report-pending` 時補送。`pre-push` hook 情境下，hook 結束後才推送，所以同樣先存檔，推送後再補送。
- **失敗不影響結束碼**：`gh` 未登入、離線或 API 錯誤時，印出警告並保留待送紀錄；檢查本身的成功或失敗仍以結束碼為準。
- **權限**：使用者既有的 `gh auth` 登入，不另外建立 token，也不把 token 寫進任何檔案。
- **合併規則（可選，由使用者決定）**：在 GitHub 的 branch protection 把 `reglyph/local-check` 設為 `main` 的必要檢查。腳本不自動修改儲存庫設定。

## 不在此版

- ruff／mypy／eslint：專案目前沒有設定檔，先加設定再加入檢查。
- SBOM 只在發行時產生（`packaging/release.sh`）；本機檢查只做授權審查。
- Spike B 的 300 頁捲動基準（需要 GUI）、`core/bench/bench_spike_c.py` 準確率基準（約 4 分鐘）與 `core/bench/spike_d_rebuild.py` 掃描重建量測（每頁 15–35 秒）：保持手動執行。

## 完成條件

- 在這台 Mac 上執行完整檢查通過，且全程沒有開啟視窗。
- 移走任一測試字型或模型時檢查失敗，並印出補救方式，而不是跳過後成功。
- 對 PR #1 的最新 commit 執行後，PR 頁面出現 `reglyph/local-check` 的狀態；工作目錄不乾淨時不回報；未推送的 commit 在推送後能補送。
- 決定已記錄於 `docs/adr/0001-local-checks-instead-of-cloud-ci.md`，並在第 15 節註明。
