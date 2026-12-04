#!/usr/bin/env bash
# Build the portable (no installer) Windows x64 folder on macOS (ADR 0005).
#
#   packaging/build_windows_on_mac.sh
#
# Core: py2bin (pinned by hash, run in a sandbox) puts the python.org embeddable
# CPython and the locked Windows wheels together. Shell: cargo-xwin, when
# installed (rustup target add x86_64-pc-windows-msvc; cargo install cargo-xwin;
# brew install llvm lld). Without it only the core is built.
# Nothing here can run the result: test it on Windows.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd -P)"
cd "$ROOT"
export PATH="/opt/homebrew/opt/rustup/bin:/opt/homebrew/opt/llvm/bin:/opt/homebrew/opt/lld/bin:$HOME/.cargo/bin:$PATH"
HOST="$(uname -s)"
if [ "$HOST" != Darwin ] && [ -z "${REGLYPH_BUILD_CONTAINER:-}" ]; then  # set by the build image
  echo "run this on macOS, or on any machine through packaging/build_windows_in_docker.sh" >&2; exit 1
fi

PY2BIN_VERSION=0.9.13
PY2BIN_SHA=551ac38556d67bc9f1932f46661ee6bbef84e1047f8cb2c4fb8545b09f966c39
PYTHON_VERSION=3.12.10  # the embeddable package; its hash is in windows_cross/fetch.lock
WORK="$ROOT/packaging/build/windows"
OUT="$ROOT/release/ReGlyph-windows-x64-portable"
APP="$OUT/ReGlyph"
rm -rf "$WORK/stage" "$WORK/wheels" "$WORK/frozen" "$OUT"
mkdir -p "$WORK"/{tool,stage,wheels,home,tmp,fetch} "$APP"

uv python install --quiet 3.12
# what the license audit reads offline
uv sync --project core --locked --inexact --quiet
(cd ui && pnpm install --frozen-lockfile --silent)
(cd src-tauri && cargo fetch --locked --quiet)
python3 tools/fetch_fonts.py
for f in PP-OCRv5_mobile_det.onnx PP-OCRv5_server_rec.onnx PP-OCRv5_server_rec.dict.txt; do
  [ -f "models/$f" ] || { echo "missing models/$f: run tools/convert_models/convert.py first" >&2; exit 1; }
done

echo "== locked Windows wheels"
uv export --project core --no-dev --no-emit-project --frozen --format requirements-txt --quiet -o "$WORK/req.txt"
uv run --no-project --python 3.12 --with pip python -m pip download -q -r "$WORK/req.txt" --require-hashes \
  --only-binary=:all: --platform win_amd64 --python-version 3.12 --implementation cp --abi cp312 -d "$WORK/wheels"
uv build --project core --wheel --quiet -o "$WORK/wheels"

echo "== py2bin $PY2BIN_VERSION"
WHL="$WORK/python_to_binary-$PY2BIN_VERSION-py3-none-any.whl"
if ! echo "$PY2BIN_SHA  $WHL" | shasum -a 256 -c - >/dev/null 2>&1; then
  URL="$(curl -sSf "https://pypi.org/pypi/python-to-binary/$PY2BIN_VERSION/json" | python3 -I -c \
    'import json,sys; print(next(f["url"] for f in json.load(sys.stdin)["urls"] if f["filename"].endswith(".whl")))')"
  curl -sSfL -o "$WHL" "$URL"
  echo "$PY2BIN_SHA  $WHL" | shasum -a 256 -c - >/dev/null
fi
rm -rf "$WORK/tool"; python3 -I -m zipfile -e "$WHL" "$WORK/tool"

# py2bin is a third-party build tool: it may read the interpreter and this build
# folder, nothing else of the home directory, and writes only the build folder.
HOSTPY="$(uv python find --managed-python 3.12)"
PYHOME="$(python3 -I -c 'import os,sys; print(os.path.dirname(os.path.dirname(os.path.realpath(sys.argv[1]))))' "$HOSTPY")"
SANDBOX=()
if [ "$HOST" = Darwin ]; then  # in a container, the container is the boundary
cat > "$WORK/sandbox.sb" <<SB
(version 1)
(allow default)
(deny file-read* (subpath "$HOME") (subpath "/Volumes"))
(allow file-read* (subpath "$WORK") (subpath "$PYHOME"))
(allow file-read-metadata)
(deny file-write* (subpath "/"))
(allow file-write* (subpath "$WORK") (literal "/dev/null"))
SB
  SANDBOX=(sandbox-exec -f "$WORK/sandbox.sb")
fi
cp packaging/windows_cross/entry.py "$WORK/stage/"
cp packaging/windows_cross/fetch.lock "$WORK/fetch.lock"
(cd "$WORK" && env -i PATH=/usr/bin:/bin HOME="$WORK/home" TMPDIR="$WORK/tmp" PYTHONDONTWRITEBYTECODE=1 \
  PYTHONPATH="$WORK/tool" ${SANDBOX[@]+"${SANDBOX[@]}"} "$PYHOME/bin/python3.12" -m py2bin freeze stage/entry.py \
  --source-root stage --dependency-mode none --target windows-x86_64 --auto-fetch \
  --fetch-python "$PYTHON_VERSION" --fetch-cache "$WORK/fetch" --fetch-lock "$WORK/fetch.lock" \
  --wheel-dir wheels --onedir --name reglyph-core -o frozen)

echo "== assemble the core folder"
CORE="$APP/reglyph-core"
mkdir -p "$CORE/models" "$CORE/fonts"
# the interpreter at the top, where the shell looks for reglyph-core.exe
cp -R "$WORK/frozen/runtime/." "$CORE/"
cp -R "$WORK/frozen/site-packages" "$CORE/"
rm -f "$CORE/pythonw.exe"
rm -rf "$CORE/site-packages/pymupdf/layout" "$CORE/site-packages/pymupdf/mupdf-devel"
cp packaging/windows_cross/sitecustomize.py "$CORE/"
echo "== Visual C++ runtime (from Microsoft, pinned)"
# beside reglyph-core.exe, where Windows looks first; Windows itself has none
python3 tools/fetch_vc_runtime.py "$WORK/vc_runtime" --cache "$WORK/fetch/vc_runtime"
cp "$WORK/vc_runtime/"*.dll "$CORE/"
for p in "$CORE/python312._pth" "$CORE/reglyph-core._pth"; do
  printf 'python312.zip\n.\nsite-packages\nimport site\n' > "$p"
done
cp models/PP-OCRv5_mobile_det.onnx models/PP-OCRv5_server_rec.onnx models/PP-OCRv5_server_rec.dict.txt "$CORE/models/"
cp fonts/bundled/* "$CORE/fonts/"
# compiled ahead, so the first start on Windows does not compile every module;
# unchecked: unzipping changes file times (3.12 byte code is the same across patch releases)
# -s: the byte code records paths from the app folder, not this machine's
"$PYHOME/bin/python3.12" -I -m compileall -q -f -j 0 -s "$APP" --invalidation-mode unchecked-hash "$CORE/site-packages" >/dev/null || true
"$PYHOME/bin/python3.12" -I -m compileall -q -f -s "$APP" --invalidation-mode unchecked-hash "$CORE/sitecustomize.py" >/dev/null
mkdir -p "$APP/licenses"
python3 tools/license_audit.py --quiet --target x86_64-pc-windows-msvc --notices "$APP/licenses/THIRD_PARTY_LICENSES.txt"
cp LICENSE "$APP/licenses/LICENSE"
cp "$WORK/vc_runtime/VC-RUNTIME-LICENSE.rtf" packaging/windows_cross/VC-RUNTIME-NOTICE.txt "$APP/licenses/"
cp packaging/windows_cross/README-Windows.txt "$APP/"  # what the target PC needs
cp "$CORE/LICENSE.txt" "$APP/licenses/PYTHON-LICENSE.txt"

if command -v cargo-xwin >/dev/null && rustup target list --installed | grep -q x86_64-pc-windows-msvc; then
  echo "== shell (cargo-xwin)"
  . packaging/remap_paths.sh
  (cd src-tauri && ../ui/node_modules/.bin/tauri build --runner cargo-xwin --target x86_64-pc-windows-msvc --no-bundle)
  cp "${CARGO_TARGET_DIR:-src-tauri/target}/x86_64-pc-windows-msvc/release/reglyph.exe" "$APP/"
  (cd "$OUT" && rm -f ../ReGlyph-windows-x64-portable.zip && zip -qr ../ReGlyph-windows-x64-portable.zip ReGlyph)
  python3 tools/check_local_paths.py "$OUT/../ReGlyph-windows-x64-portable.zip"  # a zip needs no PyInstaller reader
  echo "portable app: $APP  (and release/ReGlyph-windows-x64-portable.zip)"
else
  echo "cargo-xwin or the Windows Rust target is missing: built the core only, no reglyph.exe" >&2
  echo "core: $CORE"
fi
