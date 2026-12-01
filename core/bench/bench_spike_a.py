"""Spike A timings: hit test, in-memory edit + region preview, export.

Usage: uv run python bench/bench_spike_a.py [WORK_DIR]
"""

from __future__ import annotations

import gc
import importlib.util
import json
import statistics
import sys
import tempfile
import time
from pathlib import Path

import psutil
import pymupdf

from reglyph_core.document.pdf.mupdf_backend import PdfDocument

REPO = Path(__file__).resolve().parents[2]
TOTAL = "合計金額 NT$ 12,345.67 元"


def load_gen():
    spec = importlib.util.spec_from_file_location("gen_spike_a", REPO / "tools/gen_testset/gen_spike_a.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


def point(ann, page, ch):
    line = next(ln for ln in ann["pages"][page]["lines"] if ln["text"] == TOTAL)
    q = line["chars"][line["text"].index(ch)]["quad"]
    return (q[0][0] + q[1][0]) / 2, line["y"] + 0.3 * line["size"]


def ms(samples):
    s = sorted(samples)
    p95 = s[min(len(s) - 1, int(round(0.95 * (len(s) - 1))))]
    return f"p50 {statistics.median(s) * 1000:7.2f} ms   p95 {p95 * 1000:7.2f} ms   (n={len(s)})"


def bench(pdf: Path, ann: dict, out_dir: Path, n: int = 200) -> dict:
    res = {}
    t = time.perf_counter()
    d = PdfDocument(pdf)
    res["open"] = time.perf_counter() - t
    x, y = point(ann, 0, "3")

    t = time.perf_counter()
    hit = d.hit_test(0, x, y)
    res["hit_cold"] = time.perf_counter() - t

    warm = []
    for _ in range(n):
        t = time.perf_counter()
        hit = d.hit_test(0, x, y)
        warm.append(time.perf_counter() - t)
    res["hit_warm"] = warm

    x0, y0, x1, y1 = hit.glyph.quad.rect
    line_rect = (60, y0 - 4, 300, y1 + 4)
    prev = []
    for i in range(n):
        t = time.perf_counter()
        h = d.hit_test(0, x, y)
        d.replace_char(h, "5" if i % 2 == 0 else "3")
        d.render_clip(0, line_rect, dpi=192)
        prev.append(time.perf_counter() - t)
    res["click_edit_preview"] = prev

    full = []
    for _ in range(20):
        t = time.perf_counter()
        d.doc[0].get_pixmap(dpi=144)
        full.append(time.perf_counter() - t)
    res["page_render_144dpi"] = full

    t = time.perf_counter()
    d.save_as(out_dir / f"{pdf.stem}.bench-out.pdf")
    res["save_as"] = time.perf_counter() - t
    d.close()
    return res


def bench_300(pdf: Path, ann: dict, out_dir: Path) -> dict:
    src = pymupdf.open(pdf)
    big = pymupdf.open()
    while big.page_count < 300:
        big.insert_pdf(src, from_page=0, to_page=min(src.page_count, 300 - big.page_count) - 1)
    path = out_dir / f"{pdf.stem}.300p.pdf"
    big.save(str(path), garbage=3, deflate=True)
    big.close()
    gc.collect()
    rss0 = psutil.Process().memory_info().rss
    t = time.perf_counter()
    d = PdfDocument(path)
    open_t = time.perf_counter() - t
    x, y = point(ann, 0, "3")
    t = time.perf_counter()
    hit = d.hit_test(299, x, y)
    cold = time.perf_counter() - t
    t = time.perf_counter()
    d.replace_char(hit, "5")
    edit = time.perf_counter() - t
    t = time.perf_counter()
    d.save_as(out_dir / f"{pdf.stem}.300p.out.pdf")
    save = time.perf_counter() - t
    rss = psutil.Process().memory_info().rss - rss0
    d.close()
    return {"size_mb": path.stat().st_size / 1e6, "open": open_t, "hit_cold_p300": cold,
            "edit": edit, "save_as": save, "rss_delta_mb": rss / 1e6}


def main():
    work = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(tempfile.mkdtemp())
    gen = load_gen()
    pdfs = gen.generate(work)
    print(f"PyMuPDF {pymupdf.VersionBind} / MuPDF {pymupdf.VersionFitz}, Python {sys.version.split()[0]}")
    for kind, pdf in pdfs.items():
        ann = json.loads(pdf.with_suffix(".json").read_text("utf-8"))
        r = bench(pdf, ann, work)
        print(f"\n== {kind}")
        for k, v in r.items():
            print(f"  {k:22s} " + (ms(v) if isinstance(v, list) else f"{v * 1000:7.2f} ms"))
        b = bench_300(pdf, ann, work)
        print(f"  300 pages ({b['size_mb']:.1f} MB): open {b['open'] * 1000:.1f} ms, "
              f"cold hit p.300 {b['hit_cold_p300'] * 1000:.1f} ms, edit {b['edit'] * 1000:.1f} ms, "
              f"save_as {b['save_as'] * 1000:.0f} ms, RSS +{b['rss_delta_mb']:.0f} MB")


if __name__ == "__main__":
    main()
