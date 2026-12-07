"""The font report of a document: which fonts it uses and which are not installed here."""

from __future__ import annotations

import shutil
from pathlib import Path

import pymupdf
import pytest

from reglyph_core.fonts.index import FontIndex, bundled_font_dir
from reglyph_core.fonts.report import document_fonts, strip_subset_tag
from reglyph_core.rpc.protocol import ErrorCode

BUNDLED = bundled_font_dir()
NEEDED = ["LiberationSans-Regular.ttf", "LiberationSerif-Regular.ttf", "NotoSerifCJKtc-Regular.otf"]
pytestmark = pytest.mark.skipif(any(not (BUNDLED / f).exists() for f in NEEDED), reason="bundled fonts not fetched")


@pytest.fixture(scope="module")
def index(tmp_path_factory) -> FontIndex:
    d = tmp_path_factory.mktemp("fonts")
    for f in ("LiberationSans-Regular.ttf", "NotoSerifCJKtc-Regular.otf"):  # no Liberation Serif here
        shutil.copy(BUNDLED / f, d)
    idx = FontIndex(tmp_path_factory.mktemp("db") / "fonts.sqlite", [d])
    idx.rebuild()
    return idx


@pytest.fixture(scope="module")
def pdf(tmp_path_factory) -> str:
    doc = pymupdf.open()
    p0 = doc.new_page()
    p0.insert_text((72, 72), "Standard", fontname="helv")  # one of the 14 built-in fonts
    p0.insert_text((72, 100), "合計", fontname="china-t")  # a CJK font that is only named
    p1 = doc.new_page()
    p1.insert_font("LS", str(BUNDLED / "LiberationSans-Regular.ttf"))
    p1.insert_text((72, 72), "Installed here", fontname="LS")
    p1.insert_font("LF", str(BUNDLED / "LiberationSerif-Regular.ttf"))
    p1.insert_text((72, 100), "Not installed here", fontname="LF")
    p1.insert_text((72, 130), "Standard again", fontname="helv")
    doc.subset_fonts()
    path = tmp_path_factory.mktemp("pdf") / "fonts.pdf"
    doc.save(path)
    return str(path)


def by_name(fonts, start: str):
    return next(f for f in fonts if f.name.replace(" ", "").startswith(start))


def test_subset_tag_is_removed():
    assert strip_subset_tag("ABCDEF+MingLiU") == "MingLiU"
    assert strip_subset_tag("ArialMT") == "ArialMT"
    assert strip_subset_tag("Abcdef+Name") == "Abcdef+Name"  # not a subset tag


def test_installed_font_is_reported_installed(index, pdf):
    f = by_name(document_fonts(pdf, index), "LiberationSans")
    assert (f.status, f.embedded, f.subset, f.pages) == ("installed", True, True, [1])
    assert f.installed_as == "LiberationSans" and f.embeddable and f.stand_in == ""


def test_embedded_subset_of_a_missing_font_keeps_the_page_but_is_missing(index, pdf):
    f = by_name(document_fonts(pdf, index), "LiberationSerif")
    assert (f.status, f.embedded, f.subset, f.pages) == ("missing", True, True, [1])
    assert f.stand_in  # a similar installed face for new text; the original is still not here


def test_font_that_is_only_named_is_missing_and_not_embedded(index, pdf):
    fonts = document_fonts(pdf, index)
    f = next(f for f in fonts if f.kind == "Type0")
    assert (f.status, f.embedded, f.pages) == ("missing", False, [0])
    assert f.stand_in == "NotoSerifCJKtc-Regular"  # a Ming-style stand-in, not a promise it is the original


def test_standard_fonts_need_nothing_and_pages_are_merged(index, pdf):
    f = by_name(document_fonts(pdf, index), "Helvetica")
    assert (f.status, f.pages) == ("builtin", [0, 1])


def test_unknown_names_are_not_called_free(index, pdf):
    assert not any(f.free for f in document_fonts(pdf, index))


def test_fonts_document_rpc_reports_a_pdf_and_marks_a_picture_as_having_no_fonts(pdf, tmp_path):
    from .test_rpc import Client

    d = tmp_path / "fonts"
    d.mkdir()
    shutil.copy(BUNDLED / "LiberationSans-Regular.ttf", d)
    png = tmp_path / "scan.png"
    pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 40, 40), False).save(str(png))
    client = Client(tmp_path / "cache", {"REGLYPH_FONT_DIRS": str(d)})
    try:
        client.wait(lambda m: m.get("method") == "core.ready")
        assert "result" in client.call("fonts.rebuild", timeout=120)
        doc = client.call("session.open", path=pdf)["result"]["doc_id"]
        r = client.call("fonts.document", doc_id=doc)["result"]
        assert r["kind"] == "pdf" and not r["scanned"]
        status = {f["name"].replace(" ", ""): f["status"] for f in r["fonts"]}
        assert status["Helvetica"] == "builtin" and status["LiberationSerifRegular"] == "missing"
        assert status["LiberationSansRegular"] == "installed"
        pic = client.call("session.open", path=str(png))["result"]["doc_id"]
        assert client.call("fonts.document", doc_id=pic)["result"] == {"fonts": [], "kind": "image", "scanned": True}
        assert client.call("fonts.document", doc_id="nope")["error"]["code"] == ErrorCode.NOT_FOUND
    finally:
        client.close()
