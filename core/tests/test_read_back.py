"""An edit in a picture is read back, and one that does not say what it should is
marked for a look (``session.read_back``)."""

from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np
import pytest

from reglyph_core.session.edit_session import EditSession
from reglyph_core.session.read_back import (
    check,
    close_around,
    doubtful,
    hard_to_read,
    out_of_place,
    reaching,
)

from .test_raster_phase6 import client, ok, write_png  # noqa: F401  (client: fixture)
from .test_raster_phase6 import pytestmark as needs_models
from .test_raster_replay_cache import _page

BUNDLED = Path(__file__).resolve().parents[2] / "fonts" / "bundled"  # there on every computer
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


@pytest.mark.parametrize("old, new, before, after, doubt", [
    ("K6HT", "K0HT", "K6HT", "KOHT", False),  # a 0 drawn, read as O
    ("KOHT", "K0HT", "KOHT", "KOHT", True),  # an O stood there: is it still the old one?
    ("K6HT", "K0HT", "K6HT", "K8HT", True),
    ("WEST", "EAST", "WEST", "WAST", True),
    ("年_月", "年_中", "_年__月__", "____年___中___", False),  # the rules of a blank to fill in
    ("HEREOF)", "HEREON)", "HEREQF)", "HEREN)", True),  # the O is gone, which was misread before
    ("HEREOF)", "HEREON)", "HEREQF)", "HEREQN)", False),
    ("AB 1205", "AB 120534", "A8 1205", "A8 120534", False),
    ("AB 120534", "AB 1205", "A8 120534", "A8 1205", False),
    ("a_b", "a_c", "a_b", "ac", True),
])
def test_what_a_reading_cannot_tell_is_no_doubt(old, new, before, after, doubt):
    assert doubtful(old, new, before, after) is doubt


def test_a_line_is_read_close_too():
    before = np.full((120, 400, 3), 255, np.uint8)
    after, quad = before.copy(), [[100, 50], [130, 50], [130, 70], [100, 70]]
    after[52:68, 120:150] = 0  # it goes on past the end of the line, not as far as the area worked in
    margin = (40, 10, 220, 110)
    assert close_around(quad, before, after, margin) == [[97, 50], [153, 50], [153, 70], [97, 70]]
    assert close_around(quad, before, before, margin) == [[97, 50], [133, 50], [133, 70], [97, 70]]
    one = [[100, 50], [106, 50], [106, 76], [100, 76]]  # a narrow character is no column
    assert close_around(one, before, before, margin) == [[93, 50], [113, 50], [113, 76], [93, 76]]


@pytest.mark.parametrize("far, near, doubt", [("|1250|", "1480", False), ("1480", "1250", False), ("1250", "1250", True)])
def test_an_edit_is_doubtful_when_neither_reading_says_it(far, near, doubt):
    before = np.full((120, 400, 3), 255, np.uint8)
    after, quad = before.copy(), [[100, 50], [150, 50], [150, 70], [100, 70]]
    after[52:68, 110:140] = 0

    def read(png, at):
        wide = at[1][0] - at[0][0] > 100
        img = cv2.imdecode(np.frombuffer(png, np.uint8), cv2.IMREAD_COLOR)
        return (far if wide else near) if img.min() < 128 else "1250"

    s = type("Session", (), {"_doubts": {}})()
    assert EditSession._doubtful(s, "k", before, after, {"quad": quad}, "1250", "1480", (40, 10, 220, 110), read) is doubt


def _printed(text: str, odd: int = -1, larger: float = 1.0, lower: float = 0.0):
    """A line of capitals and digits, one of them (``odd``) in another size or place."""
    from reglyph_core.render.text_renderer import FaceRef, RenderParams, composite, render

    p = RenderParams(FaceRef(str(BUNDLED / "NotoSansCJKtc-Regular.otf")), 30, color=(20, 20, 20), blur_sigma=0.8)
    img, x, chars = np.full((120, 420, 3), 250, np.uint8), 40.0, []
    for i, c in enumerate(text):
        r = render(c, p)
        q = p.with_(size_px=p.size_px * larger) if i == odd else p
        img = composite(img, render(c, q), q, (x, 70.0 + (lower if i == odd else 0.0)))
        chars.append((c, (x, 45.0, x + r.advance, 73.0), 0.98))
        x += r.advance + 2
    return img, {"quad": [[40, 42], [x, 42], [x, 76], [40, 76]], "chars": chars}


@pytest.mark.parametrize("larger, lower, odd", [(1.0, 0.0, False), (1.1, 1.0, False), (1.8, 0.0, True), (0.45, 0.0, True),
                                                (1.0, 14.0, True), (1.0, -14.0, True)])
def test_a_new_character_of_another_size_or_off_the_line_is_told(larger, lower, odd):
    old, new = "NO.23,5-FLOOR", "NO.23,8-FLOOR"
    before, rec = _printed(old)
    after, _ = _printed(new, 6, larger, lower)
    after[:, :int(rec["chars"][5][1][2])] = before[:, :int(rec["chars"][5][1][2])]
    assert out_of_place(before, after, rec, old, new, (20, 10, 400, 110)) is odd
    assert not out_of_place(before, before, rec, old, old, (20, 10, 400, 110))
    s = type("Session", (), {"_doubts": {}})()  # though a reading has it right
    assert EditSession._doubtful(s, "k", before, after, rec, old, new, (20, 10, 400, 110), lambda png, at: new) is odd


def test_nothing_vouches_for_a_line_that_can_hardly_be_read():
    img, rec = _printed("NO.23")
    assert not hard_to_read(rec) and not hard_to_read({"quad": rec["quad"]})
    poor = dict(rec, chars=[(c, b, 0.6) for c, b, _ in rec["chars"]])
    assert hard_to_read(poor)
    s = type("Session", (), {"_doubts": {}})()
    assert EditSession._doubtful(s, "k", img, img, poor, "NO.23", "NO.28", None, lambda png, at: "NO.28")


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
