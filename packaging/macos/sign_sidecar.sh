#!/usr/bin/env bash
# Sign every Mach-O file in the sidecar folder, the interpreter last, with the
# hardened-runtime entitlements the embedded Python needs. macOS notarization rejects
# bundles with any unsigned binary (architecture plan section 15). The launcher
# script (reglyph-core) is sealed by the app's own signature.
#
#   packaging/macos/sign_sidecar.sh DIR
#
# REGLYPH_CODESIGN_IDENTITY unset -> ad-hoc signature ("-"), enough to run locally.
set -euo pipefail
DIR="$1"
ID="${REGLYPH_CODESIGN_IDENTITY:--}"
ENT="$(cd "$(dirname "$0")" && pwd)/entitlements.plist"
PY="$DIR/runtime/bin/python3"
opts=(--force --timestamp --options runtime)
[ "$ID" = "-" ] && opts=(--force)

n=0
while IFS= read -r -d '' f; do
  if [ "$f" != "$PY" ] && file -b "$f" | grep -q 'Mach-O'; then
    codesign "${opts[@]}" --sign "$ID" "$f"
    n=$((n + 1))
  fi
done < <(find "$DIR" -type f -print0)
codesign "${opts[@]}" --entitlements "$ENT" --sign "$ID" "$PY"
codesign --verify --strict "$PY"
echo "signed $((n + 1)) binaries with identity: $ID"
