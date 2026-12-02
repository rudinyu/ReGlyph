#!/usr/bin/env bash
# Build everything a release needs for this platform into release/vX.Y.Z/
# (architecture plan section 15, "release tag" pipeline). Run it on each
# platform (macOS arm64, macOS x86_64, Windows x64 in Git Bash), then publish
# the folder's files together as one GitHub release. Nothing is uploaded here.
#
#   packaging/release.sh [--allow-dirty]
#
# Produces, as applicable:
#   ReGlyph-X.Y.Z-macos-arm64.dmg            signed + notarized when credentials are set
#   ReGlyph-X.Y.Z-windows-x64-setup.exe/.msi Authenticode-signed when configured in Tauri
#   ReGlyph_*.app.tar.gz / setup.exe + .sig   update packages (only with an updater key)
#   latest.json                               update manifest (merged across platforms)
#   ReGlyph-X.Y.Z.cdx.json                    SBOM (CycloneDX), from tools/license_audit.py
#   ReGlyph-X.Y.Z-source.tar.gz               the exact source (AGPL), from git
#   LICENSE, THIRD_PARTY_NOTICES.md, THIRD_PARTY_LICENSES.txt (full texts), SHA256SUMS
#
# Updates: when packaging/updater.pub exists, the build embeds that public key and
# the GitHub endpoint, and TAURI_SIGNING_PRIVATE_KEY (+ _PASSWORD) must be set to
# sign the update packages (docs/packaging.md, "Updates").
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
  MINGW*|MSYS*|CYGWIN*) OS=windows; PLATFORM_OS=windows ;;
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
  if [ -z "${TAURI_SIGNING_PRIVATE_KEY:-}" ]; then
    echo "release: packaging/updater.pub exists, so TAURI_SIGNING_PRIVATE_KEY must be set to sign updates" >&2
    exit 1
  fi
  UPDATER=1
  python3 - "$OUT/updater.conf.json" "$REPO" <<'PY'
import json, sys
from pathlib import Path
out, repo = sys.argv[1], sys.argv[2]
cfg = {"bundle": {"createUpdaterArtifacts": True},
       "plugins": {"updater": {
           "pubkey": Path("packaging/updater.pub").read_text().strip(),
           "endpoints": [f"https://github.com/{repo}/releases/latest/download/latest.json"],
           "requireSignedVersion": True}}}
Path(out).write_text(json.dumps(cfg, indent=1))
PY
  export REGLYPH_TAURI_EXTRA_CONFIG="$ROOT/$OUT/updater.conf.json"
fi

echo "== build"
packaging/build_app.sh

BUNDLE=src-tauri/target/release/bundle
if [ "$OS" = macos ]; then
  DMG="$OUT/ReGlyph-$VERSION-macos-$ARCH.dmg"
  packaging/macos/make_dmg.sh "$BUNDLE/macos/ReGlyph.app" "$DMG"
  packaging/macos/notarize.sh "$DMG"
  if [ $UPDATER = 1 ]; then
    PKG="$OUT/ReGlyph-$VERSION-macos-$ARCH.app.tar.gz"
    cp "$BUNDLE/macos/ReGlyph.app.tar.gz" "$PKG"
    cp "$BUNDLE/macos/ReGlyph.app.tar.gz.sig" "$PKG.sig"
  fi
elif [ "$OS" = windows ]; then
  cp "$BUNDLE"/nsis/*-setup.exe "$OUT/ReGlyph-$VERSION-windows-$ARCH-setup.exe"
  cp "$BUNDLE"/msi/*.msi "$OUT/ReGlyph-$VERSION-windows-$ARCH.msi"
  if [ $UPDATER = 1 ]; then
    PKG="$OUT/ReGlyph-$VERSION-windows-$ARCH-setup.exe"
    cp "$BUNDLE"/nsis/*-setup.exe.sig "$PKG.sig"
  fi
fi
if [ $UPDATER = 1 ] && [ -n "${PKG:-}" ]; then
  python3 tools/updater_manifest.py "$OUT/latest.json" --version "$VERSION" \
    --platform "$PLATFORM_OS-$PLATFORM_ARCH" --artifact "$PKG" --sig "$PKG.sig" --repo "$REPO"
fi
rm -f "$OUT/updater.conf.json"

echo "== source and notices"
git archive --format=tar.gz --prefix="ReGlyph-$VERSION/" -o "$OUT/ReGlyph-$VERSION-source.tar.gz" HEAD
cp LICENSE THIRD_PARTY_NOTICES.md packaging/dist/licenses/THIRD_PARTY_LICENSES.txt "$OUT/"
(cd "$OUT" && find . -maxdepth 1 -type f ! -name SHA256SUMS -print0 | sort -z | xargs -0 shasum -a 256 > SHA256SUMS)

echo
echo "release files in $OUT:"
ls -lh "$OUT"
echo
echo "publish (after building every platform into the same folder):"
echo "  gh release create v$VERSION $OUT/* --draft --title \"ReGlyph $VERSION\""
