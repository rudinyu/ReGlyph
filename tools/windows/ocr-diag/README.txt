ReGlyph 辨識引擎診斷 第 3 版（Windows）

1. 把整個 zip 解壓到 ReGlyph 資料夾旁邊（或上一層），保持裡面的資料夾結構：
     reglyph-ocr-diag.bat
     reglyph-ocr-diag.py
     zeroed\      （權重改成 0 的模型）
     directml\    （顯示卡版的 ONNX Runtime，只給這個工具用）
2. 先關掉 ReGlyph，再雙擊 reglyph-ocr-diag.bat。
3. 每一項會一邊跑一邊顯示。新電腦約 2～3 分鐘，舊電腦可能 10 分鐘以上。
4. 跑完後同一個資料夾會有 reglyph-ocr-diag-results.txt，拍照或傳給我都可以。

第六項用顯示卡（DirectML）。顯示卡驅動太舊或不支援時，那一項會顯示「失敗」，其他項目照常。
這個工具不會改動已安裝的 ReGlyph，也不會讀你的文件。
結果只有 CPU、指令集、顯示卡名稱、記憶體和秒數。

directml\ 裡是微軟的 onnxruntime-directml 1.24.4（MIT 授權，授權檔在 directml\onnxruntime\LICENSE）。
