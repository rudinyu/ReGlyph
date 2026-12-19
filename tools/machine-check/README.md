# ReGlyph 電腦檢查（Windows、macOS）

讓使用者在自己的電腦上看 ReGlyph 為什麼慢：CPU 指令集與硬體、辨識引擎診斷、速度測試，合成一個工具。它用 ReGlyph 自己的 Python 執行（Windows 是 `reglyph-core.exe -c`，macOS 是 App 裡的 `runtime/bin/python3`），不需要另外安裝 Python，也不會改動 ReGlyph 或讀使用者的文件。

結果只有步驟名稱、秒數、CPU、指令集、顯示卡名稱與記憶體，不含檔名或文件內容。

## 使用方式

把這個資料夾裡的檔案交給使用者（打包成 zip）：

| 檔案 | 用途 |
| --- | --- |
| `reglyph-check.bat` | Windows：雙擊。把解壓後的 ReGlyph 資料夾（可以好幾個版本）放在同一個資料夾裡 |
| `reglyph-check.command` | macOS：雙擊。用同一個資料夾裡的 ReGlyph.app，沒有就用 /Applications/ReGlyph.app |
| `reglyph-check.py` | 選單後面的主程式 |
| `machine_info.py` | 共用：CPU、指令集、記憶體、顯示卡，以及 ReGlyph 依這些做的決定 |
| `reglyph-ocr-diag.py` | 辨識引擎診斷 |
| `reglyph-speed.py` | 速度測試 |

啟動後選：

1. **指令集與硬體**（幾秒）→ `reglyph-check-results.txt`
2. **辨識引擎診斷**（2～10 分鐘以上）→ `reglyph-ocr-diag-results.txt`
3. **速度測試**（10～30 分鐘）→ `reglyph-speed-results.txt`
4. **全部**

在 Windows 把自己的 PDF 或圖片拖到 `reglyph-check.bat` 上，速度測試也會量那個檔案（檔名不會寫進結果）。

macOS 第一次打開 `.command` 若被擋下，在 Finder 按右鍵選「打開」。

## 1. 指令集與硬體

- x86（Intel、AMD）：SSE4.1、SSE4.2、AVX、FMA、AVX2、AVX-512F、AVX-512 VNNI、AVX-VNNI。
- ARM（Apple 晶片、Windows on ARM）：NEON、FP16、DotProd、I8MM、BF16。
- 系統沒有提供的項目列為「無法得知」（例如 Windows 不提供 FMA、VNNI）。
- 會指出 ReGlyph 是否以 Rosetta 或 x64 模擬在 ARM 電腦上執行。
- 列出 ReGlyph 自己的判斷：讀到的 AVX2、是否事先辨識整頁、用哪個辨識模型、用 CoreML 或 CPU，以及 ONNX Runtime 可用的執行方式。這些直接呼叫 `reglyph_core.ocr.machine` 與 `models`，和 App 的判斷一致（ADR 0011）。

## 2. 辨識引擎診斷

- 量辨識一行、另一個執行緒辨識、找整頁位置、整頁 28 行，比較 Intel 修正（denormal 設成 0）開與關、執行緒數。
- 每一項在自己的程序裡跑，一項失敗不影響其他項。
- 顯示卡：macOS 量 CoreML 辨識一行（和 Mac 版 App 相同）；Windows 在有 `directml/` 時量 DirectML。

工具旁邊可以另外放這些資料夾，沒放的項目會略過：

| 資料夾 | 內容 | 怎麼取得 |
| --- | --- | --- |
| `zeroed/` | 權重的 denormal 改成 0 的模型 | 0.1.36 起內建的模型已經改過（`tools/convert_models/convert.py`），只在比較舊版時需要 |
| `mobile/` | `PP-OCRv5_mobile_rec.onnx`，加上從 App 的 `models/` 複製的 `PP-OCRv5_mobile_det.onnx` 與 `PP-OCRv5_server_rec.dict.txt` | 行動版辨識模型用 `tools/convert_models/convert.py --models PP-OCRv5_mobile_rec` 產生 |
| `directml/` | 顯示卡版 ONNX Runtime（只給這個工具用，僅 Windows） | PyPI 上 `onnxruntime-directml` 1.24.4 的 Windows wheel，解壓後的 `onnxruntime` 資料夾；MIT 授權，附上它的 `LICENSE` |

這些資料夾很大，不放進 git，需要時再準備、一起打包。

## 3. 速度測試

- 找出工具旁邊的每個 ReGlyph（Windows：解壓後資料夾裡的 `reglyph-core.exe`；macOS：`.app`），輪流各跑 4 輪（`ROUNDS`），比較同一台電腦上的不同版本。第 1 輪從空的快取開始。
- 量開檔、掃描字型、搜尋、修改與新增文字、另存，以及圖片的框出文字、辨識一行、辨識整頁、改字預覽等步驟。
