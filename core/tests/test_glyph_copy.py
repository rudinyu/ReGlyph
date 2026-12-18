"""The page's own letters copied into a line's cells: nothing drawn with a font."""

from __future__ import annotations

import cv2
import numpy as np
import pytest

from reglyph_core.render.glyph_copy import MissingGlyphs, apply_ops, plan

PITCH, H = 24, 40


def _typed(page, text, x0, base):
    """A typewriter line: one character per cell, and its OCR-like boxes."""
    chars = []
    for i, c in enumerate(text):
        x = x0 + i * PITCH
        if c != " ":
            cv2.putText(page, c, (x + 3, base), cv2.FONT_HERSHEY_SIMPLEX, 0.9, (30, 30, 30), 2)
        chars.append((c, (x + 6, base - 22, x + 18, base), 0.99))  # narrow, as OCR's are
    quad = [(x0, base - 26), (x0 + len(text) * PITCH, base - 26), (x0 + len(text) * PITCH, base + 6), (x0, base + 6)]
    return quad, chars


def test_changed_digits_are_the_lines_own_and_the_rest_stays_put():
    page = np.full((220, 520, 3), 236, np.uint8)
    quad, chars = _typed(page, "1,358,440.-", 20, 60)
    other = _typed(page, "JUNE 7, 2026", 20, 160)
    ops = plan(page, quad, chars, "1,358,440.-", "  565,110.-", page_lines=[other])
    assert ops["anchor"] == "right"  # numbers keep their right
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


def test_a_character_found_nowhere_is_named():
    page = np.full((120, 400, 3), 236, np.uint8)
    quad, chars = _typed(page, "1,358", 20, 60)
    with pytest.raises(MissingGlyphs) as e:
        plan(page, quad, chars, "1,358", "9,358")
    assert e.value.chars == "9"
