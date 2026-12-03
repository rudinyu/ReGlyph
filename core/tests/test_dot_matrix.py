"""Thin or dot-matrix print: a character the line lacks is borrowed from
another line of the page (same print head), and a substitute font glyph
takes the line's stroke width and ink density."""

from __future__ import annotations

import cv2
import numpy as np
import pytest

from reglyph_core.render.raster_edit import _match_weight, _stroke_width

from .dotmatrix import MING, page
from .test_raster_phase6 import SANS, ok, write_png
from .test_rpc import Client

pytestmark = pytest.mark.skipif(not MING.exists(), reason="TW-Sung test font missing")


@pytest.fixture
def client(tmp_path):
    d = tmp_path / "fonts"
    d.mkdir()
    for f in (SANS, MING):
        (d / f.name).symlink_to(f)
    c = Client(tmp_path / "cache" / "tiles", {"REGLYPH_FONT_DIRS": str(d)})
    c.wait(lambda m: m.get("method") == "core.ready")
    c.call("fonts.rebuild", timeout=120)
    yield c
    c.close()


def _date_line(c, doc):
    lines = ok(c.call("ocr.page", doc_id=doc, page=0, timeout=180))["lines"]
    return next(ln for ln in lines if "1151202" in ln["text"])


def test_a_digit_missing_from_the_line_is_borrowed_from_the_page(client, tmp_path):
    png = write_png(tmp_path / "note.png", page())
    doc = ok(client.call("session.open", path=str(png)))["doc_id"]
    ln = _date_line(client, doc)
    args = dict(doc_id=doc, page=0, line=ln, timeout=300)
    # "3" is not on this line but is in 0031408 on the first line: borrowed
    pv = ok(client.call("raster.preview", text=ln["text"].replace("1151202", "1151203"), **args))
    assert pv["status"] == "ok" and pv["banked"] >= 1
    # "7" is nowhere on the page: drawn with a font
    pv7 = ok(client.call("raster.preview", text=ln["text"].replace("1151202", "1151207"), **args))
    assert pv7["status"] == "ok" and pv7["banked"] == 0

    # the borrowed glyph travels with the edit: a fresh core replays it exactly
    ok(client.call("raster.commit", text=ln["text"].replace("1151202", "1151203"), **args))
    a = tmp_path / "a.png"
    ok(client.call("session.save_as", doc_id=doc, path=str(a), timeout=300))
    proj = ok(client.call("project.save", doc_id=doc, path=str(tmp_path / "p.reglyph")))["path"]
    fresh = Client(tmp_path / "cache2" / "tiles", {"REGLYPH_FONT_DIRS": str(tmp_path / "fonts")})
    try:
        fresh.wait(lambda m: m.get("method") == "core.ready")
        fresh.call("fonts.rebuild", timeout=120)
        doc2 = ok(fresh.call("project.open", path=proj, timeout=300))["info"]["doc_id"]
        b = tmp_path / "b.png"
        ok(fresh.call("session.save_as", doc_id=doc2, path=str(b), timeout=300))
    finally:
        fresh.close()
    assert np.array_equal(cv2.imread(str(a)), cv2.imread(str(b)))


def test_a_substitute_glyph_takes_the_line_weight():
    cov = np.zeros((60, 60), np.float32)
    cv2.rectangle(cov, (20, 5), (31, 55), 1.0, -1)  # a 12-px stem
    thin = _match_weight(cov, 0.5, 1.0)
    assert 4 <= _stroke_width(thin > 0.5) <= 8
    light = _match_weight(cov, 1.0, 0.6)
    assert abs(float(light.max()) - 0.6) < 1e-6
    assert np.array_equal(_match_weight(cov, 1.1, 0.95), cov)  # within tolerance: unchanged


def test_a_new_digit_keeps_the_line_size_on_a_tight_tilted_page(client, tmp_path):
    """Close lines photographed 1.2 degrees askew: the font fit came out about
    three times too large and the new digit (not on the page: drawn with a
    font) with it. The line's own digits agree on the size: they win."""
    from .dotmatrix import tight_page

    lines = ["單號:0031408     姓名:測試", "日期:1151202     序號:0000", "金額:$ 250"]
    img = tight_page(lines, tilt_deg=1.2)
    ideal = tight_page([ln.replace("1151202", "1151207") for ln in lines], tilt_deg=1.2)
    png = write_png(tmp_path / "form.png", img)
    doc = ok(client.call("session.open", path=str(png)))["doc_id"]
    ln = next(l for l in ok(client.call("ocr.page", doc_id=doc, page=0, timeout=180))["lines"] if "1151202" in l["text"])
    text = ln["text"].replace("1151202", "1151207")
    assert ok(client.call("raster.commit", doc_id=doc, page=0, line=ln, text=text, timeout=300))["status"] == "ok"
    out = tmp_path / "out.png"
    ok(client.call("session.save_as", doc_id=doc, path=str(out), timeout=300))
    edited = cv2.imread(str(out))
    changed = np.abs(edited.astype(int) - img.astype(int)).max(2) > 0
    ys, xs = np.nonzero(changed)
    # the change stays on its own line (no glyph three lines tall)
    assert ys.max() - ys.min() < 50
    g = lambda im: cv2.cvtColor(im[ys.min():ys.max() + 1, xs.min():xs.max() + 1], cv2.COLOR_BGR2GRAY).astype(np.float32)  # noqa: E731
    # a substitute glyph is solid where the print is dotted: closer, not equal
    assert np.abs(g(edited) - g(ideal)).mean() < 0.75 * np.abs(g(img) - g(ideal)).mean()
