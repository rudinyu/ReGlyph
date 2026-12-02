"""License audit and SBOM for everything ReGlyph ships (architecture plan sections 15-16).

    python3 tools/license_audit.py [--sbom OUT.cdx.json] [--target TRIPLE] [--quiet]

Collects the components that end up in an installer:
  * Python runtime dependencies of core/ (uv export --no-dev, metadata from core/.venv)
  * Rust crates of src-tauri/ for the target platform (cargo metadata, normal dependencies)
  * JavaScript production dependencies of ui/ (pnpm licenses --prod)
  * bundled OCR models (models/manifest.json) and extra components in tools/license_overrides.json

Every license is reduced to an SPDX expression and checked against the
AGPL-3.0 compatibility table of plan section 16: an expression passes when
each AND-term has at least one allowed OR-alternative. Unknown or
incompatible licenses (for example GPL-2.0-only) fail the audit unless
tools/license_overrides.json gives the reason they are acceptable.

Exit status: 0 = all compatible, 1 = something needs attention. Works offline.
"""

from __future__ import annotations

import argparse
import json
import platform
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OVERRIDES = ROOT / "tools" / "license_overrides.json"

# Compatible with distribution under AGPL-3.0-or-later (plan section 16).
ALLOWED = {
    "MIT", "MIT-0", "Apache-2.0", "BSD-2-Clause", "BSD-3-Clause", "0BSD", "ISC", "Zlib", "Unicode-3.0",
    "Unicode-DFS-2016", "CC0-1.0", "BSL-1.0", "MPL-2.0", "PSF-2.0", "Python-2.0", "Unlicense", "BlueOak-1.0.0",
    "CDLA-Permissive-2.0", "HPND", "FTL", "OFL-1.1", "LGPL-2.1-or-later", "LGPL-3.0-only", "LGPL-3.0-or-later",
    "GPL-2.0-or-later", "GPL-3.0-only", "GPL-3.0-or-later", "AGPL-3.0-only", "AGPL-3.0-or-later",
}
EXCEPTIONS = {"LLVM-exception", "Classpath-exception-2.0", "Bootloader-exception"}

# Free-text license fields seen in Python metadata -> SPDX.
ALIASES = {
    "mit": "MIT", "mit license": "MIT", "apache 2.0": "Apache-2.0", "apache-2.0": "Apache-2.0",
    "apache license 2.0": "Apache-2.0", "apache software license": "Apache-2.0",
    "apache license, version 2.0": "Apache-2.0", "bsd-3-clause": "BSD-3-Clause", "3-clause bsd license": "BSD-3-Clause",
    "new bsd license": "BSD-3-Clause", "bsd-2-clause": "BSD-2-Clause", "isc": "ISC", "isc license": "ISC",
    "psf-2.0": "PSF-2.0", "python software foundation license": "PSF-2.0", "mpl-2.0": "MPL-2.0",
    "mozilla public license 2.0 (mpl 2.0)": "MPL-2.0",
}

TOKEN = re.compile(r"\(|\)|[A-Za-z0-9.+\-]+")


def spdx_ok(expr: str) -> bool:
    """Evaluate an SPDX expression: OR = any side allowed, AND = both, WITH = the
    license (the exception only adds permissions)."""
    toks = [t for t in TOKEN.findall(expr.replace("/", " OR "))]
    pos = 0

    def peek():
        return toks[pos] if pos < len(toks) else None

    def take():
        nonlocal pos
        pos += 1
        return toks[pos - 1]

    def primary() -> bool:
        t = take()
        if t == "(":
            v = or_expr()
            if take() != ")":
                raise ValueError("unbalanced parentheses")
            return v
        ok = t in ALLOWED
        if peek() == "WITH":
            take()
            ok = ok and take() in EXCEPTIONS
        return ok

    def and_expr() -> bool:
        v = primary()
        while peek() == "AND":
            take()
            v = primary() and v
        return v

    def or_expr() -> bool:
        v = and_expr()
        while peek() == "OR":
            take()
            v = and_expr() or v
        return v

    if not toks:
        return False
    try:
        v = or_expr()
    except (IndexError, ValueError):
        return False
    return v and pos == len(toks)


def _run(cmd: list[str], cwd: Path) -> str:
    return subprocess.run(cmd, cwd=cwd, check=True, capture_output=True, text=True).stdout


def python_components() -> list[dict]:
    req = _run(["uv", "export", "--project", "core", "--no-dev", "--frozen", "--no-hashes",
                "--format", "requirements-txt", "--quiet"], ROOT)
    pins = [ln.split(";")[0].strip() for ln in req.splitlines() if "==" in ln and not ln.startswith(("#", " "))]
    code = ("import importlib.metadata as md, json, sys\n"
            "out = {}\n"
            "for n in json.loads(sys.argv[1]):\n"
            "    m = md.metadata(n)\n"
            "    out[n] = {'expr': m.get('License-Expression'), 'license': m.get('License'),\n"
            "              'classifiers': [c for c in m.get_all('Classifier') or [] if c.startswith('License ::')]}\n"
            "print(json.dumps(out))\n")
    names = [p.split("==")[0] for p in pins]
    meta = json.loads(_run(["uv", "run", "--project", "core", "--offline", "--quiet", "python", "-c", code,
                            json.dumps(names)], ROOT))
    comps = []
    for pin in pins:
        name, ver = pin.split("==")
        m = meta.get(name, {})
        lic = m.get("expr") or ""
        if not lic and m.get("license"):
            lic = ALIASES.get(m["license"].strip().lower(), "")
        if not lic and len(m.get("classifiers", [])) == 1:
            lic = ALIASES.get(m["classifiers"][0].split("::")[-1].strip().lower(), "")
        comps.append({"ecosystem": "pypi", "name": name, "version": ver, "license": lic,
                      "purl": f"pkg:pypi/{name.lower()}@{ver}"})
    return comps


def host_triple() -> str:
    out = _run(["rustc", "-vV"], ROOT)
    return next(ln.split(": ")[1] for ln in out.splitlines() if ln.startswith("host: "))


def rust_components(target: str) -> list[dict]:
    meta = json.loads(_run(["cargo", "metadata", "--format-version", "1", "--locked", "--offline",
                            "--filter-platform", target], ROOT / "src-tauri"))
    pkgs = {p["id"]: p for p in meta["packages"]}
    nodes = {n["id"]: n for n in meta["resolve"]["nodes"]}
    root = meta["resolve"]["root"]
    seen, stack = set(), [root]
    while stack:  # follow normal (shipped) dependencies only, not build or dev ones
        nid = stack.pop()
        if nid in seen:
            continue
        seen.add(nid)
        for d in nodes[nid]["deps"]:
            if any(k["kind"] is None for k in d["dep_kinds"]):
                stack.append(d["pkg"])
    comps = []
    for nid in sorted(seen - {root}, key=lambda i: (pkgs[i]["name"], pkgs[i]["version"])):
        p = pkgs[nid]
        comps.append({"ecosystem": "cargo", "name": p["name"], "version": p["version"],
                      "license": p.get("license") or "", "purl": f"pkg:cargo/{p['name']}@{p['version']}"})
    return comps


def js_components() -> list[dict]:
    data = json.loads(_run(["pnpm", "licenses", "list", "--prod", "--json"], ROOT / "ui"))
    comps = []
    for lic, items in data.items():
        for it in items:
            for ver in it["versions"]:
                comps.append({"ecosystem": "npm", "name": it["name"], "version": ver,
                              "license": it.get("license") or lic, "purl": f"pkg:npm/{it['name']}@{ver}"})
    return sorted(comps, key=lambda c: (c["name"], c["version"]))


def model_components() -> list[dict]:
    man = json.loads((ROOT / "models" / "manifest.json").read_text())
    return [{"ecosystem": "model", "name": name, "version": m.get("revision", "")[:12], "license": m.get("license", ""),
             "purl": f"pkg:generic/{name}@{m.get('revision', '')}", "type": "machine-learning-model"}
            for name, m in sorted(man["models"].items())]


def audit(comps: list[dict], overrides: dict) -> list[str]:
    problems = []
    for c in comps:
        key = f"{c['ecosystem']}/{c['name']}"
        ov = overrides.get(key)
        if ov:
            c["license"] = ov.get("license", c["license"])
            if ov.get("accept"):
                c["note"] = ov["accept"]
                continue
        if not spdx_ok(c["license"]):
            problems.append(f"{key} {c['version']}: {c['license'] or 'no license metadata'}")
    return problems


def sbom(comps: list[dict], version: str) -> dict:
    def comp(c):
        out = {"type": c.get("type", "library"), "name": c["name"], "version": c["version"], "purl": c["purl"]}
        if c["license"] and c["license"] != "NOASSERTION":
            out["licenses"] = [{"expression": c["license"]}]
        if c.get("note"):
            out["properties"] = [{"name": "reglyph:license-note", "value": c["note"]}]
        return out

    return {
        "bomFormat": "CycloneDX", "specVersion": "1.5", "version": 1,
        "metadata": {"component": {"type": "application", "name": "ReGlyph", "version": version,
                                   "licenses": [{"expression": "AGPL-3.0-or-later"}]}},
        "components": [comp(c) for c in comps],
    }


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--sbom", help="write a CycloneDX 1.5 JSON SBOM here")
    ap.add_argument("--target", help="Rust target triple (default: this machine)")
    ap.add_argument("--quiet", action="store_true")
    args = ap.parse_args()
    overrides = json.loads(OVERRIDES.read_text()) if OVERRIDES.exists() else {}
    extra = [dict(c, ecosystem=c.get("ecosystem", "generic")) for c in overrides.pop("_extra", [])]
    comps = (python_components() + rust_components(args.target or host_triple()) + js_components()
             + model_components() + extra)
    problems = audit(comps, overrides)
    if args.sbom:
        version = json.loads((ROOT / "src-tauri" / "tauri.conf.json").read_text())["version"]
        Path(args.sbom).write_text(json.dumps(sbom(comps, version), indent=1, ensure_ascii=False) + "\n")
    if not args.quiet:
        counts = {}
        for c in comps:
            counts[c["ecosystem"]] = counts.get(c["ecosystem"], 0) + 1
        print(f"{len(comps)} components ({', '.join(f'{k} {v}' for k, v in counts.items())}) on "
              f"{platform.system()}")
    for p in problems:
        print(f"license problem: {p}", file=sys.stderr)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
