# Release checklist

[繁體中文](../release-checklist.md)

Corresponds to the "release tags" pipeline in section 15 of the architecture plan. Complete in order for every release; before the first release also complete the one-time preparation.

## One-time preparation (project owner)

- [ ] Apple Developer ID Application certificate, and a notarization profile created with `xcrun notarytool store-credentials` (`REGLYPH_NOTARY_PROFILE`).
- [ ] A Windows computer and an Authenticode signing service (SignPath or Azure Trusted Signing), and a first `packaging/release.sh` run on Windows.
- [ ] Update signing key: `pnpm tauri signer generate`, back up the private key offline, save the public key as `packaging/updater.pub` and commit it (`docs/packaging.md`).
- [ ] An Intel Mac (or x86_64 Python under Rosetta) to build the macOS Intel version.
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
5. [ ] On a clean working tree, run `packaging/release.sh` on each platform, output into the same `release/vX.Y.Z/`.
6. [ ] Install smoke test on a clean virtual machine: install → open a sample PDF → change a number → save as → reopen and confirm; test a scan the same way; confirm Gatekeeper / SmartScreen do not block.
7. [ ] If there is an update key: confirm `latest.json` contains all platforms; test that "check for updates" in the previous version finds and installs the new one.
8. [ ] `git tag -s vX.Y.Z`, push the tag; `gh release create vX.Y.Z release/vX.Y.Z/* --draft`, check the attachments (installers, update packages, `latest.json`, SBOM, source archive, `LICENSE`, `THIRD_PARTY_NOTICES.md`, `THIRD_PARTY_LICENSES.txt`, `SHA256SUMS`) before publishing.
