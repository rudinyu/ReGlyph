"""Search in the text of images: matching in recognised lines, and which pages are read."""

from __future__ import annotations

import os
from pathlib import Path

import numpy as np
import pymupdf
import pytest

from reglyph_core.ocr.models import find_models
from reglyph_core.text.ocr_search import find_spans, span_rect

from .test_rpc import Client

SANS = Path(os.environ.get("REGLYPH_TEST_FONT_DIR", Path.home() / "Library" / "Fonts")) / "SourceHanSansTC-Regular.otf"
needs_ocr = pytest.mark.skipif(find_models() is None or not SANS.exists(), reason="needs the OCR models and test font")


def spans(text, query, **kw):
    return [(s.start, s.end) for s in find_spans(text, query, **kw)]


def test_matching_is_normalised_and_ignores_blanks():
    assert spans("合計 NT$ 21,950 元", "NT$21,950元") == [(3, 15)]
    assert spans("合計NT$21,950元", "NT$ 21,950 元") == [(2, 12)]
    assert spans("ＡＢＣ　１２３", "abc123") == [(0, 7)]
    assert spans("Total TOTAL", "total") == [(0, 5), (6, 11)]
    assert spans("Total TOTAL", "total", case_sensitive=True) == []
    assert spans("aaaa", "aa") == [(0, 2), (2, 4)]
    assert spans("abc", " ") == [] and spans("", "a") == []


def test_traditional_and_simplified_do_not_match_each_other():
    assert spans("戶籍謄本", "户籍誊本") == []


def test_other_readings_count_only_when_asked():
    text, alts = "戶口名簿", [["户"], [], [], []]
    assert spans(text, "户口") == []
    found = find_spans(text, "户口", alternatives=alts)
    assert [(s.start, s.end, s.uncertain) for s in found] == [(0, 2, True)]
    assert find_spans(text, "戶口", alternatives=alts)[0].uncertain is False
    assert spans(text, "户口", alternatives=[["户"]]) == []  # not one for each character: not used


def test_box_of_a_match():
    quad = [[0, 10], [100, 10], [100, 0], [0, 0]]
    chars = [[[10 * i, 10], [10 * i + 10, 10], [10 * i + 10, 0], [10 * i, 0]] for i in range(10)]
    assert span_rect(quad, chars, 10, 2, 5) == [20, 0, 50, 10]
    assert span_rect(quad, [], 10, 2, 5) == [20, 0, 50, 10]
    del chars[2]  # a blank the recogniser left out: the box reaches into it, not over the next character
    assert span_rect(quad, chars, 9, 2, 4) == [27, 0, 50, 10]


# ---------------------------------------------------------------- through the core


def picture(text: str, w: int = 1000, h: int = 160, at=(60, 100), size: int = 44):
    from reglyph_core.render.text_renderer import FaceRef, RenderParams, composite, render

    p = RenderParams(FaceRef(str(SANS)), size, color=(20, 20, 20), blur_sigma=0.4)
    img = composite(np.full((h, w, 3), 250, np.uint8), render(text, p), p, at)
    return pymupdf.Pixmap(pymupdf.csRGB, w, h, img[..., ::-1].tobytes(), False)


def scan_page(doc, text: str, hidden: str = ""):
    page = doc.new_page(width=595, height=842)
    page.insert_image(page.rect, pixmap=picture(text, 1240, 1754, (150, 400), 50))
    if hidden:
        page.insert_text((72, 190), hidden, fontname="helv", fontsize=24, render_mode=3)
    return page


@pytest.fixture
def core(tmp_path):
    fonts = tmp_path / "fonts"
    fonts.mkdir()
    if SANS.exists():
        (fonts / SANS.name).symlink_to(SANS)
    c = Client(tmp_path / "cache" / "tiles", {"REGLYPH_FONT_DIRS": str(fonts)})
    c.wait(lambda m: m.get("method") == "core.ready")
    c.call("fonts.rebuild", timeout=120)
    yield c
    c.close()


def ok(m):
    assert "result" in m, m
    return m["result"]


@pytest.fixture
def mixed(tmp_path):
    """A native page with a picture, two scans, a searchable scan, and a page with text alone."""
    d = pymupdf.open()
    p = d.new_page(width=595, height=842)
    p.insert_text((72, 72), "Invoice 777 of 2026", fontname="helv", fontsize=14)
    p.insert_image(pymupdf.Rect(72, 300, 422, 356), pixmap=picture("Stamp no. 777 A"))
    scan_page(d, "Receipt 777 paid")
    scan_page(d, "Nothing here")
    scan_page(d, "Receipt 777 paid", hidden="Receipt 777 paid")
    d.new_page().insert_text((72, 72), "777", fontname="helv")
    out = tmp_path / "mixed.pdf"
    d.save(out)
    return out


@needs_ocr
def test_pages_are_read_when_asked_and_found_at_once_afterwards(core, mixed):
    doc = ok(core.call("session.open", path=str(mixed)))["doc_id"]
    r = ok(core.call("ocr.find", doc_id=doc, query="777", timeout=120))
    assert r["matches"] == [] and r["pending"] == [0, 1, 2] and r["pages"] == 3
    r = ok(core.call("ocr.find", doc_id=doc, query="777", pages=[1], recognise=True, timeout=240))
    assert [m["page"] for m in r["matches"]] == [1] and r["pending"] == []
    m = r["matches"][0]
    assert m["line"]["text"][m["start"]:m["end"]] == "777" and m["confidence"] > 0.8
    x0, y0, x1, y1 = m["rect"]
    assert 72 < x0 < x1 < 350 and 842 - 200 < y0 < y1 < 842 - 160
    r = ok(core.call("ocr.find", doc_id=doc, query="777", timeout=120))
    assert r["pending"] == [0, 2] and len(r["matches"]) == 1


@needs_ocr
def test_a_native_pages_own_text_is_not_found_twice(core, mixed):
    doc = ok(core.call("session.open", path=str(mixed)))["doc_id"]
    r = ok(core.call("ocr.find", doc_id=doc, query="777", pages=[0], recognise=True, timeout=240))
    assert [m["line"]["text"].replace(" ", "") for m in r["matches"]] == ["Stampno.777A"]
    assert len(ok(core.call("edit.find", doc_id=doc, query="777", pages=[0]))["matches"]) == 1


@needs_ocr
def test_regex_case_and_bad_input(core, tmp_path):
    png = tmp_path / "a.png"
    picture("Receipt 777 paid").save(str(png))
    doc = ok(core.call("session.open", path=str(png)))["doc_id"]

    def find(q, **kw):
        return ok(core.call("ocr.find", doc_id=doc, query=q, recognise=True, timeout=240, **kw))["matches"]

    assert len(find("RECEIPT")) == 1 and find("RECEIPT", case_sensitive=True) == []
    m, = find(r"\d+", regex=True)
    assert m["line"]["text"][m["start"]:m["end"]] == "777"
    assert "error" in core.call("ocr.find", doc_id=doc, query="(", regex=True)
    assert "error" in core.call("ocr.find", doc_id=doc, query="a", pages=[5])


@needs_ocr
def test_an_edited_image_is_found_by_its_new_text_and_undo_needs_no_new_reading(core, tmp_path):
    png = tmp_path / "a.png"
    picture("Receipt 777 paid").save(str(png))
    doc = ok(core.call("session.open", path=str(png)))["doc_id"]

    def find(q, recognise=False):
        return ok(core.call("ocr.find", doc_id=doc, query=q, recognise=recognise, timeout=240))

    line = find("777", True)["matches"][0]["line"]
    res = ok(core.call("raster.commit", doc_id=doc, page=0, line=line, text=line["text"].replace("777", "888"),
                       timeout=240))
    assert res["status"] == "ok"
    assert find("777")["pending"] == [0]  # what was read shows the old text
    assert len(find("888", True)["matches"]) == 1 and find("777")["matches"] == []
    ok(core.call("edit.undo", doc_id=doc, timeout=120))
    r = find("777")
    assert r["pending"] == [] and len(r["matches"]) == 1
    ok(core.call("edit.redo", doc_id=doc, timeout=120))
    assert len(find("888")["matches"]) == 1


@needs_ocr
def test_a_click_beside_native_text_leads_to_that_text(core, mixed):
    doc = ok(core.call("session.open", path=str(mixed)))["doc_id"]
    x = 72 + pymupdf.Font("helv").text_length("Invoice 777 of 2026", 14) + 9
    assert ok(core.call("edit.select", doc_id=doc, page=0, x=x, y=775))["selection"] is None
    r = ok(core.call("ocr.at", doc_id=doc, page=0, x=x, y=775, timeout=240))
    assert r["reason"] == "native_text" and r["line"] is None
    sel = ok(core.call("edit.select", doc_id=doc, page=0, x=r["native_at"][0], y=r["native_at"][1]))["selection"]
    assert sel["text"] == "2026" and sel["editable"]
