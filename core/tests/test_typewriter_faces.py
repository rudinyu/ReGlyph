"""Typewriter faces for typed lines in images (plan section 7, 2026-12-21)."""

from __future__ import annotations

import cv2
import numpy as np
import pytest

from reglyph_core.fonts.index import FontIndex, bundled_font_dir
from reglyph_core.fonts.substitute import monospaced, typewriter_faces

PRIME = bundled_font_dir() / "CourierPrime-Bold.ttf"
pytestmark = pytest.mark.skipif(not PRIME.exists(), reason="bundled fonts not fetched")


def test_an_even_pitch_is_monospaced():
    even = [(10 + 20 * i, 0, 22 + 20 * i, 30) for i in range(8)]
    assert monospaced(even)
    # proportional print: narrow and wide letters side by side
    widths = [6, 6, 20, 20, 6, 20, 6, 6]  # i, l, m, w ...
    x, boxes = 0.0, []
    for w in widths:
        boxes.append((x, 0, x + w, 30))
        x += w + 2
    assert not monospaced(boxes)
    assert not monospaced(even[:4])  # too few to tell


@pytest.fixture(scope="module")
def fonts(tmp_path_factory):
    idx = FontIndex(tmp_path_factory.mktemp("idx") / "f.sqlite", [bundled_font_dir()])
    idx.rebuild()
    return idx


def test_typewriter_faces_are_upright_and_cover_full_width_forms(fonts):
    names = [f.postscript_name for f in typewriter_faces(fonts, "@￥1,358,440.-")]
    assert names[:2] == ["CourierPrime-Bold", "CourierPrime-Regular"] or \
        names[:2] == ["CourierPrime-Regular", "CourierPrime-Bold"]
    assert not any("Italic" in n for n in names)
    assert typewriter_faces(fonts, "合計") == []  # no typewriter face has Chinese


def test_a_typed_line_is_fitted_with_a_typewriter_face(tmp_path):
    """Matching by outline can leave every typewriter face out (a typed scan is
    blurred and uneven); the fit of a monospaced line tries them anyway."""
    import pymupdf

    from reglyph_core.ocr.models import find_models
    from reglyph_core.render.text_renderer import FaceRef, RenderParams, composite, render

    from .test_rpc import Client

    if find_models() is None:
        pytest.skip("OCR models missing")
    p = RenderParams(FaceRef(str(PRIME)), 44, color=(30, 30, 30), blur_sigma=1.0)
    img = np.full((200, 1300, 3), 238, np.uint8)
    img = composite(img, render("TOTAL 1,358,440.- 2,716,880.-", p), p, (60.0, 110.0))
    png = tmp_path / "typed.png"
    cv2.imwrite(str(png), img)
    doc = pymupdf.open()
    page = doc.new_page(width=img.shape[1] * 72 / 300, height=img.shape[0] * 72 / 300)
    page.insert_image(page.rect, filename=str(png))
    doc.save(tmp_path / "typed.pdf")

    c = Client(tmp_path / "cache" / "tiles", {"REGLYPH_FONT_DIRS": str(bundled_font_dir())})
    try:
        c.wait(lambda m: m.get("method") == "core.ready")
        c.call("fonts.rebuild", timeout=300)
        d = c.call("session.open", path=str(tmp_path / "typed.pdf"))["result"]["doc_id"]
        lines = c.call("ocr.page", doc_id=d, page=0, timeout=300)["result"]["lines"]
        line = max(lines, key=lambda ln: len(ln["text"]))
        # what matching gave for the user's typed scan on Windows: a sans face only
        r = c.call("render.fit", doc_id=d, page=0, line=line, fonts=["LiberationSans"], timeout=300)
        assert "result" in r, r
        assert r["result"]["font"].startswith("CourierPrime"), r["result"]["ranked"]
    finally:
        c.close()
