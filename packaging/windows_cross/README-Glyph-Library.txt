ReGlyph 字形庫（Windows x64 免安裝版，試行）

把舊的掃描檔、傳真和圖片上的字收進 ReGlyph 的字形庫。這個工具自帶辨識程式，
不需要另外安裝 ReGlyph。

使用方式：解壓整個 ReGlyph-Glyph-Library 資料夾，執行 reglyph-glyphs.exe。不要只複製單一檔案。
1. 按「加入資料夾…」，選放掃描檔、傳真或圖片的資料夾（含子資料夾）。
2. 按「找檔案」，看有幾頁還沒收。
3. 按「開始收字」。可以隨時停止，已收的字會保留。

字形庫存在 %LOCALAPPDATA%\ReGlyph\glyphs（視窗裡也會顯示）。這台電腦有 ReGlyph 的話會直接用到；
要給別台電腦，把 glyphs 資料夾拷過去，在那台 ReGlyph 的「外掛」面板 →「字形庫」→「合併其他電腦的字形庫…」選它。

需要：Microsoft Edge WebView2（Windows 10／11 通常已內建）。Visual C++ 執行階段已附在資料夾內。
程式沒有簽章，SmartScreen 出現警告時選「其他資訊」再按「仍要執行」。
全部在這台電腦上處理，不會上傳。授權：licenses\ 資料夾。

ReGlyph Glyph Library for Windows x64 (portable, experimental). It reads old scans, faxes and
pictures into ReGlyph's glyph library and carries its own recognition, so ReGlyph need not be
installed. Unzip the whole folder and run reglyph-glyphs.exe: add folders, find files, collect.
The library is kept in %LOCALAPPDATA%\ReGlyph\glyphs; copy that folder to another computer and
merge it there in ReGlyph's Plugins panel. Needs the Edge WebView2 runtime; the Visual C++ runtime
is included. The program is not signed. Nothing is uploaded.
