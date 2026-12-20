# 發行檢查清單

[English](en/release-checklist.md)

對應架構計畫書第 15 節的「發行標籤」管線。每次發行依序完成；第一次發行前另需完成「一次性準備」。

## 一次性準備（專案負責人）

- [ ] Apple Developer ID Application 憑證，並以 `xcrun notarytool store-credentials` 建立公證設定檔（`REGLYPH_NOTARY_PROFILE`）。
- [ ] Authenticode 簽章服務（SignPath 或 Azure Trusted Signing）。Windows 版在 Linux 容器中建置（`packaging/build_windows_in_docker.sh`，ADR 0005），目前未簽章。
- [ ] 更新簽章金鑰：`pnpm tauri signer generate`，私鑰離線備份，公鑰存成 `packaging/updater.pub` 並提交（`docs/packaging.md`）。
- [ ] 更新端點：建立固定的發行項 `updater`（只放 `latest.json`），`gh release create updater --prerelease --title "ReGlyph updates" --notes "Update manifest for installed apps. Not a version."`。
- [ ] macOS Intel 版：暫不發行，PyMuPDF 2.x 與 onnxruntime 新版沒有 Intel Mac 的 wheel（`docs/packaging.md`）。
- [ ] 請熟悉開源授權的律師複核第三方授權（計畫書第 16 節；`THIRD_PARTY_LICENSES.txt` 與 SBOM 可直接提供）。
- [ ] 以自行製作或取得授權的真實中文 PDF 與掃描檔做少量端對端驗收（第 14 節）。

## 每次發行

1. [ ] `main` 上 `tools/check.sh` 通過（`reglyph/local-check`）。
2. [ ] 品質量測：產生資料集並評估，結果與上一版比較，更新 `docs/quality-report.md`：
   ```bash
   uv run --project core python tools/gen_testset/gen_dataset.py /tmp/rg-ds --lines 30 --seed 7
   (cd core && uv run python bench/eval_dataset.py /tmp/rg-ds --md /tmp/rg-ds/report.md)
   ```
3. [ ] 效能基準沒有退步超過 15%：`cd core && uv run python ../tools/bench.py`。
4. [ ] 更新 `CHANGELOG.md`，設定版本：`python3 tools/version.py --set X.Y.Z`（也會改 README 的「目前版本」），提交。
4a. [ ] 公式外掛有改動時：提高 `plugins/formula/plugin.json` 的版本，執行 `uv run --project core python tools/build_plugin.py formula --write`，並更新 `docs/plugins.md` 的檔名。已發布過的版本要保留在 `known.json`。`packaging/release.sh` 會把 `.rgplugin` 放進發布資料夾。
5. [ ] 在乾淨的工作目錄、每個平台執行 `packaging/release.sh`，輸出到同一個 `release/vX.Y.Z/`。
6. [ ] 在乾淨的虛擬機安裝冒煙測試：安裝 → 開啟樣本 PDF → 修改一個數字 → 另存 → 重新開啟確認；掃描檔同樣測一次；確認 Gatekeeper／SmartScreen 不阻擋。Windows：在 Windows 10 或 11 上把 zip 完整解壓，以中文檔名的 PDF 與一張掃描圖各做一次；沒有做時，在發行說明寫明這一版的 Windows 沒有手測。
7. [ ] 若有更新金鑰：確認 `latest.json` 含所有要更新的平台；`packaging/release.sh` 已確認更新包的簽章綁定版本號。
8. [ ] `git tag -s vX.Y.Z`，推送標籤；`gh release create vX.Y.Z release/vX.Y.Z/* --draft`，檢查附件（安裝檔、更新包、`latest.json`、SBOM、原始碼壓縮檔、`LICENSE`、`THIRD_PARTY_NOTICES.md`、`THIRD_PARTY_LICENSES.txt`、`SHA256SUMS`），並以 `gh workflow run windows-release-check.yml -f tag=vX.Y.Z` 在 Windows 執行器上測試 draft 裡的 zip（核心改 PDF 與圖片、OCR、另存、命令列，App 能啟動核心，以及這個標籤原始碼的核心測試），全部通過後再發布。
9. [ ] 若有更新金鑰，在 vX.Y.Z 公開後：`gh release upload updater release/vX.Y.Z/latest.json --clobber`；以 `curl -sL https://github.com/rudinyu/ReGlyph/releases/download/updater/latest.json` 確認版本號；以上一個簽章版本實際執行「檢查更新…」，確認能找到、安裝並重新啟動（第一個簽章版本沒有上一版可測，已安裝 0.1.x 的使用者須手動安裝一次）。
