# ADR 0001: Local checks instead of cloud CI

[繁體中文](../../adr/0001-local-checks-instead-of-cloud-ci.md)

Date: 2026-12-01 · Status: accepted

## Context

Section 15 plans to run checks on every push in a three-platform GitHub Actions matrix. In the project owner's experience GitHub CI often fails for environmental reasons. In addition, this project's tests depend on local test fonts (some are system fonts that cannot be distributed) and OCR models (about 190 MB, not committed); on a clean cloud runner they would all be skipped and the run would appear to succeed.

## Decision

- Pre-merge checks run on the developer's computer through a local script; the specification is in `docs/ci-spec.md`.
- The checks run offline (network only to report the commit status), open no GUI and do not modify the source. Missing fonts or models are a failure; skipping and then succeeding is not allowed.
- The release steps in section 15 (PyInstaller, signing, notarization, cross-platform installers) are unaffected; whether they run locally or in the cloud is decided before release.

## Consequences

- No cloud runner minutes, and results match the development environment.
- The script reports the result to GitHub by setting a commit status with `gh` (`reglyph/local-check`), visible on the PR; it only represents the result on one developer's computer, and only commits with a clean working tree are reported.
- Automatic Windows verification is lost; Windows has to be checked manually on a real or virtual machine until cloud CI is re-evaluated.
