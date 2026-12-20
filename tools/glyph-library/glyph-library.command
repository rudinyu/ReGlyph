#!/bin/sh
# ReGlyph glyph library (macOS). Double-click it in Finder and choose a folder of scans,
# faxes or pictures. It reads them with a ReGlyph .app in this folder, else
# /Applications/ReGlyph.app, and keeps the letters OCR is sure of in ReGlyph's data
# folder (~/Library/Application Support/ReGlyph/glyphs).
HERE=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd -P) || exit 1
PY=$(find "$HERE" -maxdepth 4 -path "*.app/Contents/Resources/reglyph-core/runtime/bin/python3" 2>/dev/null | head -n 1)
[ -z "$PY" ] && PY=/Applications/ReGlyph.app/Contents/Resources/reglyph-core/runtime/bin/python3
if [ ! -x "$PY" ]; then
  echo "找不到 ReGlyph。請先安裝 ReGlyph，或把 ReGlyph.app 和這個工具放在同一個資料夾裡。"
  printf "按 Return 結束"; read -r _; exit 1
fi
echo "ReGlyph 字形庫：讀資料夾裡的掃描檔、傳真和圖片，保留辨識有把握的字形。"
echo "使用：$PY"
echo
if [ $# -eq 0 ]; then
  DIR=$(osascript -e 'POSIX path of (choose folder with prompt "選擇要讀的資料夾（掃描檔、傳真、圖片）")' 2>/dev/null)
  if [ -z "$DIR" ]; then
    echo "沒有選擇資料夾。"
    printf "按 Return 結束"; read -r _; exit 1
  fi
  set -- "$DIR"
fi
"$PY" -E -s -B "$HERE/build_glyphs.py" "$@"
echo
printf "按 Return 結束"; read -r _
