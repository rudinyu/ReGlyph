"""An edit in a picture is read back, and one that does not say what it should is
marked for a look (``session.read_back``)."""

from __future__ import annotations

import cv2
import numpy as np
import pytest

from reglyph_core.session.read_back import check, doubtful, reaching

from .test_raster_phase6 import client, ok, write_png  # noqa: F401  (client: fixture)
from .test_raster_phase6 import pytestmark as needs_models
from .test_raster_replay_cache import _page

OLD, NEW = "PIER 7 HARBOR WEST", "PIER 7 HARDOR WEST"


@pytest.mark.parametrize("before, after, doubt", [
    (OLD, NEW, False),
    (OLD, "PIER7 HARDOR WEST", False),  # a blank lost
    ("P1ER 7 HARBOR WEST", "PlER 7 HARDOR WEST", False),  # which of these it is, OCR cannot tell
    ("PIER 7 HARBOR WFST", "PIER 7 HARDOR WFST", False),  # misread before as well
    (OLD, OLD, True),  # nothing has changed
    (OLD, "PIER 7 HAR OR WEST", True),  # wiped out, nothing drawn
    (OLD, "PIER 7 HARDOR ST", True),  # what stood beside it is gone
    (OLD, "PIER 7 HARBDOR WEST", True),  # drawn beside the old one
    ("PER7 HA3OP VFST", "PER7 HARDOP VFST", True),  # hardly readable before: nothing vouches for it
    ("PER7 HA3OP VFST", NEW, False),  # now it says just that
])
def test_what_makes_an_edit_doubtful(before, after, doubt):
    assert doubtful(OLD, NEW, before, after) is doubt


def test_an_erased_line_is_doubtful_while_it_can_be_read():
    assert not doubtful(OLD, "", OLD, "")
    assert doubtful(OLD, "", OLD, "PIER HARBOR")


def test_a_character_read_in_its_other_form_is_no_doubt():
    assert not doubtful("货到付款", "貨到付款", "货到付款", "货到付款")


def test_the_line_is_read_as_far_as_the_edit_goes():
    quad = [[100, 50], [300, 50], [300, 80], [100, 80]]
    assert reaching(quad, (250, 50, 420, 80)) == [[100, 50], [420, 50], [420, 80], [100, 80]]
    assert reaching(quad, (60, 50, 200, 80))[0] == [60, 50]
    assert reaching(quad, (150, 50, 200, 80)) == quad


def test_the_original_is_read_only_when_needed_and_a_failed_reading_says_nothing():
    img = np.full((120, 400, 3), 255, np.uint8)
    quad, asked = [[100, 50], [300, 50], [300, 80], [100, 80]], []

    def reader(*texts):
        left = list(texts)
        asked.clear()
        return lambda png, at: asked.append(at) or left.pop(0)

    assert not check(reader(NEW), img, img, OLD, NEW, quad, False) and len(asked) == 1
    assert check(reader(OLD, OLD), img, img, OLD, NEW, quad, False) and len(asked) == 2
    assert not check(reader(None), img, img, OLD, NEW, quad, False)
    assert not check(reader(OLD, None), img, img, OLD, NEW, quad, False)
    assert check(reader(OLD, OLD), img, img, OLD, NEW, quad, True) and asked == [None, None]


@needs_models
def test_the_core_says_so_in_the_preview_and_after_the_edit(client, tmp_path):
    png = write_png(tmp_path / "page.png", _page())
    doc = ok(client.call("session.open", path=str(png)))["doc_id"]
    lines = ok(client.call("ocr.page", doc_id=doc, page=0, timeout=180))["lines"]
    ln = next(l for l in lines if "1250" in l["text"].replace(",", ""))
    good = dict(doc_id=doc, page=0, line=ln, text=ln["text"].replace("25", "48"), fonts=["SourceHanSansTC-Regular"],
                timeout=300)
    assert not ok(client.call("raster.preview", **good))["doubtful"]
    # said to read something else than OCR finds there: nothing vouches for the edit
    odd = {**good, "line": {**ln, "text": "".join("乙" if "一" <= c <= "龥" or c.isdigit() else c for c in ln["text"])}}
    odd["line"]["chars"] = [{**c, "char": t} for c, t in zip(ln["chars"], odd["line"]["text"])]
    odd["text"] = odd["line"]["text"].replace("乙", "丙", 1)
    assert not ok(client.call("raster.preview", draft=True, **odd))["doubtful"]  # a draft is not read
    assert ok(client.call("raster.preview", **odd))["doubtful"]
    done = ok(client.call("raster.commit", **odd))
    assert done["status"] == "ok" and done["doubtful"]
    ok(client.call("edit.undo", doc_id=doc, timeout=300))
    done = ok(client.call("raster.commit", **good))
    assert done["status"] == "ok" and not done["doubtful"]
