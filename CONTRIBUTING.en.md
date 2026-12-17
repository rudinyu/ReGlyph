# Contributing to ReGlyph

[繁體中文](CONTRIBUTING.md)

ReGlyph is released under AGPL-3.0-or-later. The design reference is [`docs/architecture-plan.md`](docs/en/architecture-plan.md); a change that departs from the design must also update the plan or add an ADR in `docs/adr/`.

## DCO (Developer Certificate of Origin)

This project uses **no CLA**; it uses [DCO 1.1](https://developercertificate.org/) instead. Every commit needs a sign-off stating that you have the right to submit the changes under the project's license:

```
Signed-off-by: Your Name <you@example.com>
```

`git commit -s` adds it automatically. The name and email must match the commit author.

## Before submitting

- Run `tools/check.sh`. It runs the checks offline on your machine and reports the result to GitHub as `reglyph/local-check`; `main` requires this check to pass before merging (see ADR 0001).
- When adding a third-party dependency, confirm that its license is compatible with AGPL-3.0 and record it in [`docs/dependencies.md`](docs/en/dependencies.md). Incompatible licenses such as GPL-2.0-only are not allowed, and operating-system proprietary fonts must not be bundled.
- UI strings must be provided in zh-TW, zh-CN and en-US. A new message of the core that users can see also needs its translation in the zh-TW and zh-CN tables in `ui/src/i18n/core/`.
- Traditional Chinese must never be silently converted to Simplified (or the reverse); OpenCC conversion can only be turned on by the user.
- Do not add any upload, telemetry or cloud-service dependency; all features must work offline.
