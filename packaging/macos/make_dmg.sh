#!/usr/bin/env bash
# Make a DMG for ReGlyph.app with hdiutil only: no Finder scripting, no windows
# opened (Tauri's own DMG step drives Finder with AppleScript).
#
#   packaging/macos/make_dmg.sh APP OUT.dmg [VOLUME NAME]
#
# The image holds the app and a link to /Applications. With APPLE_SIGNING_IDENTITY
# set the DMG is signed too (notarize it afterwards: packaging/macos/notarize.sh).
set -euo pipefail
APP="$1"
OUT="$2"
VOLUME="${3:-$(basename "$APP" .app)}"
STAGE="$(mktemp -d)"
trap 'rm -rf "$STAGE"' EXIT
ditto "$APP" "$STAGE/$(basename "$APP")"
ln -s /Applications "$STAGE/Applications"
rm -f "$OUT"
hdiutil create -quiet -volname "$VOLUME" -srcfolder "$STAGE" -fs HFS+ -format ULMO -ov "$OUT"
if [ -n "${APPLE_SIGNING_IDENTITY:-}" ]; then
  codesign --force --timestamp --sign "$APPLE_SIGNING_IDENTITY" "$OUT"
fi
hdiutil verify -quiet "$OUT"
echo "dmg: $OUT ($(du -h "$OUT" | cut -f1))"
