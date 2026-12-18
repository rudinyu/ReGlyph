"""A whole line deleted: new text "" removes PDF text, and erases a line of a picture."""

from __future__ import annotations

import cv2
import numpy as np
import pymupdf
import pytest

from .test_page_glyphs import CELLS, SANS, TIMES, _page
from .test_raster_phase6 import ok, write_png
from .test_rpc import Client


def _client(tmp_path):
    d = tmp_path / "fonts"
    d.mkdir()
    for f in (TIMES, SANS):
        (d / f.name).symlink_to(f)
    c = Client(tmp_path / "cache" / "tiles", {"REGLYPH_FONT_DIRS": str(d)})
    c.wait(lambda m: m.get("method") == "core.ready")
    c.call("fonts.rebuild", timeout=120)
    return c


@pytest.mark.skipif(not TIMES.exists(), reason="Times New Roman not installed")
def test_a_line_of_pdf_text_is_deleted_and_the_others_stay(tmp_path):
    pdf = tmp_path / "a.pdf"
    d = pymupdf.open()
    pg = d.new_page()
    pg.insert_text((72, 100), "Invoice total 2026 paid", fontsize=14)
    pg.insert_text((72, 140), "Second line stays", fontsize=14)
    d.save(pdf)
    c = _client(tmp_path)
    try:
        doc = ok(c.call("session.open", path=str(pdf)))["doc_id"]
        sel = ok(c.call("edit.find", doc_id=doc, query="Invoice total 2026 paid"))["matches"][0]["selection"]
        assert ok(c.call("edit.preview", doc_id=doc, selection=sel, text="", timeout=120))["status"] == "ok"
        assert ok(c.call("edit.commit", doc_id=doc, selection=sel, text="", timeout=120))["status"] == "ok"
        out = tmp_path / "out.pdf"
        ok(c.call("session.save_as", doc_id=doc, path=str(out)))
        assert pymupdf.open(out)[0].get_text().split() == ["Second", "line", "stays"]
    finally:
        c.close()


@pytest.mark.skipif(not TIMES.exists(), reason="Times New Roman not installed")
def test_a_line_of_a_picture_is_erased_and_nothing_else_changes(tmp_path):
    png = write_png(tmp_path / "cells.png", _page(CELLS))
    c = _client(tmp_path)
    try:
        info = ok(c.call("session.open", path=str(png)))
        doc, k = info["doc_id"], info["pages"][0]["w"] / 1100
        ln = ok(c.call("ocr.at", doc_id=doc, page=0, x=150 * k, y=217 * k, timeout=180))["line"]
        assert "8372" in ln["text"]
        pv = ok(c.call("raster.preview", doc_id=doc, page=0, line=ln, text="", timeout=300))
        assert pv["status"] == "ok" and pv["file"]
        assert ok(c.call("raster.commit", doc_id=doc, page=0, line=ln, text="", timeout=300))["status"] == "ok"
        out = tmp_path / "out.png"
        ok(c.call("session.save_as", doc_id=doc, path=str(out)))
        before, after = cv2.imread(str(png)), cv2.imread(str(out))
        changed = np.abs(before.astype(int) - after.astype(int)).sum(axis=2) > 30
        ys, xs = np.nonzero(changed)
        assert 60 < xs.min() and xs.max() < 260 and 180 < ys.min() and ys.max() < 260  # that line only
        gray = cv2.cvtColor(after, cv2.COLOR_BGR2GRAY)[195:240, 70:270]
        assert gray.min() > 200  # no ink left there
        back = ok(c.call("session.open", path=str(out)))["doc_id"]
        texts = [x["text"] for x in ok(c.call("ocr.page", doc_id=back, page=0, timeout=300))["lines"]]
        assert not any("8372" in t for t in texts) and any("24584" in t for t in texts)
    finally:
        c.close()
