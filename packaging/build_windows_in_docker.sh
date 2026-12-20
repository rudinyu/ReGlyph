#!/usr/bin/env bash
# Build the portable Windows x64 zip inside a container (ADR 0005). The project is
# mounted read-only; only release/docker/ is written. Needs Apple's `container`
# (macOS) or a running Docker engine, and the converted OCR models in models/.
#
#   packaging/build_windows_in_docker.sh --accept-microsoft-license
#
# REGLYPH_CONTAINER_ENGINE=container|docker picks one (default: container when
# installed). REGLYPH_BUILD_CPUS (8) and REGLYPH_BUILD_MEMORY (16G) size the VM.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd -P)"
if [ "${1:-}" != "--accept-microsoft-license" ]; then
  echo "The build downloads Microsoft's Windows SDK and C runtime (cargo-xwin), which is subject to" >&2
  echo "Microsoft's license terms. Run again with --accept-microsoft-license to agree." >&2
  exit 2
fi
ENGINE="${REGLYPH_CONTAINER_ENGINE:-}"
if [ -z "$ENGINE" ]; then
  if command -v container >/dev/null; then ENGINE=container; else ENGINE=docker; fi
fi
case "$ENGINE" in container|docker) ;; *) echo "unknown engine: $ENGINE" >&2; exit 2 ;; esac
command -v "$ENGINE" >/dev/null || { echo "$ENGINE is not installed" >&2; exit 1; }
CPUS="${REGLYPH_BUILD_CPUS:-8}"
MEMORY="${REGLYPH_BUILD_MEMORY:-16G}"
IMAGE=reglyph-windows-cross
mkdir -p "$ROOT/release/docker"

if [ "$ENGINE" = container ]; then
  container system status >/dev/null 2>&1 || { echo "start it first: container system start" >&2; exit 1; }
  for v in reglyph-windows-cache reglyph-windows-cargo; do
    container volume inspect "$v" >/dev/null 2>&1 || container volume create "$v" >/dev/null
  done
  container build -c "$CPUS" -m "$MEMORY" -t "$IMAGE" -f "$ROOT/packaging/docker/windows.Dockerfile" "$ROOT/packaging/docker"
  LIMITS=(--cap-drop ALL)
else
  docker build -t "$IMAGE" -f "$ROOT/packaging/docker/windows.Dockerfile" "$ROOT/packaging/docker"
  LIMITS=(--security-opt no-new-privileges)
fi
"$ENGINE" run --rm "${LIMITS[@]}" --cpus "$CPUS" --memory "$MEMORY" \
  --mount "type=bind,source=$ROOT,target=/src,readonly" \
  -v "$ROOT/release/docker:/out" \
  -v reglyph-windows-cache:/cache -v reglyph-windows-cargo:/usr/local/cargo/registry \
  "$IMAGE"
python3 "$ROOT/tools/check_local_paths.py" "$ROOT/release/docker/ReGlyph-windows-x64-portable.zip" \
  "$ROOT/release/docker/ReGlyph-Glyph-Library-windows-x64-portable.zip"
ls -lh "$ROOT/release/docker/"
