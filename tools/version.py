"""One version number for the whole app.

    python3 tools/version.py             print it (fails if the files disagree)
    python3 tools/version.py --check     same, quietly (used by tools/check.sh)
    python3 tools/version.py --set 0.2.0 write it everywhere, lockfiles included

The installer, the updater and the core all report this number, so the
places below must agree: the updater compares it with the release's, and a
mismatch would offer the same release again or never offer it.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SEMVER = re.compile(r"^\d+\.\d+\.\d+(-[0-9A-Za-z.-]+)?$")

# (file, regex with one group around the version)
PLACES = [
    ("src-tauri/tauri.conf.json", r'^  "version": "([^"]+)"'),
    ("src-tauri/Cargo.toml", r'^\[package\]\nname = "reglyph"\nversion = "([^"]+)"'),
    ("src-tauri/Cargo.lock", r'^name = "reglyph"\nversion = "([^"]+)"'),
    ("ui/package.json", r'^  "version": "([^"]+)"'),
    ("core/pyproject.toml", r'^\[project\]\nname = "reglyph-core"\nversion = "([^"]+)"'),
    ("core/uv.lock", r'^name = "reglyph-core"\nversion = "([^"]+)"'),
    ("core/src/reglyph_core/__init__.py", r'^__version__ = "([^"]+)"'),
    # what the READMEs call the current version
    ("README.zh-TW.md", r'^目前版本：\*\*([^（*]+)（'),
    ("README.md", r'^Current version: \*\*([^ *]+) \('),
]


def read() -> dict[str, str | None]:
    out = {}
    for rel, pat in PLACES:
        m = re.search(pat, (ROOT / rel).read_text(encoding="utf-8"), re.M)
        out[rel] = m.group(1) if m else None
    return out


def write(version: str) -> None:
    for rel, pat in PLACES:
        p = ROOT / rel
        s = p.read_text(encoding="utf-8")
        m = re.search(pat, s, re.M)
        if not m:
            raise SystemExit(f"version not found in {rel}")
        p.write_text(s[:m.start(1)] + version + s[m.end(1):], encoding="utf-8")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--set", metavar="X.Y.Z")
    ap.add_argument("--check", action="store_true")
    args = ap.parse_args()
    if args.set:
        if not SEMVER.match(args.set):
            raise SystemExit(f"not a semantic version: {args.set}")
        write(args.set)
    found = read()
    versions = set(found.values())
    if len(versions) != 1 or None in versions:
        for rel, v in found.items():
            print(f"  {v or 'MISSING':10s} {rel}", file=sys.stderr)
        print("version numbers disagree; fix with tools/version.py --set X.Y.Z", file=sys.stderr)
        return 1
    if not args.check:
        print(versions.pop())
    return 0


if __name__ == "__main__":
    sys.exit(main())
