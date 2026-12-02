#!/usr/bin/env bash
# Notarize and staple a signed DMG (or app zip) with Apple's notary service.
#
#   packaging/macos/notarize.sh FILE
#
# Credentials, either:
#   REGLYPH_NOTARY_PROFILE   a keychain profile made once with
#                            `xcrun notarytool store-credentials` (recommended), or
#   APPLE_ID, APPLE_PASSWORD (app-specific password), APPLE_TEAM_ID
# Nothing is done without them (local builds stay ad-hoc signed).
set -euo pipefail
FILE="$1"
if [ -n "${REGLYPH_NOTARY_PROFILE:-}" ]; then
  auth=(--keychain-profile "$REGLYPH_NOTARY_PROFILE")
elif [ -n "${APPLE_ID:-}" ] && [ -n "${APPLE_PASSWORD:-}" ] && [ -n "${APPLE_TEAM_ID:-}" ]; then
  auth=(--apple-id "$APPLE_ID" --password "$APPLE_PASSWORD" --team-id "$APPLE_TEAM_ID")
else
  echo "notarize: no credentials; skipped (see docs/packaging.md)"
  exit 0
fi
xcrun notarytool submit "$FILE" "${auth[@]}" --wait
xcrun stapler staple "$FILE"
xcrun stapler validate "$FILE"
spctl --assess --type open --context context:primary-signature -v "$FILE" || true
