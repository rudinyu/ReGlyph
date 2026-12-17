#!/usr/bin/env bash
# Build the ReGlyph desktop app with the packaged core sidecar.
#
#   packaging/build_app.sh          sidecar + .app (macOS)
#
# Windows is not built here: packaging/build_windows_on_mac.sh (ADR 0005).
#
# The .app is built without Tauri's DMG step, which drives Finder with AppleScript
# and opens windows; packaging/macos/make_dmg.sh makes the DMG with hdiutil instead
# (packaging/release.sh does both).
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
. packaging/remap_paths.sh

packaging/build_sidecar.sh
PY=python3
# License texts of everything shipped travel inside the app (MIT/BSD/Apache require it).
"$PY" tools/license_audit.py --quiet --notices packaging/dist/licenses/THIRD_PARTY_LICENSES.txt
cp LICENSE packaging/dist/licenses/LICENSE
EXTRA=()
# packaging/release.sh adds the updater key and endpoint through this file.
if [ -n "${REGLYPH_TAURI_EXTRA_CONFIG:-}" ]; then EXTRA=(--config "$REGLYPH_TAURI_EXTRA_CONFIG"); fi
(cd src-tauri && ../ui/node_modules/.bin/tauri build --config tauri.release.conf.json ${EXTRA[@]+"${EXTRA[@]}"})

if [ "$(uname -s)" = Darwin ]; then
  APP="src-tauri/target/release/bundle/macos/ReGlyph.app"
  if [ "${REGLYPH_SIDECAR:-freeze}" = capi ]; then
    # Tauri copies resources without their symbolic links, which turns the CPython framework in
    # Core.app into a different, broken one (Apple rejects it). Put the folder back as it was built,
    # then seal the app again; the code inside keeps the signatures it was given.
    rsync -a --delete packaging/dist/reglyph-core/ "$APP/Contents/Resources/reglyph-core/"
    codesign --force --options runtime --timestamp --sign "${APPLE_SIGNING_IDENTITY:--}" "$APP"
  fi
  uv run --project core --locked python tools/build_plugin.py formula packaging/dist/plugins
  python3 packaging/smoke_sidecar.py "$APP/Contents/Resources/reglyph-core" packaging/dist/plugins/ReGlyph-formula-*.rgplugin
  if [ -z "${APPLE_SIGNING_IDENTITY:-}" ]; then
    # No Developer ID: seal the bundle with an ad-hoc signature so it runs locally.
    # (Notarization needs a real identity; see docs/packaging.md.)
    codesign --force --sign - "$APP"
  fi
  codesign --verify --deep --strict "$APP"
  python3 tools/check_local_paths.py "$APP"
  echo "app signature ok (${APPLE_SIGNING_IDENTITY:-ad-hoc})"
  echo "app: $APP ($(du -sh "$APP" | cut -f1))"
fi
