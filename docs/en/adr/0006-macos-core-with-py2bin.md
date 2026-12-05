# ADR 0006: Packaging the macOS core with py2bin instead of PyInstaller

[繁體中文](../../adr/0006-macos-core-with-py2bin.md)

Date: 2026-12-06 · Status: accepted

## Context

The macOS core was frozen with PyInstaller, while the Windows core has been assembled with py2bin since ADR 0005. The project owner asked for the macOS build to use py2bin as well, so that both platforms are packaged by one tool. py2bin's `compile-capi` mode (Python translated to C) was tried first and cannot compile the core: version 0.9.13 has no translation for a subscript holding several slices (`a[:, :n]`), which the core uses about 180 times. Its `freeze` mode, already used for Windows, works.

## Decision

- `packaging/build_sidecar.sh` runs `py2bin freeze` for `darwin-arm64` (or `darwin-x86_64` on an Intel Mac) with the locked macOS wheels. py2bin is pinned by hash and runs under `sandbox-exec`, through `packaging/py2bin.sh`, which the Windows build shares.
- The runtime is the uv-managed CPython 3.12 that runs py2bin (python-build-standalone, statically linked). Its `libpython3.12.dylib`, which nothing loads, is removed, and the build variables have the build machine's uv folder replaced, so no published file names it.
- The core folder holds `runtime/`, `site-packages/`, `models/`, `fonts/`, `reglyph_core_main.py` and the launcher `reglyph-core`, a shell script that runs the bundled interpreter with `-E -s -P -B`. py2bin's own launcher and bootstrap are not used. Worker processes are the same interpreter, given `site-packages` by `multiprocessing`.
- Byte code is compiled ahead (unchecked hash), because the signed app is read-only.
- Every Mach-O file is signed with the hardened runtime; the interpreter carries the entitlements in `packaging/macos/entitlements.plist`.
- PyInstaller, its spec file and the `packaging` dependency group are removed.

## Consequences

- One packaging tool for both platforms; no PyInstaller bootloader is shipped.
- The core folder is larger: 523 MB against 417 MB with PyInstaller, because py2bin copies whole packages (source and byte code) instead of only the imported modules. Some unused packages (PyMuPDF's `layout` and LLM helpers, ONNX Runtime's model tools, networkx, psutil, PyYAML, tabulate) are removed after the freeze.
- Measured on Apple Silicon (2026-12-06): the JSON-RPC smoke test passes (cold start about 0.7–1.5 s, OCR on CoreML), the Developer ID-signed app starts its core, and the 96 checks of the exploit test of 0.1.5 all pass.
- The Python version follows uv's latest 3.12 (3.12.16 at the time of writing), not a pinned patch release.
- py2bin is a single-author project: on a version update, review it again and change `PY2BIN_VERSION` and `PY2BIN_SHA` in `packaging/py2bin.sh`.
