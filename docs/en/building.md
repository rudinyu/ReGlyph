# How to build ReGlyph

[繁體中文](../building.md)

ReGlyph is built for two platforms. **macOS** is built natively on a Mac. **Windows** is never built on Windows: the portable folder is cross-built on a Mac, or inside a Linux container (ADR 0005), which any machine with a container engine can run. Pick the section for the platform you want, after the shared steps.

| You want | Build on | Command | Result |
| --- | --- | --- | --- |
| macOS app | a Mac | `packaging/build_app.sh` | `ReGlyph.app` |
| macOS release (DMG, source, notices) | a Mac | `packaging/release.sh` | `release/vX.Y.Z/` |
| Windows x64 portable zip | a Mac or any machine with a container engine | `packaging/build_windows_in_docker.sh --accept-microsoft-license` | `release/docker/ReGlyph-windows-x64-portable.zip` |

Windows is x64 only, and so is the cross-build. A macOS build is for the architecture of the Mac that runs it (Apple Silicon or Intel); it cannot cross architectures.

## Shared steps

Do these once per checkout, whatever the platform.

1. **Tools.** Install [uv](https://docs.astral.sh/uv/), pnpm, Node.js and Rust (rustup). With Homebrew:

   ```bash
   brew install uv pnpm node rustup
   rustup default stable
   ```

   Python 3.12 is installed by uv; nothing else is needed for Python.

2. **OCR models.** The models are not in git (about 190 MB). Download and convert the two the product bundles; the downloads are pinned to a revision and checked against `models/manifest.json`:

   ```bash
   cd tools/convert_models
   uv sync
   uv run python -I convert.py --models PP-OCRv5_mobile_det PP-OCRv5_server_rec
   cd ../..
   ```

   This writes `models/PP-OCRv5_mobile_det.onnx`, `models/PP-OCRv5_server_rec.onnx` and `models/PP-OCRv5_server_rec.dict.txt`. Without `--models` all four PP-OCRv5 models are converted; the other two are not bundled.

3. **Bundled fonts.** The build scripts download them for you (`tools/fetch_fonts.py`, about 104 MB, SHA-256 verified). To fetch them yourself first: `python3 tools/fetch_fonts.py`.

4. **Check before you build (recommended).** `tools/check.sh --no-report` runs the core tests, schema check, UI typecheck and tests, UI build, Rust lints and tests, and the license audit, offline and without opening a window. It needs three test fonts in `~/Library/Fonts` (`TW-Sung-98_1.ttf`, `SourceHanSansTC-Regular.otf`, `SourceHanSansSC-Regular.otf`) or a folder named by `REGLYPH_TEST_FONT_DIR`; see [dependencies](dependencies.md). Without `--no-report` it also posts the result to GitHub as a commit status, which only works for a pushed commit on a clean working tree.

## macOS

Needs a Mac with the Xcode command line tools (`xcode-select --install`) and the tools from the shared steps.

### Build the app

```bash
(cd ui && pnpm install --frozen-lockfile)
packaging/build_app.sh
```

The script, in order: downloads the bundled fonts, assembles the Python core with py2bin (the bundled CPython plus the locked macOS wheels; ADR 0006) and smoke-tests it over JSON-RPC, builds the UI and the Tauri shell, signs, checks the signature, and checks that no file names your home folder.

The app is `src-tauri/target/release/bundle/macos/ReGlyph.app` (about 540 MB). Start it with `open src-tauri/target/release/bundle/macos/ReGlyph.app`.

Without a signing identity the app is signed ad hoc: it runs on the Mac that built it, but Gatekeeper blocks it on other computers. To sign with a Developer ID certificate, set the identity first; it signs the shell and every binary in the sidecar with the hardened runtime:

```bash
APPLE_SIGNING_IDENTITY="Developer ID Application: Your Name (TEAMID)" packaging/build_app.sh
```

To build only the core sidecar and smoke-test it: `packaging/build_sidecar.sh`.

To try the core compiled with py2bin's compile-capi instead (ADR 0007, trial): `REGLYPH_SIDECAR=capi packaging/build_app.sh`. It downloads py2bin from the author's repository at a pinned commit.

### Build a release

```bash
packaging/release.sh
```

Run it on a clean working tree (the source archive is made from git; `--allow-dirty` overrides). It builds the app as above, then writes to `release/vX.Y.Z/`, where `X.Y.Z` is the version in `tools/version.py`:

- `ReGlyph-X.Y.Z-macos-arm64.dmg` (`x64` on an Intel Mac)
- `ReGlyph-X.Y.Z-source.tar.gz`, the exact source (AGPL)
- `ReGlyph-X.Y.Z.cdx.json` (SBOM), `LICENSE`, `THIRD_PARTY_NOTICES.md`, `THIRD_PARTY_LICENSES.txt`
- `SHA256SUMS`

The DMG is notarized and stapled when credentials are set, and the step is skipped otherwise. Use either a keychain profile made once with `xcrun notarytool store-credentials` and named in `REGLYPH_NOTARY_PROFILE`, or `APPLE_ID`, `APPLE_PASSWORD` (an app-specific password) and `APPLE_TEAM_ID`. Notarization also needs `APPLE_SIGNING_IDENTITY`; nothing checks this, so if the notary credentials are set without it, Apple rejects the ad-hoc-signed DMG and `release.sh` stops before writing the source archive and `SHA256SUMS`. Nothing is uploaded; publish the folder yourself (see [packaging](packaging.md), "Releasing").

## Windows

Windows is built from a Mac or from a container. There are two ways; the container is the one used for releases, because it builds apart from your own files and home folder.

Both download Microsoft's Windows SDK and C runtime (through `cargo-xwin`), which is under Microsoft's license terms. The container script refuses to run until you pass `--accept-microsoft-license`, which means you accept them. The portable folder also ships Microsoft's Visual C++ runtime DLLs; before publishing a build, confirm you hold a license that allows it (ADR 0005).

### With a container (recommended)

Install Apple's [`container`](https://github.com/apple/container) and start it once (`container system start`), or install Docker. Only Apple `container` has been run so far; Docker is supported by the script but untested. Then, with the OCR models from the shared steps in `models/`:

```bash
packaging/build_windows_in_docker.sh --accept-microsoft-license
```

- The image is built from `packaging/docker/windows.Dockerfile`. The project is mounted read-only; nothing of yours is written except `release/docker/`.
- Apple `container` is used when installed, otherwise Docker. `REGLYPH_CONTAINER_ENGINE=container|docker` chooses. The build VM gets 8 cores and 16 GB; change it with `REGLYPH_BUILD_CPUS` and `REGLYPH_BUILD_MEMORY`.
- The Microsoft SDK is kept only in the local volume `reglyph-windows-cache`. Do not put that volume or an image holding it anywhere public.
- The first build takes about 7 minutes; later ones reuse the caches.
- Result: `release/docker/ReGlyph-windows-x64-portable.zip` (about 290 MB).
- This script builds ReGlyph only. To build Windows versions of other projects (Rust/Tauri, C/C++, Python, Electron) the same way, use the separate [windows-cross](https://github.com/rudinyu/windows-cross). For Python it has two routes: `wincross-pyapp` (embeddable CPython + wheels + its own launcher) and `wincross-py2bin` (py2bin `freeze`, with py2bin's launcher replaced as ReGlyph does, so multiprocessing works). Its images and volumes (`windows-cross`, `wincross-*`) are independent of the `reglyph-windows-*` ones here.

### Directly on macOS

Install the cross tools once:

```bash
brew install llvm lld
rustup target add x86_64-pc-windows-msvc
cargo install --locked cargo-xwin --version 0.24.2
```

Then:

```bash
packaging/build_windows_on_mac.sh
```

It installs the UI dependencies itself, gathers the locked Windows wheels, assembles the core from the python.org embeddable Python with py2bin (pinned by hash and run in a sandbox), and builds the shell with `cargo-xwin`. Result: the folder `release/ReGlyph-windows-x64-portable/` and `release/ReGlyph-windows-x64-portable.zip`.

### py2bin (nothing to install by hand)

[py2bin](https://pypi.org/project/python-to-binary/) (PyPI package `python-to-binary`, MIT) assembles the core on both platforms: for Windows it combines python.org's embeddable CPython with the locked Windows wheels, for macOS the uv-managed CPython with the locked macOS wheels (ADR 0006). It is a build tool only and is not shipped.

You do not install it. `build_sidecar.sh` (macOS), `build_windows_on_mac.sh` and the container script do it for you on every run, through `packaging/py2bin.sh`:

1. download `python_to_binary-0.9.13` from PyPI, only that exact version;
2. check its SHA-256 against the value pinned in the script (`PY2BIN_SHA`), and stop if it differs;
3. unpack it into the build folder and run it with the uv-managed Python 3.12 (`uv` installs that Python; see the shared steps). On macOS it runs under `sandbox-exec`, allowed to read only that interpreter and the build folder and to write only the build folder; in the container the container is the boundary.

Only the build folder is touched: nothing goes into your site-packages, `PATH` or home folder. It needs network access: on a Mac, `build_sidecar.sh` and `build_windows_on_mac.sh` reuse the verified download in `packaging/build/macos/` and `packaging/build/windows/` on later runs, but the container starts each build from a fresh copy of the source, so it downloads py2bin every time. To try it by hand, run `uv run --no-project --python 3.12 --with python-to-binary==0.9.13 py2bin --help`; a hand install is not hash-checked and is not what the build uses.

To update the version, review the new release, then change `PY2BIN_VERSION` and `PY2BIN_SHA` in `packaging/py2bin.sh` together (ADR 0005, 0006).

### Running and testing the result

A Mac cannot run it, so test it on Windows:

1. Unzip the whole archive (run nothing from inside the zip) and start `ReGlyph\reglyph.exe`. The Microsoft Edge WebView2 Runtime must be installed; the app says so if it is missing. The build is not signed, so SmartScreen warns.
2. To start the core alone: the script is not in the zip, so this needs a ReGlyph source checkout and Python 3 on the Windows PC. From the checkout, run `python packaging\smoke_sidecar.py <unzipped folder>\ReGlyph\reglyph-core`. In a folder with a Chinese name it changes a number in a PDF and in an image, runs one regular-expression search, runs OCR, saves and reads the files back, checks that the core's worker processes (the one for regular expressions included) exit with it, then runs the command line's `find` and `info`.
3. To test on a GitHub Windows machine without owning one: attach the zip to a draft release, then run `gh workflow run windows-release-check.yml -f tag=vX.Y.Z`. It downloads that zip, runs the smoke test of the previous step on Windows, starts the app, and runs the core tests of the tag's source; it fails if any of them fails. With `-f source=<branch or commit>` the core tests come from there instead, to run newer tests against a zip already released. Publish only if it passes, and delete a draft you made only for the check.

The `windows` workflow (Actions page, or a push to the `build/windows` branch) builds the folder on a macOS runner and tests it on a Windows runner, without a container.

## If a build fails

- `missing models/…`: do the OCR model step above.
- Linker warnings `LNK4099` about `libcmt.lib` or `libvcruntime.lib` in the Windows build: harmless. Microsoft's libraries point at debug symbols that are not on your machine, and the release shell is stripped anyway.
- `check_local_paths: … name a build folder`: a file about to be published contains your home or project folder. The build stops on purpose; do not publish that output. `packaging/remap_paths.sh` handles Rust paths, and the check reads inside zips and tar archives.
- `run this on macOS, or … through packaging/build_windows_in_docker.sh`: `build_windows_on_mac.sh` refuses other hosts. Use the container script instead.
