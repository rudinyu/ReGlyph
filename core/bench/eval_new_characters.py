"""How new Chinese characters in a scan look beside the ones that were there.

    uv run python bench/eval_new_characters.py [--jobs 5] [--fonts fonts.sqlite] [--save DIR] [--every 5] [--vertical] [--borrow]

Lines of made-up text are drawn and degraded like a scan, in several fonts, resolutions and
softnesses, and edited over the app's own path (OCR, raster.commit): one character for another, or
two more put in; with ``--vertical`` in columns, with ``--borrow`` characters that stand elsewhere on
the page, taken from there. The same page drawn with the new text, with the same blur and grain, is what the
edit should look like. At the new characters:

  darkness   the ink there over the ideal's (1: as heavy)
  depth      the darkest tones over the ideal's
  edges      the steepest edges over the ideal's (above 1: too sharp, below: too soft)
  rough      the finest detail, mostly grain, over the ideal's (above 1: speckled)
  ssim       likeness to the ideal (sigma 1)
  moved      the darkest tones over the ideal's, of the old characters pushed along by an insertion
"""

from __future__ import annotations

import argparse
import concurrent.futures as cf
import random
import sys
from collections import Counter
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).parents[2]
sys.path[:0] = [str(ROOT / "tools" / "gen_testset"), str(Path(__file__).parents[1])]
NEW = "新增法理工本名文地同要主核准期限件容共方"
BLURS = (0.3, 0.6, 1.0, 1.5)
DPIS = (150, 200, 300)
LINES = 6


def drawn(font, texts, size, blur, seed, tilt, vertical):
    """The page as scanned, and each character's place on it (x0, y0, x1, y1)."""
    from gen_vertical import draw_column

    from reglyph_core.render.text_renderer import FaceRef, RenderParams, composite, render

    shape, at = (int(size * (2.2 * len(texts) + 2)), int(size * 27)), []
    if vertical:
        g = np.full(shape[::-1], 255, np.float32)
        for i, t in enumerate(texts):
            cells = draw_column(g, font, t, size, shape[0] - size * (2.2 * i + 2.2), 2 * size)
            at.append([(x0 - 0.1 * size, y0, x1 + 0.1 * size, y1) for x0, y0, x1, y1 in cells])
    else:
        p = RenderParams(FaceRef(str(font[0]), font[1]), size, color=(25, 25, 25))
        img = np.full((*shape, 3), 255, np.uint8)
        for i, t in enumerate(texts):
            r, y = render(t, p), size * (2.2 * i + 2.2)
            img = composite(img, r, p, (2 * size, y))
            at.append([(2 * size + a, y - 0.95 * size, 2 * size + b, y + 0.2 * size)
                       for a, b in zip(r.char_x, [*r.char_x[1:], r.advance])])
        g = img[:, :, 0].astype(np.float32)
    h, w = g.shape
    m = cv2.getRotationMatrix2D((w / 2, h / 2), tilt, 1)
    if tilt:
        g = cv2.warpAffine(g, m, (w, h), flags=cv2.INTER_CUBIC, borderValue=255)
    g = cv2.GaussianBlur(g, (0, 0), blur) * 0.9 + 20
    g = g + np.random.default_rng(seed).normal(0, random.Random(seed).uniform(1, 5), g.shape)
    return np.clip(g, 0, 255).astype(np.uint8), [[(*(m @ (x0, y0, 1)), *(m @ (x1, y1, 1))) for x0, y0, x1, y1 in row]
                                                    for row in at]


def ssim(a, b):
    a, b = (cv2.GaussianBlur(v.astype(np.float32), (0, 0), 1.0) for v in (a, b))
    f = lambda v: cv2.GaussianBlur(v, (0, 0), 1.5)  # noqa: E731
    ma, mb = f(a), f(b)
    va, vb, ab = f(a * a) - ma * ma, f(b * b) - mb * mb, f(a * b) - ma * mb
    return float(((2 * ma * mb + 6.5) * (2 * ab + 58.5) / ((ma * ma + mb * mb + 6.5) * (va + vb + 58.5))).mean())


def edges(g):
    g = cv2.GaussianBlur(g.astype(np.float32), (0, 0), 0.6)  # not the grain
    return float(np.percentile(np.hypot(cv2.Sobel(g, cv2.CV_32F, 1, 0), cv2.Sobel(g, cv2.CV_32F, 0, 1)), 95))


def rough(g):
    g = g.astype(np.float32)
    return float(np.std(g - cv2.medianBlur(g, 3)))


def run(cases, fonts, save, vertical, borrow):
    from bench.eval_vertical_edit import client
    from gen_vertical import sentence
    from opencc import OpenCC

    c, tmp = client(fonts)
    call = lambda m, **k: c.call(m, timeout=300, **k)  # noqa: E731
    out, simple = [], OpenCC("t2s")
    try:
        for script, font, dpi, blur in cases:
            key = f"{script}|{font[0].name}|{dpi}|{blur}"
            rng = random.Random(key)
            size, tilt, seed = rng.uniform(10.5, 13) * dpi / 72, rng.uniform(-0.6, 0.6), rng.randrange(1 << 30)
            old, new, where = [], [], []
            texts = [sentence(rng, 15).rstrip("。，")[:18] for _ in range(LINES)]
            for i, t in enumerate(texts):
                others = "".join(texts[:i] + texts[i + 1:]) if borrow else NEW
                others = sorted({v for v in others if "\u4e00" <= v <= "\u9fff" and v not in t + "一二三"})
                han = [k for k, ch in enumerate(t) if "\u4e00" <= ch <= "\u9fff" and 1 < k < len(t) - 2]
                k, add = rng.choice(han), "".join(rng.sample(others, 2 if i % 2 else 1))
                n = t[:k] + add + t[k + (i % 2 == 0):]
                if script == "zh-Hans":
                    t, n = simple.convert(t), simple.convert(n)
                old.append(t), new.append(n), where.append((k, len(add)))
            page, _ = drawn(font, old, size, blur, seed, tilt, vertical)
            want, at = drawn(font, new, size, blur, seed, tilt, vertical)
            name = key.replace("|", "-").replace(".", "_")
            src = (Path(save) if save else tmp) / f"{name}.png"
            cv2.imwrite(str(src), page)
            doc = call("session.open", path=str(src))["result"]["doc_id"]
            lines = call("ocr.page", doc_id=doc, page=0)["result"]["lines"]
            done = {}
            for i, (t, n) in enumerate(zip(old, new)):
                ln = next((x for x in lines if x["text"] == t), None)
                if ln is None:
                    continue  # misread: another matter
                r = call("raster.commit", doc_id=doc, page=0, line=ln, text=n, page_glyphs="read" if borrow else "off")
                done[i] = r["result"]["status"] if "result" in r else r["error"]["message"]
            to = src.with_name(f"{name}-edited.png")
            call("session.save_as", doc_id=doc, path=str(to))
            call("session.close", doc_id=doc)
            got = cv2.imread(str(to), 0)
            if save:
                cv2.imwrite(str(src.with_name(f"{name}-ideal.png")), want)
            for i, status in done.items():
                e = {"key": key, "script": script, "font": font[0].name, "dpi": dpi, "blur": blur, "add": i % 2 == 1,
                     "status": status}
                out.append(e)
                if status != "ok":
                    continue
                k, n = where[i]
                last = at[i][k + n - 1]
                box = slice(int(at[i][k][1]), int(last[3]) + 1), slice(int(at[i][k][0]), int(last[2]) + 1)
                a, b = got[box], want[box]
                paper = float(np.median(want[want > 180]))
                ink = lambda v: np.clip(paper - v.astype(np.float32) - 12, 0, None)  # noqa: E731
                e.update(darkness=float(ink(a).sum() / ink(b).sum()), edges=edges(a) / edges(b), ssim=ssim(a, b),
                         rough=rough(a) / rough(b),
                         depth=float((paper - np.percentile(a, 3)) / (paper - np.percentile(b, 3))))
                if len(at[i]) > k + n + 1 and n == 2:
                    p, q = at[i][k + n], at[i][-1]
                    rest = slice(int(p[1]), int(q[3]) + 1), slice(int(p[0]) + 1, int(q[2]) + 1)
                    e["moved"] = float((paper - np.percentile(got[rest], 3)) / (paper - np.percentile(want[rest], 3)))
    finally:
        c.close()
    return out


def main() -> None:
    from gen_vertical import FONTS

    ap = argparse.ArgumentParser()
    ap.add_argument("--jobs", type=int, default=5)
    ap.add_argument("--fonts", help="a font index (fonts.sqlite) to use instead of looking at every font again")
    ap.add_argument("--save", type=Path)
    ap.add_argument("--every", type=int, default=1, help="only every n-th page (5 still covers every kind)")
    ap.add_argument("--vertical", action="store_true")
    ap.add_argument("--borrow", action="store_true")
    a = ap.parse_args()
    if a.save:
        a.save.mkdir(parents=True, exist_ok=True)
    cases = [(s, f, d, b) for s, fs in FONTS.items() for f in fs if f[0].exists() for d in DPIS for b in BLURS][::a.every]
    with cf.ProcessPoolExecutor(a.jobs) as pool:
        rows = [e for part in pool.map(run, [cases[i::a.jobs] for i in range(a.jobs)], [a.fonts] * a.jobs,
                                       [a.save and str(a.save)] * a.jobs, [a.vertical] * a.jobs,
                                       [a.borrow] * a.jobs) for e in part]
    ok = [e for e in rows if e["status"] == "ok"]
    print(f"{len(cases) * LINES} lines, {len(rows)} read and edited, {len(ok)} done")
    for why, n in Counter(e["status"] for e in rows if e["status"] != "ok").most_common():
        print(f"not done: {n} {why}")

    def show(label, part):
        if part:
            of = {m: [e[m] for e in part if m in e]
                  for m in ("darkness", "depth", "edges", "rough", "ssim", "moved")}
            print(f"{label:<34}{len(part):>4}  " + "  ".join(
                f"{m} {np.median(v):.2f} ({np.percentile(v, 10):.2f}-{np.percentile(v, 90):.2f})"
                for m, v in of.items() if v))

    show("all", ok)
    for by in ("add", "font", "dpi", "blur"):
        for v in sorted({e[by] for e in ok}):
            show(f"{by} {v}", [e for e in ok if e[by] == v])
    for d in DPIS:
        for b in BLURS:
            show(f"  {d} dpi, blur {b}", [e for e in ok if e["dpi"] == d and e["blur"] == b])


if __name__ == "__main__":
    main()
