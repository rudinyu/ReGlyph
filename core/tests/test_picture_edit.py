"""Text in a picture on an ordinary PDF page (a logo in a web page printed to
PDF): edited at the picture's own pixels and written back to its own image
object, keeping its colour space, bits per component and soft mask."""

from __future__ import annotations

import hashlib
import os
from pathlib import Path

import cv2
import numpy as np
import pymupdf
import pytest

from reglyph_core.document import raster
from reglyph_core.ocr.models import find_models

from .test_rpc import Client

FONTS = Path(os.environ.get("REGLYPH_TEST_FONT_DIR", Path.home() / "Library" / "Fonts"))
SANS = FONTS / "SourceHanSansTC-Regular.otf"
needs_ocr = pytest.mark.skipif(find_models() is None or not SANS.exists(), reason="models or test fonts missing")
needs_font = pytest.mark.skipif(not SANS.exists(), reason="test fonts missing")

LOGO_TEXT = "千諾國際 2024"
LOGO_RECT = pymupdf.Rect(72, 60, 72 + 168, 60 + 28.8)  # 700 x 120 px at 300 dpi
DARK, LIGHT = (0.15, 0.25, 0.45), (0.95, 0.96, 0.98)  # bands a logo sits on


def logo_png(text: str = LOGO_TEXT, alpha: bool = True) -> bytes:
    """A logo as a web page has it: coloured text on a transparent background."""
    from reglyph_core.render.text_renderer import FaceRef, RenderParams, composite, render

    colour = (40, 60, 210)  # BGR
    white = np.full((120, 700, 3), 255, np.uint8)
    p = RenderParams(FaceRef(str(SANS)), 64, color=(0, 0, 0))
    ink = composite(white, render(text, p), p, (20.0, 88.0))
    a = 255 - cv2.cvtColor(ink, cv2.COLOR_BGR2GRAY)
    if not alpha:
        out = np.full_like(white, 255)
        f = a.astype(np.float32)[..., None] / 255
        out = (np.array(colour) * f + out * (1 - f)).astype(np.uint8)
        return cv2.imencode(".png", out)[1].tobytes()
    bgra = np.dstack([np.full_like(a, colour[0]), np.full_like(a, colour[1]), np.full_like(a, colour[2]), a])
    return cv2.imencode(".png", bgra)[1].tobytes()


def web_page(doc: pymupdf.Document, logo: bytes, rotate: int = 0, text_over: bool = False,
             band=DARK) -> pymupdf.Page:
    page = doc.new_page(width=595, height=842)
    page.draw_rect(pymupdf.Rect(0, 0, 595, 160), fill=band, color=None)
    page.insert_text((72, 300), "Native text below the header", fontname="helv", fontsize=14)
    page.insert_image(LOGO_RECT, stream=logo, rotate=rotate)
    if text_over:
        page.insert_text((80, 80), "Overlay 2024", fontname="helv", fontsize=12, color=(1, 1, 1))
    return page


def logo_line(text: str = LOGO_TEXT) -> dict:
    """An OCR line over the logo (user space), for checks that refuse before any fit."""
    x0, x1 = LOGO_RECT.x0 + 5, LOGO_RECT.x1 - 5
    y0, y1 = 842 - LOGO_RECT.y1 + 4, 842 - LOGO_RECT.y0 - 4
    quad = [[x0, y1], [x1, y1], [x1, y0], [x0, y0]]
    step = (x1 - x0) / len(text)
    chars = [{"char": c, "quad": [[x0 + i * step, y1], [x0 + (i + 1) * step, y1], [x0 + (i + 1) * step, y0],
                                  [x0 + i * step, y0]], "confidence": 0.98} for i, c in enumerate(text)]
    return {"text": text, "quad": quad, "confidence": 0.98, "chars": chars}


def sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def ok(m):
    assert "result" in m, m
    return m["result"]


def samples(doc: pymupdf.Document, xref: int) -> bytes:
    return pymupdf.Pixmap(doc, xref).samples


def the_picture(doc: pymupdf.Document, pno: int = 0) -> tuple[int, int]:
    """(image xref, soft mask xref) of the page's one picture."""
    (img,) = doc[pno].get_images(full=True)
    return img[0], img[1]


@pytest.fixture
def client(tmp_path):
    d = tmp_path / "fonts"
    d.mkdir()
    (d / SANS.name).symlink_to(SANS)
    c = Client(tmp_path / "cache" / "tiles", {"REGLYPH_FONT_DIRS": str(d)})
    c.wait(lambda m: m.get("method") == "core.ready")
    c.call("fonts.rebuild", timeout=120)
    yield c
    c.close()


def _read_logo(c, doc_id) -> dict:
    r = ok(c.call("ocr.at", doc_id=doc_id, page=0, x=LOGO_RECT.x0 + 40, y=842 - (LOGO_RECT.y0 + 14), timeout=180))
    assert r["reason"] == "ok", r
    return r["line"]


def _ink(path: Path, band) -> int:
    """Pixels of the logo, scaled down (MuPDF scales a picture's colour and its
    soft mask apart: an edit that left the colour of erased pixels behind shows
    their outline there)."""
    pix = pymupdf.open(path)[0].get_pixmap(dpi=100, clip=LOGO_RECT, alpha=False)
    img = np.frombuffer(pix.samples, np.uint8).reshape(pix.h, pix.w, 3).astype(int)
    return int((np.abs(img - np.array(band) * 255).max(axis=2) > 40).sum())


@needs_font
def test_blanks_over_a_picture_do_not_stop_its_edit(client, tmp_path):
    """Word puts a blank where a picture stands in the text; it shows nothing."""
    for k, (over, editable) in enumerate(((" ", True), ("x", False))):
        doc = pymupdf.open()
        web_page(doc, logo_png())
        doc[0].insert_text((LOGO_RECT.x0 + 30, LOGO_RECT.y1 - 8), over, fontsize=14)
        doc.save(tmp_path / f"w{k}.pdf")
        doc_id = ok(client.call("session.open", path=str(tmp_path / f"w{k}.pdf")))["doc_id"]
        r = ok(client.call("raster.check", doc_id=doc_id, page=0, line=logo_line()))
        assert r["editable"] is editable, r


@needs_ocr
@pytest.mark.parametrize("band, alpha", [(DARK, True), (LIGHT, True), (LIGHT, False)],
                         ids=["light_text_on_dark", "dark_text_on_light", "opaque_logo"])
def test_a_logo_on_a_native_page_is_edited_in_its_own_image(client, tmp_path, band, alpha):
    doc = pymupdf.open()
    web_page(doc, logo_png(alpha=alpha), band=band)
    src = tmp_path / "web.pdf"
    doc.save(src)
    before = sha(src)
    with pymupdf.open(src) as d0:
        xref, smask = the_picture(d0)
        assert bool(smask) == alpha
        orig_img, orig_mask = samples(d0, xref), samples(d0, smask) if smask else b""
        orig_cs = d0.xref_get_key(xref, "ColorSpace")
    doc_id = ok(client.call("session.open", path=str(src)))["doc_id"]
    assert ok(client.call("page.kind", doc_id=doc_id, page=0))["scanned"] is False
    line = _read_logo(client, doc_id)
    assert "2024" in line["text"]
    assert ok(client.call("raster.check", doc_id=doc_id, page=0, line=line)) == {"editable": True, "reason": ""}
    new = line["text"].replace("2024", "2025")
    pv = ok(client.call("raster.preview", doc_id=doc_id, page=0, line=line, text=new,
                        fonts=["SourceHanSansTC-Regular"], timeout=180))
    assert pv["status"] == "ok" and Path(pv["file"]).exists()
    # the preview's rectangle lies in the logo
    x0, y0, x1, y1 = pv["rect"]
    assert LOGO_RECT.x0 - 1 <= x0 < x1 <= LOGO_RECT.x1 + 1 and 842 - LOGO_RECT.y1 - 1 <= y0 < y1 <= 842 - LOGO_RECT.y0 + 1
    res = ok(client.call("raster.commit", doc_id=doc_id, page=0, line=line, text=new,
                         fonts=["SourceHanSansTC-Regular"], timeout=180))
    assert res["status"] == "ok", res
    edit_id = res["edit_id"]
    assert "2025" in _read_logo(client, doc_id)["text"]

    out = tmp_path / "out.pdf"
    rep = ok(client.call("session.save_as", doc_id=doc_id, path=str(out), timeout=120))
    assert rep["edits"] == 1 and rep["conflicts"] == []
    assert sha(src) == before  # the original never changes
    v = ok(client.call("session.verify", doc_id=doc_id, path=str(out), timeout=120))
    assert v["ok"], v  # nothing changed outside the edited line
    # one digit changed: about as much ink as before, no outlines of the old one
    assert abs(_ink(out, band) - _ink(src, band)) < 0.1 * _ink(src, band)
    with pymupdf.open(out) as d1:
        assert "Native text below the header" in d1[0].get_text()
        x2, m2 = the_picture(d1)
        assert bool(m2) == alpha, "the soft mask is kept"
        assert d1.xref_get_key(x2, "ColorSpace")[0] == orig_cs[0]
        assert d1.xref_get_key(x2, "BitsPerComponent")[1] == "8"
        changed = np.frombuffer(samples(d1, x2), np.uint8) != np.frombuffer(orig_img, np.uint8)
        if alpha:
            # a logo in one colour keeps its colour samples; its mask changes where
            # the old digit was erased and the new one drawn, and nowhere else
            assert changed.mean() < 0.05
            moved = np.frombuffer(samples(d1, m2), np.uint8) != np.frombuffer(orig_mask, np.uint8)
            assert moved.any() and moved.mean() < 0.1
        else:
            assert changed.any() and changed.mean() < 0.1

    # turned off: the picture is the original again, sample for sample
    ok(client.call("edit.set_enabled", doc_id=doc_id, edit_id=edit_id, enabled=False, timeout=120))
    off = tmp_path / "off.pdf"
    ok(client.call("session.save_as", doc_id=doc_id, path=str(off), timeout=120))
    with pymupdf.open(off) as d2:
        x3, m3 = the_picture(d2)
        assert samples(d2, x3) == orig_img and (samples(d2, m3) if m3 else b"") == orig_mask
    ok(client.call("edit.set_enabled", doc_id=doc_id, edit_id=edit_id, enabled=True, timeout=120))

    # a project replays it on the file as opened
    proj = ok(client.call("project.save", doc_id=doc_id, path=str(tmp_path / "p.reglyph")))["path"]
    ok(client.call("edit.undo", doc_id=doc_id, timeout=120))
    assert "2024" in _read_logo(client, doc_id)["text"]
    opened = ok(client.call("project.open", path=proj, timeout=180))
    edits = opened["changes"]["history"]["edits"]
    assert [(e["new_text"], e["engine"], e["status"]) for e in edits] == [(new, "raster", "ok")]
    again = tmp_path / "again.pdf"
    ok(client.call("session.save_as", doc_id=opened["info"]["doc_id"], path=str(again), timeout=120))
    with pymupdf.open(out) as a, pymupdf.open(again) as b:
        assert samples(a, the_picture(a)[0]) == samples(b, the_picture(b)[0])


def test_light_text_on_a_dark_ground_is_told_apart():
    from reglyph_core.render.inverse import light_text

    crop = np.full((40, 200, 3), (115, 64, 38), np.uint8)  # dark blue band
    cv2.putText(crop, "2024", (10, 32), cv2.FONT_HERSHEY_SIMPLEX, 1.0, (40, 60, 210), 2)
    assert light_text(crop)
    assert not light_text(255 - crop)
    paper = np.full((40, 200, 3), 245, np.uint8)
    cv2.putText(paper, "2024", (10, 32), cv2.FONT_HERSHEY_SIMPLEX, 1.0, (30, 30, 30), 2)
    assert not light_text(paper)


@needs_font
@pytest.mark.parametrize("case, reason", [
    ("two_pages", "other pages"),
    ("rotated", "rotated"),
    ("text_over", "page's own text"),
    ("beside", "no image text"),
])
def test_pictures_that_cannot_be_edited_in_place_are_refused_saying_why(client, tmp_path, case, reason):
    doc = pymupdf.open()
    logo = logo_png()
    web_page(doc, logo, rotate=90 if case == "rotated" else 0, text_over=case == "text_over")
    if case == "two_pages":
        web_page(doc, logo)  # one image object, drawn on both pages
    src = tmp_path / "web.pdf"
    doc.save(src)
    doc_id = ok(client.call("session.open", path=str(src)))["doc_id"]
    line = logo_line()
    if case == "beside":  # native text, no picture under it
        line["quad"] = [[70, 548], [300, 548], [300, 536], [70, 536]]
    m = client.call("raster.preview", doc_id=doc_id, page=0, line=line, text=line["text"].replace("2024", "2025"),
                    fonts=["SourceHanSansTC-Regular"], timeout=60)
    assert m.get("error", {}).get("code") == -32004, m
    assert reason in m["error"]["message"], m
    # said up front, with the same words, so the popup offers no edit
    chk = ok(client.call("raster.check", doc_id=doc_id, page=0, line=line))
    assert chk == {"editable": False, "reason": m["error"]["message"]}


# ------------------------------------------------------------ writing back, colour space by colour space


def _page_with(doc: pymupdf.Document, head: str, data: bytes, rect=pymupdf.Rect(100, 100, 300, 200)) -> int:
    """A native page drawing one image object made from ``head`` and ``data``."""
    page = doc.new_page(width=400, height=300)
    page.insert_text((20, 250), "native", fontname="helv")
    xref = doc.get_new_xref()
    doc.update_object(xref, head)
    doc.update_stream(xref, data, compress=True)
    page.insert_image(rect, xref=xref)
    return xref


def _edit_box(im: raster.PageImage) -> None:
    im.pixels = im.pixels.copy()
    im.pixels[10:20, 10:30] = (0, 0, 0)


def _render(doc: pymupdf.Document) -> np.ndarray:
    pix = doc[0].get_pixmap(dpi=72, alpha=False)
    return np.frombuffer(pix.samples, np.uint8).reshape(pix.h, pix.w, pix.n)


def _write_and_check(doc, xref, keep_cs: str | None = None, keep_bpc: str | None = None):
    before = _render(doc)
    orig = doc.xref_stream_raw(xref)
    xref_found = raster.find_picture(doc, 0, [(150, 140), (250, 140), (250, 160), (150, 160)])
    assert xref_found == xref
    im = raster.load(doc, 0, None, xref)
    # nothing changed: the very same bytes back
    raster.write_back(doc, 0, im)
    assert doc.xref_stream_raw(xref) == orig
    _edit_box(im)
    raster.write_back(doc, 0, im)
    if keep_cs:
        assert doc.xref_get_key(xref, "ColorSpace")[1] == keep_cs
    if keep_bpc:
        assert doc.xref_get_key(xref, "BitsPerComponent")[1] == keep_bpc
    after = _render(doc)
    diff = np.abs(after.astype(int) - before.astype(int)).max(axis=2) > 8
    ys, xs = np.nonzero(diff)
    # only the edited box changed (image pixels 10-30 x 10-20 of a 64 x 32 image on 200 x 100 pt)
    assert len(ys) and xs.min() >= 100 + 10 * 200 / 64 - 2 and xs.max() <= 100 + 30 * 200 / 64 + 2
    assert ys.min() >= 100 + 10 * 100 / 32 - 2 and ys.max() <= 100 + 20 * 100 / 32 + 2
    raster.restore(doc, 0, im)
    assert doc.xref_stream_raw(xref) == orig
    return im


def test_a_cmyk_picture_stays_cmyk_and_keeps_its_untouched_samples():
    rng = np.random.default_rng(1)
    cmyk = rng.integers(0, 120, (32, 64, 4), dtype=np.uint8)
    doc = pymupdf.open()
    xref = _page_with(doc, "<< /Type /XObject /Subtype /Image /Width 64 /Height 32 /ColorSpace /DeviceCMYK "
                           "/BitsPerComponent 8 >>", cmyk.tobytes())
    im = _write_and_check(doc, xref, keep_cs="/DeviceCMYK", keep_bpc="8")
    _edit_box(im)
    raster.write_back(doc, 0, im)
    out = np.frombuffer(samples(doc, xref), np.uint8).reshape(32, 64, 4)
    mask = np.ones((32, 64), bool)
    mask[10:20, 10:30] = False
    assert (out[mask] == cmyk[mask]).all()


def test_a_one_bit_picture_stays_one_bit():
    """Scanned stamps and faxes are 1-bit (JBIG2, CCITT or Flate); the decode
    array is applied once, not twice."""
    bits = np.zeros((32, 64), np.uint8)
    bits[4:28, 36:60] = 1  # with /Decode [1 0], 1 is black
    data = np.packbits(bits, axis=1).tobytes()
    doc = pymupdf.open()
    xref = _page_with(doc, "<< /Type /XObject /Subtype /Image /Width 64 /Height 32 /ColorSpace /DeviceGray "
                           "/BitsPerComponent 1 /Decode [1 0] >>", data)
    _write_and_check(doc, xref, keep_cs="/DeviceGray", keep_bpc="1")


def test_a_palette_picture_is_written_in_the_colours_it_stands_for():
    rng = np.random.default_rng(2)
    idx = rng.integers(0, 4, (32, 64), dtype=np.uint8)
    doc = pymupdf.open()
    xref = _page_with(doc, "<< /Type /XObject /Subtype /Image /Width 64 /Height 32 "
                           "/ColorSpace [/Indexed /DeviceRGB 3 <ff0000 00ff00 0000ff ffffff>] "
                           "/BitsPerComponent 8 >>", idx.tobytes())
    _write_and_check(doc, xref)
    im = raster.load(doc, 0, None, xref)
    _edit_box(im)
    raster.write_back(doc, 0, im)
    assert doc.xref_get_key(xref, "ColorSpace")[1] == "/DeviceRGB"


def test_a_jpeg_picture_is_written_back_losslessly():
    rng = np.random.default_rng(3)
    img = cv2.GaussianBlur(rng.integers(0, 255, (32, 64, 3), dtype=np.uint8), (5, 5), 0)
    jpg = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 95])[1].tobytes()
    doc = pymupdf.open()
    page = doc.new_page(width=400, height=300)
    xref = doc.get_new_xref()
    doc.update_object(xref, "<< /Type /XObject /Subtype /Image /Width 64 /Height 32 /ColorSpace /DeviceRGB "
                            "/BitsPerComponent 8 >>")
    doc.update_stream(xref, jpg, compress=False)
    doc.xref_set_key(xref, "Filter", "/DCTDecode")  # after the stream: MuPDF drops it from raw streams
    page.insert_image(pymupdf.Rect(100, 100, 300, 200), xref=xref)
    im = _write_and_check(doc, xref, keep_cs="/DeviceRGB")  # every untouched pixel exactly as it was
    _edit_box(im)
    raster.write_back(doc, 0, im)
    assert doc.xref_get_key(xref, "Filter")[1] == "/FlateDecode"


def test_a_compressed_scan_survives_an_edit_and_its_undo():
    """Writing back or restoring a scan's image used to lose its /Filter (MuPDF
    drops it from a stream it is not to compress): a JPEG or Flate scan then
    rendered black after an edit, an undo or turning an edit off."""
    img = np.full((100, 200, 3), 200, np.uint8)
    img[40:60, 50:150] = 20
    for ext in (".jpg", ".png"):
        d = pymupdf.open()
        p = d.new_page(width=200, height=100)
        p.insert_image(p.rect, stream=cv2.imencode(ext, img)[1].tobytes())
        doc = pymupdf.open("pdf", d.tobytes(deflate=True))
        before = _render(doc)
        im = raster.load(doc, 0)
        filt = doc.xref_get_key(im.xref, "Filter")
        assert filt[0] != "null"
        im.pixels = im.pixels.copy()
        im.pixels[0:10, 0:10] = 0
        raster.write_back(doc, 0, im)
        after = _render(doc)
        assert abs(int(after[80, 180].mean()) - 200) < 10 and after[5, 5].max() < 40, ext
        raster.restore(doc, 0, im)
        assert doc.xref_get_key(im.xref, "Filter") == filt
        assert np.abs(_render(doc).astype(int) - before.astype(int)).max() <= 2, ext


@pytest.mark.parametrize("key, value, reason", [
    ("Mask", "[0 0 0 0 0 0]", "colour-key or stencil mask"),
    ("ColorSpace", "[/Separation /Gold /DeviceCMYK << /FunctionType 2 /Domain [0 1] /C0 [0 0 0 0] "
                   "/C1 [0 0.2 1 0] /N 1 >>]", "spot colours"),
    ("BitsPerComponent", "16", "16 bits"),
])
def test_pictures_whose_form_cannot_be_kept_are_refused(key, value, reason):
    doc = pymupdf.open()
    xref = _page_with(doc, "<< /Type /XObject /Subtype /Image /Width 64 /Height 32 /ColorSpace /DeviceRGB "
                           "/BitsPerComponent 8 >>", bytes(64 * 32 * 3))
    doc.xref_set_key(xref, key, value)
    with pytest.raises(raster.RasterError, match=reason):
        raster.find_picture(doc, 0, [(150, 140), (250, 140), (250, 160), (150, 160)])
