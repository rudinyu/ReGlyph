"""Pages with tables for ADR 0023 (table cells), from made-up text.

Every page is drawn as a native PDF, then degraded into three pictures: ``scan300`` (clean),
``scan150`` (blurred, grainy, JPEG) and ``fax`` (204 dpi, black and white, tilted, with specks,
lines dropped and thin rules broken). ``kind``:

* ``grid``    every cell ruled          * ``merged``  the same with merged cells
* ``digits``  a form with rows of one-character boxes
* ``shaded``  a dark heading with light text and grey bands instead of some rules
* ``open``    no rules at the left and right ends of the table
* ``rows``    rules between the rows only; ``three`` only above and below the heading and at the end
* ``columns`` a frame and rules between the columns, none between the rows below the heading
* ``none``    no rules at all
* ``letter``, ``chart``, ``frames``  no table: underlined blanks, a bar chart with a grid, single
  frames, tick boxes, large characters that look like boxes

index.json gives every cell's corners in the pixels of each picture (points in the PDF), its text,
alignment and whether it is merged.

Usage:
    uv run --project core python tools/gen_testset/gen_table.py OUT_DIR [--pages 10] [--seed 7]
"""

from __future__ import annotations

import argparse
import functools
import io
import json
import random
from pathlib import Path

import cv2
import numpy as np
import pymupdf

ROOT = Path(__file__).parents[2]
FONT = ROOT / "fonts/bundled/NotoSansCJKtc-Regular.otf"
TABLES = ["grid", "merged", "digits", "shaded", "open", "rows", "three", "columns", "none"]
OTHERS = ["letter", "chart", "frames"]
LOOKS = ["native", "scan300", "scan150", "fax"]
WORDS = ("螺絲 墊片 軸承 外殼 面板 電源線 包裝材料 標籤 運費 安裝工資 測試報告 備用零件 不鏽鋼管 塑膠蓋 控制器 "
         "感測器 固定座 橡膠墊圈 連接線 說明書 M6x20 Bracket Cable Label Valve A-1024 B-77 PCB").split()
HEADS = "項次 品名 規格 數量 單位 單價 金額 備註 交貨日期 料號".split()
LABELS = "客戶名稱 聯絡人 電話 傳真 地址 統一編號 訂單編號 日期 付款條件 承辦人 核准 備註".split()
TITLES = ["圖面審查同意書", "四月口田回國圖冊", "開口圍板圖"]
W, H = 595, 842


@functools.lru_cache
def font_bytes() -> bytes:
    """The font with the characters used here only: whole it is 16 MB in every page's file."""
    from fontTools import subset

    how = subset.Options(retain_gids=True)  # MuPDF takes a glyph's number for its CID
    f = subset.load_font(str(FONT), how)
    s = subset.Subsetter(how)
    s.populate(text="".join(WORDS + HEADS + LABELS + TITLES) + "".join(map(chr, range(32, 127))) + "，：採購單")
    s.subset(f)
    out = io.BytesIO()
    f.save(out)
    return out.getvalue()


def number(rng: random.Random) -> str:
    return f"{rng.randint(1, 99999):,}" + rng.choice(["", ".00", f".{rng.randint(10, 99)}"])


class Page:
    def __init__(self, rng: random.Random):
        self.rng, self.doc = rng, pymupdf.open()
        self.page = self.doc.new_page(width=W, height=H)
        self.font = pymupdf.Font(fontbuffer=font_bytes())
        self.cells: list[dict] = []
        self.how = rng.choice(["line", "word", "rect"])  # how the program that made the PDF draws a cell's sides
        self.width = rng.choice([0.25, 0.5, 0.5, 0.75, 1.2])
        self.dashes = rng.choice([None, None, None, "[1 1.5] 0", "[3 2] 0"])

    def text(self, x: float, y: float, text: str, size: float, color=(0, 0, 0)) -> None:
        w = pymupdf.TextWriter(self.page.rect, color=color)
        w.append((x, y), text, font=self.font, fontsize=size)
        w.write_text(self.page)

    def rule(self, a, b, width: float | None = None, plain: bool = False) -> None:
        width = width or self.width
        if self.how == "word" and not self.dashes and not plain:  # a thin filled box, as Word writes it
            r = pymupdf.Rect(min(a[0], b[0]) - width / 2, min(a[1], b[1]) - width / 2,
                             max(a[0], b[0]) + width / 2, max(a[1], b[1]) + width / 2)
            self.page.draw_rect(r, color=None, fill=(0, 0, 0), width=0)
        else:
            self.page.draw_line(a, b, width=width, dashes=None if plain else self.dashes)

    def cell(self, r, text: str, size: float, align: str, color=(0, 0, 0), merged: bool = False, truth: bool = True) -> None:
        """Text in a cell, broken into as many lines as there is room for."""
        x0, y0, x1, y1 = r
        room, lead, lines = x1 - x0 - 6, size * 1.25, [""]
        for ch in text:
            if self.font.text_length(lines[-1] + ch, size) > room:
                if (len(lines) + 1) * lead > y1 - y0 - 2:
                    break
                lines.append("")
            lines[-1] += ch
        y = (y0 + y1) / 2 - len(lines) * lead / 2 + 0.98 * size
        for ln in lines:
            w = self.font.text_length(ln, size)
            x = {"left": x0 + 3, "center": (x0 + x1 - w) / 2, "right": x1 - 3 - w}[align]
            if ln:
                self.text(x, y, ln, size, color)
            y += lead
        if truth:
            self.cells.append({"rect": list(r), "text": "\n".join(lines).strip(), "align": align, "merged": merged})

    def table(self, kind: str, x0: float, y0: float, x1: float) -> float:
        rng = self.rng
        size = rng.uniform(8, 11)
        cols, rows = rng.randint(3, 8), rng.randint(4, 12)
        part = [rng.uniform(0.6, 2.2) for _ in range(cols)]
        xs = [x0 + (x1 - x0) * sum(part[:i]) / sum(part) for i in range(cols + 1)]
        ys = [y0]
        for _ in range(rows):
            ys.append(ys[-1] + size * rng.choice([1.7, 1.9, 1.9, 2.2, 3.2]))
        kinds = [rng.choice(["words", "number", "number", "code"]) for _ in range(cols)]
        owner = {(r, c): (r, c, r + 1, c + 1) for r in range(rows) for c in range(cols)}
        if kind == "merged":
            for _ in range(rng.randint(2, 5)):
                r, c = rng.randrange(rows), rng.randrange(cols)
                r1, c1 = min(rows, r + rng.choice([1, 1, 2, 3])), min(cols, c + rng.choice([1, 2, 3]))
                at = [(i, j) for i in range(r, r1) for j in range(c, c1)]
                if len(at) > 1 and all(owner[p] == (*p, p[0] + 1, p[1] + 1) for p in at):
                    owner.update({p: (r, c, r1, c1) for p in at})
        dark = kind == "shaded" and rng.random() < 0.7
        if kind == "shaded":
            for r in range(rows):
                shade = (0.15, 0.25, 0.45) if dark and r == 0 else (0.88, 0.9, 0.93) if r % 2 == 0 else None
                if shade:
                    self.page.draw_rect(pymupdf.Rect(xs[0], ys[r], xs[-1], ys[r + 1]), color=None, fill=shade, width=0)
        for r0, c0, r1, c1 in dict.fromkeys(owner.values()):
            head, what = r0 == 0, kinds[c0]
            text = rng.choice(HEADS) if head else "" if rng.random() < 0.25 else (
                number(rng) if what == "number" else rng.choice(WORDS) if what == "code"
                else " ".join(rng.sample(WORDS, rng.randint(1, 4))))
            align = "center" if head else "right" if what == "number" else "left" if what == "words" else "center"
            self.cell((xs[c0], ys[r0], xs[c1], ys[r1]), text, size, align,
                      (1, 1, 1) if dark and r0 == 0 else (0, 0, 0), (r1 - r0) * (c1 - c0) > 1)
        # the sides: between two boxes that belong to different cells
        def of(r: int, c: int):
            return owner.get((r, c))

        ends = kind not in ("open", "rows", "three")
        whole = self.how == "line" and kind not in ("merged",)  # one line from end to end, else side by side
        if kind == "none":
            return ys[-1]
        if self.how == "rect" and kind in ("grid", "merged", "digits"):
            for r0, c0, r1, c1 in dict.fromkeys(owner.values()):
                self.page.draw_rect(pymupdf.Rect(xs[c0], ys[r0], xs[c1], ys[r1]), width=self.width, dashes=self.dashes)
            return ys[-1]
        for j in range(rows + 1):
            if kind in ("three", "columns") and j not in (0, 1, rows) or kind == "shaded" and 0 < j < rows:
                continue
            side = [c for c in range(cols) if of(j - 1, c) != of(j, c)]
            if whole and len(side) == cols:
                self.rule((xs[0], ys[j]), (xs[-1], ys[j]))
                continue
            for c in side:
                self.rule((xs[c], ys[j]), (xs[c + 1], ys[j]))
        for i in range(cols + 1):
            if kind in ("rows", "three") or not ends and i in (0, cols):
                continue
            side = [r for r in range(rows) if of(r, i - 1) != of(r, i)]
            if whole and len(side) == rows:
                self.rule((xs[i], ys[0]), (xs[i], ys[-1]))
                continue
            for r in side:
                self.rule((xs[i], ys[r]), (xs[i], ys[r + 1]))
        if kind in ("grid", "merged") and rng.random() < 0.25:  # a second frame around it
            r = pymupdf.Rect(xs[0] - 2, ys[0] - 2, xs[-1] + 2, ys[-1] + 2)
            self.page.draw_rect(r, width=self.width)
        return ys[-1]

    def digits(self, x0: float, y: float, x1: float) -> float:
        rng, size = self.rng, self.rng.uniform(9, 11)
        for _ in range(rng.randint(4, 7)):
            h, n, w = size * rng.uniform(1.7, 2.2), rng.choice([7, 8, 10]), rng.uniform(13, 18)
            label = x0 + rng.uniform(70, 100)
            sides = [x0, label] + [label + w * (i + 1) for i in range(n)] + [x1]
            for i, (a, b) in enumerate(zip(sides, sides[1:])):
                text = rng.choice(LABELS) if i == 0 else rng.choice(["", rng.choice(WORDS)]) if i == n + 1 else (
                    rng.choice("0123456789") if rng.random() < 0.7 else "")
                self.cell((a, y, b, y + h), text, size, "center" if 0 < i <= n else "left")
            self.rule((x0, y), (x1, y))
            for s in sides:
                self.rule((s, y), (s, y + h))
            y += h
        self.rule((x0, y), (x1, y))
        return y

    def words(self, x: float, y: float, x1: float, size: float) -> float:
        for _ in range(self.rng.randint(1, 3)):
            t = "，".join("".join(self.rng.sample(LABELS + WORDS, 3)) for _ in range(5))
            while self.font.text_length(t, size) > x1 - x:
                t = t[:-1]
            self.text(x, y, t, size)
            y += size * 1.7
        return y

    def others(self, kind: str) -> None:
        rng = self.rng
        self.text(60, 90, rng.choice(TITLES), rng.uniform(20, 34))
        y = 130.0
        if kind == "letter":
            while y < 740:
                if rng.random() < 0.5:
                    y = self.words(60, y, 540, 11) + 8
                else:
                    self.text(60, y, rng.choice(LABELS) + "：", 11)
                    self.page.draw_line((125, y + 3), (rng.uniform(220, 540), y + 3), width=0.6)
                    y += 22
        elif kind == "chart":
            for _ in range(2):
                x0, y0, x1, y1 = 90, y, 520, y + 230
                n = rng.randint(4, 7)
                for i in range(n + 1):
                    g = y0 + (y1 - y0) * i / n
                    self.page.draw_line((x0, g), (x1, g), width=0.4, color=(0.6, 0.6, 0.6))
                    self.text(60, g + 3, str((n - i) * 20), 8)
                if rng.random() < 0.5:
                    self.page.draw_rect(pymupdf.Rect(x0, y0, x1, y1), width=0.6)
                bars = rng.randint(4, 9)
                for i in range(bars):
                    a = x0 + (x1 - x0) * (i + 0.25) / bars
                    r = pymupdf.Rect(a, rng.uniform(y0 + 5, y1 - 10), a + (x1 - x0) * 0.5 / bars, y1)
                    self.page.draw_rect(r, color=None, fill=(0.3, 0.45, 0.7), width=0)
                y = self.words(60, y1 + 30, 540, 10) + 20
        else:
            for _ in range(4):
                h = rng.uniform(50, 110)
                self.page.draw_rect(pymupdf.Rect(60, y, rng.uniform(250, 540), y + h), width=rng.choice([0.5, 1, 2]))
                self.words(70, y + 20, 245, 10)
                y += h + 14
                x = 60.0
                for _ in range(4):
                    self.page.draw_rect(pymupdf.Rect(x, y, x + 9, y + 9), width=0.7)
                    self.text(x + 13, y + 8.5, rng.choice(LABELS), 10)
                    x += 110
                y += 28


def degrade(img: np.ndarray, look: str, rng: random.Random) -> tuple[np.ndarray, np.ndarray]:
    """The picture as it comes from a scanner, and the 2x3 matrix from drawn to degraded pixels."""
    h, w = img.shape
    r = np.random.default_rng(rng.randrange(1 << 30))
    tilt = {"scan300": 0.4, "scan150": 1.0, "fax": 1.8}[look]
    m = cv2.getRotationMatrix2D((w / 2, h / 2), rng.uniform(-tilt, tilt), 1)
    img = cv2.warpAffine(img, m, (w, h), flags=cv2.INTER_CUBIC, borderValue=255)
    if look == "scan300":
        img = cv2.GaussianBlur(img, (0, 0), 0.7) * 0.93 + 12 + r.normal(0, 2, img.shape)
        return np.clip(img, 0, 255).astype(np.uint8), m
    if look == "scan150":
        ramp = np.linspace(-12, 8, w)[None, :]
        img = cv2.GaussianBlur(img, (0, 0), rng.uniform(0.7, 1.0)) * 0.8 + 35 + ramp + r.normal(0, 5, img.shape)
        img = np.clip(img, 0, 255).astype(np.uint8)
        return cv2.imdecode(cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 60])[1], 0), m
    soft = cv2.GaussianBlur(img, (0, 0), rng.uniform(0.7, 1.1)).astype(np.float32)
    patchy = cv2.GaussianBlur(r.normal(0, 1, img.shape).astype(np.float32), (0, 0), 3)
    out = np.where(soft + patchy / patchy.std() * rng.uniform(10, 28) < rng.uniform(150, 185), 0, 255).astype(np.uint8)
    for _ in range(rng.randint(60, 400)):  # specks
        cv2.circle(out, (rng.randrange(w), rng.randrange(h)), rng.choice([0, 0, 1, 1, 2]), 0, -1)
    for _ in range(rng.randint(0, 4)):  # a row of the picture lost
        out[rng.randrange(h)] = 255
    return out, m


def main(out: Path, pages: int, seed: int) -> list[dict]:
    out.mkdir(parents=True, exist_ok=True)
    index = []
    for kind in TABLES + OTHERS:
        for n in range(pages):
            rng = random.Random(f"{seed}|{kind}|{n}")
            p = Page(rng)
            if kind in OTHERS:
                p.others(kind)
            else:
                p.text(60, 60, "採購單 Purchase order", 15)
                y = p.words(60, 90, 540, 10)
                while y < 560:
                    x0, x1 = rng.uniform(40, 90), rng.uniform(470, 555)
                    y = (p.digits if kind == "digits" else lambda a, b, c: p.table(kind, a, b, c))(x0, y + 6, x1) + 26
                    y = p.words(60, y, 540, 10)
            name = f"{kind}-{n}"
            p.doc.save(out / f"{name}.pdf", deflate=True, garbage=3)
            item = {"name": name, "kind": kind, "drawn": p.how, "dashes": p.dashes, "width": p.width, "files": {"native": f"{name}.pdf"},
                    "cells": p.cells, "quads": {}}
            corners = np.array([[[c["rect"][i], c["rect"][j]] for i, j in ((0, 1), (2, 1), (2, 3), (0, 3))]
                                for c in p.cells], np.float64).reshape(-1, 4, 2)
            item["quads"]["native"] = corners.round(2).tolist()
            for look, dpi in (("scan300", 300), ("scan150", 150), ("fax", 204)):
                pix = p.page.get_pixmap(dpi=dpi, colorspace=pymupdf.csGRAY)
                img = np.frombuffer(pix.samples, np.uint8).reshape(pix.h, pix.stride)[:, :pix.w].copy()
                img, m = degrade(img, look, random.Random(f"{seed}|{name}|{look}"))
                cv2.imwrite(str(out / f"{name}-{look}.png"), img)
                item["files"][look] = f"{name}-{look}.png"
                item["quads"][look] = ((corners * dpi / 72) @ m[:, :2].T + m[:, 2]).round(2).tolist()
            index.append(item)
    (out / "index.json").write_text(json.dumps(index, ensure_ascii=False), encoding="utf-8")
    return index


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("out", type=Path)
    ap.add_argument("--pages", type=int, default=10)
    ap.add_argument("--seed", type=int, default=7)
    a = ap.parse_args()
    items = main(a.out, a.pages, a.seed)
    print(f"{len(items)} pages, {sum(len(i['cells']) for i in items)} cells in {a.out}")
