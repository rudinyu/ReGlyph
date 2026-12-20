# Packaging, signing and notarization

[繁體中文](../packaging.md)

Step-by-step instructions for building on macOS and Windows are in [How to build](building.md); this page covers how the packages are made, signed and released.

Corresponds to section 15 of the architecture plan. Verified on macOS (Apple Silicon). The Windows portable zip is built on macOS or in a container and smoke-tested on a GitHub Windows runner (`windows-release-check.yml`).

## Structure

```
ReGlyph.app/Contents/
├── MacOS/reglyph                 Tauri shell (Rust)
└── Resources/reglyph-core/       Python core sidecar (assembled with py2bin, ADR 0006)
    ├── reglyph-core              entry (JSON-RPC on stdio): starts runtime/bin/python3
    ├── reglyph_core_main.py      the program it runs
    ├── runtime/                  CPython 3.12
    ├── site-packages/            reglyph_core, PyMuPDF and so on
    └── models/, fonts/           OCR models and bundled fonts
```

At startup the shell looks for the core in order (`CoreCommand::resolve` in `src-tauri/src/core_client.rs`):

1. Environment variable `REGLYPH_CORE_CMD` (debug builds only; a release build ignores it, so that nobody who can set environment variables for the user's apps can make ReGlyph run another program).
2. `reglyph-core/reglyph-core` in the app resource directory (release).
3. Debug builds only: run `core/` from source with `uv run`.

The core's stderr is written to the app log directory (macOS: `~/Library/Logs/org.reglyph.app/core.log`), rotated once above 5 MB. If the core exits unexpectedly the shell restarts it automatically at most 3 times a minute and tells the UI to reopen the document.

### The glyph library tool (ADR 0019)

`ReGlyph Glyph Library.app` (Windows: `ReGlyph-Glyph-Library\reglyph-glyphs.exe`) is the glyph library tool, an app of its own: the same shell and core, built with `src-tauri/tauri.glyphs.conf.json` laid over the release configuration (its name, `mainBinaryName` `reglyph-glyphs`, identifier `org.reglyph.glyphs`, a window that loads `ui/glyphs.html`, no file associations or updates). The shell tells by the identifier (`is_glyph_tool`): the menu takes the tool's name, has no update items, and opens no documents. The tool carries its own copy of the core, so ReGlyph need not be installed. `packaging/build_app.sh` builds it after ReGlyph and `packaging/release.sh` makes and notarizes a DMG of its own; on Windows `packaging/build_windows_on_mac.sh` makes a portable zip of its own.

## Building

```bash
packaging/build_sidecar.sh    # build only the sidecar and smoke test it over JSON-RPC
packaging/build_app.sh        # sidecar + ReGlyph.app, then check the signature
```

- Only the `.app` is produced; the DMG is made by `packaging/macos/make_dmg.sh` with `hdiutil` (Tauri's built-in DMG step drives Finder with AppleScript and opens a window).
- For releases run `packaging/release.sh`, see "Releasing" below.
- Release settings (bundle, resources) are in `src-tauri/tauri.release.conf.json`, merged only when packaging; ordinary `cargo check` and development mode do not need the sidecar built.

### Phase 1 measurements (2026-12-02, Apple M5 Pro)

| Item | Value |
| --- | --- |
| sidecar (onedir, uncompressed) | 77 MB; 37 MB compressed |
| of which PyMuPDF / MuPDF | 47 MB |
| of which Python runtime | 17 MB |
| ReGlyph.app (uncompressed) | 118 MB |
| sidecar cold start to `core.ready` | 0.5–0.8 s |

After excluding the `layout` model shipped in PyMuPDF (49 MB) and unused optional packages such as PIL, pyyaml and psutil, the sidecar went from 147 MB down to 77 MB.

### Phase 3 (OCR added, 2026-12-02)

| Item | Value |
| --- | --- |
| sidecar (onedir, uncompressed) | 310 MB; 162 MB compressed |
| of which OCR models | 85 MB (mobile detection + server recognition) |
| of which ONNX Runtime | 75 MB |
| of which OpenCV headless | 64 MB |
| sidecar cold start to `core.ready` | about 2.5 s (first run; about 1 s afterwards) |

OpenCV is used for only a few functions (resizing, contours, perspective transform); the releases ship a build with only the modules used (ADR 0013).

### Optional: compile-capi (2026-12-07, ADR 0007)

`REGLYPH_SIDECAR=capi` builds `Resources/reglyph-core/` as a launcher script, `Core.app` (executable with the core compiled in, CPython framework, packages), `models/` and `fonts/`. Same size as the default (522 MB folder, 552 MB app); the launcher clears `PYTHON*` variables first. Details and measurements: the ADR.

### py2bin instead of PyInstaller (2026-12-06, ADR 0006)

| Item | Value |
| --- | --- |
| sidecar (uncompressed) | 523 MB (417 MB with PyInstaller) |
| of which CPython runtime | 59 MB |
| ReGlyph.app (uncompressed) | 538 MB |
| sidecar cold start to `core.ready` | 0.7–1.5 s |

py2bin copies whole packages, source and byte code, where PyInstaller kept only the imported modules' byte code.

## Signing and notarization (macOS)

**Requires an Apple Developer ID from the project owner**; not yet obtained at the time of writing, so local builds always use ad-hoc signing: they run locally but cannot be notarized, and Gatekeeper blocks them on other computers.

After obtaining the certificate set these environment variables and run `packaging/build_app.sh`:

| Variable | Use |
| --- | --- |
| `APPLE_SIGNING_IDENTITY` | "Developer ID Application: …". Signs both shell and sidecar (the sidecar reads `REGLYPH_CODESIGN_IDENTITY` and falls back to this value) |
| `APPLE_ID`, `APPLE_PASSWORD` (app-specific password), `APPLE_TEAM_ID` | Submitted to notarytool for notarization during Tauri packaging |

Every Mach-O file in the sidecar must be signed with the hardened runtime or notarization fails (section 15). `packaging/macos/sign_sidecar.sh` signs them one by one from the inside out; the entry executable uses `packaging/macos/entitlements.plist` (allowing the unsigned executable memory the Python runtime needs).

## Windows (portable version, ADR 0005)

The Windows version is a folder that runs after unzipping (run `ReGlyph\reglyph.exe`; the whole folder must stay together; WebView2 is required on the system), without PyInstaller and without an installer; it is unsigned, so SmartScreen warns. On 2026-12-04 opening files was confirmed on one Windows computer; editing, OCR and saving are not yet verified on Windows. There is no native ARM64 build: PyMuPDF 2.2, uharfbuzz and freetype-py publish no Windows ARM64 wheels. The x64 zip runs on Windows 11 ARM64 through emulation; on 2026-12-05 `windows-release-check` steps (core smoke test, rendering, OCR, app start) passed on a GitHub `windows-11-arm` runner.

The `windows` GitHub Actions workflow (run manually from the Actions page, or by pushing to the `build/windows` branch) runs the script below on a macOS runner, producing `ReGlyph-windows-x64-portable`; it then does a smoke test and the core tests on a Windows runner.

### Building on macOS

```bash
packaging/build_windows_on_mac.sh
```

The core is assembled by py2bin; the shell needs `brew install llvm lld`, `rustup target add x86_64-pc-windows-msvc` and `cargo install cargo-xwin` (first use downloads Microsoft's Windows SDK, meaning its license is accepted). Output goes to `release/ReGlyph-windows-x64-portable/`.

The folder includes the Microsoft Visual C++ runtime DLLs (downloaded and hash-pinned by `tools/fetch_vc_runtime.py`). Before publishing, confirm you hold an applicable Visual Studio license and meet its Distributable Code terms (ADR 0005).

Container version (no need to install the tools above locally): `packaging/build_windows_in_docker.sh --accept-microsoft-license`. Apple's `container` is used if present, otherwise Docker (`REGLYPH_CONTAINER_ENGINE` selects); default 8 cores and 16 GB (`REGLYPH_BUILD_CPUS`, `REGLYPH_BUILD_MEMORY`). The project is mounted read-only and results go to `release/docker/`; the Microsoft SDK exists only in the local `reglyph-windows-cache` volume — do not put it into images or share it. With Apple `container` 1.6.1 the first build takes about 7 minutes (2026-12-04) and the file list matches a direct macOS build; Docker has not actually been run yet. The general-purpose version for other projects is the separate [windows-cross](https://github.com/rudinyu/windows-cross).

The Windows zip for publication is built with the container version and attached to a draft release; first start it on a GitHub Windows host with `gh workflow run windows-release-check.yml -f tag=vX.Y.Z`, and publish only if it passes.

Release files must not contain the build machine's home folder path: `packaging/remap_paths.sh` rewrites Rust source paths and `tools/check_local_paths.py` checks at build time (including inside zips and tar archives), failing if any is found.

## File associations (phase 9)

- **macOS** (`src-tauri/tauri.macos.conf.json`): PDF and images are registered as "alternate" editor (`LSHandlerRank = Alternate`), appearing under "Open With" without taking over the user's default PDF viewer; `.reglyph` project files are owned by ReGlyph, which exports the UTI `org.reglyph.project`. Finder double-click, "Open With" and `open -a ReGlyph file` all arrive through `RunEvent::Opened`.
- **Windows**: the portable version registers no extensions; the user can use "Open with → Choose another app". The file path comes on the command line; when ReGlyph is already open, the single-instance plugin hands the path from the second start to the existing window.
- The shell first queues files to open and hands them over when the UI is ready (`take_open_requests`); afterwards they arrive as `app://open-file` events. With unsaved edits, opening another file (by any route) asks first.

## Auto-update (phase 9)

Using Tauri's updater plugin according to point 5 of section 15:

- **Only release builds can update themselves.** When `packaging/updater.pub` exists, `packaging/release.sh` adds the public key, the update endpoint (`latest.json` in a fixed GitHub release named `updater`) and `requireSignedVersion` (rejecting downgrade attacks that pass off an old signature as new) to the build configuration. Other builds lack these settings and "Check for updates…" says this build cannot update itself.
- **Privacy**: checking for updates downloads one JSON file only; the request carries no parameters or document data. Automatic checking is off by default (the product can be used fully offline); the user can tick "Check for updates automatically" in the menu, after which it checks at most once a day; manual "Check for updates…" is always available. The setting is stored in `settings.json` in the app config directory.
- **Installation**: update packages are installed only after verification with the public key, then the app restarts; with unsaved edits it asks first.
- **Endpoint**: `https://github.com/rudinyu/ReGlyph/releases/download/updater/latest.json`. Versions are published as prereleases, and GitHub's `releases/latest` skips those (it answers 404), so a fixed release named `updater` holds only `latest.json`. Every installed build keeps this address, so it must not change. The download URLs inside `latest.json` point at each version's own release (`releases/download/vX.Y.Z/`), so the `latest.json` in `updater` is replaced only after that version is published (not a draft).
- **macOS only**: the Windows build is a portable zip, and Tauri's updater installs only NSIS / MSI, so the Windows build carries no public key and "Check for updates…" sends people to GitHub Releases.

### Generating the update signing key (project owner, once)

```bash
cd ui && pnpm tauri signer generate -w ~/.tauri/reglyph-updater.key
```

- Set a password when prompted. The private key (`~/.tauri/reglyph-updater.key`) **must not be committed**; back it up separately; if lost, installed versions can no longer be updated.
- Save the generated public key (contents of `.key.pub`) as `packaging/updater.pub` and commit it.
- For releases set `TAURI_SIGNING_PRIVATE_KEY_PATH` (the key file; or `TAURI_SIGNING_PRIVATE_KEY` with its text) and `TAURI_SIGNING_PRIVATE_KEY_PASSWORD`. The build itself never reads the key: after `packaging/build_app.sh` has finished (the app's last seal), `packaging/sign_update.sh` packs the app into the update package and signs it, bound to the version number, and fails when it is not bound. So the update package holds exactly the app in the DMG.

## Releasing

```bash
python3 tools/version.py --set 0.2.0   # one version number for all components (checked by tools/check.sh)
packaging/release.sh                    # run once on each macOS platform, output to release/v0.2.0/
gh release create v0.2.0 release/v0.2.0/* --draft --title "ReGlyph 0.2.0"
```

`release/vX.Y.Z/` contains: DMG (macOS, made with `hdiutil`; signed and notarized when a certificate is available, `packaging/macos/notarize.sh`), update package and `.sig`, `latest.json` merging all platforms (`tools/updater_manifest.py`), CycloneDX SBOM, the corresponding source archive required by AGPL (`git archive`), `LICENSE`, `THIRD_PARTY_NOTICES.md`, `THIRD_PARTY_LICENSES.txt` (full license text of every component, also packaged in the app's `Resources/licenses/`) and `SHA256SUMS`. The script uploads nothing; it refuses to run with uncommitted changes (the source archive must match the build).

Notarization can use a keychain profile created with `xcrun notarytool store-credentials` (`REGLYPH_NOTARY_PROFILE`), or `APPLE_ID`, `APPLE_PASSWORD`, `APPLE_TEAM_ID`.

### Still pending from the project owner

- Apple Developer ID certificate and notarization account (macOS signing and notarization).
- Authenticode signing for Windows (SignPath or Azure Trusted Signing), and full testing on Windows.
- macOS Intel (x86_64) version: not released for now. Checked on 2026-12-08: of the locked packages, PyMuPDF 2.2 (Intel Macs only up to 1.28.2) and onnxruntime 1.32.0 (only up to 1.23.2) have no macOS x86_64 wheel; all others do. An Intel build would need these two cross-compiled from source, or older versions on Intel (which behave differently). `build_sidecar.sh` still picks `darwin-x86_64` from the Mac's own architecture.
- Update signing key (previous section).
