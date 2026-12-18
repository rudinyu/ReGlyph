"""A scan stored turned (a landscape page kept as a portrait image, turned by /Rotate):
its text runs down the stored pixels, and is edited upright."""

from __future__ import annotations

import numpy as np
import pymupdf
import pytest

from .test_delete_line import _client
from .test_page_glyphs import CELLS, TIMES, _page
from .test_raster_phase6 import ok, write_png

pytestmark = pytest.mark.skipif(not TIMES.exists(), reason="Times New Roman not installed")


def _turned_pdf(tmp_path, k: int):
    """The cells page stored as np.rot90(page, k) and shown upright by /Rotate 90k."""
    img = np.ascontiguousarray(np.rot90(_page(CELLS), k))
    png = write_png(tmp_path / f"stored{k}.png", img)
    h, w = img.shape[:2]
    d = pymupdf.open()
    pg = d.new_page(width=w * 72 / 150, height=h * 72 / 150)
    pg.insert_image(pg.rect, filename=str(png))
    pg.set_rotation(90 * k)
    pdf = tmp_path / f"turned{k}.pdf"
    d.save(pdf)
    return pdf, img.shape


def _line(c, doc, text):
    lines = ok(c.call("ocr.page", doc_id=doc, page=0, timeout=300))["lines"]
    return next(ln for ln in lines if text in ln["text"])


@pytest.mark.parametrize("k", [0, 1, 2, 3])
def test_a_number_on_a_turned_scan_is_changed_and_the_scan_stays_turned(tmp_path, k):
    pdf, stored = _turned_pdf(tmp_path, k)
    c = _client(tmp_path)
    try:
        doc = ok(c.call("session.open", path=str(pdf)))["doc_id"]
        ln = _line(c, doc, "8372")
        new = ln["text"].replace("8372.16", "8372.19")
        assert ok(c.call("raster.preview", doc_id=doc, page=0, line=ln, text=new, timeout=300))["status"] == "ok"
        assert ok(c.call("raster.commit", doc_id=doc, page=0, line=ln, text=new, timeout=300))["status"] == "ok"
        out = tmp_path / "out.pdf"
        ok(c.call("session.save_as", doc_id=doc, path=str(out)))
        # stored as before: the same size, turned the same way
        with pymupdf.open(out) as o:
            pix = pymupdf.Pixmap(o, o[0].get_images()[0][0])
            assert (pix.h, pix.w) == stored[:2] and o[0].rotation == (90 * k) % 360
        doc2 = ok(c.call("session.open", path=str(out)))["doc_id"]
        texts = [x["text"] for x in ok(c.call("ocr.page", doc_id=doc2, page=0, timeout=300))["lines"]]
        assert any("8372.19" in t for t in texts), texts
        assert any("24584.90" in t for t in texts) and any("1415.09" in t for t in texts), texts
    finally:
        c.close()
