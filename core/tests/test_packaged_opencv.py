"""The app ships an OpenCV with fewer functions than the wheel these tests run on (ADR 0013)."""

from __future__ import annotations

import re
from pathlib import Path

import numpy as np

from reglyph_core.render.inpaint import from_edges

CORE = Path(__file__).resolve().parents[1]


def test_the_core_uses_only_what_the_packaged_opencv_has():
    names = {n for f in (CORE / "src").rglob("*.py")
             for n in re.findall(r"\bcv2\.([A-Za-z_]\w*)", f.read_text(encoding="utf-8"))}
    known = set((CORE / "tests" / "opencv_names.txt").read_text(encoding="utf-8").split())
    assert not names - known, "check these against the built module with tools/opencv_names.py --write"


def test_a_hole_is_filled_from_its_edges():
    slope = np.dstack([np.tile(np.linspace(60, 200, 120), (80, 1))] * 3).astype(np.float32)
    holes = np.zeros((80, 120), bool)
    holes[20:32, 30:90] = holes[50:60, 0:20] = True  # one inside, one at the edge of the picture
    img = np.where(holes[..., None], 0, slope)
    out = from_edges(img, holes)
    assert np.abs(out - slope)[holes].max() < 12 and (out[~holes] == slope[~holes]).all()
    assert (from_edges(img, np.zeros_like(holes)) == img).all()
    large = from_edges(np.full((400, 400, 3), 90, np.uint8), np.pad(np.ones((390, 390), bool), 5))
    assert np.allclose(large, 90)
