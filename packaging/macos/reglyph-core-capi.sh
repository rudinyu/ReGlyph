#!/bin/sh
# Starts the ReGlyph core in the macOS app when it was built with compile-capi
# (packaging/build_sidecar_capi.sh): the executable inside Core.app has the core compiled in and
# carries its own CPython. No PYTHON* variable from the user's environment may reach it, and the
# folder it is started from is not searched for modules.
ROOT=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd -P) || exit 1
for v in $(env | sed -n 's/^\(PYTHON[A-Za-z0-9_]*\)=.*/\1/p'); do unset "$v"; done
PYTHONSAFEPATH=1
PYTHONNOUSERSITE=1
PYTHONDONTWRITEBYTECODE=1
export PYTHONSAFEPATH PYTHONNOUSERSITE PYTHONDONTWRITEBYTECODE
REGLYPH_BUNDLE_DIR="$ROOT"
export REGLYPH_BUNDLE_DIR
exec "$ROOT/Core.app/Contents/MacOS/reglyph-core" "$@"
