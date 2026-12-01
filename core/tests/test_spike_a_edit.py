"""Spike A: click -> char/font -> change one digit -> Save As, on synthetic PDFs."""

from __future__ import annotations

import numpy as np
import pymupdf
import pypdfium2 as pdfium
import pytest

from reglyph_core.document.pdf.mupdf_backend import EditError, PdfDocument
from reglyph_core.model import EditStatus

from .conftest import char_point

KINDS = ["truetype_simple", "cff_identity_h"]
TOTAL = "合計金額 NT$ 12,345.67 元"
DPI = 144


def _edit(testset, kind, tmp_path, new="5"):
    pdf, ann = testset[kind]
    d = PdfDocument(pdf)
    hit = d.hit_test(0, *char_point(ann, 0, TOTAL, "3"))
    res = d.replace_char(hit, new)
    out = d.save_as(tmp_path / f"{kind}-edited.pdf")
    d.close()
    return pdf, out, hit, res


# ------------------------------------------------------------------ hit test


@pytest.mark.parametrize("kind", KINDS)
def test_hit_test_digit_reports_char_font_and_style(testset, kind):
    pdf, ann = testset[kind]
    d = PdfDocument(pdf)
    hit = d.hit_test(0, *char_point(ann, 0, TOTAL, "3"))
    assert hit is not None
    assert hit.glyph.char == "3"
    assert hit.run_text == TOTAL
    assert hit.run_text[slice(*hit.number_range)] == "12,345.67"
    assert hit.style.size_pt == pytest.approx(12)
    assert hit.style.fill[0] == "DeviceRGB"
    assert hit.style.fill[1] == pytest.approx((0.1, 0.1, 0.3), abs=1e-3)
    assert hit.style.font.subset_tag is not None  # subset font, tag split off
    expected = "TW-Sung" if kind == "truetype_simple" else "SourceHanSansTC"
    assert expected in hit.style.font.postscript_name
    # quad is user space (origin bottom-left): baseline line is at y=710
    x0, y0, x1, y1 = hit.glyph.quad.rect
    assert y0 < 710 < y1 and x1 > x0


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("ch", ["金", "N", "$"])
def test_hit_test_mixed_script(testset, kind, ch):
    pdf, ann = testset[kind]
    hit = PdfDocument(pdf).hit_test(0, *char_point(ann, 0, TOTAL, ch))
    assert hit.glyph.char == ch


@pytest.mark.parametrize("kind", KINDS)
def test_hit_test_simplified_line_uses_its_own_font(testset, kind):
    pdf, ann = testset[kind]
    hit = PdfDocument(pdf).hit_test(0, *char_point(ann, 0, "简体测试 合计 456.78", "体"))
    assert hit.glyph.char == "体"  # never converted to 體
    if kind == "cff_identity_h":
        assert "SourceHanSansSC" in hit.style.font.postscript_name


@pytest.mark.parametrize("kind", KINDS)
def test_hit_test_outside_text_returns_none(testset, kind):
    pdf, _ = testset[kind]
    assert PdfDocument(pdf).hit_test(0, 300, 300) is None


# ------------------------------------------------------------------ edit + export


@pytest.mark.parametrize("kind", KINDS)
def test_edited_text_is_extractable_by_two_parsers(testset, kind, tmp_path):
    pdf, out, _hit, res = _edit(testset, kind, tmp_path)
    assert res.status is EditStatus.OK
    assert res.width_delta_pt == pytest.approx(0)

    text = pymupdf.open(out)[0].get_text()
    assert "12,545.67" in text and "12,345.67" not in text

    pdoc = pdfium.PdfDocument(str(out))
    ptext = pdoc[0].get_textpage().get_text_range()
    assert "12,545.67" in ptext and "12,345.67" not in ptext

    # other pages untouched
    src = pymupdf.open(pdf)
    dst = pymupdf.open(out)
    for p in range(1, src.page_count):
        assert src[p].get_text() == dst[p].get_text()


@pytest.mark.parametrize("kind", KINDS)
def test_edit_reuses_original_font_and_glyph(testset, kind, tmp_path):
    _pdf, out, hit, _ = _edit(testset, kind, tmp_path)
    doc = pymupdf.open(out)
    span = next(s for s in doc[0].get_texttrace()
                if "".join(chr(c[0]) for c in s["chars"]) == "合計金額 NT$ 12,545.67 元")
    chars = span["chars"]
    edited = chars[hit.index_in_run]
    other_five = next(c for i, c in enumerate(chars) if chr(c[0]) == "5" and i != hit.index_in_run)
    assert chr(edited[0]) == "5"
    assert edited[1] == other_five[1]  # same glyph id as the existing '5'
    assert hit.style.font.postscript_name.split("-")[0] in span["font"].replace(" ", "")
    # no new font resources were added
    assert len(doc[0].get_fonts()) == len(pymupdf.open(testset[kind][0])[0].get_fonts())


def _render_mupdf(path, page):
    pix = pymupdf.open(path)[page].get_pixmap(dpi=DPI)
    return np.frombuffer(pix.samples, np.uint8).reshape(pix.height, pix.width, pix.n)


def _render_pdfium(path, page):
    return pdfium.PdfDocument(str(path))[page].render(scale=DPI / 72).to_numpy()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("render", [_render_mupdf, _render_pdfium], ids=["mupdf", "pdfium"])
def test_only_edited_glyph_pixels_change(testset, kind, render, tmp_path):
    pdf, out, hit, _ = _edit(testset, kind, tmp_path)
    page_h = pymupdf.open(pdf)[0].rect.height
    a, b = render(pdf, 0), render(out, 0)
    assert a.shape == b.shape
    diff = np.any(a != b, axis=2)
    ys, xs = np.nonzero(diff)
    assert len(xs) > 0, "edit produced no visible change"
    # glyph rect in pixel space (top-left origin) plus 2 px anti-aliasing margin
    x0, y0, x1, y1 = hit.glyph.quad.rect
    s = DPI / 72
    px0, px1 = x0 * s - 2, x1 * s + 2
    py0, py1 = (page_h - y1) * s - 2, (page_h - y0) * s + 2
    outside = (xs < px0) | (xs > px1) | (ys < py0) | (ys > py1)
    assert not outside.any(), f"{outside.sum()} changed pixels outside the edited glyph"
    for p in (1, 2):
        assert np.array_equal(render(pdf, p), render(out, p))


@pytest.mark.parametrize("kind", KINDS)
def test_only_the_operand_bytes_change(testset, kind, tmp_path):
    pdf, out, hit, _ = _edit(testset, kind, tmp_path)
    src, dst = pymupdf.open(pdf), pymupdf.open(out)
    sx, dx = src[0].get_contents(), dst[0].get_contents()
    assert len(sx) == len(dx)
    edited = sx.index(hit.content.stream_xref)
    for k, (x, y) in enumerate(zip(sx, dx)):
        a, b = src.xref_stream(x), dst.xref_stream(y)
        if k != edited:
            assert a == b
            continue
        assert len(a) == len(b)
        changed = [i for i in range(len(a)) if a[i] != b[i]]
        assert changed
        assert all(hit.content.token_start <= i < hit.content.token_end for i in changed)
    for p in range(1, src.page_count):
        assert src[p].read_contents() == dst[p].read_contents()


@pytest.mark.parametrize("kind", KINDS)
def test_images_and_font_programs_byte_identical(testset, kind, tmp_path):
    pdf, out, _, _ = _edit(testset, kind, tmp_path)
    src, dst = pymupdf.open(pdf), pymupdf.open(out)
    for p in range(src.page_count):
        si, di = src[p].get_images(full=True), dst[p].get_images(full=True)
        assert len(si) == len(di) > 0
        for a, b in zip(si, di):
            assert src.xref_stream_raw(a[0]) == dst.xref_stream_raw(b[0])
        sf = {f[3]: src.extract_font(f[0])[3] for f in src[p].get_fonts()}
        df = {f[3]: dst.extract_font(f[0])[3] for f in dst[p].get_fonts()}
        assert sf == df


# ------------------------------------------------------------------ refusals


def test_missing_glyph_in_subset_is_refused_and_doc_untouched(testset):
    pdf, ann = testset["cff_identity_h"]
    d = PdfDocument(pdf)
    before = d.doc[0].read_contents()
    hit = d.hit_test(0, *char_point(ann, 0, TOTAL, "3"))
    res = d.replace_char(hit, "9")  # '9' never occurs in the document
    assert res.status is EditStatus.MISSING_GLYPH
    assert d.doc[0].read_contents() == before
    assert not d.dirty_pages


def test_empty_glyph_slot_in_subset_is_not_treated_as_present(testset):
    """The CFF subset keeps empty slots (retain_gids); CID 26 ('9') must not
    count as encodable even though the slot exists."""
    pdf, ann = testset["cff_identity_h"]
    d = PdfDocument(pdf)
    hit = d.hit_test(0, *char_point(ann, 0, TOTAL, "3"))
    codec = next(s.codec for s in d._page_index(0).slots if s.codec.xref == hit.style.font.xref)
    assert codec.glyph_has_outline(22)  # '5'
    assert not codec.glyph_has_outline(26)  # '9': slot exists, outline empty


def test_truetype_simple_subset_has_all_ascii(testset):
    """ReportLab's first subset always carries ASCII, so '9' *is* encodable."""
    pdf, ann = testset["truetype_simple"]
    d = PdfDocument(pdf)
    hit = d.hit_test(0, *char_point(ann, 0, TOTAL, "3"))
    assert d.replace_char(hit, "9").status is EditStatus.OK


def test_wider_glyph_reports_overflow_and_is_not_applied(testset):
    pdf, ann = testset["cff_identity_h"]
    d = PdfDocument(pdf)
    before = d.doc[0].read_contents()
    hit = d.hit_test(0, *char_point(ann, 0, TOTAL, "3"))
    res = d.replace_char(hit, "金")  # in subset, 1000 units vs 555
    assert res.status is EditStatus.OVERFLOW
    assert res.width_delta_pt == pytest.approx((1000 - 555) / 1000 * 12, abs=0.01)
    assert d.doc[0].read_contents() == before


@pytest.mark.parametrize("kind", KINDS)
def test_save_as_refuses_to_overwrite_original(testset, kind):
    pdf, _ = testset[kind]
    with pytest.raises(EditError):
        PdfDocument(pdf).save_as(pdf)
