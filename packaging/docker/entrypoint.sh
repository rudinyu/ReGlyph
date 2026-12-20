#!/usr/bin/env bash
# Inside the container: /src is the project (read-only), /out receives the result.
set -euo pipefail
rm -rf /work && mkdir -p /work
# sources and the converted OCR models; nothing built on the host
(cd /src && tar -cf - --exclude=./.git --exclude=node_modules --exclude=.venv --exclude=./src-tauri/target \
  --exclude=./release --exclude=./packaging/build --exclude=./packaging/dist --exclude=./models/src \
  --exclude=./ui/dist --exclude=__pycache__ .) | tar -xf - -C /work
cd /work
packaging/build_windows_on_mac.sh
cp release/ReGlyph-windows-x64-portable.zip release/ReGlyph-Glyph-Library-windows-x64-portable.zip /out/
echo "result: ReGlyph-windows-x64-portable.zip, ReGlyph-Glyph-Library-windows-x64-portable.zip"
