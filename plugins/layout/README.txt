ReGlyph 版面分析外掛（Layout plugin）
====================================

只給 Windows 版使用；macOS 版已內建。重建掃描頁並「拆成物件」時，分辨照片、圖表與印章，
讓它們各自保持成一個物件。完全離線。

安裝
  1. 打開 ReGlyph，按工具列的「外掛」。
  2. 按「安裝…」，選擇這個 .rgplugin 檔案；或直接把檔案拖進 ReGlyph 視窗。
  不需要解壓縮，也不需要連線。

使用
  按「重建本頁」，問到文字以外的部分時選「拆成物件」。

移除
  在「外掛」面板按「移除」。沒有外掛時，ReGlyph 只依筆畫的遠近分組。

授權
  外掛：AGPL-3.0-or-later。模型 PP-DocLayout_plus-L：Apache-2.0
  （https://huggingface.co/PaddlePaddle/PP-DocLayout_plus-L）。

------------------------------------------------------------------------

ReGlyph Layout plugin (Windows only; the macOS app has it built in). When a scanned
page is rebuilt and split into objects, it tells photos, charts and seals apart so
that each stays one object. Install it from the Plugins panel (Install…, or drag the
file onto the window); do not unzip it. Fully offline. Plugin: AGPL-3.0-or-later;
model PP-DocLayout_plus-L: Apache-2.0.
