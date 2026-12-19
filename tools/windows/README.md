# Windows 測速與診斷工具

給 Windows 使用者在自己的電腦上量 ReGlyph 有多快、辨識引擎為什麼慢。兩個工具都用解壓後 ReGlyph 自己的 `reglyph-core.exe` 執行（`reglyph-core.exe -c ...`），不需要另外安裝 Python，也不會改動 ReGlyph 或讀使用者的文件。

結果只有步驟名稱、秒數、CPU、指令集、顯示卡名稱與記憶體，不含檔名或文件內容。

## speed：速度測試

`speed/` 裡的 `reglyph-speed.bat`、`reglyph-speed.py`、`使用說明.txt`。

- 同一個資料夾可以放好幾個解壓後的 ReGlyph 版本，工具會輪流各跑 4 輪（`ROUNDS`），比較同一台電腦上的不同版本。
- 量的是開檔、掃描字型、搜尋、修改與新增文字、另存，以及圖片的框出文字、辨識一行、辨識整頁、改字預覽等步驟。
- 把自己的 PDF 或圖片拖到 `.bat` 上，也會量那個檔案（檔名不會寫進結果）。
- 結果寫到 `reglyph-speed-results.txt`。

給使用者時把這三個檔案打包成 zip 即可。

## ocr-diag：辨識引擎診斷

`ocr-diag/` 裡的 `reglyph-ocr-diag.bat`、`reglyph-ocr-diag.py`、`README.txt`。

- 量辨識一行、找整頁位置、整頁 28 行，比較 Intel 修正（denormal 設成 0）開與關、執行緒數。
- 每一項在自己的程序裡跑，一項失敗不影響其他項。
- 結果寫到 `reglyph-ocr-diag-results.txt`。

腳本旁邊可以另外放這些資料夾；沒放的話，那幾項會顯示失敗，其他照常：

| 資料夾 | 內容 | 怎麼取得 |
| --- | --- | --- |
| `zeroed/` | 權重的 denormal 改成 0 的模型 | 現在內建的模型已經改過（`tools/convert_models/convert.py`），這組只在比較舊版時需要 |
| `mobile/` | PP-OCRv5 行動版模型 | `tools/convert_models/convert.py --models PP-OCRv5_mobile_rec PP-OCRv5_mobile_det` |
| `directml/` | 顯示卡版 ONNX Runtime（只給這個工具用） | PyPI 上 `onnxruntime-directml` 1.24.4 的 Windows wheel，解壓後的 `onnxruntime` 資料夾；MIT 授權，附上它的 `LICENSE` |

這些資料夾很大，不放進 git，需要時再準備、一起打包成 zip。

這兩個工具的發現已經寫進 `docs/adr/0011-ocr-on-slow-computers.md`。
