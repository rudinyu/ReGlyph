#!/bin/sh
# ReGlyph computer check (macOS). Double-click it in Finder. It uses a ReGlyph .app
# in this folder (several versions may sit here), else /Applications/ReGlyph.app.
HERE=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd -P) || exit 1
PY=$(find "$HERE" -maxdepth 4 -path "*.app/Contents/Resources/reglyph-core/runtime/bin/python3" 2>/dev/null | head -n 1)
[ -z "$PY" ] && PY=/Applications/ReGlyph.app/Contents/Resources/reglyph-core/runtime/bin/python3
if [ ! -x "$PY" ]; then
  echo "找不到 ReGlyph。請先安裝 ReGlyph，或把 ReGlyph.app 和這個工具放在同一個資料夾裡。"
  printf "按 Return 結束"; read -r _; exit 1
fi
echo "ReGlyph 電腦檢查"
echo "  1  指令集與硬體（幾秒）"
echo "  2  辨識引擎診斷（2 到 10 分鐘以上）"
echo "  3  速度測試（10 到 30 分鐘）"
echo "  4  全部"
printf "請輸入 1-4 後按 Return（直接按 Return 是 1）："
read -r MODE
echo
CHECK_HOME="$HERE" CHECK_MODE="${MODE:-1}" SPEED_FILE="${1:-}" "$PY" -E -s -B "$HERE/reglyph-check.py"
echo
printf "按 Return 結束"; read -r _
