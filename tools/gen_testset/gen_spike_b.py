"""300-page synthetic PDF for Spike B (scrolling a large document).

Dense mixed Traditional Chinese / English / numeric text, a numeric table
and a vector chart on every page, and a raster photo-like image on every
third page, so tiles are not trivially empty. Text is generated from word
lists (no third-party content). Font: TW-Sung TrueType via ReportLab, read
from the local machine and subset into the PDF; nothing is committed.

Usage:
    uv run --project core python tools/gen_testset/gen_spike_b.py OUT.pdf [--pages 300]
"""

from __future__ import annotations

import argparse
import io
import os
import random
from pathlib import Path

FONT_DIR = Path(os.environ.get("REGLYPH_TEST_FONT_DIR", Path.home() / "Library" / "Fonts"))

ZH = ("本公司 年度 營業 收入 成本 毛利 報告 客戶 訂單 出貨 庫存 品質 管理 系統 "
      "專案 預算 執行 進度 檢討 改善 會議 決議 事項 負責 單位 完成 日期 說明 附件 "
      "財務 部門 採購 合約 發票 金額 稅額 總計 數量 單價 規格 型號 供應商 交期").split()
EN = ("revenue cost margin report customer order shipment inventory quality system "
      "project budget schedule review action owner due date note appendix").split()


def sentence(rng: random.Random) -> str:
    parts = []
    for _ in range(rng.randint(6, 11)):
        r = rng.random()
        if r < 0.65:
            parts.append(rng.choice(ZH))
        elif r < 0.85:
            parts.append(rng.choice(EN))
        else:
            parts.append(f"{rng.randint(1, 99999):,}.{rng.randint(0, 99):02d}")
    return " ".join(parts) + "。"


def photo(rng: random.Random) -> bytes:
    from PIL import Image, ImageFilter

    w, h = 360, 240
    img = Image.new("RGB", (w, h))
    px = img.load()
    a, b, c = rng.random() * 6, rng.random() * 6, rng.random() * 6
    for y in range(h):
        for x in range(w):
            px[x, y] = (int(128 + 120 * ((x * a + y) % 97) / 97),
                        int(60 + 150 * ((y * b + x) % 71) / 71),
                        int(90 + 140 * ((x * c) % 53) / 53))
    img = img.filter(ImageFilter.GaussianBlur(2))
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=85)
    return buf.getvalue()


def generate(out: Path, pages: int = 300, seed: int = 7) -> Path:
    from reportlab.lib.utils import ImageReader
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    from reportlab.pdfgen import canvas

    rng = random.Random(seed)
    pdfmetrics.registerFont(TTFont("TWSung", str(FONT_DIR / "TW-Sung-98_1.ttf")))
    images = [ImageReader(io.BytesIO(photo(rng))) for _ in range(4)]
    W, H = 595.0, 842.0
    c = canvas.Canvas(str(out), pagesize=(W, H), pageCompression=1)
    c.setTitle("ReGlyph Spike B - 300 pages")
    for p in range(1, pages + 1):
        c.setFont("TWSung", 15)
        c.drawString(56, H - 60, f"第 {p} 章　營運報告 Operating Report {p:03d}")
        c.setLineWidth(0.6)
        c.line(56, H - 68, W - 56, H - 68)
        y = H - 92
        c.setFont("TWSung", 9.5)
        bottom = 480 if p % 3 == 0 else 300
        while y >= bottom:
            para = "".join(sentence(rng) for _ in range(rng.randint(3, 6)))
            while para and y >= bottom:
                n = len(para)
                while n > 1 and pdfmetrics.stringWidth(para[:n], "TWSung", 9.5) > W - 112:
                    n -= 1
                c.drawString(56, y, para[:n])
                para = para[n:]
                y -= 13
            y -= 6  # paragraph gap
        if p % 3 == 0:
            c.drawImage(images[p % 4], 56, 300, 240, 160)
        # table
        ty = 270
        c.setFont("TWSung", 8.5)
        for r in range(8):
            c.line(56, ty + 4, W - 56, ty + 4)
            cols = [rng.choice(ZH) + rng.choice(ZH), f"{rng.randint(1, 9999):,}",
                    f"{rng.random() * 1e5:,.2f}", f"{rng.random() * 100:.1f}%"]
            for i, txt in enumerate(cols):
                c.drawString(60 + i * 120, ty - 8, txt)
            ty -= 16
        # vector chart
        c.setStrokeColorRGB(0.2, 0.3, 0.7)
        x0, y0 = 330, 290
        pts = [(x0 + i * 20, y0 + 10 + 50 * rng.random()) for i in range(10)]
        for a, b in zip(pts, pts[1:]):
            c.line(a[0], a[1], b[0], b[1])
        c.setStrokeColorRGB(0, 0, 0)
        c.setFont("TWSung", 8)
        c.drawString(W / 2 - 20, 30, f"— {p} / {pages} —")
        c.showPage()
    c.save()
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("out", type=Path)
    ap.add_argument("--pages", type=int, default=300)
    a = ap.parse_args()
    print(generate(a.out, a.pages))


if __name__ == "__main__":
    main()
