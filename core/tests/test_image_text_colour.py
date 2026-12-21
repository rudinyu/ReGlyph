"""Text colour of image edits: only the characters selected change colour, and
keep their shapes (render/recolor.py)."""
from __future__ import annotations

import cv2
import numpy as np
import pymupdf
import pytest

from reglyph_core.fonts.index import bundled_font_dir
from reglyph_core.ocr.models import find_models
from reglyph_core.render.raster_edit import LineGeometry, apply
from reglyph_core.render.recolor import char_spans, recolor
from reglyph_core.render.text_renderer import FaceRef, RenderParams, composite, render

from .test_rpc import Client

SANS = bundled_font_dir() / "LiberationSans-Regular.ttf"
pytestmark = pytest.mark.skipif(not SANS.exists(), reason="bundled fonts not fetched")
TEXT = "Total due 12,345.67 USD"
RED = [0.85, 0.1, 0.1]
ORIGIN = (60.3, 120.6)


def line_image(text: str = TEXT):
    p = RenderParams(FaceRef(str(SANS)), 44, color=(30, 30, 30))
    bg = np.full((200, 1000, 3), (236, 238, 240), np.uint8)
    r = render(text, p)
    img = composite(bg, r, p, ORIGIN)
    x0 = ORIGIN[0]
    chars = []
    for i, ch in enumerate(text):
        d1 = r.char_x[i + 1] if i + 1 < len(text) else r.advance
        chars.append((ch, (x0 + r.char_x[i], ORIGIN[1] - 34, x0 + d1, ORIGIN[1] + 8), 0.99))
    quad = ((x0, ORIGIN[1] - 34), (x0 + r.advance, ORIGIN[1] - 34), (x0 + r.advance, ORIGIN[1] + 8),
            (x0, ORIGIN[1] + 8))
    return img, quad, chars, p, r


def reddish(img, x0, x1) -> np.ndarray:
    """Ink pixels in columns [x0, x1) of the line that are red, and all ink pixels there."""
    band = img[70:140, int(x0):int(x1)].astype(int)
    ink = band.sum(axis=2) < 450
    red = ink & (band[..., 2] - band[..., 0] > 60)
    return red, ink


def test_only_the_selected_characters_change_colour():
    img, quad, chars, p, r = line_image()
    start = TEXT.index("345")
    spans = char_spans(img, quad, chars, TEXT, TEXT, None)
    out, area = recolor(img, quad, spans, [[start, start + 3, RED]])
    assert area is not None
    x = ORIGIN[0]
    a, b = x + r.char_x[start], x + r.char_x[start + 3]
    red, ink = reddish(out, a + 2, b - 2)
    assert red.sum() > 0.8 * ink.sum()  # the three characters are red
    for i, j in ((0, start - 1), (start + 4, len(TEXT))):  # (a column off: the edges may share)
        red, ink = reddish(out, x + r.char_x[i], x + (r.char_x[j] if j < len(TEXT) else r.advance))
        assert red.sum() == 0 and ink.sum() > 0
    # the shapes are the same: as much ink, in the same places
    before = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY) < 150
    after = (cv2.cvtColor(out, cv2.COLOR_BGR2GRAY) < 150) | (out[..., 2].astype(int) - out[..., 0] > 60)
    assert (before ^ after).sum() < 0.03 * before.sum()
    # the paper is left alone
    assert np.array_equal(out[:60], img[:60]) and np.array_equal(out[150:], img[150:])


def test_nothing_selected_colours_the_whole_line():
    img, quad, chars, p, r = line_image()
    spans = char_spans(img, quad, chars, TEXT, TEXT, None)
    out, _ = recolor(img, quad, spans, [[0, len(TEXT), RED]])
    red, ink = reddish(out, ORIGIN[0] - 2, ORIGIN[0] + r.advance + 2)
    assert red.sum() > 0.9 * ink.sum()


def test_the_new_characters_of_an_edit_are_found():
    img, quad, chars, p, r = line_image()
    new = TEXT.replace("12,345.67", "76,543.21")
    o, edited = apply(img, LineGeometry(quad, tuple(chars)), TEXT, new, p, ORIGIN, "align_left")
    assert o.status == "ok" and o.bbox is not None
    start = new.index("543")
    spans = char_spans(edited, quad, chars, TEXT, new, o.bbox)
    assert all(i in spans for i in range(len(new)) if not new[i].isspace())
    out, _ = recolor(edited, quad, spans, [[start, start + 3, RED]], o.bbox)
    rn = render(new, p)
    x = ORIGIN[0]
    red, ink = reddish(out, x + rn.char_x[start] + 2, x + rn.char_x[start + 3] - 2)
    assert red.sum() > 0.7 * ink.sum()
    red, ink = reddish(out, x, x + rn.char_x[new.index("76")])  # "Total due " stays as it was
    assert red.sum() == 0 and ink.sum() > 0
    red, ink = reddish(out, x + rn.char_x[new.index("USD")], x + rn.advance + 4)
    assert red.sum() == 0 and ink.sum() > 0


@pytest.fixture
def client(tmp_path):
    c = Client(tmp_path / "cache" / "tiles", {"REGLYPH_FONT_DIRS": str(bundled_font_dir())})
    c.wait(lambda m: m.get("method") == "core.ready")
    c.call("fonts.rebuild", timeout=120)
    yield c
    c.close()


def ok(m):
    assert "result" in m, m
    return m["result"]


@pytest.mark.skipif(find_models() is None, reason="OCR models missing")
def test_colour_alone_is_an_edit_that_is_saved_and_moved_lines_are_refused(client, tmp_path):
    img, *_ = line_image()
    png = tmp_path / "scan.png"
    pix = pymupdf.Pixmap(pymupdf.csRGB, img.shape[1], img.shape[0], cv2.cvtColor(img, cv2.COLOR_BGR2RGB).tobytes(),
                         False)
    pix.set_dpi(300, 300)
    pix.save(str(png))
    doc = ok(client.call("session.open", path=str(png)))["doc_id"]
    lines = ok(client.call("ocr.page", doc_id=doc, page=0, timeout=180))["lines"]
    line = max(lines, key=lambda ln: len(ln["text"]))
    text = line["text"]
    k = text.index("345")
    colors = [{"start": k, "end": k + 3, "color": RED}]
    args = dict(doc_id=doc, page=0, line=line, text=text, fonts=["LiberationSans"], colors=colors, timeout=180)
    pv = ok(client.call("raster.preview", **args))
    assert pv["status"] == "ok" and pv["file"]
    moved = client.call("raster.preview", **dict(args, style={"dx_pt": 20.0}))
    assert "error" in moved and "colour" in moved["error"]["message"]
    res = ok(client.call("raster.commit", **args))
    assert res["status"] == "ok"
    out = tmp_path / "edited.png"
    ok(client.call("session.save_as", doc_id=doc, path=str(out)))
    saved = cv2.imread(str(out)).astype(int)
    red = (saved[..., 2] - saved[..., 0] > 60) & (saved.sum(axis=2) < 500)
    ys, xs = np.nonzero(red)
    assert len(xs) > 100
    # only around "345": the rest of the line keeps its colour
    _img, _q, _c, p, r = line_image()
    s = TEXT.index("345")
    assert xs.min() > ORIGIN[0] + r.char_x[s] - 8 and xs.max() < ORIGIN[0] + r.char_x[s + 3] + 8
