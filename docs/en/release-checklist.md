# Release checklist

[繁體中文](../release-checklist.md)

Corresponds to the "release tags" pipeline in section 15 of the architecture plan. Complete in order for every release; before the first release also complete the one-time preparation.

## One-time preparation (project owner)

- [ ] Apple Developer ID Application certificate, and a notarization profile created with `xcrun notarytool store-credentials` (`REGLYPH_NOTARY_PROFILE`).
- [ ] An Authenticode signing service (SignPath or Azure Trusted Signing). The Windows build is made in a Linux container (`packaging/build_windows_in_docker.sh`, ADR 0005) and is unsigned for now.
- [ ] Update signing key: `pnpm tauri signer generate`, back up the private key offline, save the public key as `packaging/updater.pub` and commit it (`docs/packaging.md`).
- [ ] Update endpoint: create the fixed release `updater` (it holds only `latest.json`): `gh release create updater --prerelease --title "ReGlyph updates" --notes "Update manifest for installed apps. Not a version."`.
- [ ] macOS Intel version: not released for now; PyMuPDF 2.x and current onnxruntime have no Intel Mac wheels (`docs/packaging.md`).
- [ ] Have a lawyer familiar with open-source licensing review third-party licenses (section 16 of the plan; `THIRD_PARTY_LICENSES.txt` and the SBOM can be handed over directly).
- [ ] A little end-to-end acceptance with real Chinese PDFs and scans that are self-made or licensed (section 14).

## Every release

1. [ ] `tools/check.sh` passes on `main` (`reglyph/local-check`).
2. [ ] Quality measurement: generate a data set and evaluate, compare with the previous version, update `docs/quality-report.md`:
   ```bash
   uv run --project core python tools/gen_testset/gen_dataset.py /tmp/rg-ds --lines 30 --seed 7
   (cd core && uv run python bench/eval_dataset.py /tmp/rg-ds --md /tmp/rg-ds/report.md)
   ```
3. [ ] Performance baselines have not regressed more than 15%: `cd core && uv run python ../tools/bench.py`.
4. [ ] Update `CHANGELOG.md`, set the version with `python3 tools/version.py --set X.Y.Z`, commit.
4a. [ ] When the formula plugin changed: raise the version in `plugins/formula/plugin.json`, run `uv run --project core python tools/build_plugin.py formula --write`, and update the file name in `docs/en/plugins.md`. Versions that were released stay in `known.json`. `packaging/release.sh` puts the `.rgplugin` into the release folder.
5. [ ] On a clean working tree, run `packaging/release.sh` on each platform, output into the same `release/vX.Y.Z/`.
6. [ ] Install smoke test on a clean virtual machine: install → open a sample PDF → change a number → save as → reopen and confirm; test a scan the same way; confirm Gatekeeper / SmartScreen do not block. Windows: on Windows 10 or 11, unzip the whole zip and do this once with a PDF that has a Chinese file name and once with a scan; if it is not done, say in the release notes that this version was not tested by hand on Windows.
7. [ ] If there is an update key: confirm `latest.json` contains every platform that updates; `packaging/release.sh` has checked that the update package's signature is bound to the version.
8. [ ] `git tag -s vX.Y.Z`, push the tag; `gh release create vX.Y.Z release/vX.Y.Z/* --draft`, check the attachments (installers, update packages, `latest.json`, SBOM, source archive, `LICENSE`, `THIRD_PARTY_NOTICES.md`, `THIRD_PARTY_LICENSES.txt`, `SHA256SUMS`), and test the zip in the draft on a Windows runner with `gh workflow run windows-release-check.yml -f tag=vX.Y.Z` (the core edits a PDF and an image, runs OCR, saves and answers the command line; the app starts its core; the core tests of the tag's source pass). Publish only when all of it passes.
9. [ ] If there is an update key, once vX.Y.Z is published: `gh release upload updater release/vX.Y.Z/latest.json --clobber`; confirm the version with `curl -sL https://github.com/rudinyu/ReGlyph/releases/download/updater/latest.json`; from the previous signed build, run "Check for updates…" and confirm it finds, installs and restarts (the first signed version has no previous one to test from, and people on 0.1.x install it by hand once).
