# py2bin, shared by the macOS and Windows core builds (ADR 0005). Source it, then:
#
#   py2bin_prepare WORK     fetch the pinned wheel, check its hash, unpack it into WORK/tool
#   py2bin_run WORK ARGS... run "python -m py2bin ARGS" inside WORK
#
# py2bin is a third-party build tool: it may read the interpreter that runs it and
# WORK, nothing else of the home directory, and writes only WORK (sandbox-exec on
# macOS; in the build container the container is the boundary).

PY2BIN_VERSION=0.9.13
PY2BIN_SHA=551ac38556d67bc9f1932f46661ee6bbef84e1047f8cb2c4fb8545b09f966c39

py2bin_prepare() {
  local work="$1" whl url
  mkdir -p "$work"/{tool,home,tmp}
  echo "== py2bin $PY2BIN_VERSION"
  whl="$work/python_to_binary-$PY2BIN_VERSION-py3-none-any.whl"
  if ! echo "$PY2BIN_SHA  $whl" | shasum -a 256 -c - >/dev/null 2>&1; then
    url="$(curl -sSf "https://pypi.org/pypi/python-to-binary/$PY2BIN_VERSION/json" | python3 -I -c \
      'import json,sys; print(next(f["url"] for f in json.load(sys.stdin)["urls"] if f["filename"].endswith(".whl")))')"
    curl -sSfL -o "$whl" "$url"
    echo "$PY2BIN_SHA  $whl" | shasum -a 256 -c - >/dev/null
  fi
  rm -rf "$work/tool"; python3 -I -m zipfile -e "$whl" "$work/tool"
  # the uv-managed CPython 3.12 runs py2bin; a macOS build also carries it as the core's runtime
  uv python install --quiet 3.12
  PY2BIN_PYTHON="$(uv python find --managed-python 3.12)"
  PY2BIN_PYHOME="$(python3 -I -c 'import os,sys; print(os.path.dirname(os.path.dirname(os.path.realpath(sys.argv[1]))))' "$PY2BIN_PYTHON")"
  PY2BIN_SANDBOX=()
  if [ "$(uname -s)" = Darwin ]; then
    cat > "$work/sandbox.sb" <<SB
(version 1)
(allow default)
(deny file-read* (subpath "$HOME") (subpath "/Volumes"))
(allow file-read* (subpath "$work") (subpath "$PY2BIN_PYHOME"))
(allow file-read-metadata)
(deny file-write* (subpath "/"))
(allow file-write* (subpath "$work") (literal "/dev/null"))
SB
    PY2BIN_SANDBOX=(sandbox-exec -f "$work/sandbox.sb")
  fi
}

py2bin_run() {
  local work="$1"; shift
  (cd "$work" && env -i PATH=/usr/bin:/bin HOME="$work/home" TMPDIR="$work/tmp" PYTHONDONTWRITEBYTECODE=1 \
    PYTHONPATH="$work/tool" ${PY2BIN_SANDBOX[@]+"${PY2BIN_SANDBOX[@]}"} "$PY2BIN_PYHOME/bin/python3.12" -m py2bin "$@")
}
