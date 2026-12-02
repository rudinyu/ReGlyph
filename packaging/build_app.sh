#!/usr/bin/env bash
# Build the ReGlyph desktop app with the packaged core sidecar.
#
#   packaging/build_app.sh          sidecar + .app (macOS) / NSIS+MSI (Windows)
#
# The .app is built without a DMG by default: DMG creation drives Finder with
# AppleScript and opens windows. Run `pnpm tauri build --bundles dmg ...` yourself
# when you want one.
#
# Signing and notarization use Tauri's standard variables when present:
#   APPLE_SIGNING_IDENTITY, APPLE_ID, APPLE_PASSWORD, APPLE_TEAM_ID (macOS)
# and REGLYPH_CODESIGN_IDENTITY for the sidecar binaries (packaging/macos/sign_sidecar.sh).
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
export PATH="/opt/homebrew/opt/rustup/bin:$PATH"
renice -n 10 -p $$ >/dev/null 2>&1 || true
: "${REGLYPH_CODESIGN_IDENTITY:=${APPLE_SIGNING_IDENTITY:-}}"
export REGLYPH_CODESIGN_IDENTITY

packaging/build_sidecar.sh
(cd src-tauri && ../ui/node_modules/.bin/tauri build --config tauri.release.conf.json)

if [ "$(uname -s)" = Darwin ]; then
  APP="src-tauri/target/release/bundle/macos/ReGlyph.app"
  python3 packaging/smoke_sidecar.py "$APP/Contents/Resources/reglyph-core"
  if [ -z "${APPLE_SIGNING_IDENTITY:-}" ]; then
    # No Developer ID: seal the bundle with an ad-hoc signature so it runs locally.
    # (Notarization needs a real identity; see docs/packaging.md.)
    codesign --force --sign - "$APP"
  fi
  codesign --verify --deep --strict "$APP"
  echo "app signature ok (${APPLE_SIGNING_IDENTITY:-ad-hoc})"
  echo "app: $APP ($(du -sh "$APP" | cut -f1))"
fi
