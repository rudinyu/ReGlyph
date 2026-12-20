"""A part of a picture copied or cut, and pasted elsewhere on it."""

from __future__ import annotations

import cv2
import numpy as np
import pytest

from reglyph_core.render.raster_edit import paste_clip

from .test_page_glyphs import CELLS, SANS, TIMES, _page
from .test_raster_phase6 import ok, write_png
from .test_rpc import Client


def test_a_copy_shows_ink_over_paper_and_no_box_edge():
    page = np.full((200, 400, 3), 240, np.uint8)
    cv2.putText(page, "42", (20, 60), cv2.FONT_HERSHEY_SIMPLEX, 1.5, (20, 20, 20), 3)
    page[150:160, 300:400] = 30  # a rule where the copy lands: it stays
    o, out = paste_clip(page, (10, 20, 90, 75), (300, 110))
    assert o.status == "ok"
    assert (out[150:160, 300:390] <= 30).all()  # the rule shows through the copy's paper
    assert (out[115:165, 300:390] < 100).sum() > 100  # the digits are there
    assert np.array_equal(out[20:75, 10:90], page[20:75, 10:90])  # copied, not cut
    o, cut = paste_clip(page, (10, 20, 90, 75), (300, 110), cut=True)
    assert o.status == "ok" and (cut[25:70, 15:85] > 200).all()  # its own place is paper now
    with pytest.raises(ValueError):
        paste_clip(page, (10, 20, 11, 21), (300, 110))


@pytest.mark.skipif(not TIMES.exists(), reason="Times New Roman not installed")
def test_a_number_is_copied_and_another_moved_on_a_picture_and_undone(tmp_path):
    png = write_png(tmp_path / "cells.png", _page(CELLS))
    d = tmp_path / "fonts"
    d.mkdir()
    for f in (TIMES, SANS):
        (d / f.name).symlink_to(f)
    c = Client(tmp_path / "cache" / "tiles", {"REGLYPH_FONT_DIRS": str(d)})
    try:
        c.wait(lambda m: m.get("method") == "core.ready")
        info = ok(c.call("session.open", path=str(png)))
        doc, k = info["doc_id"], info["pages"][0]["w"] / 1100
        box = lambda x0, y0, x1, y1: [v * k for v in (x0, y0, x1, y1)]  # noqa: E731  image pixels -> page
        # 306.45 (right column, second row) copied to the empty third row on the right
        src, dst = box(570, 190, 720, 240), box(570, 330, 720, 380)
        pv = ok(c.call("raster.clip_preview", doc_id=doc, page=0, src=src, dst=dst))
        assert pv["status"] == "ok" and pv["file"]
        assert ok(c.call("raster.clip_commit", doc_id=doc, page=0, src=src, dst=dst))["status"] == "ok"
        # 8372.16 (left, second row) cut and moved down a little
        assert ok(c.call("raster.clip_commit", doc_id=doc, page=0, src=box(70, 190, 230, 240),
                         dst=box(70, 400, 230, 450), cut=True))["status"] == "ok"
        out = tmp_path / "out.png"
        ok(c.call("session.save_as", doc_id=doc, path=str(out)))
        back = ok(c.call("session.open", path=str(out)))["doc_id"]
        lines = ok(c.call("ocr.page", doc_id=back, page=0, timeout=300))["lines"]
        texts = [x["text"] for x in lines]
        assert sum("306.45" in t for t in texts) == 2 and sum("8372" in t for t in texts) == 1
        moved = next(x for x in lines if "8372" in x["text"])
        assert min(p[1] for p in moved["quad"]) > 380 * k  # read where it was put
        ok(c.call("edit.undo", doc_id=doc))
        ok(c.call("edit.undo", doc_id=doc))
        again = tmp_path / "again.png"
        ok(c.call("session.save_as", doc_id=doc, path=str(again)))
        assert np.abs(cv2.imread(str(again)).astype(int) - cv2.imread(str(png)).astype(int)).max() <= 2
        bad = c.call("raster.clip_preview", doc_id=doc, page=0, src=box(5, 5, 6, 6), dst=box(100, 100, 101, 101))
        assert "empty" in bad["error"]["message"]
    finally:
        c.close()


def test_one_character_replaces_another_on_its_bottom_and_leaves_the_neighbours():
    page = np.full((160, 400, 3), 238, np.uint8)
    cv2.putText(page, "A", (30, 60), cv2.FONT_HERSHEY_SIMPLEX, 1.6, (25, 25, 25), 3)     # the good one
    cv2.putText(page, "XBY", (200, 120), cv2.FONT_HERSHEY_SIMPLEX, 1.2, (25, 25, 25), 6)  # B to replace, bold
    gray = lambda im: cv2.cvtColor(im, cv2.COLOR_BGR2GRAY)  # noqa: E731
    b_box = (226, 82, 254, 126)  # framed loosely around B, catching an edge of X and Y
    o, out = paste_clip(page, (22, 15, 68, 66), b_box, replace=True)
    assert o.status == "ok"
    changed = np.abs(out.astype(int) - page.astype(int)).sum(axis=2) > 30
    xs = np.nonzero(changed.any(axis=0))[0]
    assert xs.min() >= b_box[0] - 4 and xs.max() <= b_box[2] + 4  # X and Y untouched
    ys = np.nonzero((gray(out)[:, 226:256] < 120).any(axis=1))[0]
    assert abs(ys.max() - 120) <= 3  # on the old letter's bottom
    # an empty place: the letter alone (none of what else the source box caught), same line as in its box
    o, put = paste_clip(page, (22, 15, 68, 66), (330, 15, 376, 66), replace=True)
    assert o.status == "ok"
    ink = np.nonzero((gray(put)[:, 300:400] < 120).any(axis=1))[0]
    src_ink = np.nonzero((gray(page)[:, 22:68] < 120).any(axis=1))[0]
    assert abs(ink.max() - src_ink.max()) <= 1 and abs(ink.min() - src_ink.min()) <= 1


def test_a_word_replaces_a_word_aligned_as_chosen_and_nudged():
    page = np.full((200, 600, 3), 238, np.uint8)
    cv2.putText(page, "SET", (30, 60), cv2.FONT_HERSHEY_SIMPLEX, 1.2, (25, 25, 25), 2)      # the good one
    cv2.putText(page, "SET", (300, 150), cv2.FONT_HERSHEY_SIMPLEX, 1.2, (25, 25, 25), 6)    # bold, to replace
    src, dst = (22, 25, 120, 68), (292, 112, 400, 160)
    gray = lambda im: cv2.cvtColor(im, cv2.COLOR_BGR2GRAY)  # noqa: E731
    ink_cols = lambda im: np.nonzero((gray(im)[100:170, 280:420] < 120).any(axis=0))[0] + 280  # noqa: E731
    for align in ("left", "center", "right"):
        o, out = paste_clip(page, src, dst, replace=True, align=align)
        assert o.status == "ok", align
        cols = ink_cols(out)
        if align == "left":
            left = cols.min()
        else:
            assert cols.min() > left - 1 or align == "center"
    o, base = paste_clip(page, src, dst, replace=True, align="left")
    o, moved = paste_clip(page, src, dst, replace=True, align="left", shift=(6, -2))
    assert ink_cols(moved).min() == ink_cols(base).min() + 6  # the nudge, in pixels
    o, right = paste_clip(page, src, dst, replace=True, align="right")
    assert ink_cols(right).max() >= ink_cols(base).max()  # right-aligned ends at the old word's right
    # all three letters were taken, not only the middle one
    assert ink_cols(base).max() - ink_cols(base).min() > 60


def test_a_part_is_erased_and_nothing_pasted():
    page = np.full((200, 400, 3), 240, np.uint8)
    cv2.putText(page, "42", (20, 60), cv2.FONT_HERSHEY_SIMPLEX, 1.5, (20, 20, 20), 3)
    cv2.putText(page, "7", (20, 150), cv2.FONT_HERSHEY_SIMPLEX, 1.5, (20, 20, 20), 3)  # two lines, one box
    cv2.putText(page, "9", (300, 60), cv2.FONT_HERSHEY_SIMPLEX, 1.5, (20, 20, 20), 3)  # outside it
    o, out = paste_clip(page, (10, 15, 120, 165), (300, 110), erase=True)
    assert o.status == "ok" and o.bbox == (10, 15, 120, 165)
    assert (out[20:160, 15:115] > 200).all()  # both lines are paper now
    assert np.array_equal(out[:, 200:], page[:, 200:])  # nothing pasted at dst, the 9 untouched
    o, none = paste_clip(page, (10, 15, 120, 165), (0, 0), erase=True, dry_run=True)
    assert o.status == "ok" and none is None
    with pytest.raises(ValueError):
        paste_clip(page, (10, 20, 11, 21), (0, 0), erase=True)


@pytest.mark.skipif(not TIMES.exists(), reason="Times New Roman not installed")
def test_a_part_of_a_picture_is_erased_over_rpc_and_undone(tmp_path):
    png = write_png(tmp_path / "cells.png", _page(CELLS))
    d = tmp_path / "fonts"
    d.mkdir()
    for f in (TIMES, SANS):
        (d / f.name).symlink_to(f)
    c = Client(tmp_path / "cache" / "tiles", {"REGLYPH_FONT_DIRS": str(d)})
    try:
        c.wait(lambda m: m.get("method") == "core.ready")
        info = ok(c.call("session.open", path=str(png)))
        doc, k = info["doc_id"], info["pages"][0]["w"] / 1100
        box = lambda x0, y0, x1, y1: [v * k for v in (x0, y0, x1, y1)]  # noqa: E731  image pixels -> page
        src = box(70, 190, 230, 240)  # 8372.16
        pv = ok(c.call("raster.clip_preview", doc_id=doc, page=0, src=src, dst=src, erase=True))
        assert pv["status"] == "ok" and pv["file"]
        assert ok(c.call("raster.clip_commit", doc_id=doc, page=0, src=src, dst=src, erase=True))["status"] == "ok"
        out = tmp_path / "out.png"
        ok(c.call("session.save_as", doc_id=doc, path=str(out)))
        back = ok(c.call("session.open", path=str(out)))["doc_id"]
        texts = [x["text"] for x in ok(c.call("ocr.page", doc_id=back, page=0, timeout=300))["lines"]]
        assert not any("8372" in t for t in texts) and any("306.45" in t for t in texts)
        ok(c.call("edit.undo", doc_id=doc))
        again = tmp_path / "again.png"
        ok(c.call("session.save_as", doc_id=doc, path=str(again)))
        assert np.abs(cv2.imread(str(again)).astype(int) - cv2.imread(str(png)).astype(int)).max() <= 2
    finally:
        c.close()
