#!/usr/bin/env bash
# Sign every Mach-O file in the sidecar folder (innermost first), then the executable.
# macOS notarization rejects bundles with any unsigned binary (architecture plan section 15).
#
#   packaging/macos/sign_sidecar.sh DIR
#
# REGLYPH_CODESIGN_IDENTITY unset -> ad-hoc signature ("-"), enough to run locally.
set -euo pipefail
DIR="$1"
ID="${REGLYPH_CODESIGN_IDENTITY:--}"
ENT="$(cd "$(dirname "$0")" && pwd)/entitlements.plist"
opts=(--force --timestamp --options runtime)
[ "$ID" = "-" ] && opts=(--force)

n=0
while IFS= read -r -d '' f; do
  if file -b "$f" | grep -q 'Mach-O'; then
    codesign "${opts[@]}" --sign "$ID" "$f"
    n=$((n + 1))
  fi
done < <(find "$DIR" -type f ! -name reglyph-core -print0)
codesign "${opts[@]}" --entitlements "$ENT" --sign "$ID" "$DIR/reglyph-core"
codesign --verify --strict "$DIR/reglyph-core"
echo "signed $((n + 1)) binaries with identity: $ID"
