# ReGlyph

跨平台（macOS／Windows）的智慧型 PDF 與圖片文字編輯器：開啟檔案、點擊文字或數字、輸入新內容，系統自動匹配原始字型與排版，預覽後另存新檔。

> **Open → Click → Edit → Preview → Save**

目前狀態：**MVP 開發中**，各階段進度見 [`docs/roadmap.md`](docs/roadmap.md)。 完整技術審查與架構設計見 [`docs/architecture-plan.md`](docs/architecture-plan.md)。

## 已定案的技術方向

| 項目 | 決定 |
| --- | --- |
| 授權 | AGPL-3.0-or-later（見 `LICENSE`） |
| 介面 | Tauri 2 + React + TypeScript |
| 核心 | Python 3.12，以 Tauri sidecar 執行，JSON-RPC 2.0 溝通 |
| PDF 引擎 | PyMuPDF（MuPDF） |
| 文字渲染 | 自建 FreeType + HarfBuzz 管線，預覽與匯出共用 |
| OCR | PaddleOCR PP-OCRv5 → ONNX，於 ONNX Runtime 執行 |
| 字型 | fontTools + SQLite 本機字型索引；不打包任何系統專有字型 |
| 平台 | macOS（Apple Silicon、Intel）、Windows 10/11 x64；Windows ARM64 第 2 版 |
| 隱私 | 全部本機離線運作，不上傳文件、不收集文件內容 |

## 預計目錄結構

見 `docs/architecture-plan.md` 第 11 節。主要子專案：

- `core/`：Python 核心（文件、OCR、字型、渲染、Inverse Rendering、修復、排版、EditSession、RPC）
- `ui/`：React + TypeScript 前端
- `src-tauri/`：Tauri 2 外殼

## 下一步

2–3 週技術驗證（spike），詳見規劃文件第 18 節：

1. 以 PyMuPDF 在 20 份真實中文 PDF 上完成「點擊數字 → 改值 → 匯出」最短路徑。
2. Tauri + React 頁面檢視器可流暢捲動 300 頁 PDF，並打通 Python sidecar 的簽章與公證。
3. PP-OCRv5 ONNX 在 M 系列 Mac 與無 GPU 的 Windows 筆電上的速度與準確率。

## 授權

本專案以 GNU Affero General Public License v3.0 或更新版本發布。

## 命令列

核心可不開視窗使用（開發環境：`uv run --project core reglyph …`；打包後：App 內的 `reglyph-core` 執行檔帶子指令）：

```bash
reglyph find  報價單.pdf "NT$"
reglyph edit  報價單.pdf --find "12,345.67" --replace "12,500.00" -o 報價單-修改.pdf --dry-run
reglyph edit  報價單.pdf --find "12,345.67" --replace "12,500.00" -o 報價單-修改.pdf
```

`edit` 不會覆蓋原檔，先檢查每一處，只取代可以安全取代的部分；結束碼 0 = 全部取代，2 = 有略過，1 = 錯誤。
