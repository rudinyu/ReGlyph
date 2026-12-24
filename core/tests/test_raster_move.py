"""Image text as an object: moved, resized, and shorter or longer numbers."""

from __future__ import annotations

import os
from pathlib import Path

import cv2
import numpy as np
import pytest

from reglyph_core.render.raster_edit import LineGeometry, apply
from reglyph_core.render.raster_move import Transform, apply_moved, transform_line
from reglyph_core.render.text_renderer import FaceRef, RenderParams, composite, render

FONTS = Path(os.environ.get("REGLYPH_TEST_FONT_DIR", Path.home() / "Library" / "Fonts"))
SANS = FONTS / "SourceHanSansTC-Regular.otf"
pytestmark = pytest.mark.skipif(not SANS.exists(), reason="test fonts missing")


def scene(text="99009.90", size=30, at=(120.0, 100.0), other: str | None = None, paper=250, noise=0.0):
    p = RenderParams(FaceRef(str(SANS)), size, color=(20, 20, 20), blur_sigma=0.4)
    img = np.full((300, 700, 3), paper, np.uint8)
    if noise:
        img = np.clip(img + np.random.default_rng(0).normal(0, noise, img.shape), 0, 255).astype(np.uint8)
    r = render(text, p)
    img = composite(img, r, p, at)
    if other:
        img = composite(img, render(other, p), p, (120.0, 200.0))
    ends = [at[0] + x for x in (*r.char_x[:len(text)], r.advance)]
    top, bottom = at[1] - 0.85 * size, at[1] + 0.15 * size
    chars = tuple((c, (ends[i], top, ends[i + 1], bottom), 0.99) for i, c in enumerate(text))
    quad = ((ends[0], top), (ends[-1], top), (ends[-1], bottom), (ends[0], bottom))
    return img, LineGeometry(quad, chars), p


def ink(img, level=130):
    on = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY) < level
    ys, xs = np.nonzero(on)
    return xs.min(), ys.min(), xs.max() + 1, ys.max() + 1


def test_a_moved_line_keeps_its_pixels_and_leaves_clean_paper():
    img, geo, _ = scene()
    o, out = transform_line(img, geo.quad, Transform(dx=60, dy=90))
    assert o.status == "ok"
    x0, y0, x1, y1 = ink(img)
    assert ink(out) == (x0 + 60, y0 + 90, x1 + 60, y1 + 90)
    a, b = img[y0:y1, x0:x1].astype(int), out[y0 + 90:y1 + 90, x0 + 60:x1 + 60].astype(int)
    assert np.abs(a - b).max() <= 2
    assert (out[y0 - 5:y1 + 5, x0 - 5:x1 + 5] > 240).all()


@pytest.mark.parametrize("w,h", [(1.5, 1.5), (0.6, 0.6), (2.0, 1.0), (1.0, 1.4)])
def test_resizing_stands_on_the_same_baseline(w, h):
    img, geo, _ = scene()
    o, out = transform_line(img, geo.quad, Transform(w, h))
    assert o.status == "ok"
    a, b = ink(img), ink(out)
    assert b[2] - b[0] == pytest.approx((a[2] - a[0]) * w, abs=3)
    assert b[3] - b[1] == pytest.approx((a[3] - a[1]) * h, abs=2)
    assert abs(b[0] - a[0]) <= 2 and abs(b[3] - a[3]) <= 1


def test_onto_other_text_or_off_the_picture_is_refused_unless_allowed():
    img, geo, _ = scene(other="12345")
    for t in (Transform(dy=100), Transform(dx=5000), Transform(dx=600)):
        o, out = transform_line(img, geo.quad, t)
        assert o.status == "overflow" and out is None and o.overflow_px > 0
    o, out = transform_line(img, geo.quad, Transform(dy=100), allow_overflow=True)
    assert o.status == "ok" and out is not None
    # the other line is not lifted along, nor harmed by a move past it
    o, out = transform_line(img, geo.quad, Transform(dy=160))
    assert np.abs(out[170:210, 100:300].astype(int) - img[170:210, 100:300]).max() <= 2


def test_light_text_on_a_dark_ground_and_grainy_paper():
    img, geo, _ = scene()
    o, out = transform_line(255 - img, geo.quad, Transform(dx=40, dy=60), inverted=True)
    _, want = transform_line(img, geo.quad, Transform(dx=40, dy=60))
    assert o.status == "ok" and np.array_equal(out, 255 - want)
    img, geo, _ = scene(paper=235, noise=5.0)
    o, out = transform_line(img, geo.quad, Transform(dy=90))
    assert o.status == "ok"
    x0, y0, x1, y1 = ink(img)
    was = out[y0:y1, x0:x1].astype(float)
    assert was.mean() == pytest.approx(235, abs=3) and 2 < was.std() < 8  # its grain is back as well


@pytest.mark.parametrize("new", ["5.00", "297029.70", "1297029.700990099"])
def test_a_number_is_changed_and_moved_in_one_edit(new):
    img, geo, p = scene()
    t = Transform(1.2, 1.2, 30, 110)
    o, out = apply_moved(img, geo, "99009.90", new, p, (120.0, 100.0), "align_left", t, span=True)
    assert o.status == "ok", o
    q = p.with_(size_px=p.size_px * 1.2)
    want = composite(np.full_like(img, 250), render(new, q), q, (120.0 + 30, 100.0 + 110))
    a, b = ink(out), ink(want)
    assert all(abs(u - v) <= 4 for u, v in zip((a[0], a[1], a[3]), (b[0], b[1], b[3]))) and abs(a[2] - b[2]) <= 10
    assert (out[60:110] > 240).all()  # nothing is left at the old place


def test_a_longer_number_finds_the_room_at_its_new_place():
    img, geo, p = scene("99009.90 ")
    cv2.line(img, (262, 60), (262, 115), (20, 20, 20), 2)  # the edge of its cell
    new = "1299009.9012"
    old = "99009.90 "
    o, _ = apply(img, geo, old, new, p, (120.0, 100.0), "align_left", span=True)
    assert o.status == "overflow"
    o, out = apply_moved(img, geo, old, new, p, (120.0, 100.0), "align_left", Transform(dy=110), span=True)
    assert o.status == "ok" and out is not None


@pytest.mark.parametrize("old,new", [("99009.900990099", "297029.70"), ("199009.900990099", "5.00")])
@pytest.mark.parametrize("size", [16, 24, 40])
def test_a_shorter_number_starts_where_the_old_one_did(old, new, size):
    img, geo, p = scene(old, size)
    o, out = apply(img, geo, old, new, p, (120.0, 100.0), "align_left", span=True)
    assert o.status == "ok"
    a, b = ink(img, 170), ink(out, 170)
    assert abs(a[0] - b[0]) <= max(2, 0.12 * size)
    want = render(new, p).advance
    assert b[2] - b[0] == pytest.approx(want, abs=0.3 * size)


def test_digits_that_touch_are_cut_at_their_pitch():
    """A hollow 0 is as thin in its middle as the gap between two digits."""
    from reglyph_core.render.raster_edit import _split_touching

    cell = [6, 8, 2, 2, 8, 6, 1]  # columns of a 0 and its bridge to the next digit
    colsum = np.array([0, *(cell * 5)[:-1], 0])
    seg = _split_touching([[1, 35]], "00000", colsum, [4.0 + 7 * k for k in range(5)], 12.0)
    assert [round(b - a) for a, b in seg[:-1]] == [7, 7, 7, 7] or all(6 <= b - a <= 8 for a, b in seg)


def test_a_project_with_moved_image_text_is_refused_by_older_versions(tmp_path):
    import json
    import zipfile

    from reglyph_core.render.raster_edit import params_to_dict
    from reglyph_core.session.edit_session import EditSession

    img, geo, p = scene()
    cv2.imwrite(str(tmp_path / "a.png"), img)
    s = EditSession(tmp_path / "a.png", tmp_path / "w")
    try:
        style = {"width": 1.0, "height": 1.0, "dx_pt": 0.0, "dy_pt": 40.0}
        rec = {"quad": [list(c) for c in geo.quad], "chars": [[c, list(b), v] for c, b, v in geo.chars],
               "params": params_to_dict(p), "origin": [120.0, 100.0], "span": True,
               "transform": s.raster_transform(0, style)}
        res, _ = s.raster_commit(0, rec, "99009.90", "297029.70", "align_left", False, style)
        assert res["status"] == "ok", res
        moved = s.page_image(0).pixels.copy()
        path = s.save_project(tmp_path / "p")
        with zipfile.ZipFile(path) as z:
            assert json.loads(z.read("manifest.json"))["format_version"] == 3
        _, recs = EditSession.read_project(path)
    finally:
        s.close()
    again = EditSession(tmp_path / "a.png", tmp_path / "w2")
    try:
        again.load_records(recs)
        assert np.array_equal(again.page_image(0).pixels, moved)
        again.undo()
    finally:
        again.close()


def test_damaged_transforms_are_refused():
    for bad in ({"width": 0}, {"height": "2"}, {"dx": float("nan")}):
        with pytest.raises(ValueError):
            Transform.of(bad)


def test_a_file_saved_again_under_its_name_is_read_anew(tmp_path):
    from reglyph_core.workers import ocr, tiles

    path = tmp_path / "a.png"
    for shade in (10, 200):
        cv2.imwrite(str(path), np.full((40, 60 if shade == 10 else 90, 3), shade, np.uint8))
        for worker in (ocr, tiles):
            pix = worker._doc(str(path))[0].get_pixmap()
            assert abs(pix.pixel(5, 5)[0] - shade) <= 1, worker.__name__
    for worker in (ocr, tiles):
        for d in worker._docs.values():
            d.close()
        worker._docs.clear()


def test_edits_and_undo_after_the_first_images_were_dropped(tmp_path):
    """The cache of page images holds only the last ones: more edits than that, and undoing
    them, must go on working (every edit after the first dropped image failed)."""
    from reglyph_core.render.raster_edit import params_to_dict
    from reglyph_core.session.edit_session import EditSession

    img, geo, p = scene()
    cv2.imwrite(str(tmp_path / "a.png"), img)
    s = EditSession(tmp_path / "a.png", tmp_path / "w")
    try:
        s.raster_cache.budget = 2 * img.nbytes
        rec = {"quad": [list(c) for c in geo.quad], "chars": [[c, list(b), v] for c, b, v in geo.chars],
               "params": params_to_dict(p), "origin": [120.0, 100.0], "span": True}
        old, seen = "99009.90", []
        for new in ("99009.91", "99009.92", "99009.93", "99009.94", "99009.95"):
            res, _ = s.raster_commit(0, dict(rec), old, new, "align_left", False)
            assert res["status"] == "ok", res
            seen.append(s.page_image(0).pixels.copy())
        assert len(s.raster_cache.items) <= 2
        for want in seen[-2::-1]:
            s.undo()
            assert np.array_equal(s.page_image(0).pixels, want)
        s.undo()
        assert np.array_equal(s.page_image(0).pixels, img)
    finally:
        s.close()


@pytest.mark.parametrize("gray", [False, True])
@pytest.mark.parametrize("mark", [1, 3, 6, 8])
def test_a_photo_marked_as_turned_is_edited_as_it_is_shown(tmp_path, mark, gray):
    import struct

    import pymupdf

    from reglyph_core.document.raster import load

    a = np.full((400, 600), 255, np.uint8)
    cv2.rectangle(a, (20, 30), (220, 90), 0, -1)
    jpeg = cv2.imencode(".jpg", a if gray else cv2.cvtColor(a, cv2.COLOR_GRAY2BGR), [cv2.IMWRITE_JPEG_QUALITY, 95])[1]
    exif = (b"Exif\0\0II*\0" + struct.pack("<IH", 8, 1)  # one entry: 274, the orientation
            + struct.pack("<HHIHHI", 274, 3, 1, mark, 0, 0))
    path = tmp_path / "photo.jpg"
    path.write_bytes(jpeg[:2].tobytes() + b"\xff\xe1" + struct.pack(">H", len(exif) + 2) + exif + jpeg[2:].tobytes())
    with pymupdf.open(path) as doc:
        page = load(doc, 0, str(path))
        shown = doc[0].get_pixmap(matrix=pymupdf.Matrix(page.pixels.shape[1] / doc[0].rect.width,
                                                        page.pixels.shape[0] / doc[0].rect.height), alpha=False)
        want = np.frombuffer(shown.samples, np.uint8).reshape(shown.h, shown.w, -1)[:, :, 0]
    assert (shown.width > shown.height) == (mark in (1, 3))
    assert page.gray == gray and abs(page.to_page.a - page.to_page.d) < 1e-3
    assert want.shape == page.pixels.shape[:2]
    assert (np.abs(want.astype(int) - page.pixels[:, :, 0]) > 60).mean() < 0.005
