# py2bin, shared by the macOS and Windows core builds (ADR 0005, 0006, 0007). Source it, then:
#
#   py2bin_prepare WORK      fetch the pinned PyPI wheel, check its hash, unpack it into WORK/tool
#   py2bin_prepare_git WORK  the same from the pinned commit of its repository (compile-capi, ADR 0007)
#   py2bin_run WORK ARGS...  run "python -m py2bin ARGS" inside WORK
#
# py2bin is a third-party build tool: it may read the interpreter that runs it and
# WORK, nothing else of the home directory, and writes only WORK (sandbox-exec on
# macOS; in the build container the container is the boundary).

PY2BIN_VERSION=0.9.13
PY2BIN_SHA=551ac38556d67bc9f1932f46661ee6bbef84e1047f8cb2c4fb8545b09f966c39

# The repository's commit that compile-capi needs (the PyPI wheel above predates its fixes; the
# version number is still 0.9.13). Pinned by commit and by a hash of every file, so a rewritten
# branch or a moved tag changes nothing.
PY2BIN_GIT_URL=https://github.com/yu314-coder/python_to_binary
PY2BIN_GIT_COMMIT=08fff046a9930c952d50462a0a56b78238884dff
PY2BIN_GIT_TREE_SHA=25019581c8e9399a5daee09da4b0c8880d28ae917bcd0202008dd304ae975a5b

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
  _py2bin_python_and_sandbox "$work"
}

_py2bin_python_and_sandbox() {
  local work="$1"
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

py2bin_prepare_git() {
  local work="$1" src="$1/py2bin-src"
  mkdir -p "$work"/{home,tmp}
  echo "== py2bin $PY2BIN_GIT_COMMIT"
  rm -rf "$src" "$work/tool"; mkdir -p "$src"
  git -C "$src" init -q
  git -C "$src" fetch -q --depth 1 "$PY2BIN_GIT_URL" "$PY2BIN_GIT_COMMIT"
  git -C "$src" checkout -q FETCH_HEAD
  [ "$(git -C "$src" rev-parse HEAD)" = "$PY2BIN_GIT_COMMIT" ] || { echo "py2bin: wrong commit" >&2; return 1; }
  python3 -I - "$src" "$PY2BIN_GIT_TREE_SHA" <<'PY' || { echo "py2bin: the files differ from the pinned hash" >&2; return 1; }
import hashlib, subprocess, sys
src, want = sys.argv[1], sys.argv[2]
files = subprocess.run(["git", "-C", src, "ls-files", "-z"], capture_output=True, check=True).stdout.split(b"\0")
h = hashlib.sha256()
for name in sorted(x for x in files if x):
    with open(f"{src}/{name.decode()}", "rb") as fh:
        h.update(name + b"\0" + hashlib.sha256(fh.read()).digest())
sys.exit(0 if h.hexdigest() == want else 1)
PY
  mkdir -p "$work/tool"; cp -R "$src/src/py2bin" "$work/tool/py2bin"
  _py2bin_python_and_sandbox "$work"
}

py2bin_run() {
  local work="$1"; shift
  (cd "$work" && env -i PATH=/usr/bin:/bin HOME="$work/home" TMPDIR="$work/tmp" PYTHONDONTWRITEBYTECODE=1 \
    PYTHONPATH="$work/tool" ${PY2BIN_SANDBOX[@]+"${PY2BIN_SANDBOX[@]}"} "$PY2BIN_PYHOME/bin/python3.12" -m py2bin "$@")
}
