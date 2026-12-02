"""Performance benchmark for the core's hot paths (architecture plan section 14).

    cd core && uv run --offline python ../tools/bench.py [--save] [--json]

Measures, on synthetic inputs with known answers:
  tile        render + encode one 1024 px text tile (median of 15)
  fit         inverse rendering of one line, one face (median of 3)
  match       font matching of one line against the test fonts (median of 3)
  match_latin the same for a Latin line (compared word by word)

Timings depend on the machine, so the baseline is per machine: ``--save``
writes it to the cache directory, and later runs compare against it and exit
with status 3 when anything is more than 15 % slower. Uses the same test
fonts as the local check (REGLYPH_TEST_FONT_DIR, default ~/Library/Fonts).
"""

from __future__ import annotations

import argparse
import json
import os
import statistics
import sys
import tempfile
import time
from pathlib import Path

import numpy as np
import pymupdf

from reglyph_core.render.inverse import fit
from reglyph_core.render.text_renderer import FaceRef, RenderParams, composite, render
from reglyph_core.rpc.server import default_cache_dir
from reglyph_core.workers.tiles import TileSpec, render_tile

FONTS = Path(os.environ.get("REGLYPH_TEST_FONT_DIR", Path.home() / "Library" / "Fonts"))
SANS, KAI = FONTS / "SourceHanSansTC-Regular.otf", FONTS / "TW-Kai-98_1.ttf"
TEXT = "合計金額 NT$ 12,345.67 元"
REGRESSION = 0.15


def _median_ms(f, n: int) -> float:
    f()  # warm-up (caches, lazy imports)
    out = []
    for _ in range(n):
        t = time.perf_counter()
        f()
        out.append((time.perf_counter() - t) * 1000)
    return statistics.median(out)


def bench_tile(work: Path) -> float:
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    y = 40
    while y < 820:
        page.insert_text((36, y), "The quick brown fox jumps over the lazy dog 0123456789. " * 2, fontsize=9)
        y += 12
    src = work / "tile.pdf"
    doc.save(src)
    cache = work / "tiles"
    n = [0]

    def once():
        n[0] += 1  # a new revision each time: never served from the cache
        render_tile(TileSpec(str(src), "bench", 0, 2.5, 0, 0, 1024, "png", n[0]), str(cache))

    return _median_ms(once, 15)


LATIN = "Invoice Payment Total Amount 12,345.67"


def _scene(truth: RenderParams, at=(30.3, 72.6), text: str = TEXT):
    bg = np.full((110, 900, 3), (235, 240, 245), np.uint8)
    r = render(text, truth)
    img = composite(bg, r, truth, at)
    img = np.clip(img + np.random.default_rng(1).normal(0, 4.0, img.shape), 0, 255).astype(np.uint8)
    chars = [(ch, (at[0] + r.char_x[i], 10, at[0] + (r.char_x[i + 1] if i + 1 < len(text) else r.advance), 100))
             for i, ch in enumerate(text)]
    return img, chars


def bench_fit() -> float:
    truth = RenderParams(FaceRef(str(SANS)), 46, h_scale=0.9, tracking_px=2.5, rotation_deg=1.2,
                         blur_sigma=0.9, color=(30, 30, 140))
    img, chars = _scene(truth)
    return _median_ms(lambda: fit(img, TEXT, chars, truth.face), 3)


def bench_match(work: Path) -> tuple[float, float]:
    import cv2

    from reglyph_core.fonts.index import FontIndex
    from reglyph_core.fonts.match import CharBox, match

    d = work / "fonts"
    d.mkdir()
    for f in (SANS, KAI):
        (d / f.name).symlink_to(f)
    idx = FontIndex(work / "f.sqlite", [d])
    idx.rebuild()
    out = []
    for text, script in ((TEXT, "zh-Hant"), (LATIN, "und")):
        img, chars = _scene(RenderParams(FaceRef(str(KAI)), 42, color=(20, 20, 20)), text=text)
        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
        # Latin keeps its spaces: words are what it is compared by
        boxes = [CharBox(ch, tuple(int(round(v)) for v in box)) for ch, box in chars
                 if script == "und" or not ch.isspace()]
        out.append(_median_ms(lambda: match(idx, gray, boxes, script), 3))
    return out[0], out[1]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--save", action="store_true", help="store these results as this machine's baseline")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()
    if not SANS.exists() or not KAI.exists():
        print(f"test fonts missing in {FONTS} (see docs/dependencies.md)", file=sys.stderr)
        return 1
    with tempfile.TemporaryDirectory() as w:
        work = Path(w)
        match_ms, match_latin_ms = bench_match(work)
        res = {"tile_ms": bench_tile(work), "fit_ms": bench_fit(), "match_ms": match_ms,
               "match_latin_ms": match_latin_ms}
    base_file = default_cache_dir().parent / "bench-baseline.json"
    base = json.loads(base_file.read_text()) if base_file.exists() else {}
    slow = [k for k, v in res.items() if k in base and v > base[k] * (1 + REGRESSION)]
    if args.json:
        print(json.dumps({"results": res, "baseline": base, "regressions": slow}, indent=1))
    else:
        for k, v in res.items():
            ref = f"  (baseline {base[k]:.1f}, {100 * (v / base[k] - 1):+.0f} %)" if k in base else ""
            print(f"{k:14s} {v:8.1f}{ref}{'  SLOWER' if k in slow else ''}")
    if args.save:
        base_file.parent.mkdir(parents=True, exist_ok=True)
        base_file.write_text(json.dumps(res, indent=1))
        print(f"baseline saved to {base_file}", file=sys.stderr)
    return 3 if slow and not args.save else 0


if __name__ == "__main__":
    sys.exit(main())
