#!/bin/sh
# ReGlyph private test set (macOS). Double-click it in Finder. It reads your record of
# corrections again with a ReGlyph .app in this folder, else /Applications/ReGlyph.app,
# and writes a report in this folder. An exported reglyph-corrections.zip put in this
# folder is used instead of the record in ReGlyph's data folder.
HERE=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd -P) || exit 1
PY=$(find "$HERE" -maxdepth 4 -path "*.app/Contents/Resources/reglyph-core/runtime/bin/python3" 2>/dev/null | head -n 1)
[ -z "$PY" ] && PY=/Applications/ReGlyph.app/Contents/Resources/reglyph-core/runtime/bin/python3
if [ ! -x "$PY" ]; then
  echo "找不到 ReGlyph。請先安裝 ReGlyph，或把 ReGlyph.app 和這個工具放在同一個資料夾裡。"
  printf "按 Return 結束"; read -r _; exit 1
fi
echo "ReGlyph 私人測試集：用目前的 ReGlyph 重讀你修正過的行，算錯誤率。"
echo "使用：$PY"
echo
"$PY" -E -s -B "$HERE/private_eval.py" --reports "$HERE" "$@"
echo
printf "按 Return 結束"; read -r _
