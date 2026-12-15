# Local check specification: first version (for implementers)

[繁體中文](../ci-spec.md)

Status: implemented in `tools/check.sh` (2026-12-01). The script was written by an AI agent, under the user's explicit override of the project's model rule, limited to this script; later changes return to the project's rules.

## Decision

**Checks run on the developer's computer; cloud CI such as GitHub Actions is not used.** Reason: cloud runners often fail for environmental reasons (network, runner image changes, missing local fonts), and this project's tests depend on local test fonts and OCR models. The cloud build pipeline of section 15 (packaging, signing, notarization, cross-platform) is to be re-evaluated before release.

## Goals

One command runs all checks needed before merging a PR, with a clear result (success or failure), and:

- **Never "everything skipped but shown as success"**: `core/tests` currently calls `pytest.skip` when test fonts or OCR models are missing. In local check mode any skip must fail the check and say what is missing and how to add it.
- **No disturbance to the user**: opens no GUI window and takes no focus; long work runs at lower priority (for example `nice`) with limited parallelism, not saturating the CPU.
- **The checks themselves use no network**: for missing fonts or models only say how to get them (`tools/convert_models/convert.py`, font download sources); no automatic download. The only network action is "report to GitHub" below, which sends only status and summary text.
- **No source changes**: only read and build; no automatic formatting or rewriting.

## Entry point

- One script, for example `tools/check.sh` (macOS); a Windows (PowerShell) version can come later.
- Options: `--fast` (only Python tests and type checks, skipping Rust); the default is the full check.
- Exit code 0 if everything passes, otherwise non-zero; finally print a summary of each step's result and time.
- `--no-report`: run locally only, without reporting to GitHub.
- Optional git `pre-push` hook: enabled by the user (for example `git config core.hooksPath`), not installed by default.

## Steps

1. **Environment preflight**: confirm uv, pnpm, Node and cargo (rustup path `/opt/homebrew/opt/rustup/bin`) exist with locked versions; confirm test fonts (`REGLYPH_TEST_FONT_DIR`, default `~/Library/Fonts`) and the models and dictionary under `models/` exist. When models exist compare SHA-256 with `models/manifest.json`. Fail if anything is missing and list the commands to fix it.
2. **versions**: `python3 tools/version.py --check`; fail if the version numbers of shell, UI, core and lockfiles disagree. **core**: `uv sync --locked`; `uv run pytest -q`, failing on any skip (parse the JUnit report). Then **schema**: `python -m reglyph_core.rpc.schema ../ui/src/rpc/protocol.gen.ts --check`; fail if the generated TypeScript types are stale (section 15, "RPC schema matches TypeScript types").
3. **ui**: skip installation if `node_modules/.pnpm/lock.yaml` equals `pnpm-lock.yaml`; otherwise `pnpm install --frozen-lockfile --offline` (pnpm 12's supply-chain check fails offline with an insufficient cache, in which case suggest a normal install), `pnpm typecheck`, `pnpm test` (vitest), `pnpm build`.
4. **tauri**: `cargo clippy --locked --all-targets -- -D warnings` (needs `ui/dist` from step 3) and `cargo test --locked -- --test-threads=1` (some tests change environment variables and must run sequentially). No `tauri build` and no app launch; packaging is done separately by `packaging/build_app.sh`. Then **licenses**: `python3 tools/license_audit.py --quiet`; fail if the license of any component in the installer is incompatible with AGPL-3.0 or cannot be determined (section 16; exceptions in `tools/license_overrides.json`).

5. **Report to GitHub**: see the next section.

## Reporting to GitHub (commit status)

The result should appear on the PR automatically, by setting a commit status on the checked commit with `gh api` (`POST /repos/{owner}/{repo}/statuses/{sha}`).

- **context**: fixed as `reglyph/local-check` (`reglyph/local-check-fast` with `--fast`, so a fast check is not taken for the full one).
- **Timing**: `pending` at start, `success` or `failure` at end; `error` if the script is interrupted (Ctrl-C, errors).
- **description**: a summary within 140 characters, such as "core 49 passed · ui ok · tauri ok · 3m12s · macOS arm64"; on failure name the first failed step. Only step results; never file contents, document text or personal information beyond local paths (offline and privacy principles of section 16).
- **Report only clean commits**: with uncommitted changes, or untracked files not ignored, the result does not represent the commit, so it is not reported (shown locally with a notice).
- **Commit not yet pushed**: GitHub accepts only commits that exist on the remote. If `HEAD` is not yet on `origin`, store the result in `.git/reglyph-check/<sha>.json` and send it on the next run or with `tools/check.sh --report-pending`. In the `pre-push` hook case the push happens after the hook ends, so it is also stored first and sent after the push.
- **Failure does not affect the exit code**: if `gh` is not logged in, offline or the API errors, print a warning and keep the pending record; success or failure of the check is still given by the exit code.
- **Permissions**: the user's existing `gh auth` login; no new token and no token written to any file.
- **Merge rule (optional, the user decides)**: set `reglyph/local-check` as a required check for `main` in GitHub branch protection. The script does not change repository settings.

## Not in this version

- ruff / mypy / eslint: the project has no configuration yet; add configuration before adding the checks.
- The SBOM is produced only at release (`packaging/release.sh`); the local check does the license audit only.
- The 300-page scroll benchmark of Spike B (needs a GUI), the accuracy benchmark `core/bench/bench_spike_c.py` (about 4 minutes) and the scan rebuild measurement `core/bench/spike_d_rebuild.py` (15–35 s per page): remain manual.

## Done when

- The full check passes on this Mac without opening any window.
- Removing any test font or model makes the check fail with how to fix it, instead of skipping and succeeding.
- After running on the latest commit of PR #1, the PR page shows the `reglyph/local-check` status; nothing is reported with an unclean tree; unpushed commits can be reported after pushing.
- The decision is recorded in `docs/adr/0001-local-checks-instead-of-cloud-ci.md` and noted in section 15.
