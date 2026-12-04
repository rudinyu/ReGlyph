#!/usr/bin/env python3
"""Fail when files to be published name the build machine's home folder.

    uv run --project core --group packaging python tools/check_local_paths.py PATH...

Looks through folders, .zip and .tar.gz files, and inside PyInstaller
executables (whose modules are compressed). A DMG is compressed too: check the
.app it is made from.
"""

from __future__ import annotations

import io
import marshal
import os
import sys
import tarfile
import tempfile
import types
import zipfile
from pathlib import Path


def needles(home: str) -> list[bytes]:
    forms = {home, home.replace("/", "\\")}
    return [f.encode(enc) for f in sorted(forms) for enc in ("utf-8", "utf-16-le")]


def _code_paths(code: types.CodeType):
    yield code.co_filename
    for c in code.co_consts:
        if isinstance(c, types.CodeType):
            yield from _code_paths(c)


def _pyinstaller(name: str, path: Path, wanted: list[bytes]):
    """Compressed members of a PyInstaller executable, when ``path`` is one."""
    from PyInstaller.archive.readers import ArchiveReadError, CArchiveReader

    try:
        archive = CArchiveReader(str(path))
    except ArchiveReadError:
        return
    for entry, info in archive.toc.items():
        if info[-1] == "z":  # the archive of Python modules
            pyz = archive.open_embedded_archive(entry)
            for module in pyz.toc:
                code = pyz.extract(module)
                if isinstance(code, types.CodeType):
                    data = "\n".join(_code_paths(code)).encode()
                    if any(w in data for w in wanted):
                        yield f"{name}!{module}"
        else:
            data = archive.extract(entry)
            if isinstance(data, types.CodeType):
                data = marshal.dumps(data)
            if data and any(w in data for w in wanted):
                yield f"{name}!{entry}"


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
    elif data[:4] in (b"\xcf\xfa\xed\xfe", b"\xca\xfe\xba\xbe") or data[:2] == b"MZ" or data[:4] == b"\x7fELF":
        if b"MEI\014\013\012\013\016" in data:  # PyInstaller's archive marker
            with tempfile.TemporaryDirectory() as d:
                p = Path(d) / "exe"
                p.write_bytes(data)
                yield from _pyinstaller(name, p, wanted)


def find(paths: list[str], home: str) -> list[str]:
    wanted = needles(home)
    hits: list[str] = []
    for root in map(Path, paths):
        if not root.exists():
            raise SystemExit(f"check_local_paths: no such file: {root}")
        for p in sorted(root.rglob("*")) if root.is_dir() else [root]:
            if p.is_symlink():
                if home in os.readlink(p):
                    hits.append(str(p))
            elif p.is_file():
                hits += _scan(str(p), p.read_bytes(), wanted)
    return hits


def main() -> int:
    home = os.path.expanduser("~").rstrip("/\\")
    if len(home) < 5:  # "/" or "/root": too common a string to mean anything
        print(f"check_local_paths: home folder {home!r} is not distinctive; nothing checked")
        return 0
    hits = find(sys.argv[1:], home)
    for h in hits[:30]:
        print(f"  names the home folder: {h}")
    if hits:
        print(f"check_local_paths: {len(hits)} file(s) name the home folder", file=sys.stderr)
        return 1
    print("check_local_paths: ok")
    return 0


if __name__ == "__main__":
    sys.exit(main())
