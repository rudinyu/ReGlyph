# ADR 0007: An optional macOS core built with py2bin's compile-capi

[繁體中文](../../adr/0007-macos-core-with-compile-capi.md)

Date: 2026-12-07 · Status: trial (opt-in; `freeze` of ADR 0006 stays the default)

## Context

ADR 0006 packages the macOS core with py2bin's `freeze` mode, which ships CPython and the program's source beside each other, like PyInstaller. py2bin's `compile-capi` mode translates the program to C and compiles it into the executable. It could not compile the core in 0.9.13; after the author fixed what the core ran into (slices in subscripts, generator expressions in loops and methods, lambdas, worker processes, `sys._getframe` at class creation for pydantic, `--keep-source`, a config file dropped from bundled packages), it can.

## Decision

- `REGLYPH_SIDECAR=capi packaging/build_app.sh` (or `release.sh`, or `build_sidecar.sh`) builds the core with `packaging/build_sidecar_capi.sh`. Without the variable, nothing changes: `freeze` is used.
- The result is `reglyph-core/` with a launcher script `reglyph-core`, `Core.app` (the executable with the core compiled in, the CPython framework, the locked packages), `models/` and `fonts/`. The core's own source is not in it.
- py2bin comes from the author's repository at one commit, pinned by commit and by a hash of every file (`packaging/py2bin.sh`): the PyPI wheel (0.9.13, still pinned for Windows) predates the fixes, and the repository's version number has not changed since.
- Only the locked wheels the core imports are bundled, installed from the hash-checked downloads into a folder of their own.
- The launcher removes every `PYTHON*` variable from the environment and sets `PYTHONSAFEPATH` and `PYTHONNOUSERSITE` before starting the executable. An executable of this kind has no `-E -s -P` of its own: started directly with `PYTHONPATH` or `PYTHONUSERBASE` set, it imports from there. Everything ReGlyph starts goes through the launcher; worker processes inherit the cleaned environment.
- Tauri copies resources without their symbolic links, which breaks the framework in `Core.app` (Apple rejected the first submission: "The signature of the binary is invalid" for the framework and the executable). `build_app.sh` therefore puts the folder back with `rsync -a` after Tauri's build and seals the app again.
- py2bin's `Python.framework` is only a binary; the build gives it the structure of a framework (`Info.plist`, `Current`) so that `codesign` accepts the app, signs every Mach-O file, the framework and `Core.app` with the hardened runtime, and replaces the build machine's folder in the framework's install name and in the standard library's recorded build variables.

## Measured (Apple Silicon, 2026-12-07, py2bin commit 08fff04)

- Builds in about 80 s; the folder is 522 MB (`freeze`: 523 MB; `Core.app` alone is 337 MB), the app 552 MB (538 MB).
- Cold start to `core.ready` about 0.3–1.4 s, against 0.7–1.5 s.
- The exploit test of 0.1.5 (96 checks) passes on the core inside the signed app; module hijacking by working folder and `PYTHON*` variables, dylib injection and tampering detection behave as with `freeze`.
- Not faster where the core spends its time. MuPDF rendering is about 12 % quicker; numpy and onnxruntime calls are the same; integer arithmetic about 25 % quicker; but attribute reads (1.7×), method calls (2.9×) and object creation (2.1×) are slower, because each is a full C-API call where CPython 3.12 caches the lookup per call site. Selecting text and committing an edit, which are made of those, take about twice as long (150 selections: 69 ms against 31 ms).

- Notarization (2026-12-07): the signed app, in a signed DMG, was accepted by Apple once the symbolic links were kept, stapled, passes Gatekeeper ("Notarized Developer ID"), and starts its core when run from the mounted DMG.

## Not verified

- Windows; an Intel Mac; the first start of a copy downloaded and quarantined by a browser.
- The tool is new and moves quickly: every version so far fixed something the core hit. A new py2bin version needs the whole exploit test and a notarization again.

## Consequences

- The opt-in costs a pinned download from a repository that is not PyPI, and a second build path to keep working.
- Switching the default to `capi` is a one-line change in `packaging/build_sidecar.sh`, to be made only after a notarization and a release candidate have been tried.
