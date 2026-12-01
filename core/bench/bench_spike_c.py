"""Spike C: PP-OCRv5 ONNX recognition accuracy (Traditional / Simplified) and speed.

Usage:
    uv run python bench/bench_spike_c.py TESTSET_DIR [--out results.json]

TESTSET_DIR comes from tools/gen_testset/gen_spike_c.py.

Metrics
* CER = edit distance / reference length, after removing spaces from both
  sides (PP-OCR drops inter-script spaces; spacing is restored by layout, not OCR).
* Cross-script substitutions: reference char c recognised as its counterpart in
  the other script (e.g. 體 -> 体). ReGlyph must never do this silently.
"""

from __future__ import annotations

import argparse
import collections
import json
import statistics
import time
from pathlib import Path

import cv2
import numpy as np
import opencc

from reglyph_core.ocr.ppocr_onnx import PpOcrDetector, PpOcrRecognizer

MODELS = Path(__file__).resolve().parents[2] / "models"
T2S, S2T = opencc.OpenCC("t2s"), opencc.OpenCC("s2t")


def align(ref: str, hyp: str) -> tuple[int, list[tuple[str, str]]]:
    """Levenshtein distance and the list of substitutions (ref_char, hyp_char)."""
    n, m = len(ref), len(hyp)
    d = np.zeros((n + 1, m + 1), np.int32)
    d[:, 0] = np.arange(n + 1)
    d[0, :] = np.arange(m + 1)
    for i in range(1, n + 1):
        for j in range(1, m + 1):
            d[i, j] = min(d[i - 1, j] + 1, d[i, j - 1] + 1, d[i - 1, j - 1] + (ref[i - 1] != hyp[j - 1]))
    subs = []
    i, j = n, m
    while i > 0 and j > 0:
        if d[i, j] == d[i - 1, j - 1] + (ref[i - 1] != hyp[j - 1]):
            if ref[i - 1] != hyp[j - 1]:
                subs.append((ref[i - 1], hyp[j - 1]))
            i, j = i - 1, j - 1
        elif d[i, j] == d[i - 1, j] + 1:
            i -= 1
        else:
            j -= 1
    return int(d[n, m]), subs


def is_cross_script(ref: str, hyp: str, script: str) -> bool:
    if script == "zh-Hant":
        return T2S.convert(ref) == hyp and ref != hyp
    return S2T.convert(ref) == hyp and ref != hyp


def pct(xs, p):
    s = sorted(xs)
    return s[min(len(s) - 1, round(p / 100 * (len(s) - 1)))]


def accuracy(rec: PpOcrRecognizer, samples: list[dict], root: Path) -> dict:
    groups: dict[tuple, list[int]] = collections.defaultdict(lambda: [0, 0, 0, 0])  # edits, ref chars, lines, exact
    cross = collections.Counter()
    worst = collections.Counter()
    for s in samples:
        img = cv2.imread(str(root / s["file"]))
        hyp = rec.recognize(img).text.replace(" ", "")
        ref = s["text"].replace(" ", "")
        dist, subs = align(ref, hyp)
        for r, h in subs:
            if is_cross_script(r, h, s["script"]):
                cross[(s["script"], r, h)] += 1
            worst[(r, h)] += 1
        for key in [("all",), (s["script"],), (s["script"], f"{s['dpi']}dpi"),
                    (s["script"], f"{s['dpi']}dpi", "degraded" if s["degraded"] else "clean"),
                    (s["script"], s["font"])]:
            g = groups[key]
            g[0] += dist
            g[1] += len(ref)
            g[2] += 1
            g[3] += int(dist == 0)
    table = {" / ".join(k): {"cer_pct": round(100 * v[0] / v[1], 2), "line_acc_pct": round(100 * v[3] / v[2], 1),
                             "lines": v[2], "chars": v[1]} for k, v in sorted(groups.items())}
    return {"groups": table,
            "cross_script_substitutions": [{"script": k[0], "ref": k[1], "hyp": k[2], "n": n}
                                           for k, n in cross.most_common()],
            "cross_script_total": sum(cross.values()),
            "top_confusions": [{"ref": r, "hyp": h, "n": n} for (r, h), n in worst.most_common(15)]}


def speed(model: str, samples: list[dict], root: Path, providers, threads, n=150) -> dict:
    t = time.perf_counter()
    rec = PpOcrRecognizer(MODELS / f"{model}.onnx", MODELS / f"{model}.dict.txt", providers, threads)
    load = time.perf_counter() - t
    picks = [s for s in samples if s["dpi"] == 300 and not s["degraded"]][:n]
    imgs = [cv2.imread(str(root / s["file"])) for s in picks]
    t = time.perf_counter()
    rec.recognize(imgs[0])  # first inference (includes provider compilation)
    first = time.perf_counter() - t
    lat = []
    for im in imgs:
        t = time.perf_counter()
        rec.recognize(im)
        lat.append(time.perf_counter() - t)
    widths = [im.shape[1] * 48 / im.shape[0] for im in imgs]
    return {"model": model, "providers": providers, "threads": threads or "default",
            "load_ms": round(load * 1000, 1), "first_ms": round(first * 1000, 1),
            "p50_ms": round(statistics.median(lat) * 1000, 2), "p95_ms": round(pct(lat, 95) * 1000, 2),
            "max_ms": round(max(lat) * 1000, 2), "n": len(lat),
            "median_line_chars": statistics.median(len(s["text"]) for s in picks),
            "median_input_width_px": round(statistics.median(widths))}


def det_speed(model: str, providers, threads, n=30) -> dict:
    det = PpOcrDetector(MODELS / f"{model}.onnx", providers, threads)
    rng = np.random.default_rng(0)
    out = {}
    for label, (h, w) in {"region_160x640": (160, 640), "page_960": (960, 680)}.items():
        img = (rng.random((h, w, 3)) * 255).astype(np.uint8)
        det.prob_map(img)
        lat = []
        for _ in range(n):
            t = time.perf_counter()
            det.prob_map(img)
            lat.append(time.perf_counter() - t)
        out[label] = {"p50_ms": round(statistics.median(lat) * 1000, 2), "p95_ms": round(pct(lat, 95) * 1000, 2)}
    return {"model": model, "providers": providers, "threads": threads or "default", **out}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("testset", type=Path)
    ap.add_argument("--out", type=Path)
    ap.add_argument("--skip-accuracy", action="store_true")
    a = ap.parse_args()
    samples = json.loads((a.testset / "labels.json").read_text("utf-8"))["samples"]
    res: dict = {"samples": len(samples)}
    cpu, coreml = ["CPUExecutionProvider"], ["CoreMLExecutionProvider", "CPUExecutionProvider"]

    res["speed_rec"] = []
    for model in ("PP-OCRv5_server_rec", "PP-OCRv5_mobile_rec"):
        for prov, thr in ((cpu, None), (cpu, 4), (cpu, 1), (coreml, None)):
            try:
                r = speed(model, samples, a.testset, prov, thr)
            except Exception as e:  # noqa: BLE001
                r = {"model": model, "providers": prov, "threads": thr, "error": f"{type(e).__name__}: {e}"[:300]}
            print(json.dumps(r, ensure_ascii=False))
            res["speed_rec"].append(r)
    res["speed_det"] = []
    for model in ("PP-OCRv5_server_det", "PP-OCRv5_mobile_det"):
        for prov in (cpu, coreml):
            try:
                r = det_speed(model, prov, None)
            except Exception as e:  # noqa: BLE001
                r = {"model": model, "providers": prov, "error": f"{type(e).__name__}: {e}"[:300]}
            print(json.dumps(r, ensure_ascii=False))
            res["speed_det"].append(r)

    if not a.skip_accuracy:
        for model in ("PP-OCRv5_server_rec", "PP-OCRv5_mobile_rec"):
            rec = PpOcrRecognizer(MODELS / f"{model}.onnx", MODELS / f"{model}.dict.txt")
            t = time.perf_counter()
            res[f"accuracy_{model}"] = acc = accuracy(rec, samples, a.testset)
            print(f"\n== {model} accuracy ({time.perf_counter() - t:.0f} s)")
            for k, v in acc["groups"].items():
                print(f"  {k:45s} CER {v['cer_pct']:6.2f}%  line {v['line_acc_pct']:5.1f}%  (n={v['lines']})")
            print("  cross-script substitutions:", acc["cross_script_total"], acc["cross_script_substitutions"][:10])
            print("  top confusions:", acc["top_confusions"][:10])
    if a.out:
        a.out.write_text(json.dumps(res, ensure_ascii=False, indent=1), "utf-8")


if __name__ == "__main__":
    main()
