# ADR 0013：只含核心用到部分的 OpenCV

[English](../en/adr/0013-slim-opencv.md)

日期：2026-12-19 · 狀態：已採用

## 背景

opencv-python-headless 的 wheel 含有 OpenCV 的所有模組：深度學習、影片、相片、拼接、物件偵測、特徵點，macOS 版還帶了 FFmpeg 與 X11 程式庫。0.1.38 中，它佔 Mac 核心 66 MB、Windows 資料夾 131 MB（一個 90 MB 的模組加上 41 MB 的 FFmpeg 外掛）。核心只呼叫三個模組裡約 60 個函式：core、imgproc（二值化、形態學、模糊、縮放、變形、輪廓、樣板比對、連通元件）與 imgcodecs（PNG、JPEG、TIFF、WebP、BMP）。Windows 資料夾也還帶著 Mac 版早已移除的套件（networkx、psutil、PyYAML、tabulate、pymupdf4llm、ONNX Runtime 的模型工具），以及離線 App 用不到的 Python TLS 模組。

## 決定

1. **發行版附上從原始碼建置、只含 core、imgproc、imgcodecs 與 Python 模組的 OpenCV**（`tools/build_opencv.py`）。版本與 wheel 相同（5.1.0），內附相同的影像格式程式庫與相同的加速，所以結果相同：x86-64 用 Intel IPP（IPPICV）與 SSE4／AVX2／AVX-512 分派，Apple Silicon 用 KleidiCV、carotene 與 Accelerate。全部靜態連結成一個模組，取代 wheel 的 `cv2` 資料夾。原始碼依雜湊取得；CMake 與 Ninja 經 uv 從 PyPI 取得；模組裡記錄的建置資料夾一律換成用途名稱。
2. **Windows 版在既有的容器內交叉編譯**，使用 cargo-xwin 已下載的 clang-cl 與 SDK，並以 zip 所附 CPython 版本的 NuGet「python」套件提供標頭檔與 `python312.lib`。clang-cl 與 MSVC 不同，只在以該指令集編譯的檔案裡接受 SSE4.1 與 AVX2 內建函式：libwebp 的 `*_sse41.c` 與 `*_avx2.c` 加上對應旗標，與 libwebp 自己在其他編譯器上的做法相同；執行時由它的 CPU 檢查決定是否使用。
3. **開發與測試仍用 wheel。** `tools/compare_opencv.py` 為核心的每種呼叫結果算出指紋，兩個版本必須全部相同。Windows 發布檢查會用 zip 裡的模組跑這個比對，並用該模組跑核心測試。
4. **Windows 資料夾移除 Mac 核心已移除的套件**，另外移除 OpenCV 的 FFmpeg 外掛與 `_ssl.pyd`、`libssl-3.dll`（`_hashlib` 仍需要 `libcrypto`，保留）。

## 實測

| | 0.1.38 | 現在 |
| --- | --- | --- |
| OpenCV（Mac） | 66 MB | 14 MB |
| Mac 核心資料夾 | 527 MB | 474 MB |
| OpenCV（Windows） | 131 MB | 65 MB |
| Windows 資料夾／zip | 602 MB／305 MB | 507 MB／271 MB |

在 Mac 上，`tools/compare_opencv.py` 的 46 項結果與 wheel 完全相同（品質測試集的掃描圖也相同），1087 項核心測試在這個模組下全部通過，打包後的核心通過冒煙測試。

## 不做的事

- **Windows 不帶 IPP**：模組會小很多，但 IPP 的縮放、變形、模糊與形態學運算的捨入方式與 OpenCV 自己的程式不同，結果會改變。
- **wheel 的 Python 載入器與型別提示檔**：核心只 `import cv2`，不讀它的任何檔案，所以不附。

## 影響

- 發行建置時每個平台要編譯一次 OpenCV（Mac 約一分鐘，容器內幾分鐘）；結果保存在 `packaging/build/opencv` 與容器的快取磁碟區。
- 升級 `core/uv.lock` 裡的 OpenCV 時，要一併更新 `tools/build_opencv.py` 的 `OPENCV_VERSION` 與雜湊。

補充（2026-12-28）：開發和測試用的是完整的 OpenCV，所以核心若用到精簡版沒有的函式，本機測試看不出來（`cv2.inpaint` 就是這樣，發布前才被 Windows 檢查擋下）。`tools/opencv_names.py` 用打包的模組核對核心用到的每個名稱，記在 `core/tests/opencv_names.txt`；用到沒記錄的名稱時測試會失敗，打包 macOS 版時也會再核對一次。
