#!/usr/bin/env bash
# Build everything a release needs for this platform into release/vX.Y.Z/
# (architecture plan section 15, "release tag" pipeline). Run it on each
# macOS platform (arm64, x86_64), then publish
# the folder's files together as one GitHub release. Nothing is uploaded here.
#
#   packaging/release.sh [--allow-dirty]
#
# Produces, as applicable:
#   ReGlyph-X.Y.Z-macos-arm64.dmg            signed + notarized when credentials are set
#   ReGlyph-Glyph-Library-X.Y.Z-macos-arm64.dmg  the glyph library tool, a self-contained app (ADR 0019)
#   ReGlyph_*.app.tar.gz + .sig              update packages (only with an updater key)
#   latest.json                              update manifest (merged across platforms)
#
# Windows is not released from here: its portable folder is built by
# packaging/build_windows_in_docker.sh (ADR 0005) and has no updater.
#   ReGlyph-formula-A.B.C.rgplugin            the formula plugin, with a version of its own
#   ReGlyph-layout-A.B.C.rgplugin             the layout model for Windows (built in on macOS; ADR 0015)
#   ReGlyph-X.Y.Z.cdx.json                    SBOM (CycloneDX), from tools/license_audit.py
#   ReGlyph-X.Y.Z-source.tar.gz               the exact source (AGPL), from git
#   LICENSE, THIRD_PARTY_NOTICES.md, THIRD_PARTY_LICENSES.txt (full texts), SHA256SUMS
#
# Updates: when packaging/updater.pub exists, the build embeds that public key and
# the GitHub endpoint, and TAURI_SIGNING_PRIVATE_KEY_PATH (or TAURI_SIGNING_PRIVATE_KEY,
# + _PASSWORD) must be set: packaging/sign_update.sh packs and signs the finished app
# (docs/packaging.md, "Updates"). The key is only read after the build, never by it.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
export PATH="/opt/homebrew/opt/rustup/bin:$PATH"
REPO="rudinyu/ReGlyph"

if [ "${1:-}" != "--allow-dirty" ] && [ -n "$(git status --porcelain)" ]; then
  echo "release: the working tree has changes; commit them first (the source archive comes from git)" >&2
  exit 1
fi
VERSION="$(python3 tools/version.py)"
OUT="release/v$VERSION"
mkdir -p "$OUT"
case "$(uname -s)" in
  Darwin) OS=macos; PLATFORM_OS=darwin ;;
  MINGW*|MSYS*|CYGWIN*) echo "release: build Windows with packaging/build_windows_on_mac.sh (ADR 0005)" >&2; exit 1 ;;
  *) OS=linux; PLATFORM_OS=linux ;;
esac
case "$(uname -m)" in
  arm64|aarch64) ARCH=arm64; PLATFORM_ARCH=aarch64 ;;
  *) ARCH=x64; PLATFORM_ARCH=x86_64 ;;
esac

echo "== licenses and SBOM"
python3 tools/license_audit.py --sbom "$OUT/ReGlyph-$VERSION.cdx.json"

UPDATER=0
if [ -f packaging/updater.pub ]; then
  if [ -z "${TAURI_SIGNING_PRIVATE_KEY_PATH:-}" ] && [ -z "${TAURI_SIGNING_PRIVATE_KEY:-}" ]; then
    echo "release: packaging/updater.pub exists, so TAURI_SIGNING_PRIVATE_KEY_PATH (or" \
      "TAURI_SIGNING_PRIVATE_KEY) must be set to sign updates" >&2
    exit 1
  fi
  UPDATER=1
  python3 - "$OUT/updater.conf.json" "$REPO" <<'PY'
import json, sys
from pathlib import Path
out, repo = sys.argv[1], sys.argv[2]
# no createUpdaterArtifacts: Tauri would pack the app before build_app.sh seals it again.
# The endpoint is a fixed release named "updater" that holds only latest.json: releases are
# published as prereleases, and GitHub's releases/latest skips those (it answers 404).
# Every installed build keeps this address, so it must not change.
cfg = {"plugins": {"updater": {
           "pubkey": Path("packaging/updater.pub").read_text().strip(),
           "endpoints": [f"https://github.com/{repo}/releases/download/updater/latest.json"],
           "requireSignedVersion": True}}}
Path(out).write_text(json.dumps(cfg, indent=1))
PY
  export REGLYPH_TAURI_EXTRA_CONFIG="$ROOT/$OUT/updater.conf.json"
fi

echo "== build"
# the build itself never sees the signing key (pnpm, cargo and the core build run here)
env -u TAURI_SIGNING_PRIVATE_KEY -u TAURI_SIGNING_PRIVATE_KEY_PATH -u TAURI_SIGNING_PRIVATE_KEY_PASSWORD \
  packaging/build_app.sh

BUNDLE=src-tauri/target/release/bundle
if [ "$OS" = macos ]; then
  DMG="$OUT/ReGlyph-$VERSION-macos-$ARCH.dmg"
  packaging/macos/make_dmg.sh "$BUNDLE/macos/ReGlyph.app" "$DMG"
  packaging/macos/notarize.sh "$DMG"
  GDMG="$OUT/ReGlyph-Glyph-Library-$VERSION-macos-$ARCH.dmg"
  packaging/macos/make_dmg.sh "$BUNDLE/macos/ReGlyph Glyph Library.app" "$GDMG"
  packaging/macos/notarize.sh "$GDMG"
  if [ $UPDATER = 1 ]; then
    PKG="$OUT/ReGlyph-$VERSION-macos-$ARCH.app.tar.gz"
    packaging/sign_update.sh "$BUNDLE/macos/ReGlyph.app" "$PKG" "$VERSION"
  fi
fi
if [ $UPDATER = 1 ] && [ -n "${PKG:-}" ]; then
  python3 tools/updater_manifest.py "$OUT/latest.json" --version "$VERSION" \
    --platform "$PLATFORM_OS-$PLATFORM_ARCH" --artifact "$PKG" --sig "$PKG.sig" --repo "$REPO"
fi
rm -f "$OUT/updater.conf.json"

echo "== plugins (one file for every system, installed by the user: ADR 0010)"
uv run --project core --locked python tools/build_plugin.py formula "$OUT"
uv run --project core --locked python tools/build_plugin.py layout "$OUT"

echo "== source and notices"
git archive --format=tar.gz --prefix="ReGlyph-$VERSION/" -o "$OUT/ReGlyph-$VERSION-source.tar.gz" HEAD
cp LICENSE THIRD_PARTY_NOTICES.md packaging/dist/licenses/THIRD_PARTY_LICENSES.txt "$OUT/"
# nothing published may name this machine's folders (the app was checked as it was built)
python3 tools/check_local_paths.py \
  "$OUT/ReGlyph-$VERSION-source.tar.gz" "$OUT/ReGlyph-$VERSION.cdx.json" "$OUT/THIRD_PARTY_LICENSES.txt"
(cd "$OUT" && find . -maxdepth 1 -type f ! -name SHA256SUMS -print0 | sort -z | xargs -0 shasum -a 256 > SHA256SUMS)

echo
echo "release files in $OUT:"
ls -lh "$OUT"
echo
echo "publish (after building every platform into the same folder):"
echo "  gh release create v$VERSION $OUT/* --draft --title \"ReGlyph $VERSION\""
if [ $UPDATER = 1 ]; then
  echo "then, once v$VERSION is published (not a draft), offer it to installed apps:"
  echo "  gh release upload updater $OUT/latest.json --clobber"
fi
