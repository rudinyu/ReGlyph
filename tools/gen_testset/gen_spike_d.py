"""Synthetic scanned pages for Spike D (scan -> objects -> rebuilt PDF / SVG).

Each page is drawn with the product's own renderer, then degraded like a
scan (tilt, blur, grain, JPEG). The text, font, size and colour of every line
are written to ``<name>.json`` so the rebuild can be scored.

* quote     Traditional Chinese quote: a title, body lines with amounts, a
            table with rules, a red seal printed over one line.
* letter    English letter in Times and Helvetica with a coloured logo block
            (a figure that is not text).
* textured  Blue Song/Kai text on patterned paper (the background is not a plane).

Usage:
    uv run --project core python tools/gen_testset/gen_spike_d.py OUT_DIR [--dpi 300]
"""

from __future__ import annotations

import argparse
import json
import os
import random
from pathlib import Path

import cv2
import numpy as np

from reglyph_core.render.text_renderer import FaceRef, RenderParams, composite, render

FONTS = Path(os.environ.get("REGLYPH_TEST_FONT_DIR", Path.home() / "Library" / "Fonts"))
SANS = FONTS / "SourceHanSansTC-Regular.otf"
SANS_BOLD = FONTS / "SourceHanSansTC-Bold.otf"
SUNG = FONTS / "TW-Sung-98_1.ttf"
KAI = FONTS / "TW-Kai-98_1.ttf"
TIMES = Path("/System/Library/Fonts/Times.ttc")
HELV = Path("/System/Library/Fonts/Helvetica.ttc")

INK = (35, 30, 30)  # BGR
RED = (50, 50, 215)
BLUE = (150, 70, 30)


def _ps(path: Path, index: int = 0) -> str:
    from fontTools.ttLib import TTFont

    f = TTFont(str(path), fontNumber=index, lazy=True)
    return f["name"].getDebugName(6) or path.stem


class Page:
    def __init__(self, w_pt: float, h_pt: float, dpi: int, paper=(238, 240, 242)):
        self.s = dpi / 72
        self.img = np.full((round(h_pt * self.s), round(w_pt * self.s), 3), paper, np.uint8)
        self.lines: list[dict] = []

    def text(self, t: str, font: Path, size_pt: float, x_pt: float, y_pt: float, color=INK, index: int = 0):
        p = RenderParams(FaceRef(str(font), index), size_pt * self.s, color=color)
        self.img = composite(self.img, render(t, p), p, (x_pt * self.s, y_pt * self.s))
        self.lines.append({"text": t, "font": _ps(font, index), "size_pt": size_pt, "color_bgr": list(color),
                           "baseline_pt": [x_pt, y_pt]})

    def rule(self, x0, y0, x1, y1, width_pt=0.8, color=INK):
        s = self.s
        cv2.line(self.img, (round(x0 * s), round(y0 * s)), (round(x1 * s), round(y1 * s)), color,
                 max(1, round(width_pt * s)), cv2.LINE_AA)

    def seal(self, cx_pt, cy_pt, r_pt, words: tuple[str, str], color=RED, alpha=0.7):
        """A round seal printed over what is there, like ink (multiplied)."""
        s = self.s
        top = self.img.copy()
        c, r = (round(cx_pt * s), round(cy_pt * s)), round(r_pt * s)
        cv2.circle(top, c, r, color, max(2, round(r * 0.07)), cv2.LINE_AA)
        cv2.circle(top, c, round(r * 0.84), color, max(1, round(r * 0.02)), cv2.LINE_AA)
        size = r * 0.32
        for i, w in enumerate(words):
            p = RenderParams(FaceRef(str(SANS)), size, color=color)
            adv = render(w, p).advance
            top = composite(top, render(w, p), p, (c[0] - adv / 2, c[1] - size * 0.15 + i * size * 1.25))
        mask = np.any(top != self.img, axis=2)
        out = self.img.astype(np.float32) * np.where(mask[..., None], (1 - alpha) + alpha * top.astype(np.float32) / 255,
                                                     1.0)
        self.img = np.clip(out, 0, 255).astype(np.uint8)


def degrade(img: np.ndarray, rng: random.Random, angle: float) -> np.ndarray:
    h, w = img.shape[:2]
    if angle:
        m = cv2.getRotationMatrix2D((w / 2, h / 2), angle, 1.0)
        img = cv2.warpAffine(img, m, (w, h), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
    img = cv2.GaussianBlur(img, (0, 0), rng.uniform(0.4, 0.7))
    noise = np.random.default_rng(rng.randint(0, 2**31)).normal(0, rng.uniform(2.5, 4.0), img.shape)
    return np.clip(img.astype(np.float32) + noise, 0, 255).astype(np.uint8)


def quote(dpi: int) -> Page:
    p = Page(420, 340, dpi)
    p.text("穎滿興業股份有限公司　報價單", SANS_BOLD, 16, 40, 50)
    p.text("客戶名稱：台北市文山區某某科技有限公司", SANS, 10.5, 40, 82)
    p.text("報價日期：2026年12月15日　統一編號 53712849", SANS, 10.5, 40, 100)
    y0, rows = 118, [("品名", "數量", "金額"), ("不鏽鋼螺絲 M6", "1,200", "8,400"),
                     ("鋁合金支架", "35", "12,950"), ("運費", "1", "600")]
    for i in range(len(rows) + 1):
        p.rule(40, y0 + i * 22, 380, y0 + i * 22)
    for x in (40, 230, 300, 380):
        p.rule(x, y0, x, y0 + len(rows) * 22)
    for i, (a, b, c) in enumerate(rows):
        y = y0 + i * 22 + 15
        p.text(a, SUNG, 10.5, 46, y)
        p.text(b, SUNG, 10.5, 236, y)
        p.text(c, SUNG, 10.5, 306, y)
    p.text("合計金額 NT$ 21,950 元（未稅）", SANS, 10.5, 40, 230)
    p.text("報價有效期限 30 天，逾期請重新詢價。", SANS, 10.5, 40, 250)
    p.seal(222, 244, 34, ("穎滿興業", "發票專用章"))
    return p


def letter(dpi: int) -> Page:
    p = Page(420, 300, dpi, paper=(244, 245, 246))
    logo = p.img
    s = p.s
    cv2.rectangle(logo, (round(40 * s), round(28 * s)), (round(80 * s), round(58 * s)), (160, 110, 30), -1)
    cv2.circle(logo, (round(60 * s), round(43 * s)), round(9 * s), (240, 240, 240), -1, cv2.LINE_AA)
    p.text("Northwind Components Ltd.", HELV, 14, 90, 48)
    p.text("Invoice 2026-1215 / Order 48213", TIMES, 11, 40, 92)
    p.text("Dear Ms. Chen, thank you for your order of 1,200 M6 screws.", TIMES, 11, 40, 120)
    p.text("The total of USD 1,284.50 is due by 15 January 2027.", TIMES, 11, 40, 136)
    p.text("Please quote the invoice number with your payment.", TIMES, 11, 40, 152)
    p.text("Kind regards,", TIMES, 11, 40, 190)
    p.text("Accounts Department", HELV, 10, 40, 206)
    return p


def textured(dpi: int) -> Page:
    p = Page(360, 200, dpi, paper=(225, 236, 242))
    h, w = p.img.shape[:2]
    yy, xx = np.mgrid[0:h, 0:w]
    s = p.s
    weave = (np.sin(xx / (2.2 * s)) * np.sin(yy / (2.2 * s)) * 7 + np.sin((xx + yy) / (9 * s)) * 5)
    p.img = np.clip(p.img.astype(np.float32) + weave[..., None], 0, 255).astype(np.uint8)
    p.text("繳費通知", KAI, 18, 40, 50, BLUE)
    p.text("戶號 0912-345-678　本期應繳 1,385 元", SUNG, 11, 40, 92, BLUE)
    p.text("繳費期限：2026年12月31日", SUNG, 11, 40, 114, BLUE)
    p.text("逾期繳納者，依規定加收滯納金。", SUNG, 11, 40, 136, BLUE)
    return p


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("out", type=Path)
    ap.add_argument("--dpi", type=int, default=300)
    ap.add_argument("--seed", type=int, default=4)
    a = ap.parse_args()
    a.out.mkdir(parents=True, exist_ok=True)
    rng = random.Random(a.seed)
    for name, make, angle, jpeg in (("quote", quote, 0.6, 85), ("letter", letter, -0.4, None),
                                    ("textured", textured, 0.0, 80)):
        page = make(a.dpi)
        img = degrade(page.img, rng, angle)
        path = a.out / (f"{name}.jpg" if jpeg else f"{name}.png")
        cv2.imwrite(str(path), img, [cv2.IMWRITE_JPEG_QUALITY, jpeg] if jpeg else [])
        (a.out / f"{name}.json").write_text(json.dumps(
            {"image": path.name, "dpi": a.dpi, "tilt_deg": angle, "jpeg": jpeg, "lines": page.lines},
            ensure_ascii=False, indent=1), encoding="utf-8")
        print(path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
