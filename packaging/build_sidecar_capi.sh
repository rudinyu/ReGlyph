#!/usr/bin/env bash
# Build the macOS core sidecar with py2bin's compile-capi (ADR 0007), into packaging/dist/reglyph-core/.
# Started by packaging/build_sidecar.sh when REGLYPH_SIDECAR=capi; run that one, not this.
#
# The core's own modules are translated to C and compiled into one executable; the CPython
# framework and the locked packages travel beside it in a small .app (Core.app), found by
# relative paths, so the folder runs on a Mac that has none of this machine's Python.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd -P)"
cd "$ROOT"
renice -n 10 -p $$ >/dev/null 2>&1 || true
. packaging/py2bin.sh

case "$(uname -m)" in
  arm64) TARGET=darwin-arm64; WHEEL_ARCH=arm64 ;;
  *) TARGET=darwin-x86_64; WHEEL_ARCH=x86_64 ;;
esac
WORK="$ROOT/packaging/build/macos-capi"
OUT="$ROOT/packaging/dist/reglyph-core"
rm -rf "$WORK/stage" "$WORK/wheels" "$WORK/site" "$WORK/frozen" "$OUT"
mkdir -p "$WORK"/{stage,wheels} "$OUT/models" "$OUT/fonts" packaging/dist/licenses

python3 tools/fetch_fonts.py  # bundled open fonts, checksum-verified
# the layout model is built in on macOS; on Windows it is the layout plugin (ADR 0015)
MODEL_FILES=(PP-OCRv5_mobile_det.onnx PP-OCRv5_server_rec.onnx PP-OCRv5_server_rec.dict.txt
             PP-DocLayout_plus-L.onnx layout.json)
for f in "${MODEL_FILES[@]}"; do
  [ -f "models/$f" ] || { echo "missing models/$f: run tools/convert_models/convert.py first" >&2; exit 1; }
done

echo "== locked macOS wheels ($WHEEL_ARCH)"
uv export --project core --no-dev --no-emit-project --frozen --format requirements-txt --quiet -o "$WORK/req.txt"
PLATFORMS=()
for v in 11 12 13 14 15; do PLATFORMS+=(--platform "macosx_${v}_0_$WHEEL_ARCH"); done
uv run --no-project --python 3.12 --with pip python -m pip download -q -r "$WORK/req.txt" --require-hashes \
  --only-binary=:all: "${PLATFORMS[@]}" --python-version 3.12 --implementation cp --abi cp312 -d "$WORK/wheels"

py2bin_prepare_git "$WORK"

# Only what the core imports at run time. Installed from the hash-checked wheels above, into a folder
# of their own, so nothing of this machine's environment (test tools, other projects) is bundled.
uv pip install -q --python "$PY2BIN_PYTHON" --target "$WORK/site" --no-deps --no-index \
  --find-links "$WORK/wheels" --require-hashes -r "$WORK/req.txt"
SP="$WORK/site"
rm -rf "$SP/pymupdf/layout" "$SP/pymupdf/mupdf-devel" "$SP/pymupdf4llm" \
  "$SP/onnxruntime/tools" "$SP/onnxruntime/transformers" "$SP/onnxruntime/quantization" \
  "$SP/networkx" "$SP/psutil" "$SP/yaml" "$SP/_yaml" "$SP/tabulate" "$SP/bin" "$SP/share"
# OpenCV with only what the core uses, in place of the wheel's (ADR 0013)
if [ "$WHEEL_ARCH" = arm64 ]; then  # no Intel build is published
  uv run --no-project --python 3.12 python tools/build_opencv.py --target macos-arm64 \
    --numpy-include "$SP/numpy/_core/include" --out "$WORK/opencv/cv2.cpython-312-darwin.so"
  rm -rf "$SP/cv2" && cp "$WORK/opencv/cv2.cpython-312-darwin.so" "$SP/"
fi

cp packaging/reglyph_core_main.py "$WORK/stage/"
cp -R core/src/reglyph_core "$WORK/stage/"
find "$WORK/stage" -name __pycache__ -prune -exec rm -rf {} +
py2bin_run "$WORK" compile-capi stage/reglyph_core_main.py -o frozen/Core.app --app --name reglyph-core \
  --target "$TARGET" --embed-python --site ../Resources/site-packages --bundle-site site \
  --keep-source --prune-unused --zip-stdlib --include stage/reglyph_core

echo "== assemble the core folder"
cp -R "$WORK/frozen/Core.app" "$OUT/"
APP="$OUT/Core.app"
# the core's modules are inside the executable; the carried copy of their source is not needed
rm -rf "$APP/Contents/MacOS/reglyph_core"
# Nothing published may name this machine's folders. The interpreter was copied from the uv folder: its
# install name still says so (the app finds it by a relative path, so it is set to that), and the build
# variables recorded in its standard library do too (replaced by a path of the same length).
install_name_tool -id "@executable_path/../Frameworks/Python.framework/Versions/3.12/Python" \
  "$APP/Contents/Frameworks/Python.framework/Versions/3.12/Python"
python3 -I - "$APP/Contents/lib/python312.zip" "$PY2BIN_PYHOME" <<'PY'
import sys, zipfile
path, home = sys.argv[1], sys.argv[2].encode()
fake = b"/reglyph-core/runtime"
fake = fake + b"/" * (len(home) - len(fake))
assert len(fake) == len(home), "the build folder's name is shorter than the stand-in"
with zipfile.ZipFile(path) as z:
    entries = [(i, z.read(i)) for i in z.infolist()]
with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
    for info, data in entries:
        z.writestr(info, data.replace(home, fake), compress_type=zipfile.ZIP_DEFLATED)
PY
# py2bin copies the interpreter as Python.framework/Versions/3.12/Python with nothing else; codesign needs
# a framework to be one (Info.plist, Current, and the top-level links), or it refuses the whole app.
FW="$APP/Contents/Frameworks/Python.framework"
mkdir -p "$FW/Versions/3.12/Resources"
cat > "$FW/Versions/3.12/Resources/Info.plist" <<'PLIST'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>CFBundleIdentifier</key><string>org.reglyph.python-framework</string>
  <key>CFBundleName</key><string>Python</string>
  <key>CFBundleExecutable</key><string>Python</string>
  <key>CFBundlePackageType</key><string>FMWK</string>
  <key>CFBundleShortVersionString</key><string>3.12</string>
  <key>CFBundleVersion</key><string>3.12</string>
</dict>
</plist>
PLIST
ln -sfn 3.12 "$FW/Versions/Current"
ln -sfn Versions/Current/Python "$FW/Python"
ln -sfn Versions/Current/Resources "$FW/Resources"
install -m 755 packaging/macos/reglyph-core-capi.sh "$OUT/reglyph-core"
cp "${MODEL_FILES[@]/#/models/}" "$OUT/models/"
cp fonts/bundled/* "$OUT/fonts/"
cp "$APP"/Contents/Frameworks/Python.framework/Versions/3.12/lib/python3.12/LICENSE.txt packaging/dist/licenses/PYTHON-LICENSE.txt 2>/dev/null \
  || cp "$(find "$APP/Contents" -name LICENSE.txt -path "*python3.12*" | head -1)" packaging/dist/licenses/PYTHON-LICENSE.txt

packaging/macos/sign_sidecar_capi.sh "$OUT"
echo "core: $OUT ($(du -sh "$OUT" | cut -f1))"
python3 packaging/smoke_sidecar.py "$OUT"
