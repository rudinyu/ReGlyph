"""Pages of vertical Chinese for the tests of ADR 0022, drawn from made-up text.

Each page is degraded like a scan (blur, grain, tilt), at 150, 200 or 300 dpi.
index.json gives every column's text, its characters' boxes (before the tilt)
and the tilt. ``kind``:

* ``vertical``  columns, right to left, in the ``vert`` forms of the font;
* ``turned``    a horizontal page lying on its side: not vertical writing;
* ``numbers``   narrow table columns, one short number below another: the same.

Usage:
    uv run --project core python tools/gen_testset/gen_vertical.py OUT_DIR [--pages 4] [--seed 7]
"""

from __future__ import annotations

import argparse
import json
import random
from pathlib import Path

import cv2
import numpy as np
from gen_dataset import CJK_FONTS, GOV_WORDS, TC_WORDS

ROOT = Path(__file__).parents[2]
FONTS = {
    "zh-Hant": [(ROOT / "fonts/bundled/NotoSerifCJKtc-Regular.otf", 0), (ROOT / "fonts/bundled/NotoSansCJKtc-Regular.otf", 0),
                *CJK_FONTS["zh-Hant"]],
    "zh-Hans": [(Path("/System/Library/Fonts/Supplemental/Songti.ttc"), 0), *CJK_FONTS["zh-Hans"]],
}
NUMERALS = "〇一二三四五六七八九"


def sentence(rng: random.Random, n: int) -> str:
    """About ``n`` characters of words, Chinese numerals and full-width marks."""
    out = ""
    if rng.random() < 0.3:
        out = rng.choice("一二三四五六七八九十") + "、"
    while len(out) < n - 2:
        r = rng.random()
        if r < 0.12:
            out += rng.choice("一二三四五六七八九") + rng.choice(["月", "年", "日", "號", "樓", "十"])
        elif r < 0.2:
            a, b = rng.choice(["「」", "（）", "『』"])
            out += a + rng.choice(GOV_WORDS) + b
        else:
            out += rng.choice(TC_WORDS + GOV_WORDS)
        if rng.random() < 0.18 and len(out) < n - 4:
            out += rng.choice("，、：；")
    return out + (rng.choice("。。，") if rng.random() < 0.7 else "")


def draw_column(img: np.ndarray, font: tuple[Path, int], text: str, size: float, cx: float, top: float,
                color: int = 25) -> list[list[float]]:
    """Draw ``text`` down from ``top`` around ``cx``; each character's cell."""
    import freetype
    import uharfbuzz as hb

    face = hb.Face(hb.Blob.from_file_path(str(font[0])), font[1])
    buf = hb.Buffer()
    buf.add_str(text)
    buf.guess_segment_properties()
    buf.direction = "ttb"
    hb.shape(hb.Font(face), buf, {"vert": True})
    k, ft = size / face.upem, freetype.Face(str(font[0]), font[1])
    ft.set_char_size(int(size * 64))
    y, cells = top, []
    for info, pos in zip(buf.glyph_infos, buf.glyph_positions):
        ft.load_glyph(info.codepoint, freetype.FT_LOAD_NO_HINTING | freetype.FT_LOAD_RENDER)
        bm = ft.glyph.bitmap
        if bm.rows:
            a = np.array(bm.buffer, np.uint8).reshape(bm.rows, bm.pitch)[:, :bm.width].astype(np.float32) / 255
            r = int(round(y - pos.y_offset * k - ft.glyph.bitmap_top))
            c = int(round(cx + pos.x_offset * k + ft.glyph.bitmap_left))
            part = img[r:r + a.shape[0], c:c + a.shape[1]]
            part[:] = part * (1 - a) + color * a
        cells.append([cx - size / 2, y, cx + size / 2, y - pos.y_advance * k])
        y -= pos.y_advance * k
    return cells


def degrade(img: np.ndarray, rng: random.Random, dpi: int, tilt: float) -> np.ndarray:
    h, w = img.shape
    if tilt:
        img = cv2.warpAffine(img, cv2.getRotationMatrix2D((w / 2, h / 2), tilt, 1), (w, h), flags=cv2.INTER_CUBIC,
                             borderValue=255)
    img = cv2.GaussianBlur(img, (0, 0), rng.uniform(0.4, 0.9) * dpi / 200)
    grain = np.random.default_rng(rng.randrange(1 << 30)).normal(0, rng.uniform(1, 7), img.shape)
    return np.clip(img * 0.9 + 20 + grain, 0, 255).astype(np.uint8)


def main(out: Path, pages: int, seed: int) -> list[dict]:
    from opencc import OpenCC

    out.mkdir(parents=True, exist_ok=True)
    simplified, index = OpenCC("t2s"), []
    for script, fonts in FONTS.items():
        for f, font in enumerate(fonts):
            if not font[0].exists():
                continue
            for dpi in (150, 200, 300):
                for n in range(pages):
                    rng = random.Random(f"{seed}|{script}|{f}|{dpi}|{n}")
                    size, lead = rng.uniform(10.5, 16) * dpi / 72, rng.uniform(1.35, 2.0)
                    kind = "vertical" if n < pages - 1 or f else ("turned" if dpi != 200 else "numbers")
                    cols = rng.randint(6, 9)
                    if kind == "numbers":
                        texts = ["".join(rng.choice("0123456789") for _ in range(rng.randint(5, 9))) for _ in range(cols)]
                    else:
                        texts = [sentence(rng, rng.randint(6, 22)) for _ in range(cols)]
                    if script == "zh-Hans":
                        texts = [simplified.convert(t) for t in texts]
                    m = 2 * size
                    w, h = int(2 * m + cols * size * lead), int(2 * m + 25 * size)
                    tilt = rng.choice([0.0, rng.uniform(-1.2, 1.2)])
                    img, lines = np.full((h, w), 255, np.float32), []
                    if kind == "turned":  # drawn upright on a wide page, then laid on its side
                        from reglyph_core.render.text_renderer import FaceRef, RenderParams, composite, render

                        wide = np.full((w, h, 3), 255, np.uint8)
                        for i, t in enumerate(texts):
                            p = RenderParams(FaceRef(str(font[0]), font[1]), size)
                            wide = composite(wide, render(t, p), p, (m, m + size + i * size * lead))
                        img = np.rot90(wide[:, :, 0], rng.choice([1, 3])).astype(np.float32).copy()
                    else:
                        for i, t in enumerate(texts):
                            cx = w - m - size / 2 - i * size * lead
                            lines.append({"text": t, "cells": draw_column(img, font, t, size, cx, m)})
                    name = f"{script}-{f}-{dpi}-{n}.png"
                    cv2.imwrite(str(out / name), degrade(img, rng, dpi, tilt))
                    index.append({"file": name, "kind": kind, "script": script, "font": font[0].name, "dpi": dpi,
                                  "tilt": tilt, "size_px": size, "lines": lines})
    (out / "index.json").write_text(json.dumps(index, ensure_ascii=False, indent=1), "utf-8")
    return index


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("out", type=Path)
    ap.add_argument("--pages", type=int, default=4)
    ap.add_argument("--seed", type=int, default=7)
    a = ap.parse_args()
    print(len(main(a.out, a.pages, a.seed)), "pages")
