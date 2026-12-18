#!/usr/bin/env bash
# ReGlyph local checks (ADR 0001, spec: docs/ci-spec.md).
#
# Runs the pre-merge checks on this machine, offline, without opening any
# window, and reports the result to GitHub as the commit status
# "reglyph/local-check" (or "reglyph/local-check-fast" with --fast).
#
# Usage:
#   tools/check.sh                  full check (core, ui, tauri) + report
#   tools/check.sh --fast           core tests + ui typecheck only
#   tools/check.sh --no-report      do not contact GitHub
#   tools/check.sh --report-pending only send results saved for unpushed commits
#
# Exit code: 0 when every step passed, 1 otherwise. Reporting problems only warn.

set -uo pipefail

FAST=0
REPORT=1
ONLY_PENDING=0
for arg in "$@"; do
  case "$arg" in
    --fast) FAST=1 ;;
    --no-report) REPORT=0 ;;
    --report-pending) ONLY_PENDING=1 ;;
    -h|--help) sed -n '2,15p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) echo "unknown option: $arg (see --help)" >&2; exit 2 ;;
  esac
done

ROOT="$(git -C "$(dirname "$0")" rev-parse --show-toplevel)" || exit 2
cd "$ROOT" || exit 2
STATE="$(git rev-parse --git-path reglyph-check)"
STATE="$(cd "$(dirname "$STATE")" && pwd)/$(basename "$STATE")"
PENDING="$STATE/pending"
LOGS="$STATE/logs"
mkdir -p "$PENDING" "$LOGS"

CONTEXT="reglyph/local-check"
[ "$FAST" = 1 ] && CONTEXT="reglyph/local-check-fast"

# Stay out of the user's way: lower priority for this shell and every child,
# and cap build / worker parallelism at half the cores.
renice -n 10 -p $$ >/dev/null 2>&1 || true
NCPU="$(sysctl -n hw.ncpu 2>/dev/null || echo 4)"
HALF=$(( NCPU / 2 > 0 ? NCPU / 2 : 1 ))
export CARGO_BUILD_JOBS="$HALF" REGLYPH_WORKERS=2
export PATH="/opt/homebrew/opt/rustup/bin:$PATH"
FONT_DIR="${REGLYPH_TEST_FONT_DIR:-$HOME/Library/Fonts}"

# ---------------------------------------------------------------- reporting

REPO_SLUG=""
repo_slug() {
  [ -n "$REPO_SLUG" ] && return 0
  local url
  url="$(git remote get-url origin 2>/dev/null)" || return 1
  REPO_SLUG="$(printf '%s' "$url" | sed -E 's#^(git@[^:]+:|https?://[^/]+/|ssh://git@[^/]+/)##; s#\.git$##')"
  [ -n "$REPO_SLUG" ]
}

# post_status SHA STATE CONTEXT DESCRIPTION -> 0 when GitHub accepted it
post_status() {
  [ "$REPORT" = 1 ] || return 0
  command -v gh >/dev/null 2>&1 || { echo "warning: gh not installed; status not reported" >&2; return 1; }
  repo_slug || { echo "warning: no origin remote; status not reported" >&2; return 1; }
  gh api -X POST "repos/$REPO_SLUG/statuses/$1" \
    -f state="$2" -f context="$3" -f description="${4:0:140}" >/dev/null 2>&1
}

save_pending() {  # SHA STATE CONTEXT DESCRIPTION
  printf '%s\n%s\n%s\n%s\n' "$1" "$2" "$3" "$4" > "$PENDING/$1.$(echo "$3" | tr '/' '_')"
}

send_pending() {
  [ "$REPORT" = 1 ] || return 0
  local f sha state ctx desc
  for f in "$PENDING"/*; do
    [ -f "$f" ] || continue
    { read -r sha; read -r state; read -r ctx; read -r desc; } < "$f"
    if post_status "$sha" "$state" "$ctx" "$desc"; then
      echo "reported saved result for ${sha:0:7}: $ctx $state"
      rm -f "$f"
    else
      echo "still pending: ${sha:0:7} $ctx (push the commit, then run tools/check.sh --report-pending)"
    fi
  done
}

send_pending
[ "$ONLY_PENDING" = 1 ] && exit 0

SHA="$(git rev-parse HEAD)"
DIRTY="$(git status --porcelain)"
if [ -n "$DIRTY" ]; then
  echo "note: working tree has uncommitted or untracked files; the result will not be reported."
  REPORT_THIS=0
else
  REPORT_THIS=$REPORT
fi

report() {  # STATE DESCRIPTION
  [ "$REPORT_THIS" = 1 ] || return 0
  if post_status "$SHA" "$1" "$CONTEXT" "$2"; then
    echo "reported $CONTEXT=$1 on ${SHA:0:7}"
  elif [ "$1" != pending ]; then
    save_pending "$SHA" "$1" "$CONTEXT" "$2"
    echo "warning: could not report to GitHub (commit not pushed, offline or gh not signed in);"
    echo "         saved; run tools/check.sh --report-pending after pushing."
  fi
}

on_interrupt() {
  echo; echo "interrupted"
  report error "interrupted"
  exit 130
}
trap on_interrupt INT TERM

# ---------------------------------------------------------------- steps

START=$(date +%s)
SUMMARY=()
FIRST_FAIL=""
SHORT=""

# run_step NAME SHORT_OK -- command...   (command output goes to a log file)
run_step() {
  local name="$1" ok_text="$2"; shift 3
  local log="$LOGS/$name.log" t0=$(date +%s) rc
  printf '%-10s ... ' "$name"
  "$@" > "$log" 2>&1
  rc=$?
  local dt=$(( $(date +%s) - t0 ))
  if [ $rc -eq 0 ]; then
    echo "ok (${dt}s)"
    SUMMARY+=("$name ok ${dt}s")
    SHORT="$SHORT${SHORT:+ · }$name ${ok_text:-ok}"
  else
    echo "FAILED (${dt}s) — log: $log"
    tail -n 25 "$log" | sed 's/^/    /'
    SUMMARY+=("$name FAILED ${dt}s")
    [ -z "$FIRST_FAIL" ] && FIRST_FAIL="$name"
  fi
  return $rc
}

need_tool() { command -v "$1" >/dev/null 2>&1 || { echo "missing tool: $1 — $2"; return 1; }; }

preflight() {
  local bad=0 f
  need_tool uv "install uv (https://docs.astral.sh/uv/)" || bad=1
  need_tool pnpm "install pnpm" || bad=1
  need_tool node "install Node.js" || bad=1
  if [ "$FAST" = 0 ]; then
    need_tool cargo "brew install rustup && rustup default stable" || bad=1
  fi
  for f in TW-Sung-98_1.ttf SourceHanSansTC-Regular.otf SourceHanSansSC-Regular.otf; do
    [ -f "$FONT_DIR/$f" ] || { echo "missing test font: $FONT_DIR/$f (see docs/dependencies.md; or set REGLYPH_TEST_FONT_DIR)"; bad=1; }
  done
  # OCR model used by the tests, checked against models/manifest.json.
  python3 - "$ROOT/models" <<'PY' || bad=1
import hashlib, json, sys
from pathlib import Path
d = Path(sys.argv[1])
fix = "run: cd tools/convert_models && uv sync && uv run python -I convert.py"
try:
    manifest = json.loads((d / "manifest.json").read_text("utf-8"))["models"]
except Exception as e:
    print(f"cannot read models/manifest.json: {e}"); sys.exit(1)
ok = True
# the models the product bundles: mobile detector + server recogniser (and its dictionary);
# the Windows build also the mobile recogniser, which reads with the same dictionary
for name, keys in (("PP-OCRv5_mobile_det", ("onnx",)), ("PP-OCRv5_server_rec", ("onnx", "dict")),
                   ("PP-OCRv5_mobile_rec", ("onnx",))):
    m = manifest[name]
    for key in keys:
        p = d / m[key]
        if not p.exists():
            print(f"missing model file: models/{m[key]} ({fix})"); ok = False; continue
        h = hashlib.sha256(p.read_bytes()).hexdigest()
        if h != m[f"{key}_sha256"]:
            print(f"SHA-256 mismatch: models/{m[key]} ({fix})"); ok = False
if manifest["PP-OCRv5_mobile_rec"].get("dict_sha256") != manifest["PP-OCRv5_server_rec"].get("dict_sha256"):
    print("the mobile and server recognisers no longer share a dictionary (ocr/models.py)"); ok = False
sys.exit(0 if ok else 1)
PY
  return $bad
}

core_tests() {
  local junit="$LOGS/core-junit.xml"
  ( cd core && uv sync --locked --offline && \
    uv run --offline pytest -q -rs -p no:cacheprovider --junitxml="$junit" ) || return 1
  # A skipped test means a missing asset; never report that as success.
  python3 - "$junit" <<'PY'
import sys, xml.etree.ElementTree as ET
r = ET.parse(sys.argv[1]).getroot()
s = r if r.tag == "testsuite" else r.find("testsuite")
tests, skipped = int(s.get("tests", 0)), int(s.get("skipped", 0))
fails = int(s.get("failures", 0)) + int(s.get("errors", 0))
print(f"junit: {tests} tests, {fails} failed, {skipped} skipped")
if skipped:
    print("skipped tests are not allowed in the local check (missing fonts or models?)")
sys.exit(1 if skipped or fails else 0)
PY
}

core_count() {
  python3 - "$LOGS/core-junit.xml" 2>/dev/null <<'PY'
import sys, xml.etree.ElementTree as ET
r = ET.parse(sys.argv[1]).getroot()
s = r if r.tag == "testsuite" else r.find("testsuite")
print(int(s.get("tests", 0)) - int(s.get("skipped", 0)) - int(s.get("failures", 0)) - int(s.get("errors", 0)))
PY
}

ui_install() {
  # pnpm keeps a copy of the lockfile it installed; identical means nothing to do.
  if cmp -s ui/pnpm-lock.yaml ui/node_modules/.pnpm/lock.yaml; then
    echo "node_modules matches pnpm-lock.yaml; install skipped"
    return 0
  fi
  ( cd ui && pnpm install --frozen-lockfile --offline ) || {
    echo "offline install failed; if the pnpm store is missing packages, run once: (cd ui && pnpm install --frozen-lockfile)"
    return 1
  }
}

echo "ReGlyph local check: $CONTEXT on ${SHA:0:7} (nice 10, jobs $HALF)"
report pending "running on $(uname -s) $(uname -m)"

OK=1
run_step preflight "" -- preflight || OK=0
if [ $OK = 1 ]; then
  if run_step core "" -- core_tests; then
    SHORT="${SHORT% ok}"; SHORT="$SHORT $(core_count) passed"
  else
    OK=0
  fi
  run_step versions "" -- python3 tools/version.py --check || OK=0
  run_step schema "" -- bash -c 'cd core && uv run --offline python -m reglyph_core.rpc.schema ../ui/src/rpc/protocol.gen.ts --check' || OK=0
  run_step ui-deps "" -- ui_install || OK=0
  if [ $OK = 1 ] || [ -d ui/node_modules ]; then
    run_step ui-types "" -- bash -c 'cd ui && pnpm typecheck' || OK=0
    run_step ui-test "" -- bash -c 'cd ui && pnpm test' || OK=0
    if [ "$FAST" = 0 ]; then
      if run_step ui-build "" -- bash -c 'cd ui && pnpm build'; then
        run_step tauri "" -- bash -c 'cd src-tauri && cargo clippy --locked --offline --all-targets -- -D warnings && cargo test --locked --offline -- --test-threads=1' || OK=0
        run_step licenses "" -- python3 tools/license_audit.py --quiet || OK=0
      else
        OK=0
      fi
    fi
  fi
fi

TOTAL=$(( $(date +%s) - START ))
ELAPSED="$((TOTAL / 60))m$((TOTAL % 60))s"
echo
printf '  %s\n' "${SUMMARY[@]}"
if [ $OK = 1 ]; then
  echo "PASSED in $ELAPSED"
  report success "$SHORT · $ELAPSED · $(uname -s) $(uname -m)"
  exit 0
else
  echo "FAILED at $FIRST_FAIL ($ELAPSED)"
  report failure "failed: $FIRST_FAIL · $ELAPSED · $(uname -s) $(uname -m)"
  exit 1
fi
