#!/usr/bin/env bash
# Build the ReGlyph core sidecar with PyInstaller (onedir) into packaging/dist/reglyph-core/.
#
#   packaging/build_sidecar.sh            build, then smoke-test it over JSON-RPC
#
# Signing (macOS): set REGLYPH_CODESIGN_IDENTITY to a "Developer ID Application: ..."
# identity to sign every binary with the hardened runtime; without it the files are
# ad-hoc signed, which runs locally but cannot be notarized.
set -euo pipefail
case "$(uname -s)" in
  MINGW*|MSYS*|CYGWIN*) echo "Windows is built as a portable folder: packaging/build_windows_on_mac.sh (ADR 0005)" >&2; exit 1 ;;
esac
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
renice -n 10 -p $$ >/dev/null 2>&1 || true

PY=python3
"$PY" tools/fetch_fonts.py  # bundled open fonts, checksum-verified
rm -rf packaging/build packaging/dist/reglyph-core
uv run --project core --group packaging --locked pyinstaller packaging/reglyph-core.spec \
  --noconfirm --clean --log-level WARN \
  --distpath packaging/dist --workpath packaging/build

OUT=packaging/dist/reglyph-core
if [ "$(uname -s)" = Darwin ]; then
  packaging/macos/sign_sidecar.sh "$OUT"
fi

echo "size: $(du -sh "$OUT" | cut -f1)  ($OUT)"
"$PY" packaging/smoke_sidecar.py "$OUT"
