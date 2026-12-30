"""Where the characters of a read line stand: the boxes OCR gives are off by up to a
character on Latin text, and are put on the ink (``ocr.char_boxes``)."""

from __future__ import annotations

import cv2
import numpy as np
import pytest

from reglyph_core.fonts.index import bundled_font_dir
from reglyph_core.ocr.char_boxes import snap, snap_apart
from reglyph_core.render import raster_edit
from reglyph_core.render.text_renderer import FaceRef, RenderParams, composite, render

MONO = bundled_font_dir() / "CourierPrime-Bold.ttf"
SANS = bundled_font_dir() / "LiberationSans-Regular.ttf"


def line(text: str, face=MONO, size=40, blur=1.0, off=None, pale=()):
    """A line of print (blurred), what its characters' boxes would be if OCR read them
    ``off`` (a function of the position, in pixels) away, and where their ink really is."""
    p = RenderParams(FaceRef(str(face)), size, color=(30, 30, 30), blur_sigma=blur)
    r = render(text, p)
    img = np.full((56, int(r.advance) + 40, 3), 245, np.uint8)
    truth, read = [], []
    for i, (c, x) in enumerate(zip(text, r.char_x)):
        alone = render(c, p)
        q = RenderParams(FaceRef(str(face)), size, color=(150,) * 3 if i in pale else (30,) * 3, blur_sigma=blur)
        img = composite(img, alone, q, (20 + x, 42))
        cols = np.nonzero((alone.coverage > 0.3).any(axis=0))[0]
        a = 20 + x - alone.origin[0]
        truth.append((a + cols[0], a + cols[-1] + 1) if len(cols) else (20 + x, 20 + x + alone.advance))
        mid = 20 + x + alone.advance / 2 + (off(i) if off else 0)
        read.append((c, mid - 5, mid + 5))
    noise = np.random.default_rng(3).normal(0, 3, img.shape)
    return np.clip(img + noise, 0, 255).astype(np.uint8), read, truth


@pytest.mark.parametrize("text, face, off, pale", [
    ("NO.7-41,3-ROUTE", MONO, lambda i: 10, ()),  # all half a character late
    ("UNIT 40/75 BLK 6", MONO, lambda i: -9 if i > 5 else 6, ()),  # more after a blank
    ("REF:8012-3065", MONO, lambda i: 7, (8,)),  # a hyphen hardly to be seen
    ("Total 1,080.50", SANS, lambda i: 5, ()),
])
def test_every_character_gets_its_own_ink(text, face, off, pale):
    img, read, truth = line(text, face, off=off, pale=pale)
    got = snap(img, read)
    assert got is not None
    for c, (a, b), (x0, x1) in zip(text, got, truth):
        if not c.isspace():
            assert abs((a + b) / 2 - (x0 + x1) / 2) < 4, c


def test_a_line_that_cannot_be_cut_keeps_its_boxes():
    ground = np.random.default_rng(1).integers(0, 255, (56, 400, 3)).astype(np.uint8)
    assert snap(cv2.GaussianBlur(ground, (0, 0), 1), [("A", 10, 20), ("B", 300, 310)]) is None
    assert snap(np.full((56, 400, 3), 240, np.uint8), [("A", 10, 20), ("B", 300, 310)]) is None


@pytest.mark.parametrize("text, k", [("REF:8012-3065", 6), ("Total 1,080.50", 9), ("Order Balance", 8)])
def test_ink_of_a_character_not_read_can_be_nobodys(text, k):
    img, read, truth = line(text, SANS)
    left = [r for i, r in enumerate(read) if i != k]
    snapped = snap(img, left)
    got = snap_apart(img, left, snapped)
    assert got is not None
    for (a, b), (x0, x1), c in zip(got, truth[:k] + truth[k + 1:], text[:k] + text[k + 1:]):
        assert c.isspace() or abs((a + b) / 2 - (x0 + x1) / 2) < 5, c


@pytest.mark.parametrize("text", ["REF:8012-3065", "Total 1,080.50", "Order Balance"])
def test_a_line_read_whole_has_one_way_to_stand(text):
    img, read, _ = line(text, SANS)
    assert snap_apart(img, read, snap(img, read)) is None


def _token(text: str, img, boxes, changed):
    ink = raster_edit._ink(img)
    return raster_edit._token_boxes(ink, [(a, 4.0, b, 52.0) for a, b in boxes], text, changed, (4, 52), 48.0)


def test_characters_that_touch_part_where_the_ink_is_thinnest():
    text = "KEELSTAD"
    img, _read, truth = line(text, blur=2.2)
    boxes = [(a - 2.0, b + 2.0) for a, b in truth]  # each a little over the next
    got = _token(text, img, boxes, [3])
    assert got is not None
    for i, (a, b) in got.items():
        assert abs((a + b) / 2 - sum(truth[i]) / 2) < 5
    order = [got[i] for i in sorted(got)]
    assert all(p[1] <= q[0] for p, q in zip(order, order[1:]))


def test_specks_before_a_word_are_not_taken_for_its_letters():
    text = "HARBOR"
    img, _read, truth = line(text)
    wide = np.full((56, 260 + img.shape[1], 3), 245, np.uint8)
    wide[:, 260:] = img
    for x in range(6, 250, 24):  # a dotted line leads to it
        wide[38:42, x:x + 5] = 40
    boxes = [(a + 260, b + 260) for a, b in truth]
    got = _token(text, wide, boxes, [4])
    assert got is None or abs(sum(got[4]) / 2 - sum(boxes[4]) / 2) < 6


@pytest.mark.parametrize("gap", [5, 3])  # clear of the line below, and touching it
def test_the_line_above_is_not_erased_with_a_letter_under_it(gap):
    """On a fax the feet of one line are in the box of the next."""
    p = RenderParams(FaceRef(str(SANS)), 40, color=(30, 30, 30))
    above, below = render("ragging", p), render("DOCKSIDE", p)
    paper = np.full((130, 260, 3), 255, np.uint8)
    top = composite(paper, above, p, (22, 45))
    y = 45 + gap + 37  # of the lower line's baseline: its capitals are 29 high, a g reaches 9 below
    img = composite(top, below, p, (20, y))
    ink, lone = raster_edit._ink(img), raster_edit._ink(composite(paper, below, p, (20, y)))
    xs = [20 + x for x in below.char_x] + [20 + below.advance]
    boxes = [(a, y - 38.0, b, y + 8.0) for a, b in zip(xs, xs[1:])]
    region, _keep = raster_edit._ownership(ink, boxes, "DOCKSIDE", {1, 2, 3}, (y - 38, y + 8), 46.0)
    alone, _keep = raster_edit._ownership(lone, boxes, "DOCKSIDE", {1, 2, 3}, (y - 38, y + 8), 46.0)
    theirs = (raster_edit._ink(top) > 0) & (lone == 0)
    assert (region[theirs] > 0).mean() < 0.02
    assert (region[(alone > 0) & (lone > 0)] > 0).mean() > 0.97  # and the letters themselves are, whole
