#!/bin/sh
# Starts the ReGlyph core in the macOS app (packaging/build_sidecar.sh): the bundled
# CPython runs reglyph_core_main.py, which puts site-packages on the path.
# -E: no PYTHON* variable from the user's environment reaches the core; -s: no user
# site-packages; -P: the core folder itself is not on the path; -B: the signed app is
# never written to. Worker processes inherit these flags.
ROOT=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd -P) || exit 1
exec "$ROOT/runtime/bin/python3" -E -s -P -B "$ROOT/reglyph_core_main.py" "$@"
