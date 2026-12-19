"""Build a plugin file (ADR 0010).

    uv run --project core python tools/build_plugin.py formula OUT_DIR   write ReGlyph-formula-X.Y.Z.rgplugin
    uv run --project core python tools/build_plugin.py formula --write   ... and note its SHA-256 in known.json
    uv run --project core python tools/build_plugin.py formula --check   fail when known.json does not name it

The file holds plugins/NAME, the packages it names in plugin.json, taken from
core's environment in the locked versions, and the models it names (from models/,
made by tools/convert_models; the layout plugin, ADR 0015). The same sources always give the same
bytes: names in order, one fixed time, nothing compressed (zlib's output differs
between versions). After a change raise the version in plugin.json; a version
that was released keeps its line in known.json.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.metadata as md
import io
import json
import re
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
KNOWN = ROOT / "core" / "src" / "reglyph_core" / "plugins" / "known.json"
SKIP = ("__pycache__", ".data")


def _locked() -> dict[str, str]:
    text = (ROOT / "core" / "uv.lock").read_text("utf-8")
    return dict(re.findall(r'\[\[package\]\]\nname = "([^"]+)"\nversion = "([^"]+)"', text))


def _license(name: str) -> tuple[str, str]:
    sys.path.insert(0, str(ROOT / "tools"))
    from license_audit import ALIASES, spdx_ok

    d = md.distribution(name)
    lic = d.metadata.get("License-Expression") or ALIASES.get((d.metadata.get("License") or "").strip().lower(), "")
    if not lic:
        for c in d.metadata.get_all("Classifier") or []:
            lic = lic or ALIASES.get(c.split("::")[-1].strip().lower(), "")
    if not spdx_ok(lic):
        raise SystemExit(f"{name}: the licence {lic or '(none given)'} does not go with ReGlyph's")
    texts = [Path(f.locate()).read_text("utf-8") for f in d.files or [] if "LICENSE" in f.name.upper()]
    return lic, "\n\n".join(texts)


def build(name: str) -> tuple[dict, bytes]:
    src = ROOT / "plugins" / name
    manifest = json.loads((src / "plugin.json").read_text("utf-8"))
    files: dict[str, bytes] = {}
    for f in sorted(src.rglob("*")):
        if f.is_file() and "__pycache__" not in f.parts and f.name != ".DS_Store":
            files[f.relative_to(src).as_posix()] = f.read_bytes()
    lock, notes = _locked(), []
    for pkg in manifest["packages"]:
        d = md.distribution(pkg)
        if d.version != lock.get(pkg):
            raise SystemExit(f"{pkg} {d.version} is installed, {lock.get(pkg)} is locked: run uv sync --project core")
        lic, text = _license(pkg)
        notes.append(f"{'=' * 72}\n{pkg} {d.version} - {lic}\n{d.metadata.get('Home-page') or ''}\n\n{text or lic + ' licence; no licence file is shipped with the package.'}\n")
        for f in d.files or []:
            path = f.as_posix()
            # of the package's own records only METADATA, where it looks up its version: the
            # others tell how it was installed here
            if path.startswith("..") or any(s in path for s in SKIP) or (".dist-info/" in path and not path.endswith("/METADATA")):
                continue
            files[path] = Path(f.locate()).read_bytes()
    for m in manifest.get("models", []):
        path = ROOT / "models" / m
        if not path.is_file():
            raise SystemExit(f"missing models/{m}: run tools/convert_models/convert.py first")
        files[f"{manifest['module']}/{m}"] = path.read_bytes()
    # (the formula plugin's notice is written as it always was, so that its file stays the same)
    notices = manifest.get("notices") or [{"title": "STIX Two Math (font) - OFL-1.1",
                                           "file": "reglyph_formula/LICENSE-STIXTwo.txt"}]
    files["LICENSES.txt"] = (f"The {name} plugin of ReGlyph: AGPL-3.0-or-later, see https://github.com/rudinyu/ReGlyph\n\n"
                             + "\n".join(notes)
                             + "".join("=" * 72 + f"\n{n['title']}\n\n" + (src / n["file"]).read_text("utf-8")
                                       for n in notices)).encode()
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_STORED) as z:
        for path in sorted(files):
            info = zipfile.ZipInfo(path, (2020, 1, 1, 0, 0, 0))
            info.create_system, info.external_attr = 3, 0o100644 << 16
            z.writestr(info, files[path])
    return manifest, buf.getvalue()


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("name")
    ap.add_argument("out", nargs="?", type=Path)
    ap.add_argument("--write", action="store_true")
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args()
    manifest, data = build(a.name)
    sha, version = hashlib.sha256(data).hexdigest(), manifest["version"]
    known = json.loads(KNOWN.read_text("utf-8")) if KNOWN.exists() else {}
    if a.write:
        known.setdefault(a.name, {})[version] = sha
        KNOWN.write_text(json.dumps(known, indent=1, sort_keys=True) + "\n", "utf-8")
    elif known.get(a.name, {}).get(version) != sha:
        print(f"{a.name} {version} is {sha}, known.json says {known.get(a.name, {}).get(version)}: "
              "raise the version if it was released, then run with --write", file=sys.stderr)
        return 1
    if a.out:
        a.out.mkdir(parents=True, exist_ok=True)
        f = a.out / f"ReGlyph-{a.name}-{version}.rgplugin"
        f.write_bytes(data)
        print(f, len(data), sha)
    return 0


if __name__ == "__main__":
    sys.exit(main())
