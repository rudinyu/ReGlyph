"""Pages of paragraphs for step 3 of ADR 0022 (text pushed on to the next line), from made-up text.

Each page is a heading and three paragraphs of two to five lines, some with a first line
that stands in, degraded like a scan. ``kind``: ``vertical`` (columns, right to left),
``horizontal``, ``english``, or ``form``: short lines of a form, one below the other, that
make no paragraph. index.json gives every paragraph's lines.

Usage:
    uv run --project core python tools/gen_testset/gen_paragraph.py OUT_DIR [--pages 2] [--seed 7]
"""

from __future__ import annotations

import argparse
import json
import random
from pathlib import Path

import cv2
import numpy as np
from gen_vertical import FONTS, degrade, draw_column, sentence

KINDS = ["vertical", "horizontal", "english", "form"]
WORDS = ("the application must be signed by owner and returned within ten days of this notice any change in address "
         "should reported to office which keeps records for five years after last payment has been made").split()
LABELS = ["姓名", "電話", "地址", "統一編號", "申請日期", "承辦人", "備註", "金額"]


def words(rng: random.Random, n: int) -> str:
    out = []
    while sum(len(w) + 1 for w in out) < n:
        out.append(rng.choice(WORDS) if rng.random() > 0.08 else str(rng.randint(10, 2030)))
    return " ".join(out).capitalize() + "."


def lines_of(text: str, widths: list[float], box: float, first: float) -> list[str]:
    from reglyph_core.text.wrap import wrap

    a, b = wrap(text, widths, box - first)[0]
    out, rest, w = [text[a:b]], text[b:], widths[b:]
    return [t.strip() for t in out + [rest[a:b] for a, b in wrap(rest, w, box) if rest]]


def main(out: Path, pages: int, seed: int) -> list[dict]:
    from opencc import OpenCC

    from reglyph_core.render.text_renderer import FaceRef, RenderParams, composite, render

    out.mkdir(parents=True, exist_ok=True)
    simplified, index = OpenCC("t2s"), []
    for script, fonts in FONTS.items():
        for f, font in enumerate(fonts):
            if not font[0].exists():
                continue
            for dpi in (150, 200, 300):
                for n in range(pages * len(KINDS)):
                    kind = KINDS[n % len(KINDS)]
                    rng = random.Random(f"{seed}|{script}|{f}|{dpi}|{n}")
                    size, lead = rng.uniform(10.5, 13) * dpi / 72, rng.uniform(1.4, 1.9)
                    cells = rng.randint(18, 26)
                    long, m = cells * size, 3 * size
                    paras, rows = [], []  # rows: (text, where along, line number)
                    down = 0.0
                    p = RenderParams(FaceRef(str(font[0]), font[1]), size)
                    for _ in range(3):
                        if kind == "form":
                            texts = [rng.choice(LABELS) + "：" + sentence(rng, rng.randint(3, 9)).strip("。，")
                                     for _ in range(rng.randint(3, 5))]
                            first = 0.0
                        else:
                            many = rng.uniform(1.5, 4.6) * cells
                            text = words(rng, int(2 * many)) if kind == "english" else ""
                            while kind != "english" and len(text) < many:
                                more = sentence(rng, 24)
                                text += more[2:] if text and more[1:2] == "、" else more  # numbered at the start only
                            first = 2 * size if rng.random() < 0.6 else 0.0
                            if script == "zh-Hans":
                                text = simplified.convert(text)
                            if kind == "vertical":
                                widths = [size] * len(text)
                            else:
                                xs = render(text, p).char_x
                                widths = [b - a for a, b in zip(xs, [*xs[1:], xs[-1] + size])]
                            texts = lines_of(text, widths, long, first)
                        if script == "zh-Hans" and kind == "form":
                            texts = [simplified.convert(t) for t in texts]
                        paras.append(texts)
                        for i, t in enumerate(texts):
                            rows.append((t, 0.0 if i else first, down))
                            down += size * lead
                        down += size * lead * (0.0 if first else 0.8)
                    deep = int(2 * m + down + 3 * size)  # clear paper for three more lines or so
                    if kind == "vertical":
                        img = np.full((int(long + 2 * m), deep), 255, np.float32)
                        for t, at, d in rows:
                            draw_column(img, font, t, size, deep - m - size / 2 - d, m + at)
                    else:
                        page = np.full((deep, int(long + 2 * m), 3), 255, np.uint8)
                        for t, at, d in rows:
                            page = composite(page, render(t, p), p, (m + at, m + size + d))
                        img = page[:, :, 0].astype(np.float32)
                    tilt = rng.choice([0.0, rng.uniform(-0.8, 0.8)])
                    name = f"{script}-{f}-{dpi}-{n}.png"
                    cv2.imwrite(str(out / name), degrade(img, rng, dpi, tilt))
                    index.append({"file": name, "kind": kind, "script": script, "font": font[0].name, "dpi": dpi,
                                  "tilt": tilt, "size_px": size, "paragraphs": paras})
    (out / "index.json").write_text(json.dumps(index, ensure_ascii=False, indent=1), "utf-8")
    return index


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("out", type=Path)
    ap.add_argument("--pages", type=int, default=2)
    ap.add_argument("--seed", type=int, default=7)
    a = ap.parse_args()
    print(len(main(a.out, a.pages, a.seed)), "pages")
