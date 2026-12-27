"""An image saved as a PDF carries what OCR read as invisible text: searchable,
in place, every script exactly as read, and a few kilobytes."""

from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np
import pymupdf
import pytest

from reglyph_core.ocr.models import find_models
from reglyph_core.render.text_layer import Line, add_text_layer

from .test_rpc import Client

BUNDLED = Path(__file__).resolve().parents[2] / "fonts" / "bundled"


def _quad(x0, y0, x1, y1):  # MuPDF space: the top has the smaller y
    return [[x0, y0], [x1, y0], [x1, y1], [x0, y1]]


def _picture_page():
    d = pymupdf.open()
    p = d.new_page(width=400, height=300)
    pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 40, 30), False)
    pix.clear_with(255)
    p.insert_image(p.rect, pixmap=pix)
    return d, p


def test_every_script_comes_back_exactly_and_in_place():
    d, p = _picture_page()
    text = "Hello big World"
    n, x0, w = len(text), 50, 200
    chars = [_quad(x0 + w * (i + 0.3) / n, 100, x0 + w * (i + 0.7) / n, 112) for i in range(n)]
    lines = [Line(text, _quad(x0, 100, x0 + w, 112), chars),
             Line("繁體中文 简体中文 한국어 𠀋", _quad(50, 150, 300, 166), []),
             Line("臺灣", _quad(50, 200, 90, 220), [])]
    assert add_text_layer(d, p, lines) == 3
    data = d.tobytes(garbage=3, deflate=True)
    assert len(data) < 10_000  # no font with real letters is embedded
    page = pymupdf.open(stream=data)[0]
    assert page.get_text() == "Hello big World\n繁體中文 简体中文 한국어 𠀋\n臺灣\n"  # nothing converted
    (hit,) = page.search_for("World")
    assert hit.x0 == pytest.approx(183.3, abs=1) and hit.x1 == pytest.approx(250, abs=1)
    assert hit.y0 == pytest.approx(100, abs=0.5) and hit.y1 == pytest.approx(112, abs=0.5)
    assert page.search_for("简体") and page.search_for("臺灣")
    # the layer draws nothing: the page looks like the picture alone
    pix = page.get_pixmap()
    assert np.frombuffer(pix.samples, np.uint8).min() == 255


def test_a_page_without_text_gets_no_layer():
    d, p = _picture_page()
    assert add_text_layer(d, p, [Line("   ", _quad(0, 0, 10, 10), [])]) == 0
    assert "FRgOcr" not in d.xref_object(p.xref)


@pytest.mark.skipif(find_models() is None, reason="run tools/convert_models/convert.py first")
def test_an_image_saved_as_a_pdf_can_be_searched(tmp_path):
    src = _scan_png(tmp_path)
    c = Client(tmp_path / "cache" / "tiles")
    try:
        c.wait(lambda m: m.get("method") == "core.ready")
        doc = c.call("session.open", path=str(src))["result"]["doc_id"]
        plain = c.call("session.save_as", doc_id=doc, path=str(tmp_path / "plain.pdf"),
                       text_layer="cached")["result"]
        assert plain["text_lines"] == 0  # never read: nothing to add, and nothing read unasked
        out = tmp_path / "searchable.pdf"
        r = c.call("session.save_as", doc_id=doc, path=str(out), text_layer="read", timeout=120)["result"]
        assert r["text_lines"] == 2
        again = c.call("session.save_as", doc_id=doc, path=str(tmp_path / "again.pdf"),
                       text_layer="cached")["result"]
        assert again["text_lines"] == 2  # read once, kept
    finally:
        c.close()
    page = pymupdf.open(str(out))[0]
    text = page.get_text()
    assert "臺灣營業收入報告" in text and "12,345" in text
    # where the picture shows it: the first line's letters are at 120-488 x 115-159 px
    s = page.rect.width / 1400
    (hit,) = page.search_for("臺灣")
    assert hit.x0 == pytest.approx(120 * s, abs=4) and hit.y0 == pytest.approx(115 * s, abs=4)
    assert hit.y1 == pytest.approx(159 * s, abs=4)
    assert pymupdf.open(str(tmp_path / "plain.pdf"))[0].get_text() == ""


def _scan_png(tmp_path):
    from PIL import Image, ImageDraw, ImageFont

    font = ImageFont.truetype(str(BUNDLED / "NotoSansCJKtc-Regular.otf"), 46)
    im = Image.new("RGB", (1400, 420), "white")
    dr = ImageDraw.Draw(im)
    dr.text((120, 100), "臺灣營業收入報告", font=font, fill="black")
    dr.text((120, 240), "Total NT$ 12,345", font=font, fill="black")
    src = tmp_path / "scan.png"
    cv2.imwrite(str(src), cv2.cvtColor(np.asarray(im), cv2.COLOR_RGB2BGR))
    return src


def test_an_image_becomes_a_pdf_to_edit_and_the_image_is_untouched(tmp_path):
    src = _scan_png(tmp_path)
    before = src.read_bytes()
    c = Client(tmp_path / "cache" / "tiles")
    try:
        c.wait(lambda m: m.get("method") == "core.ready")
        doc = c.call("session.open", path=str(src))["result"]["doc_id"]
        out = Path(c.call("session.to_pdf", doc_id=doc)["result"]["path"])
        assert out.name == "scan.pdf" and (tmp_path / "cache") in out.parents  # never beside the user's file
        pdf = c.call("session.open", path=str(out))["result"]
        assert pdf["kind"] == "pdf" and pdf["page_count"] == 1
        page = pymupdf.open(str(out))[0]
        assert page.rect.width == pytest.approx(1050, abs=1)  # the image's own size
        refused = c.call("session.to_pdf", doc_id=pdf["doc_id"])
        assert "error" in refused  # a PDF is one already
    finally:
        c.close()
    assert src.read_bytes() == before


@pytest.mark.skipif(find_models() is None, reason="run tools/convert_models/convert.py first")
def test_the_pdf_made_from_an_image_can_be_rebuilt_as_text(tmp_path):
    src = _scan_png(tmp_path)
    c = Client(tmp_path / "cache" / "tiles", {"REGLYPH_FONT_DIRS": str(BUNDLED)})
    try:
        c.wait(lambda m: m.get("method") == "core.ready")
        c.call("fonts.rebuild", timeout=120)  # the rebuilt lines are written with a font found here
        doc = c.call("session.open", path=str(src))["result"]["doc_id"]
        out = c.call("session.to_pdf", doc_id=doc, searchable=False)["result"]["path"]
        pdf = c.call("session.open", path=out)["result"]["doc_id"]
        r = c.call("page.rebuild", doc_id=pdf, page=0, timeout=180)["result"]
        assert r["lines"] >= 2
        saved = tmp_path / "rebuilt.pdf"
        assert c.call("session.save_as", doc_id=pdf, path=str(saved))["result"]["conflicts"] == []
    finally:
        c.close()
    assert "臺灣營業收入報告" in pymupdf.open(str(saved))[0].get_text()


@pytest.mark.skipif(find_models() is None, reason="run tools/convert_models/convert.py first")
def test_a_searchable_copy_can_still_be_rebuilt(tmp_path):
    # its invisible text shows nothing: the page is not text already
    src = _scan_png(tmp_path)
    c = Client(tmp_path / "cache" / "tiles", {"REGLYPH_FONT_DIRS": str(BUNDLED)})
    try:
        c.wait(lambda m: m.get("method") == "core.ready")
        c.call("fonts.rebuild", timeout=120)
        doc = c.call("session.open", path=str(src))["result"]["doc_id"]
        c.call("ocr.page", doc_id=doc, page=0, timeout=120)
        out = c.call("session.to_pdf", doc_id=doc, searchable=True)["result"]["path"]
        assert "臺灣" in pymupdf.open(out)[0].get_text()  # the copy is searchable
        pdf = c.call("session.open", path=out)["result"]["doc_id"]
        r = c.call("page.rebuild", doc_id=pdf, page=0, timeout=180)
        assert r.get("result", {}).get("lines", 0) >= 2, r
    finally:
        c.close()


@pytest.mark.skipif(find_models() is None, reason="run tools/convert_models/convert.py first")
def test_one_font_for_every_line_of_a_rebuilt_page(tmp_path):
    src = _scan_png(tmp_path)
    c = Client(tmp_path / "cache" / "tiles", {"REGLYPH_FONT_DIRS": str(BUNDLED)})
    try:
        c.wait(lambda m: m.get("method") == "core.ready")
        c.call("fonts.rebuild", timeout=120)
        doc = c.call("session.open", path=str(src))["result"]["doc_id"]
        out = c.call("session.to_pdf", doc_id=doc, searchable=False)["result"]["path"]
        pdf = c.call("session.open", path=out)["result"]["doc_id"]
        r = c.call("page.rebuild", doc_id=pdf, page=0, timeout=180)["result"]
        added = [e for e in r["changes"]["history"]["edits"] if e["engine"] == "insert"]
        assert len(added) == 2

        def at(x, y):  # the added text clicked at user-space (x, y)
            return c.call("edit.select", doc_id=pdf, page=0, x=x, y=y)["result"]["added"]

        # the image is 1400 x 420 px on a 1050 x 315 pt page; "Total ..." stands at 120-482 x 256-303 px
        latin, chinese = at(225, 315 - 210), at(225, 315 - 103)
        assert latin["text"].startswith("Total") and chinese["text"].startswith("臺灣")
        box = latin["box"]
        latin = {"id": latin["edit_id"], "new_text": latin["text"]}

        def commit(font):
            return c.call("insert.commit", doc_id=pdf, page=0, box={**box, "font": font}, text=latin["new_text"],
                          edit_id=latin["id"], whole_page=True, timeout=60)["result"]

        # a Latin font cannot draw the Chinese line: that line keeps its own
        assert commit("LiberationSerif")["restyled"] == 0
        assert commit("NotoSerifCJKtc-Regular")["restyled"] == 1  # covers both lines: both take it
        assert at(225, 315 - 210)["box"]["font"] == at(225, 315 - 103)["box"]["font"] == "NotoSerifCJKtc-Regular"
        c.call("edit.undo", doc_id=pdf)  # one undo: both lines go back
        assert at(225, 315 - 210)["box"]["font"] == "LiberationSerif"
        assert at(225, 315 - 103)["box"]["font"] == chinese["box"]["font"]
    finally:
        c.close()


@pytest.mark.skipif(find_models() is None, reason="run tools/convert_models/convert.py first")
def test_the_text_of_a_searchable_copy_follows_an_edit(tmp_path):
    src = _scan_png(tmp_path)
    c = Client(tmp_path / "cache" / "tiles", {"REGLYPH_FONT_DIRS": str(BUNDLED)})

    def ok(m):
        assert "result" in m, m
        return m["result"]

    try:
        c.wait(lambda m: m.get("method") == "core.ready")
        c.call("fonts.rebuild", timeout=120)
        doc = ok(c.call("session.open", path=str(src)))["doc_id"]
        c.call("ocr.page", doc_id=doc, page=0, timeout=120)
        copy = ok(c.call("session.to_pdf", doc_id=doc, searchable=True))["path"]
        doc = ok(c.call("session.open", path=copy))["doc_id"]

        def found(text):
            return len(ok(c.call("edit.find", doc_id=doc, query=text))["matches"])

        (hit,) = ok(c.call("edit.find", doc_id=doc, query="營業收入"))["matches"]
        x0, y0, x1, y1 = hit["selection"]["rect"]
        line = ok(c.call("ocr.at", doc_id=doc, page=0, x=(x0 + x1) / 2, y=(y0 + y1) / 2, timeout=180))["line"]
        new = line["text"].replace("營業收入", "年度支出")  # not one of these is in the layer yet
        assert new != line["text"]
        r = ok(c.call("raster.commit", doc_id=doc, page=0, line=line, text=new, allow_overflow=True, timeout=180))
        assert r["status"] == "ok" and r["detail"] == "", r  # nothing left to warn about
        assert (found("年度支出"), found("營業收入")) == (1, 0)
        out = tmp_path / "out.pdf"
        assert ok(c.call("session.save_as", doc_id=doc, path=str(out), timeout=120))["conflicts"] == []
        report = ok(c.call("session.verify", doc_id=doc, path=str(out), timeout=180))
        assert report["ok"], report
        page = pymupdf.open(str(out))[0]
        assert {f[3] for f in page.get_fonts()} == {"ReGlyphInvisible"}  # no real font for text nobody sees
        text = page.get_text()
        assert "年度支出" in text and "營業收入" not in text
        ok(c.call("edit.undo", doc_id=doc, timeout=120))
        assert (found("年度支出"), found("營業收入")) == (0, 1)
        ok(c.call("edit.redo", doc_id=doc, timeout=120))
        assert (found("年度支出"), found("營業收入")) == (1, 0)
    finally:
        c.close()
