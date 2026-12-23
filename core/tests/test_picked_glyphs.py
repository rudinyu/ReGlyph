"""Glyphs the user frames on the page: the new text is drawn with them, not the font."""

from __future__ import annotations

import cv2
import numpy as np
import pytest

from reglyph_core.render.raster_edit import glyph_from_box

from .test_page_glyphs import CELLS, SANS, TIMES, _page
from .test_raster_phase6 import write_png
from .test_rpc import Client


def test_a_box_without_ink_gives_no_glyph():
    page = np.full((100, 100, 3), 245, np.uint8)
    assert glyph_from_box(page, (10, 10, 60, 60), 30) is None
    cv2.putText(page, "4", (20, 60), cv2.FONT_HERSHEY_SIMPLEX, 1.5, (20, 20, 20), 3)
    g = glyph_from_box(page, (10, 10, 60, 70), 40)
    assert g and g["picked"] and 25 < g["ink_h"] < 45


@pytest.mark.skipif(not TIMES.exists(), reason="Times New Roman not installed")
def test_a_digit_the_line_lacks_is_drawn_with_the_one_the_user_framed(tmp_path):
    png = write_png(tmp_path / "cells.png", _page(CELLS))
    d = tmp_path / "fonts"
    d.mkdir()
    for f in (TIMES, SANS):
        (d / f.name).symlink_to(f)
    c = Client(tmp_path / "cache" / "tiles", {"REGLYPH_FONT_DIRS": str(d)})
    try:
        c.wait(lambda m: m.get("method") == "core.ready")
        c.call("fonts.rebuild", timeout=120)
        info = c.call("session.open", path=str(png))["result"]
        doc, k = info["doc_id"], info["pages"][0]["w"] / 1100
        ln = c.call("ocr.at", doc_id=doc, page=0, x=150 * k, y=217 * k, timeout=180)["result"]["line"]
        assert ln["text"].startswith("8372")
        # the "4" of 1415.09 in the first row: x about 101..123, y 58..92 in image pixels
        four = {"char": "4", "rect": [99 * k, 55 * k, 125 * k, 95 * k]}
        args = dict(doc_id=doc, page=0, line=ln, text=ln["text"].replace("8372", "8374"), page_glyphs="off",
                    timeout=300)
        font = c.call("raster.preview", **args)["result"]
        picked = c.call("raster.preview", picked_glyphs=[four], **args)["result"]
        assert font["status"] == picked["status"] == "ok" and picked["page_glyphs"] == "none"
        a, b = cv2.imread(font["file"]), cv2.imread(picked["file"])
        assert a.shape != b.shape or np.abs(a.astype(int) - b.astype(int)).max() > 40  # drawn otherwise, in the same tones
        empty = c.call("raster.preview", picked_glyphs=[{"char": "4", "rect": [600 * k, 400 * k, 640 * k, 440 * k]}],
                       **args)
        assert "no character in the box" in empty["error"]["message"]
        done = c.call("raster.commit", picked_glyphs=[four], **{**args, "page_glyphs": "off"})["result"]
        assert done["status"] == "ok"
    finally:
        c.close()
