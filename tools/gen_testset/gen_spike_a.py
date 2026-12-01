"""Synthetic PDFs for Spike A (native PDF digit edit).

Produces two documents with identical text content but different font
embedding styles, plus a JSON annotation per document:

* ``truetype_simple.pdf``  - ReportLab, TW-Sung TrueType subset (simple fonts,
  single-byte custom encoding, the way ReportLab subsets TTFs).
* ``cff_identity_h.pdf``   - PyMuPDF, Source Han Sans TC/SC (CID-keyed CFF,
  Type0 / Identity-H, 2-byte codes), subset after writing.

Every page also carries a raster image and vector rules so tests can check
that edits leave non-text objects untouched. The digit ``9`` never appears,
so it is absent from every subset (used to test the missing-glyph path).

Coordinates in the annotation JSON are PDF user space (pt, origin
bottom-left). Fonts are read from the local machine only; nothing generated
here is committed (see .gitignore ``tests/generated/``).

Usage:
    uv run --project core python tools/gen_testset/gen_spike_a.py OUT_DIR [--font-dir DIR]
"""

from __future__ import annotations

import argparse
import io
import json
import os
from dataclasses import asdict, dataclass
from pathlib import Path

PAGE_W, PAGE_H = 595.0, 842.0  # A4
PAGES = 3
MISSING_DIGIT = "9"

DEFAULT_FONT_DIR = os.environ.get(
    "REGLYPH_TEST_FONT_DIR", str(Path.home() / "Library" / "Fonts")
)


@dataclass
class Line:
    text: str
    x: float
    y: float  # baseline, PDF user space
    size: float
    font: str  # logical font key: "tc" or "sc"


def page_lines(page_no: int) -> list[Line]:
    lines = [
        Line("報價單 Quotation", 72, 770, 18, "tc"),
        Line("客戶編號：A-20251107", 72, 735, 11, "tc"),
        Line("合計金額 NT$ 12,345.67 元", 72, 710, 12, "tc"),
        Line("稅額 Tax: 617.28", 72, 690, 12, "tc"),
        Line("品項 Item", 72, 600, 10.5, "tc"),
        Line("數量 Qty", 260, 600, 10.5, "tc"),
        Line("單價 Price", 400, 600, 10.5, "tc"),
        Line("螺絲 M3", 72, 580, 10.5, "tc"),
        Line("120", 260, 580, 10.5, "tc"),
        Line("3.50", 400, 580, 10.5, "tc"),
        Line("墊圈 Washer", 72, 560, 10.5, "tc"),
        Line("64", 260, 560, 10.5, "tc"),
        Line("0.85", 400, 560, 10.5, "tc"),
        Line("彈簧 Spring", 72, 540, 10.5, "tc"),
        Line("15", 260, 540, 10.5, "tc"),
        Line("12.40", 400, 540, 10.5, "tc"),
        Line("简体测试 合计 456.78", 72, 500, 12, "sc"),
        Line(f"第 {page_no} 頁", 280, 40, 9, "tc"),
    ]
    for ln in lines:
        assert MISSING_DIGIT not in ln.text, ln.text
    return lines


IMAGE_RECT = (380.0, 640.0, 520.0, 780.0)  # x0, y0, x1, y1 in PDF user space
RULES = [((72, 610), (520, 610)), ((72, 530), (520, 530)), ((72, 700 - 15), (330, 700 - 15))]


def make_png() -> bytes:
    from PIL import Image

    img = Image.new("RGB", (140, 140))
    px = img.load()
    for yy in range(140):
        for xx in range(140):
            px[xx, yy] = ((xx * 7) % 256, (yy * 5) % 256, ((xx ^ yy) * 3) % 256)
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()


# --------------------------------------------------------------------- ReportLab


def gen_truetype_simple(path: Path, font_dir: Path) -> dict:
    from reportlab.lib.utils import ImageReader
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    from reportlab.pdfgen import canvas

    font_file = font_dir / "TW-Sung-98_1.ttf"
    pdfmetrics.registerFont(TTFont("TWSung", str(font_file)))
    names = {"tc": "TWSung", "sc": "TWSung"}
    img = ImageReader(io.BytesIO(make_png()))

    c = canvas.Canvas(str(path), pagesize=(PAGE_W, PAGE_H), pageCompression=1)
    c.setTitle("ReGlyph Spike A - TrueType simple")
    ann_pages = []
    for p in range(1, PAGES + 1):
        x0, y0, x1, y1 = IMAGE_RECT
        c.drawImage(img, x0, y0, x1 - x0, y1 - y0)
        c.setLineWidth(0.8)
        for (a, b) in RULES:
            c.line(a[0], a[1], b[0], b[1])
        ann_lines = []
        for ln in page_lines(p):
            fn = names[ln.font]
            c.setFont(fn, ln.size)
            c.setFillColorRGB(0.1, 0.1, 0.3)
            c.drawString(ln.x, ln.y, ln.text)
            ann_lines.append(annotate(ln, fn, lambda ch, s, fn=fn: pdfmetrics.stringWidth(ch, fn, s)))
        ann_pages.append({"page": p - 1, "lines": ann_lines})
        c.showPage()
    c.save()
    return {"file": path.name, "generator": "reportlab", "fonts": {"TWSung": font_file.name},
            "missing_digit": MISSING_DIGIT, "image_rect": IMAGE_RECT, "pages": ann_pages}


# --------------------------------------------------------------------- PyMuPDF


def gen_cff_identity_h(path: Path, font_dir: Path) -> dict:
    import pymupdf

    src = {"tc": font_dir / "SourceHanSansTC-Regular.otf",
           "sc": font_dir / "SourceHanSansSC-Regular.otf"}
    # MuPDF 1.28.6's subset_fonts() fails on the full Source Han Sans TC CFF
    # ("Reserved charstring byte") and silently embeds the whole 14 MB font,
    # so subset with fontTools first (see docs/spikes/spike-a-pymupdf-edit.md).
    used = {k: set() for k in src}
    for p in range(1, PAGES + 1):
        for ln in page_lines(p):
            used[ln.font].update(ln.text)
    files = {k: subset_otf(v, "".join(sorted(used[k])), path.parent / f".{k}-subset.otf")
             for k, v in src.items()}
    fonts = {k: pymupdf.Font(fontfile=str(v)) for k, v in files.items()}
    png = make_png()

    doc = pymupdf.open()
    ann_pages = []
    for p in range(1, PAGES + 1):
        page = doc.new_page(width=PAGE_W, height=PAGE_H)
        for k, f in files.items():
            page.insert_font(fontname=f"SHS{k.upper()}", fontfile=str(f))
        x0, y0, x1, y1 = IMAGE_RECT
        page.insert_image(pymupdf.Rect(x0, PAGE_H - y1, x1, PAGE_H - y0), stream=png)
        for (a, b) in RULES:
            page.draw_line((a[0], PAGE_H - a[1]), (b[0], PAGE_H - b[1]), width=0.8)
        ann_lines = []
        for ln in page_lines(p):
            fname = f"SHS{ln.font.upper()}"
            page.insert_text((ln.x, PAGE_H - ln.y), ln.text, fontname=fname,
                             fontsize=ln.size, color=(0.1, 0.1, 0.3))
            f = fonts[ln.font]
            ann_lines.append(annotate(ln, fname, lambda ch, s, f=f: f.text_length(ch, fontsize=s)))
        ann_pages.append({"page": p - 1, "lines": ann_lines})
    # Give embedded fonts the usual subset tag prefix, as real producers do.
    for tag, (k, _) in zip(("RGAAAA", "RGBBBB"), files.items()):
        for xref in range(1, doc.xref_length()):
            base = doc.xref_get_key(xref, "BaseFont")
            flat = base[1].replace("#20", "").replace(" ", "")
            if base[0] == "name" and flat.lstrip("/").startswith("SourceHanSans" + k.upper()):
                doc.xref_set_key(xref, "BaseFont", f"/{tag}+SourceHanSans{k.upper()}-Regular")
    doc.set_metadata({"title": "ReGlyph Spike A - CFF Identity-H"})
    doc.save(str(path), garbage=3, deflate=True)
    doc.close()
    for f in files.values():
        f.unlink()
    return {"file": path.name, "generator": "pymupdf", "fonts": {k: v.name for k, v in src.items()},
            "missing_digit": MISSING_DIGIT, "image_rect": IMAGE_RECT, "pages": ann_pages}


# --------------------------------------------------------------------- shared


def subset_otf(src: Path, text: str, dst: Path) -> Path:
    from fontTools import subset

    opts = subset.Options()
    opts.layout_features = ["*"]
    opts.name_IDs = ["*"]
    opts.retain_gids = True  # keep CID == GID so PyMuPDF writes a consistent /W array
    font = subset.load_font(str(src), opts)
    sub = subset.Subsetter(opts)
    sub.populate(text=text + " ")
    sub.subset(font)
    font.save(str(dst))
    font.close()
    return dst


def annotate(ln: Line, font_name: str, advance) -> dict:
    chars = []
    x = ln.x
    asc, desc = 0.88 * ln.size, -0.12 * ln.size
    for ch in ln.text:
        w = advance(ch, ln.size)
        chars.append({"char": ch, "quad": [[x, ln.y + desc], [x + w, ln.y + desc],
                                           [x + w, ln.y + asc], [x, ln.y + asc]]})
        x += w
    d = asdict(ln)
    d["pdf_font"] = font_name
    d["chars"] = chars
    return d


def generate(out_dir: Path, font_dir: Path = Path(DEFAULT_FONT_DIR)) -> dict[str, Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    out = {}
    for name, fn in (("truetype_simple", gen_truetype_simple), ("cff_identity_h", gen_cff_identity_h)):
        pdf = out_dir / f"{name}.pdf"
        ann = fn(pdf, font_dir)
        (out_dir / f"{name}.json").write_text(json.dumps(ann, ensure_ascii=False, indent=1), "utf-8")
        out[name] = pdf
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("out_dir", type=Path)
    ap.add_argument("--font-dir", type=Path, default=Path(DEFAULT_FONT_DIR))
    a = ap.parse_args()
    for k, v in generate(a.out_dir, a.font_dir).items():
        print(f"{k}: {v}")


if __name__ == "__main__":
    main()
