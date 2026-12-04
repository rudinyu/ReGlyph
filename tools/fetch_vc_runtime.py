#!/usr/bin/env python3
"""Take the Visual C++ runtime DLLs out of Microsoft's redistributable.

    python3 tools/fetch_vc_runtime.py DEST_DIR [--cache DIR]

For the Windows folder built on macOS (ADR 0005): PyMuPDF and ONNX Runtime need
msvcp140.dll and msvcp140_1.dll, which Windows does not come with. The installer
is downloaded from Microsoft, never run; it and every file taken from it are
pinned by SHA-256. Distributing the files is covered by the Visual Studio license
terms ("Distributable Code"), not by an open-source license: see the ADR.
Needs bsdtar (macOS has it; Debian: libarchive-tools).
"""

from __future__ import annotations

import argparse
import hashlib
import shutil
import struct
import subprocess
import sys
import tempfile
import urllib.request
from pathlib import Path

VERSION = "14.44.35211.0"
# the address https://aka.ms/vs/17/release/vc_redist.x64.exe led to, which names its own hash
SHA = "cc0ff0eb1dc3f5188ae6300faef32bf5beeba4bdd6e8e445a9184072096b713b"
URL = ("https://download.visualstudio.microsoft.com/download/pr/e9604e21-4b79-4096-a4b3-1b63d4b55b4d/"
       f"{SHA.upper()}/VC_redist.x64.exe")
# name inside the installer's cabinets -> (name to write, SHA-256)
FILES = {
    "msvcp140.dll_amd64": ("msvcp140.dll", "0f885b509a685d2bbfa652fed26b5fb31d88fbdab0a978c641d1c7b8aa460aa9"),
    "msvcp140_1.dll_amd64": ("msvcp140_1.dll", "bfad5aef4c63a669e3c140655cdfdf395b6c979b400a447bd5dcb65ed8826c3d"),
    # the embeddable Python has its own, older copies: keep the set from one release
    "vcruntime140.dll_amd64": ("vcruntime140.dll", "d5e4d9a3e835fa679450145d6a7d94e36573a509317111904d9b3712c30d9066"),
    "vcruntime140_1.dll_amd64": ("vcruntime140_1.dll",
                                 "1f2d41c4aa5db0bc33ebf7b66d72943a817d7ce6cbe880502a9403823633093f"),
}
LICENSE = ("u4", "VC-RUNTIME-LICENSE.rtf", "8099dc3cf9502c335da829e5c755948a12e3e6de490eb492a99deb673d883d8b")


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def cabinets(data: bytes):
    """Every cabinet inside ``data``, outermost first."""
    i = 0
    while (i := data.find(b"MSCF\0\0\0\0", i)) >= 0:
        size = struct.unpack_from("<I", data, i + 8)[0]
        if 36 < size <= len(data) - i:
            yield data[i:i + size]
            i += size
        else:
            i += 4


def unpack(cab: bytes, into: Path) -> None:
    into.mkdir()
    (into / ".cab").write_bytes(cab)
    subprocess.run(["bsdtar", "-xf", str(into / ".cab"), "-C", str(into)], check=True, capture_output=True)


def extract(installer: bytes, dest: Path) -> None:
    wanted = {src: out for src, out in FILES.items()}
    wanted[LICENSE[0]] = LICENSE[1:]
    found: dict[str, bytes] = {}
    with tempfile.TemporaryDirectory() as tmp:
        n = 0
        for cab in cabinets(installer):
            outer = Path(tmp) / str(n)
            unpack(cab, outer)
            n += 1
            # the installer's cabinet holds the packages' own cabinets
            inner = [p for p in outer.iterdir() if p.name != ".cab" and p.read_bytes()[:4] == b"MSCF"]
            dirs = [outer]
            for p in inner:
                try:
                    unpack(p.read_bytes(), Path(tmp) / str(n))
                except subprocess.CalledProcessError:
                    continue  # an update package for an old Windows, nothing wanted in it
                dirs.append(Path(tmp) / str(n))
                n += 1
            for d in dirs:
                for src, (name, sha) in wanted.items():
                    f = d / src
                    if name not in found and f.is_file() and _sha(f.read_bytes()) == sha:
                        found[name] = f.read_bytes()
    missing = sorted(name for name, _ in wanted.values() if name not in found)
    if missing:
        raise SystemExit(f"not in the installer with the recorded checksum: {', '.join(missing)}")
    dest.mkdir(parents=True, exist_ok=True)
    for name, data in found.items():
        (dest / name).write_bytes(data)


def installer(cache: Path) -> bytes:
    f = cache / "VC_redist.x64.exe"
    if f.is_file() and _sha(f.read_bytes()) == SHA:
        return f.read_bytes()
    print(f"fetching {URL}")
    with urllib.request.urlopen(URL, timeout=300) as r:
        data = r.read()
    if _sha(data) != SHA:
        raise SystemExit(f"checksum mismatch: {URL}")
    cache.mkdir(parents=True, exist_ok=True)
    f.write_bytes(data)
    return data


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("dest", type=Path)
    ap.add_argument("--cache", type=Path, default=Path(__file__).resolve().parents[1] / ".cache" / "vc_runtime")
    args = ap.parse_args()
    if not shutil.which("bsdtar"):
        raise SystemExit("bsdtar is needed to read the installer")
    with tempfile.TemporaryDirectory() as tmp:
        extract(installer(args.cache), Path(tmp) / "out")
        args.dest.mkdir(parents=True, exist_ok=True)
        for f in (Path(tmp) / "out").iterdir():
            shutil.copyfile(f, args.dest / f.name)
    print(f"Visual C++ runtime {VERSION} -> {args.dest}", file=sys.stderr)


if __name__ == "__main__":
    main()
