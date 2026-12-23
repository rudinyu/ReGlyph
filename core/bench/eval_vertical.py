"""Measure reading vertical Chinese (ADR 0022) on tools/gen_testset/gen_vertical.py's pages.

    uv run python bench/eval_vertical.py DATASET_DIR [--show 5]

Per resolution: character error rate of Han characters alone and with marks,
columns read as one line, columns in reading order, characters whose box is on
their own cell; and columns "read" on the pages that hold no vertical writing,
which should be none.
"""

from __future__ import annotations

import argparse
import collections
import json
import math
import unicodedata
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import cv2

FOLD = str.maketrans({"︰": "：", ":": "：", ",": "，", ";": "；", "(": "（", ")": "）", ".": "。", "·": "。", "﹁": "「"})
_pipe = None


def distance(a: str, b: str) -> int:
    row = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        prev, row[0] = row[0], i
        for j, y in enumerate(b, 1):
            prev, row[j] = row[j], min(row[j] + 1, row[j - 1] + 1, prev + (x != y))
    return row[-1]


def han(t: str) -> str:
    return "".join(c for c in t if unicodedata.category(c) == "Lo" or c == "〇")


def pipe():
    global _pipe
    if _pipe is None:
        from reglyph_core.ocr.models import find_models
        from reglyph_core.ocr.pipeline import OcrPipeline

        _pipe = OcrPipeline(find_models())
    return _pipe


def page(folder: str, item: dict) -> dict:
    img = cv2.imread(str(Path(folder) / item["file"]))
    h, w = img.shape[:2]
    lines = [ln for ln in pipe().run(img) if ln.orientation == 90 and ln.text]
    out = dict(dpi=item["dpi"], kind=item["kind"], file=item["file"], read=len(lines), n=0, err=0, n_han=0, err_han=0,
               cols=0, whole=0, on_cell=0, boxes=0, order=True, bad=[])
    a = math.radians(-item["tilt"])

    def straight(x: float, y: float) -> tuple[float, float]:  # back to where it was drawn
        dx, dy = x - w / 2, y - h / 2
        return w / 2 + dx * math.cos(a) + dy * math.sin(a), h / 2 - dx * math.sin(a) + dy * math.cos(a)

    def mid(q):
        return straight(sum(p[0] for p in q) / 4, sum(p[1] for p in q) / 4)

    seen = []
    for k, want in enumerate(item["lines"]):
        c = want["cells"]
        mine = sorted((ln for ln in lines if c[0][0] <= mid(ln.quad)[0] <= c[0][2]), key=lambda ln: mid(ln.quad)[1])
        seen += [ln.reading_order for ln in mine]
        got, text = "".join(ln.text for ln in mine).translate(FOLD).replace(" ", ""), want["text"]
        out["cols"] += 1
        out["whole"] += len(mine) == 1
        out["n"] += len(text)
        out["err"] += distance(text, got)
        out["n_han"] += len(han(text))
        out["err_han"] += distance(han(text), han(got))
        if got != text:
            out["bad"].append((text, got))
        if got == text:
            for box, ch in zip(c, [ch for ln in mine for ch in ln.chars if not ch.char.isspace()]):
                x, y = mid(ch.quad)
                out["boxes"] += 1
                out["on_cell"] += box[0] <= x <= box[2] and box[1] <= y <= box[3]
    out["order"] = seen == sorted(seen)
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("folder", type=Path)
    ap.add_argument("--show", type=int, default=0)
    a = ap.parse_args()
    items = json.loads((a.folder / "index.json").read_text("utf-8"))
    with ProcessPoolExecutor(3) as ex:
        res = list(ex.map(page, [str(a.folder)] * len(items), items))
    for dpi in (150, 200, 300):
        t = collections.Counter()
        rows = [r for r in res if r["dpi"] == dpi and r["kind"] == "vertical"]
        for r in rows:
            t.update({k: int(r[k]) for k in ("n", "err", "n_han", "err_han", "cols", "whole", "on_cell", "boxes", "order")})
        print(f"{dpi} dpi, {len(rows)} pages: Han {t['err_han'] / t['n_han']:.2%}, with marks {t['err'] / t['n']:.2%}; "
              f"one line {t['whole']}/{t['cols']}; in order {t['order']}/{len(rows)} pages; "
              f"boxes on their cell {t['on_cell']}/{t['boxes']}")
        for text, got in [b for r in rows for b in r["bad"]][:a.show]:
            print("   ", text, "->", got)
    for kind in ("turned", "numbers"):
        rows = [r for r in res if r["kind"] == kind]
        print(f"{kind}: {sum(r['read'] for r in rows)} columns read on {len(rows)} pages (should be 0)")


if __name__ == "__main__":
    main()
