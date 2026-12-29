"""A page that is turned (/Rotate) and cropped (/CropBox) is edited as the plain page is:
the same places in user space, the same page afterwards."""

from __future__ import annotations

import numpy as np
import pymupdf
import pytest

from reglyph_core.document.opener import probe
from reglyph_core.document.pdf import zorder
from reglyph_core.document.pdf.page_space import to_mupdf
from reglyph_core.fonts.index import FontIndex, bundled_font_dir
from reglyph_core.rpc.server import _turned_and_cropped
from reglyph_core.session.clipboard import Clipboard
from reglyph_core.session.edit_session import EditSession

W, H = 500, 400
CROPS = [(10, 10, 490, 390), (30, 40, 480, 395)]  # user space; the second cuts each side by another width
TURNS = [90, 180, 270]


def user(x0, y0, x1, y1):
    return [x0, H - y1, x1, H - y0]


def make(path, turn=0, crop=None, media=(0, 0)):
    d = pymupdf.open()
    p = d.new_page(width=W, height=H)
    p.insert_text((110, 120), "HELLO 123", fontsize=20)
    p.insert_text((250, 60), "Under a mark", fontsize=16)
    p.draw_rect(pymupdf.Rect(245, 44, 350, 64), color=(0.8, 0.1, 0.1), width=3)
    p.insert_text((110, 200), "Second line", fontsize=14)
    p.add_highlight_annot(pymupdf.Rect(108, 188, 190, 204)).update()
    p.insert_text((60, 250), "HIDDEN 77", fontsize=14)
    p.draw_rect(pymupdf.Rect(56, 236, 140, 256), color=(1, 1, 1), fill=(1, 1, 1))
    if crop:
        d.xref_set_key(p.xref, "CropBox", "[%g %g %g %g]" % crop)
    p.set_rotation(turn)
    d.save(path)
    return path


def seen_flat(path):
    """The page not turned and not cropped, as an image."""
    d = pymupdf.open(path)
    d[0].set_rotation(0)
    d.xref_set_key(d.page_xref(0), "CropBox", f"[0 0 {W} {H}]")
    x = pymupdf.open("pdf", d.tobytes())[0].get_pixmap(dpi=100, alpha=False)
    return np.frombuffer(x.samples, np.uint8).reshape(x.h, x.w, 3).astype(int)


@pytest.mark.parametrize("turn", [0, *TURNS])
@pytest.mark.parametrize("crop", [None, *CROPS])
def test_places_are_where_the_text_is(tmp_path, turn, crop):
    path = make(tmp_path / "p.pdf", turn, crop)
    with pymupdf.open(path) as d:
        p = d[0]
        start = pymupdf.Point(p.get_texttrace()[0]["chars"][0][2])
        assert abs(start * ~to_mupdf(p) - pymupdf.Point(110, H - 120)) < 0.01
        if not crop:
            assert np.allclose(tuple(to_mupdf(p)), tuple(p.transformation_matrix))
    w, h, to_user, to_view = probe(path)["pages"][0]
    assert _turned_and_cropped((w, h, to_user, to_view)) == bool(turn and crop)
    # the corners of the page as it is seen are those of the crop box
    a, b, c, dd, e, f = to_user
    at = {(round(a * x + c * y + e), round(b * x + dd * y + f)) for x in (0, w) for y in (0, h)}
    x0, y0, x1, y1 = crop or (0, 0, W, H)
    assert at == {(x0, y0), (x0, y1), (x1, y0), (x1, y1)}


@pytest.fixture(scope="module")
def index(tmp_path_factory):
    i = FontIndex(tmp_path_factory.mktemp("fonts") / "f.sqlite", [bundled_font_dir()])
    i.rebuild()
    return i


def edit(s):
    q = s.select(0, 150, H - 113, "line")
    return s.commit(q, "HOWDY Q 9876")


def lift(*box):
    return lambda s: Clipboard(s).commit(0, 0, user(*box), user(*box), False, False, upper=True)


def paste(s):
    return Clipboard(s).commit(0, 0, user(100, 95, 230, 130), user(200, 295, 330, 330), False, False)


def cut(s):
    return Clipboard(s).commit(0, 0, user(100, 95, 230, 130), user(100, 95, 230, 130), True, True)


def add(s):
    return s.insert_commit(0, {"x": 250, "y": 200, "size": 16, "font": "NotoSansCJKtc-Regular"}, "ADDED")


@pytest.mark.parametrize("turn", TURNS)
@pytest.mark.parametrize("do", [edit, lift(238, 38, 356, 70), lift(100, 184, 196, 208), paste, cut, add],
                         ids=["edit", "lift a mark", "lift a highlight", "paste", "cut", "add"])
def test_an_edit_does_the_same_on_a_turned_and_cropped_page(tmp_path, index, turn, do):
    made = []
    for crop in (None, *CROPS):
        s = EditSession(make(tmp_path / "p.pdf", turn if do is add or crop else 0, crop), tmp_path / "c", font_index=index)
        do(s)
        out = tmp_path / "out.pdf"
        s.save_as(out)
        assert s.verify_saved(out)["ok"], crop
        s.close()
        made.append(seen_flat(out))
    assert (np.abs(made[0] - seen_flat(make(tmp_path / "p.pdf"))).max(2) > 60).sum() > 50  # it did something
    for m in made[1:]:
        assert (np.abs(m - made[0]).max(2) > 60).sum() == 0


@pytest.mark.parametrize("turn", [0, *TURNS])
@pytest.mark.parametrize("crop", CROPS)
def test_covered_text_is_found(tmp_path, turn, crop):
    with pymupdf.open(make(tmp_path / "p.pdf", turn, crop)) as d:
        assert len(zorder.find_covers(d, 0)) == 1
