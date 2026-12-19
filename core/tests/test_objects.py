"""What is left of a rebuilt scan, split into objects (ADR 0015): table lines as
vector lines, the rest as pictures of their own with the paper transparent."""

from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np
import pymupdf
import pytest

from reglyph_core.ocr.models import find_models
from reglyph_core.render.objects import Block, cut, find_objects, paper_colour

from .test_rpc import Client

BUNDLED = Path(__file__).resolve().parents[2] / "fonts" / "bundled"


def _form(paper=(235, 240, 242)):
    """A 'scan': off-white paper, a table, a red seal, a logo and a speck of dust."""
    im = np.full((900, 1200, 3), paper, np.uint8)
    for y in (100, 300, 500):  # table rows
        cv2.line(im, (80, y), (1100, y), (30, 30, 30), 3)
    for x in (80, 600, 1100):
        cv2.line(im, (x, 100), (x, 500), (30, 30, 30), 3)
    cv2.circle(im, (900, 720), 80, (40, 40, 200), 6)  # seal (BGR red)
    cv2.putText(im, "SEAL", (845, 735), cv2.FONT_HERSHEY_SIMPLEX, 1.2, (40, 40, 200), 3)
    cv2.rectangle(im, (120, 620), (360, 800), (90, 60, 20), -1)  # logo
    im[850, 600] = (0, 0, 0)  # dust
    return im


def test_tables_become_rules_and_the_rest_blocks():
    im = _form()
    blocks, rules = find_objects(im)
    horizontal = [r for r in rules if r.start[1] == r.end[1]]
    vertical = [r for r in rules if r.start[0] == r.end[0]]
    assert len(horizontal) == 3 and len(vertical) == 3
    assert all(2 <= r.width <= 5 for r in rules)
    assert all(c < 0.2 for r in rules for c in r.color)  # dark lines
    boxes = sorted(b.box for b in blocks)
    assert len(boxes) == 2  # the logo and the seal; the speck is dropped
    logo, seal = boxes
    assert logo[0] <= 120 and logo[2] >= 360 and logo[1] <= 620 and logo[3] >= 800
    assert seal[0] <= 820 and seal[2] >= 980  # the seal's ring and its word are one block


def test_a_block_keeps_its_ink_and_drops_its_paper():
    im = _form()
    paper = paper_colour(im)
    assert np.allclose(paper, (235, 240, 242), atol=2)
    rgb, alpha = cut(im, Block((100, 600, 380, 820)), paper)
    assert alpha[0, 0] == 0  # paper: transparent
    assert alpha[100, 100] == 255  # the logo: opaque
    assert tuple(rgb[100, 100]) == (20, 60, 90)  # RGB of the logo


def test_a_layout_region_keeps_its_parts_together():
    im = np.full((600, 800, 3), 255, np.uint8)
    cv2.rectangle(im, (100, 100), (140, 140), (0, 0, 0), -1)
    cv2.rectangle(im, (300, 100), (340, 140), (0, 0, 0), -1)  # far apart: two blocks
    assert len(find_objects(im)[0]) == 2
    blocks, _ = find_objects(im, regions=[(90, 90, 350, 150)])  # one figure
    assert len(blocks) == 1


@pytest.mark.skipif(find_models() is None, reason="run tools/convert_models/convert.py first")
def test_a_rebuilt_page_shows_its_objects_and_undoes_exactly(tmp_path):
    from PIL import Image, ImageDraw, ImageFont

    im = _form((255, 255, 255))
    font = ImageFont.truetype(str(BUNDLED / "NotoSansCJKtc-Regular.otf"), 40)
    pil = Image.fromarray(cv2.cvtColor(im, cv2.COLOR_BGR2RGB))
    dr = ImageDraw.Draw(pil)
    dr.text((120, 170), "臺灣營業收入報告", font=font, fill="black")
    dr.text((120, 370), "Total NT$ 12,345", font=font, fill="black")
    page_px = cv2.cvtColor(np.asarray(pil), cv2.COLOR_RGB2BGR)
    src = tmp_path / "form.pdf"
    d = pymupdf.open()
    p = d.new_page(width=1200 * 0.48, height=900 * 0.48)  # 150 dpi
    ok, png = cv2.imencode(".png", page_px)
    p.insert_image(p.rect, stream=png.tobytes())
    d.save(str(src))

    c = Client(tmp_path / "cache" / "tiles", {"REGLYPH_FONT_DIRS": str(BUNDLED)})
    try:
        c.wait(lambda m: m.get("method") == "core.ready")
        c.call("fonts.rebuild", timeout=120)
        doc = c.call("session.open", path=str(src))["result"]["doc_id"]
        r = c.call("page.rebuild", doc_id=doc, page=0, objects=True, timeout=180)["result"]
        assert r["lines"] == 2 and r["objects"] >= 8  # 6 rules, the logo, the seal
        out = tmp_path / "split.pdf"
        assert c.call("session.save_as", doc_id=doc, path=str(out))["result"]["conflicts"] == []
        assert "result" in c.call("project.save", doc_id=doc, path=str(tmp_path / "p.rgproj"))
        c.call("edit.undo", doc_id=doc)
        undone = tmp_path / "undone.pdf"
        c.call("session.save_as", doc_id=doc, path=str(undone))
        # the preview's Show rebuilt and Apply after Show original redo it: the same page again
        c.call("edit.redo", doc_id=doc)
        redone = tmp_path / "redone.pdf"
        c.call("session.save_as", doc_id=doc, path=str(redone))
    finally:
        c.close()
    page = pymupdf.open(str(out))[0]
    assert "臺灣營業收入報告" in page.get_text()
    assert len(page.get_drawings()) >= 6  # the table, as vector lines
    assert len(page.get_images()) >= 3  # the (now blank) scan, the logo and the seal
    shown = page.get_pixmap(dpi=150, colorspace=pymupdf.csRGB)
    a = np.frombuffer(shown.samples, np.uint8).reshape(shown.h, shown.w, 3)
    assert a[700, 230].max() < 120  # the logo is still where it was
    assert a[50, 50].min() > 250  # the paper is white
    orig = pymupdf.open(str(src))[0].get_pixmap(dpi=100).samples
    assert pymupdf.open(str(undone))[0].get_pixmap(dpi=100).samples == orig
    assert pymupdf.open(str(redone))[0].get_pixmap(dpi=100).samples == page.get_pixmap(dpi=100).samples


@pytest.mark.skipif(find_models() is None, reason="run tools/convert_models/convert.py first")
def test_rebuilt_lines_stay_in_their_cells(tmp_path):
    """A table as a screenshot: thin grid, text against the cell borders. Sized from
    OCR's boxes (taller than the letters), its Chinese lines grew out of their cells."""
    from PIL import Image, ImageDraw, ImageFont

    rows = ["均合兴（厦门）进出口有限公司", "新阳工行", "¥100,000.00元", "冠名费", "89560789"]
    font = ImageFont.truetype(str(BUNDLED / "NotoSansCJKtc-Regular.otf"), 26)
    w, h = 600, 44 * len(rows) + 8
    im = Image.new("RGB", (w, h), "white")
    dr = ImageDraw.Draw(im)
    for k in range(len(rows) + 1):
        dr.line([(4, 4 + 44 * k), (w - 4, 4 + 44 * k)], fill="black", width=2)
    for x in (4, w - 4):
        dr.line([(x, 4), (x, h - 4)], fill="black", width=2)
    for k, text in enumerate(rows):
        dr.text((9, 4 + 44 * k + 4), text, font=font, fill="black")
    src = tmp_path / "table.png"
    im.save(src)
    c = Client(tmp_path / "cache" / "tiles", {"REGLYPH_FONT_DIRS": str(BUNDLED)})
    try:
        c.wait(lambda m: m.get("method") == "core.ready")
        c.call("fonts.rebuild", timeout=120)
        doc = c.call("session.open", path=str(src))["result"]["doc_id"]
        out = c.call("session.to_pdf", doc_id=doc, searchable=False)["result"]["path"]
        pdf = c.call("session.open", path=out)["result"]["doc_id"]
        r = c.call("page.rebuild", doc_id=pdf, page=0, objects=True, timeout=180)["result"]
        assert r["lines"] >= 4
        saved = tmp_path / "rebuilt.pdf"
        c.call("session.save_as", doc_id=pdf, path=str(saved))
    finally:
        c.close()
    page = pymupdf.open(str(saved))[0]
    s = page.rect.width / w  # pt per pixel
    spans = [sp for b in page.get_text("dict")["blocks"] for ln in b.get("lines", []) for sp in ln["spans"]
             if sp["text"].strip()]
    assert len(spans) >= 4
    for sp in spans:
        base, size = sp["origin"][1], sp["size"]
        k = int(base / s - 4) // 44  # the row its baseline is in
        top, bottom = (4 + 44 * k) * s, (4 + 44 * (k + 1)) * s
        # the letters (not the font's line spacing): up to about 0.88 em above the baseline, 0.12 below
        assert top - 1 <= base - 0.88 * size and base + 0.12 * size <= bottom + 1, (sp["text"], base, size, top, bottom)
        assert sp["bbox"][2] <= (w - 4) * s, sp["text"]  # not past the right border, nor off the page
