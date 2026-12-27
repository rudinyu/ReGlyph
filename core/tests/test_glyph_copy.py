"""The page's own letters copied into a line's cells: nothing drawn with a font."""

from __future__ import annotations

import unicodedata

import cv2
import numpy as np
import pytest

from reglyph_core.render.glyph_copy import MissingGlyphs, apply_ops, plan

PITCH, H = 24, 40


def _typed(page, text, x0, base, color=(30, 30, 30)):
    """A typewriter line: one character per cell, and its OCR-like boxes."""
    chars = []
    for i, c in enumerate(text):
        x = x0 + i * PITCH
        if c != " ":
            cv2.putText(page, c, (x + 3, base), cv2.FONT_HERSHEY_SIMPLEX, 0.9, color, 2)
        chars.append((c, (x + 6, base - 22, x + 18, base), 0.99))  # narrow, as OCR's are
    quad = [(x0, base - 26), (x0 + len(text) * PITCH, base - 26), (x0 + len(text) * PITCH, base + 6), (x0, base + 6)]
    return quad, chars


def test_changed_digits_are_the_lines_own_and_the_rest_stays_put():
    page = np.full((220, 520, 3), 236, np.uint8)
    quad, chars = _typed(page, "1,358,440.-", 20, 60)
    other = _typed(page, "JUNE 7, 2026", 20, 160)
    ops = plan(page, quad, chars, "1,358,440.-", "  565,110.-", page_lines=[other])
    assert ops["anchor"] == "right"  # numbers keep their right
    assert "keep" not in ops  # a typewriter's line: cells on its even grid, as always
    o, out = apply_ops(page, ops)
    assert o.status == "ok"
    # ",110.-" right of the change: ",", "0", ".-" stay exactly as they were
    for i in (5, 8, 9, 10):
        x = 20 + i * PITCH
        assert np.array_equal(out[30:70, x + 2:x + PITCH - 2], page[30:70, x + 2:x + PITCH - 2]), i
    # the first two cells are paper now; the 6 came from "2026" (the line has none)
    assert (cv2.cvtColor(out[30:70, 20:20 + 2 * PITCH - 2], cv2.COLOR_BGR2GRAY) > 200).all()
    six = out[30:70, 20 + 3 * PITCH:20 + 4 * PITCH]
    assert (cv2.cvtColor(six, cv2.COLOR_BGR2GRAY) < 100).sum() > 30
    # the same pixels again on replay
    o2, again = apply_ops(page, ops)
    assert np.array_equal(out, again)


def test_a_letter_is_not_copied_from_a_coloured_stamp():
    page = np.full((320, 520, 3), 236, np.uint8)
    quad, chars = _typed(page, "1,358,440.-", 20, 60)
    stamp = _typed(page, "TEL 2706-1629", 20, 160, (190, 70, 50))
    with pytest.raises(MissingGlyphs) as e:
        plan(page, quad, chars, "1,358,440.-", "1,358,460.-", page_lines=[stamp])
    assert e.value.chars == "6"
    black = _typed(page, "JUNE 6, 2026", 20, 260)
    (paste,) = plan(page, quad, chars, "1,358,440.-", "1,358,460.-", page_lines=[stamp, black])["paste"]
    assert paste["src"][1] > 200  # the black line's, though the stamp comes first


def _unsure(line):
    """The line as read from a bad fax: none of its characters surely."""
    return line[0], [(c, b, 0.4) for c, b, _ in line[1]]


@pytest.mark.parametrize("ink,lent", [((190, 70, 50), False), ((30, 30, 30), True), ((90, 90, 90), True)])
def test_a_line_not_read_surely_still_tells_its_ink(ink, lent):
    """A fax's black lines go on lending to each other; a stamp does not."""
    page = np.full((220, 520, 3), 236, np.uint8)
    quad, chars = _unsure(_typed(page, "1,358,440.-", 20, 60))
    other = _typed(page, "TEL 2706-1629", 20, 160, ink)
    if lent:
        assert plan(page, quad, chars, "1,358,440.-", "1,358,460.-", page_lines=[other])["paste"]
    else:
        with pytest.raises(MissingGlyphs):
            plan(page, quad, chars, "1,358,440.-", "1,358,460.-", page_lines=[other])


@pytest.mark.parametrize("ink,lent", [((231, 201, 196), False), ((200, 200, 200), True)])
def test_a_pale_stamp_is_another_ink_too(ink, lent):
    """The paler the stamp, the less colour it has to differ by. Pale black print is black."""
    page = np.full((220, 520, 3), 245, np.uint8)
    quad, chars = _typed(page, "1,358,440.-", 20, 60)
    other = _typed(page, "TEL 2706-1629", 20, 160, ink)
    if lent:
        assert plan(page, quad, chars, "1,358,440.-", "1,358,460.-", page_lines=[other])["paste"]
    else:
        with pytest.raises(MissingGlyphs):
            plan(page, quad, chars, "1,358,440.-", "1,358,460.-", page_lines=[other])


def test_an_ink_that_cannot_be_measured_takes_nothing():
    page = np.full((220, 520, 3), 245, np.uint8)
    quad, chars = _typed(page, "1,358,440.-", 20, 60, (225, 225, 225))  # hardly to be seen
    stamp = _typed(page, "TEL 2706-1629", 20, 160, (190, 70, 50))
    with pytest.raises(MissingGlyphs):
        plan(page, quad, chars, "1,358,440.-", "1,358,460.-", page_lines=[stamp])


def test_a_character_found_nowhere_is_named():
    page = np.full((120, 400, 3), 236, np.uint8)
    quad, chars = _typed(page, "1,358", 20, 60)
    with pytest.raises(MissingGlyphs) as e:
        plan(page, quad, chars, "1,358", "9,358")
    assert e.value.chars == "9"


INK = 30


def _glyph(c, H, W, x, base):
    """``c``'s ink, its left edge at ``x``: digits and letters in OpenCV's font,
    full-width characters (CJK) as a square glyph."""
    layer = np.zeros((H, W), np.uint8)
    if unicodedata.east_asian_width(c) in "WF":
        cv2.rectangle(layer, (x, base - 13), (x + 12, base + 1), 255, 1)
        cv2.line(layer, (x, base - 6), (x + 12, base - 6), 255, 1)
        cv2.line(layer, (x + 6, base - 13), (x + 6, base + 1), 255, 1)
    else:
        cv2.putText(layer, c, (x, base), cv2.FONT_HERSHEY_PLAIN, 1.0, 255, 1)
        xs = np.nonzero(layer)[1]
        layer = np.roll(layer, x - xs.min(), axis=1)
    return layer > 0


def _set(page, text, x, base, gap=1, drift=3):
    """A printed line, character by character, ``gap`` px of paper between each two.
    Gives OCR-like boxes (narrow, and ``drift`` px right of the ink, as CTC's are on a
    receipt), each character's own ink mask, and the line's quad."""
    H, W = page.shape[:2]
    chars, masks, x0 = [], [], x
    for c in text:
        m = _glyph(c, H, W, x, base)
        page[m] = INK
        masks.append(m)
        ys, xs = np.nonzero(m)
        cx = (xs.min() + xs.max() + 1) / 2 + drift
        chars.append((c, (cx - 2, base - 13, cx + 2, base + 2), 0.99))
        x = xs.max() + 1 + gap
    quad = [(x0, base - 14), (x, base - 14), (x, base + 2), (x0, base + 2)]
    return quad, chars, masks


def _box(m):
    ys, xs = np.nonzero(m)
    return xs.min(), ys.min(), xs.max() + 1, ys.max() + 1


def _changed_one(page, quad, chars, masks, i, new_char, others=()):
    """Changes character ``i``; checks that every other character's ink is exactly as it
    was, that nothing of the old one is left, and that the new one sits on the middle of
    the old one's ink and on its bottom."""
    old = "".join(c for c, _b, _f in chars)
    new = old[:i] + new_char + old[i + 1:]
    ops = plan(page, quad, chars, old, new, page_lines=list(others))
    assert "keep" in ops  # measured cells, not an even grid
    o, out = apply_ops(page, ops)
    assert o.status == "ok"
    for k, m in enumerate(masks):
        if k != i and m.any():
            assert np.array_equal(out[m], page[m]), f"{old[k]} (#{k}) was touched"
            x0, y0, x1, y1 = _box(m)  # nor any of it taken away
            lighter = page[y0:y1, x0:x1].astype(int) - out[y0:y1, x0:x1].astype(int)
            assert (lighter <= 5).all(), f"{old[k]} (#{k}) lost ink"
    # the new character: the ink between the old one's neighbours
    left = _box(masks[i - 1])[2] if i > 0 else 0
    right = _box(masks[i + 1])[0] if i + 1 < len(masks) else out.shape[1]
    x0, y0, x1, y1 = _box(masks[i])
    gray = cv2.cvtColor(out, cv2.COLOR_BGR2GRAY)
    band = np.zeros(gray.shape, bool)
    band[y0 - 4:y1 + 4, left:right] = True
    ink = (gray < 128) & band
    for k, m in enumerate(masks):
        if k != i:
            ink &= ~m
    nx0, ny0, nx1, ny1 = _box(ink)
    assert abs((nx0 + nx1) / 2 - (x0 + x1) / 2) <= 1, "the new character is off the old one's middle"
    assert abs(ny1 - y1) <= 1, "the new character is off the old one's bottom"
    # what was the old character and is not the new one is paper now
    gone = masks[i] & ~ink
    assert (gray[gone] > 180).all()
    return ops, out


def test_a_proportional_line_keeps_its_neighbours():
    """Letters of different widths, set close: each cell is its own ink."""
    page = np.full((60, 260, 3), 236, np.uint8)
    quad, chars, masks = _set(page, "Wi1W0i4", 20, 30, gap=2)
    _changed_one(page, quad, chars, masks, 4, "4")  # the 0 between W and i


def test_a_tightly_set_number_keeps_its_neighbours():
    """A 19-digit account number one pixel between digits: the grid's cells (and the
    erasing's soft edge) would take half of each neighbour."""
    page = np.full((60, 260, 3), 236, np.uint8)
    quad, chars, masks = _set(page, "4100025609200028346", 10, 30)
    _changed_one(page, quad, chars, masks, 9, "3")  # the 9 between 0 and 2


def test_a_line_of_han_and_digits_keeps_its_neighbours():
    """Full-width Han beside half-width digits (a printed receipt's date): the digit
    between "1" and "月" changes, and both stay as they were."""
    page = np.full((60, 260, 3), 236, np.uint8)
    quad, chars, masks = _set(page, "2026年11月16日", 10, 30)
    _changed_one(page, quad, chars, masks, 6, "2")  # 11月 -> 12月
    _changed_one(page, quad, chars, masks, 3, "1")  # 2026年 -> 2021年: the 6 beside 年
