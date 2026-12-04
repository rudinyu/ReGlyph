#!/usr/bin/env python3
"""Download the open-licensed fonts bundled with ReGlyph into fonts/bundled/.

    python3 tools/fetch_fonts.py

fonts/manifest.json pins every source URL and the SHA-256 of every file; a
download that does not match is discarded. Files already present and correct
are not downloaded again. Uses only the standard library.
"""

from __future__ import annotations

import hashlib
import io
import json
import sys
import tarfile
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / "fonts" / "manifest.json"
DEST = ROOT / "fonts" / "bundled"


def _ok(path: Path, sha: str) -> bool:
    return path.is_file() and hashlib.sha256(path.read_bytes()).hexdigest() == sha


def _download(url: str, sha: str) -> bytes:
    print(f"fetching {url}")
    with urllib.request.urlopen(url, timeout=300) as r:
        data = r.read()
    if hashlib.sha256(data).hexdigest() != sha:
        raise SystemExit(f"checksum mismatch: {url}")
    return data


def _write(name: str, data: bytes, sha: str) -> None:
    if hashlib.sha256(data).hexdigest() != sha:
        raise SystemExit(f"checksum mismatch: {name}")
    tmp = DEST / (name + ".part")
    tmp.write_bytes(data)
    tmp.replace(DEST / name)


def fetch() -> None:
    DEST.mkdir(parents=True, exist_ok=True)
    for source in json.loads(MANIFEST.read_text("utf-8"))["sources"]:
        files = source["files"]
        if all(_ok(DEST / f["name"], f["sha256"]) for f in files):
            continue
        data = _download(source["url"], source["sha256"])
        if source.get("archive"):
            with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as tar:
                for f in files:  # only the listed members, written under our own names
                    member = tar.extractfile(f["member"])
                    if member is None:
                        raise SystemExit(f"{source['url']}: no member {f['member']}")
                    _write(f["name"], member.read(), f["sha256"])
        else:
            _write(files[0]["name"], data, files[0]["sha256"])


if __name__ == "__main__":
    fetch()
    size = sum(p.stat().st_size for p in DEST.iterdir())
    print(f"bundled fonts ready in {DEST.relative_to(ROOT)} ({size / 1e6:.1f} MB)", file=sys.stderr)
