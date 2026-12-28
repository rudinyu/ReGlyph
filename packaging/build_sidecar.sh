#!/usr/bin/env bash
# Build the ReGlyph core sidecar for macOS into packaging/dist/reglyph-core/.
# REGLYPH_SIDECAR=capi builds it with compile-capi instead (packaging/build_sidecar_capi.sh).
#
#   packaging/build_sidecar.sh            build, then smoke-test it over JSON-RPC
#
# py2bin (pinned by hash, run in a sandbox: packaging/py2bin.sh) puts the uv-managed
# CPython 3.12 and the locked macOS wheels together; packaging/macos/reglyph-core.sh
# starts packaging/reglyph_core_main.py with that interpreter.
#
# Signing: set REGLYPH_CODESIGN_IDENTITY to a "Developer ID Application: ..." identity
# to sign every binary with the hardened runtime; without it the files are ad-hoc
# signed, which runs locally but cannot be notarized.
set -euo pipefail
if [ "$(uname -s)" != Darwin ]; then
  echo "the sidecar is built on macOS; Windows is built as a portable folder: packaging/build_windows_on_mac.sh (ADR 0005)" >&2
  exit 1
fi
ROOT="$(cd "$(dirname "$0")/.." && pwd -P)"
cd "$ROOT"
# REGLYPH_SIDECAR=capi: the core compiled with py2bin's compile-capi (ADR 0007), not frozen with CPython
if [ "${REGLYPH_SIDECAR:-freeze}" = capi ]; then exec packaging/build_sidecar_capi.sh; fi
renice -n 10 -p $$ >/dev/null 2>&1 || true
. packaging/py2bin.sh

case "$(uname -m)" in
  arm64) TARGET=darwin-arm64; WHEEL_ARCH=arm64 ;;
  *) TARGET=darwin-x86_64; WHEEL_ARCH=x86_64 ;;
esac
WORK="$ROOT/packaging/build/macos"
OUT="$ROOT/packaging/dist/reglyph-core"
rm -rf "$WORK/stage" "$WORK/wheels" "$WORK/frozen" "$OUT"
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
uv build --project core --wheel --quiet -o "$WORK/wheels"

py2bin_prepare "$WORK"
cp packaging/windows_cross/entry.py "$WORK/stage/"  # what py2bin analyses; the launcher starts the core
py2bin_run "$WORK" freeze stage/entry.py --source-root stage --dependency-mode none --target "$TARGET" \
  --wheel-dir wheels --onedir --name reglyph-core -o frozen

echo "== assemble the core folder"
cp -R "$WORK/frozen/runtime" "$WORK/frozen/site-packages" "$OUT/"
# Locked dependencies that nothing the core imports loads at run time: PyMuPDF's optional
# "layout" ML package, C headers and LLM helpers, and ONNX Runtime's model-building tools
# with what only they import.
SP="$OUT/site-packages"
rm -rf "$SP/pymupdf/layout" "$SP/pymupdf/mupdf-devel" "$SP/pymupdf4llm" \
  "$SP/onnxruntime/tools" "$SP/onnxruntime/transformers" "$SP/onnxruntime/quantization" \
  "$SP/networkx" "$SP/psutil" "$SP/yaml" "$SP/_yaml" "$SP/tabulate"
# OpenCV with only what the core uses, in place of the wheel's (ADR 0013): 14 MB instead of 66
if [ "$WHEEL_ARCH" = arm64 ]; then  # no Intel build is published
  uv run --no-project --python 3.12 python tools/build_opencv.py --target macos-arm64 \
    --numpy-include "$SP/numpy/_core/include" --out "$WORK/opencv/cv2.cpython-312-darwin.so"
  rm -rf "$SP/cv2" && cp "$WORK/opencv/cv2.cpython-312-darwin.so" "$SP/"
  # the core must not use what only the wheel has
  PYTHONPATH="$WORK/opencv:$SP" uv run --no-project --python 3.12 python tools/opencv_names.py
fi
# The interpreter is linked statically: nothing loads libpython, whose install name is this
# machine's uv folder. The build variables name that folder too; the core never reads them.
rm -f "$OUT/runtime/lib/libpython3.12.dylib"
python3 -I - "$OUT/runtime/lib/python3.12" "$PY2BIN_PYHOME" <<'PY'
import sys
from pathlib import Path
for f in Path(sys.argv[1]).glob("_sysconfigdata_*.py"):
    f.write_text(f.read_text("utf-8").replace(sys.argv[2], "/reglyph-core/runtime"), "utf-8")
PY
cp packaging/reglyph_core_main.py "$OUT/"
install -m 755 packaging/macos/reglyph-core.sh "$OUT/reglyph-core"
cp "${MODEL_FILES[@]/#/models/}" "$OUT/models/"
cp fonts/bundled/* "$OUT/fonts/"
cp "$OUT/runtime/lib/python3.12/LICENSE.txt" packaging/dist/licenses/PYTHON-LICENSE.txt
# Compiled ahead: the signed app is read-only, and the launcher never writes byte code.
# unchecked-hash: copying changes file times; -s: paths recorded from the core folder, not this machine's
"$OUT/runtime/bin/python3" -I -m compileall -q -f -j 0 -s "$ROOT/packaging/dist" --invalidation-mode unchecked-hash \
  "$OUT/site-packages" "$OUT/reglyph_core_main.py" "$OUT/runtime/lib/python3.12" >/dev/null || true

packaging/macos/sign_sidecar.sh "$OUT"
echo "core: $OUT ($(du -sh "$OUT" | cut -f1), CPython $("$OUT/runtime/bin/python3" -I -c 'import platform; print(platform.python_version())'))"
uv run --project core --locked python tools/build_plugin.py formula packaging/dist/plugins
python3 packaging/smoke_sidecar.py "$OUT" packaging/dist/plugins/ReGlyph-formula-*.rgplugin
