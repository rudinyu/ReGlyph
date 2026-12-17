"""Commas and points of amounts in images: told apart by the amount they are in,
and never copied for the other."""

from __future__ import annotations

import os
from pathlib import Path

import cv2
import numpy as np
import pytest

from reglyph_core.ocr.pipeline import _mixed_separators
from reglyph_core.render.raster_edit import LineGeometry, _sure_marks, apply
from reglyph_core.render.text_renderer import FaceRef, RenderParams, composite, render

SANS = Path(os.environ.get("REGLYPH_TEST_FONT_DIR", Path.home() / "Library" / "Fonts")) / "SourceHanSansTC-Regular.otf"


@pytest.mark.parametrize("read,meant", [
    ("2.269.43", "2,269.43"), ("2,269,43", "2,269.43"), ("¥1.234.567.89元", "¥1,234,567.89元"),
    ("1,234.567.89", "1,234,567.89"),
    # nothing to put right, or written so on purpose
    ("2,269.43", None), ("1.234.567,89", None), ("12,345,678", None), ("12.345.678", None), ("192.168.100.1", None),
    ("2026.12.16", None), ("3.14159", None), ("1.5", None), ("1.2.3", None),
])
def test_separators_follow_the_amount(read, meant):
    chars = list(read)
    for i, right in _mixed_separators(read):
        chars[i] = right
    assert "".join(chars) == (meant or read)


def test_only_marks_that_are_sure_are_copied():
    assert _sure_marks("2,269.43", [1, .6, 1, 1, 1, .6, 1, 1]) == {1, 5}  # the amount says which is which
    assert _sure_marks("2.269.43", [1, .6, 1, 1, 1, 1., 1, 1]) == {5}
    assert _sure_marks("a.b,c", [1, .95, 1, .5, 1]) == {1}


@pytest.mark.skipif(not SANS.exists(), reason="test font missing")
@pytest.mark.parametrize("read,conf", [("2.269.43", 0.65), ("2,269.43", 0.65)])
@pytest.mark.parametrize("new", ["30,000.00", "130,000.00", "999.10"])
def test_the_point_of_a_changed_amount_is_a_point(read, conf, new):
    """The comma of 2,269.43 was read as a point, so 30,000.00 got a comma for its point."""
    size, at = 40, (80.0, 100.0)
    p = RenderParams(FaceRef(str(SANS)), size, color=(20, 20, 20), blur_sigma=0.4)

    def draw(text):
        r = render(text, p)
        return composite(np.full((180, 420, 3), 250, np.uint8), r, p, at), r

    img, r = draw("2,269.43")
    ends = [at[0] + x for x in (*r.char_x[:8], r.advance)]
    top, bottom = at[1] - 0.85 * size, at[1] + 0.15 * size
    chars = tuple((c, (ends[i], top, ends[i + 1], bottom), conf if i == 1 else 0.99) for i, c in enumerate(read))
    geo = LineGeometry(((ends[0], top), (ends[-1], top), (ends[-1], bottom), (ends[0], bottom)), chars)
    o, out = apply(img, geo, read, new, p, at, "align_left", True, span=True)
    assert o.status == "ok"

    def tails(image):  # ink below the figures' line: the tails of commas
        below = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)[int(at[1] + 0.06 * size):, :] < 140
        n, _, stats, _ = cv2.connectedComponentsWithStats(below.astype(np.uint8))
        return sum(1 for s in stats[1:] if s[4] >= 4)

    assert tails(img) == 1
    assert tails(out) == new.count(",")
