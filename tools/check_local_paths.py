#!/usr/bin/env python3
"""Fail when files to be published name the build machine's home or project folder.

    python3 tools/check_local_paths.py PATH...

Looks through folders, .zip and .tar.gz files, and the paths compiled into
Python byte code. A DMG is compressed too: check the .app it is made from.
"""

from __future__ import annotations

import io
import os
import sys
import tarfile
import zipfile
from pathlib import Path


# Accounts of build services and containers: third-party wheels are built under
# the same names, so finding them says nothing about this build.
GENERIC = {"", "/", "/root", "/work", "/src", "/Users/runner", "/home/runner"}
ROOT = Path(__file__).resolve().parents[1]


def private_folders() -> list[str]:
    folders = (os.path.expanduser("~").rstrip("/\\"), str(ROOT))
    return [f for f in dict.fromkeys(folders) if f not in GENERIC]


def needles(folders: list[str]) -> list[bytes]:
    forms = {x for f in folders for x in (f, f.replace("/", "\\"))}
    return [f.encode(enc) for f in sorted(forms) for enc in ("utf-8", "utf-16-le")]


def _scan(name: str, data: bytes, wanted: list[bytes]):
    if any(w in data for w in wanted):
        yield name
    if name.endswith(".zip"):
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            for i in z.infolist():
                if not i.is_dir():
                    yield from _scan(f"{name}!{i.filename}", z.read(i), wanted)
    elif name.endswith(".tar.gz"):
        with tarfile.open(fileobj=io.BytesIO(data)) as t:
            for m in t:
                if m.isfile():
                    yield from _scan(f"{name}!{m.name}", t.extractfile(m).read(), wanted)


def find(paths: list[str], folders: list[str]) -> list[str]:
    wanted = needles(folders)
    hits: list[str] = []
    for root in map(Path, paths):
        if not root.exists():
            raise SystemExit(f"check_local_paths: no such file: {root}")
        for p in sorted(root.rglob("*")) if root.is_dir() else [root]:
            if p.is_symlink():
                if any(f in os.readlink(p) for f in folders):
                    hits.append(str(p))
            elif p.is_file():
                hits += _scan(str(p), p.read_bytes(), wanted)
    return hits


def main() -> int:
    folders = private_folders()
    if not folders:
        print("check_local_paths: only generic build folders here; nothing checked")
        return 0
    hits = find(sys.argv[1:], folders)
    for h in hits[:30]:
        print(f"  names a build folder: {h}")
    if hits:
        print(f"check_local_paths: {len(hits)} file(s) name a build folder", file=sys.stderr)
        return 1
    print("check_local_paths: ok")
    return 0


if __name__ == "__main__":
    sys.exit(main())
