"""Write the update manifest (latest.json) that installed apps check.

    python3 tools/updater_manifest.py MANIFEST --version 0.2.0 --platform darwin-aarch64 \
        --artifact ReGlyph.app.tar.gz --sig ReGlyph.app.tar.gz.sig [--notes "..."] [--repo owner/name]

Adds (or replaces) one platform's entry; run it once per platform build and
publish the merged file with the release. The download URL points at the
release asset of the same name on GitHub (`releases/download/vX.Y.Z/`). The
merged file is then uploaded to the fixed release named ``updater``, which is
the app's updater endpoint (`releases/download/updater/latest.json`).
Platforms: darwin-aarch64, darwin-x86_64, windows-x86_64, linux-x86_64.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

PLATFORMS = {"darwin-aarch64", "darwin-x86_64", "windows-x86_64", "linux-x86_64"}
DEFAULT_REPO = "rudinyu/ReGlyph"


def add(manifest: dict, version: str, platform: str, asset: str, signature: str, repo: str,
        notes: str | None = None) -> dict:
    if platform not in PLATFORMS:
        raise ValueError(f"unknown platform {platform}")
    if manifest and manifest.get("version") != version:
        raise ValueError(f"manifest is for {manifest.get('version')}, not {version}")
    out = dict(manifest) if manifest else {"version": version, "notes": "", "pub_date": "", "platforms": {}}
    out["pub_date"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    if notes is not None:
        out["notes"] = notes
    out["platforms"] = dict(out["platforms"])
    out["platforms"][platform] = {
        "signature": signature.strip(),
        "url": f"https://github.com/{repo}/releases/download/v{version}/{asset}",
    }
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("manifest")
    ap.add_argument("--version", required=True)
    ap.add_argument("--platform", required=True, choices=sorted(PLATFORMS))
    ap.add_argument("--artifact", required=True, help="the update package (its file name becomes the asset name)")
    ap.add_argument("--sig", required=True, help="its .sig file from the Tauri build")
    ap.add_argument("--notes")
    ap.add_argument("--repo", default=DEFAULT_REPO)
    a = ap.parse_args()
    path = Path(a.manifest)
    current = json.loads(path.read_text()) if path.exists() else {}
    m = add(current, a.version, a.platform, Path(a.artifact).name, Path(a.sig).read_text(), a.repo, a.notes)
    path.write_text(json.dumps(m, indent=1) + "\n")
    print(f"{path}: {', '.join(sorted(m['platforms']))}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
