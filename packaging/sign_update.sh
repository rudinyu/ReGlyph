#!/usr/bin/env bash
# Pack a finished app into an update package and sign it for the Tauri updater.
#
#   packaging/sign_update.sh APP PACKAGE VERSION
#
# Writes PACKAGE (.tar.gz) and PACKAGE.sig. The package holds APP exactly as it is
# on disk: run this after packaging/build_app.sh, which seals the app again after
# Tauri built it (ad-hoc, or after putting the capi core back), so Tauri's own
# update package would hold a different app than the DMG.
#
# The signature is bound to VERSION (the updater is built with requireSignedVersion);
# this fails when the signature does not carry it. The private key comes from
# TAURI_SIGNING_PRIVATE_KEY_PATH (a file) or TAURI_SIGNING_PRIVATE_KEY (its text),
# its password from TAURI_SIGNING_PRIVATE_KEY_PASSWORD.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
APP="${1:?app}"
PKG="${2:?package}"
VERSION="${3:?version}"

if [ -z "${TAURI_SIGNING_PRIVATE_KEY_PATH:-}" ] && [ -z "${TAURI_SIGNING_PRIVATE_KEY:-}" ]; then
  echo "sign_update: set TAURI_SIGNING_PRIVATE_KEY_PATH (or TAURI_SIGNING_PRIVATE_KEY) to sign updates" >&2
  exit 1
fi
[ -d "$APP" ] || { echo "sign_update: no app at $APP" >&2; exit 1; }

# no AppleDouble files or extended attributes: they would break the app's sealed signature
rm -f "$PKG" "$PKG.sig"
COPYFILE_DISABLE=1 tar --no-mac-metadata -czf "$PKG" -C "$(dirname "$APP")" "$(basename "$APP")"
"$ROOT/ui/node_modules/.bin/tauri" signer sign --app-version "$VERSION" "$PKG" >/dev/null

python3 - "$PKG.sig" "$VERSION" <<'PY'
import base64, sys
sig, version = sys.argv[1], sys.argv[2]
text = base64.b64decode(open(sig, "rb").read()).decode()
trusted = [ln[len("trusted comment: "):] for ln in text.splitlines() if ln.startswith("trusted comment: ")]
if not trusted or f"version:{version}" not in trusted[0].split("\t"):
    sys.exit(f"sign_update: {sig} is not bound to version {version}")
PY
echo "sign_update: $PKG signed for $VERSION"
