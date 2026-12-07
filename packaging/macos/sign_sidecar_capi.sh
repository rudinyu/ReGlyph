#!/usr/bin/env bash
# Sign the compile-capi core folder (packaging/build_sidecar_capi.sh): every Mach-O file inside
# Core.app, innermost first, then Core.app itself, so its resource seal matches what is in it.
# macOS notarization rejects bundles with any unsigned binary.
#
#   packaging/macos/sign_sidecar_capi.sh DIR
#
# REGLYPH_CODESIGN_IDENTITY unset -> ad-hoc signature ("-"), enough to run locally.
set -euo pipefail
DIR="$1"
APP="$DIR/Core.app"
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
done < <(find "$APP" -type f -not -path "$APP/Contents/MacOS/reglyph-core" -print0)
# the framework as a bundle, then the app with the executable that carries the entitlements and
# the seal over the rest
for fw in "$APP"/Contents/Frameworks/*.framework; do
  [ -d "$fw" ] && codesign "${opts[@]}" --sign "$ID" "$fw"
done
codesign "${opts[@]}" --entitlements "$ENT" --sign "$ID" "$APP"
codesign --verify --deep --strict "$APP"
echo "signed $((n + 1)) binaries with identity: $ID"
