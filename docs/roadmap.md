# 開發進度

依架構計畫書第 13 節的階段推進；每個階段一個分支與一個 PR，合併前須通過 `tools/check.sh`（`reglyph/local-check`）。

程式碼由 Claude 撰寫：使用者於 2026-12-02 明確覆寫 AGENTS.md 的模型規則，範圍為實作整份計畫書。

| 階段 | 內容 | 狀態 |
| --- | --- | --- |
| 技術驗證 | Spike A／B／C（`docs/spikes/`） | 完成（PR #1） |
| 1 | Tauri 外殼、Python sidecar、JSON-RPC、頁面磚塊渲染、打包與簽章流程 | 進行中（分支 `phase1/shell-sidecar`） |
| 2 | 原生 PDF 文字與數字編輯、Undo／Redo、專案檔 | 未開始 |
| 3 | 繁簡英 OCR（ONNX） | 未開始 |
| 4 | 字型索引與自動匹配 | 未開始 |
| 5 | Inverse Rendering、排版模式 | 未開始 |
| 6 | 圖片文字編輯、背景修復（單色背景） | 未開始 |
| 7 | 搜尋取代、批次預覽、命令列介面 | 未開始 |
| 8–10 | 效能、安裝程式完善、測試資料集與發行 | 未開始 |

## 第 1 階段

已完成：

- **JSON-RPC 協定**：方法目錄與 Pydantic 模型（`core/src/reglyph_core/rpc/protocol.py`），參數驗證、錯誤碼、`rpc.progress` 進度通知與 `rpc.cancel` 取消；自動產生 TypeScript 型別。
- **核心**：開檔移出分派執行緒（雜湊大檔會阻塞）；支援 PDF 與 PNG／JPEG／TIFF／WebP／BMP；找不到檔案、不支援的格式、有密碼的檔案各有錯誤碼；渲染池上限 4 個 process；每個渲染 process 最多同時開 4 份文件。
- **磚塊快取**：容量上限（預設 2 GiB，`REGLYPH_TILE_CACHE_MB`），LRU 清理，開啟中的文件最後才清；清掉崩潰留下的暫存檔。
- **外殼**：核心當機時自動重啟（每分鐘最多 3 次），介面重新開啟文件並重新要求磚塊；核心通知轉為 Tauri 事件；核心記錄寫入 App 記錄目錄。
- **介面**：開啟檔案對話框、拖放開檔、縮放（符合寬度與固定比例、快捷鍵）、目前頁與跳頁、開檔進度與取消、錯誤與重啟提示、簽章警告；三種語言。
- **打包**：PyInstaller onedir sidecar、ad-hoc／Developer ID 簽章腳本、冒煙測試、`ReGlyph.app` 建置（`docs/packaging.md`）。
- **檢查**：`tools/check.sh` 加入型別一致性、vitest、Rust 單元測試。

需要專案負責人提供才能完成：

- Apple Developer ID 憑證與 App 專用密碼（簽章與公證）。
- Windows 電腦與 Authenticode 憑證（Windows 打包與測試）。

GUI 實測（2026-12-02，打包後的 ReGlyph.app，經使用者同意開啟視窗）：

- 通過：開啟 300 頁 PDF、縮放快捷鍵、跳到第 150 頁、開檔對話框、有密碼檔案的錯誤提示、核心被強制結束後自動重啟並顯示提示、結束 App 後沒有殘留 process。
- 實測發現並已修正：開檔時第 1 頁被捲到中間（符合寬度在量到實際寬度時觸發了縮放錨點）；核心當機或結束 App 時，渲染 worker 成為孤兒 process（worker 現在會在核心消失時自行結束，外殼先關 stdin 讓核心正常結束，2 秒後才強制結束）。
- 尚未實測：拖放開檔（自動化工具無法模擬從 Finder 拖放）、數位簽章警告（需要已簽章的測試 PDF）、Windows。
