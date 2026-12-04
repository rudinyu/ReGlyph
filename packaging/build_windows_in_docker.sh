#!/usr/bin/env bash
# Build the portable Windows x64 zip inside a container (ADR 0005). The project is
# mounted read-only; only release/docker/ is written. Needs a running Docker
# engine and the converted OCR models in models/.
#
#   packaging/build_windows_in_docker.sh --accept-microsoft-license
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd -P)"
if [ "${1:-}" != "--accept-microsoft-license" ]; then
  echo "The build downloads Microsoft's Windows SDK and C runtime (cargo-xwin), which is subject to" >&2
  echo "Microsoft's license terms. Run again with --accept-microsoft-license to agree." >&2
  exit 2
fi
command -v docker >/dev/null || { echo "docker is not installed" >&2; exit 1; }
mkdir -p "$ROOT/release/docker"
docker build -t reglyph-windows-cross -f "$ROOT/packaging/docker/windows.Dockerfile" "$ROOT/packaging/docker"
docker run --rm --security-opt no-new-privileges \
  -v "$ROOT:/src:ro" -v "$ROOT/release/docker:/out" -v reglyph-windows-cache:/cache -v reglyph-windows-cargo:/usr/local/cargo/registry \
  reglyph-windows-cross
ls -lh "$ROOT/release/docker/"
