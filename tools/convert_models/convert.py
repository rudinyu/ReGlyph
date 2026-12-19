"""Download PP-OCRv5 and PP-DocLayout Paddle inference models and convert them to ONNX.

Build-time only (architecture plan section 5): PaddlePaddle never ships; the
app only carries the .onnx files and ONNX Runtime.

Outputs (git-ignored except the manifest):
    models/src/<name>/            downloaded Paddle files (untrusted input)
    models/<name>.onnx            converted model
    models/<name>.dict.txt        recogniser character dictionary (rec only)
    models/manifest.json          source URL, revision, SHA-256, licence
    models/layout.json            how the core runs the layout model (ADR 0015)

Usage:
    cd tools/convert_models && uv run python convert.py [--models NAME ...]
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import time
import urllib.request
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parents[2]
MODELS = REPO / "models"
HF = "https://huggingface.co"
ALL = ["PP-OCRv5_server_rec", "PP-OCRv5_mobile_rec", "PP-OCRv5_server_det", "PP-OCRv5_mobile_det",
       "PP-DocLayout_plus-L"]
# the layout model (ADR 0015): plus-L, as S and M found next to nothing on faxed scans
LAYOUT = "PP-DocLayout_plus-L"
FILES = ["inference.json", "inference.pdiparams", "inference.yml", "config.json"]
OPSET = 14

# Builds must be reproducible offline: forbid Polygraphy/paddle2onnx from
# pip-installing anything at run time (they otherwise try, incl. NVIDIA's index).
os.environ["POLYGRAPHY_AUTOINSTALL_DEPS"] = "0"


def sha256(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def fetch_json(url: str) -> dict:
    with urllib.request.urlopen(url, timeout=60) as r:
        return json.load(r)


def download(name: str) -> tuple[Path, str]:
    info = fetch_json(f"{HF}/api/models/PaddlePaddle/{name}")
    rev = info["sha"]
    dst = MODELS / "src" / name
    dst.mkdir(parents=True, exist_ok=True)
    for f in FILES:
        out = dst / f
        if not out.exists():
            url = f"{HF}/PaddlePaddle/{name}/resolve/{rev}/{f}"
            tmp = out.with_suffix(out.suffix + ".part")
            urllib.request.urlretrieve(url, tmp)
            tmp.rename(out)
    return dst, rev


def convert(name: str, src: Path) -> Path:
    import paddle2onnx

    out = MODELS / f"{name}.onnx"
    paddle2onnx.export(str(src / "inference.json"), str(src / "inference.pdiparams"), str(out),
                       opset_version=OPSET, enable_onnx_checker=True, enable_optimize=True)
    return out


def zero_denormals(path: Path) -> int:
    """Set the weights below float32's smallest normal number (about 1.2e-38) to 0.

    A quarter of the server recogniser's weights are such denormals. CPUs without a
    fast path for them (an Intel Core i5 of 2010 here) took 90 to 170 s for one line
    instead of 1.6 s, and ONNX Runtime's session.set_denormal_as_zero did not help on
    every computer. As 0 they change nothing: the text and the confidences read from
    the test lines are exactly the same. Gives the number of weights set to 0."""
    import numpy as np
    import onnx
    from onnx import numpy_helper

    model = onnx.load(str(path))
    zeroed = 0
    for t in model.graph.initializer:
        a = numpy_helper.to_array(t)
        if a.dtype != np.float32:
            continue
        tiny = (a != 0) & (np.abs(a) < np.finfo(np.float32).tiny)
        if tiny.any():
            zeroed += int(tiny.sum())
            b = a.copy()
            b[tiny] = 0
            t.CopyFrom(numpy_helper.from_array(b, t.name))
    if zeroed:
        onnx.save(model, str(path))
    return zeroed


def write_layout(name: str, cfg: dict) -> None:
    """models/layout.json: the labels and the input the core gives the layout model."""
    pre = {p["type"]: p for p in cfg["Preprocess"]}
    size = pre["Resize"]["target_size"]
    spec = {"onnx": f"{name}.onnx", "labels": cfg["label_list"], "size": size,
            "normalise": pre["NormalizeImage"].get("norm_type", "mean_std") != "none",
            "im_shape": cfg.get("arch") == "DETR", "source": f"{HF}/PaddlePaddle/{name}", "license": "Apache-2.0"}
    (MODELS / "layout.json").write_text(json.dumps(spec, ensure_ascii=False, indent=1) + "\n", "utf-8")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--models", nargs="*", default=ALL)
    ap.add_argument("--zero-denormals-only", action="store_true",
                    help="only zero the denormal weights of models converted before (no download)")
    a = ap.parse_args()
    manifest_path = MODELS / "manifest.json"
    manifest = json.loads(manifest_path.read_text()) if manifest_path.exists() else {"models": {}}
    if a.zero_denormals_only:
        for name in a.models:
            entry, out = manifest["models"][name], MODELS / f"{name}.onnx"
            n = zero_denormals(out)
            entry.update(onnx_sha256=sha256(out), onnx_bytes=out.stat().st_size,
                         converted_with=f"paddle2onnx (opset {OPSET}), denormal weights set to 0",
                         denormals_zeroed=entry.get("denormals_zeroed", 0) + n)
            print(f"{name}: {n} denormal weights set to 0")
        manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=1) + "\n", "utf-8")
        return
    for name in a.models:
        t = time.perf_counter()
        src, rev = download(name)
        out = convert(name, src)
        zeroed = zero_denormals(out)
        cfg = yaml.safe_load((src / "inference.yml").read_text("utf-8"))
        entry = {
            "source": f"{HF}/PaddlePaddle/{name}",
            "revision": rev,
            "license": "Apache-2.0",
            "converted_with": f"paddle2onnx (opset {OPSET}), denormal weights set to 0",
            "inputs_sha256": {f: sha256(src / f) for f in FILES},
            "onnx": out.name,
            "onnx_sha256": sha256(out),
            "onnx_bytes": out.stat().st_size,
            "denormals_zeroed": zeroed,
        }
        post = cfg.get("PostProcess", {})
        if "character_dict" in post:
            d = MODELS / f"{name}.dict.txt"
            d.write_text("\n".join(post["character_dict"]) + "\n", "utf-8")
            entry["dict"] = d.name
            entry["dict_size"] = len(post["character_dict"])
            entry["dict_sha256"] = sha256(d)
        entry["preprocess"] = cfg.get("PreProcess") or cfg.get("Preprocess")
        manifest["models"][name] = entry
        if name == LAYOUT:
            write_layout(name, cfg)
        print(f"{name}: {out.stat().st_size / 1e6:.1f} MB in {time.perf_counter() - t:.1f} s")
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=1) + "\n", "utf-8")


if __name__ == "__main__":
    main()
