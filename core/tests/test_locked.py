"""LOCKED (``render/locked.py``): the refusals nothing goes past. A test failing here means a
way round one of them was made: read that note first, the decision is the owner's."""

from __future__ import annotations

import numpy as np
import pytest

from reglyph_core.render import ground, locked
from reglyph_core.rpc import protocol as P
from reglyph_core.session.clipboard import ClipError, Clipboard
from reglyph_core.session.edit_session import SessionError

from .test_lift import RED, erase, lift_off, make, pdf, ring, scan, seal_drawn, tint  # noqa: F401


def test_the_note_is_there():
    for name in ("seal_text", "security_pattern", "SEAL_BACK", "docs/adr/0026"):
        assert name in locked.__doc__


def test_a_seal_does_not_go_back_over_changed_print(tmp_path, make):  # noqa: F811
    s = make(scan(tmp_path, RED)[0])
    e = lift_off(s)
    assert e["seal"]
    under = erase(s, (255, 170, 330, 230))
    with pytest.raises(SessionError) as err:
        s.set_enabled(e["id"], False)
    assert str(err.value) == locked.SEAL_BACK
    assert tint(s.page_image(0).pixels) == 0
    s.set_enabled(under, False)  # as it was when the seal was put on it
    s.set_enabled(e["id"], False)
    assert tint(s.page_image(0).pixels) > 2000


def test_not_a_seal_cannot_become_one_over_changed_print(tmp_path, make):  # noqa: F811
    s = make(scan(tmp_path, RED)[0])
    e = lift_off(s)
    s.set_seal(e["id"], False)
    erase(s, (255, 170, 330, 230))
    s.set_enabled(e["id"], False)
    with pytest.raises(SessionError):
        s.set_seal(e["id"], True)


def test_a_drawn_seal_does_not_go_back_over_changed_pdf_text(tmp_path, make):  # noqa: F811
    s = make(pdf(tmp_path, ring))
    e = lift_off(s, [25, 30, 260, 140])
    res, _ = s.commit(s.find("4096")[0][0].selection, "7351")
    with pytest.raises(SessionError):
        s.set_enabled(e["id"], False)
    s.set_seal(e["id"], False)
    s.set_enabled(e["id"], False)
    assert "7351" in s.doc[0].get_text()


def test_a_seal_of_several_parts_does_not_go_back_part_by_part(tmp_path, make):  # noqa: F811
    s = make(pdf(tmp_path, seal_drawn))
    lift_off(s, [25, 20, 390, 155])
    ids = [e["id"] for e in s.history()["edits"]]
    s.commit(s.find("INVOICE")[0][0].selection, "RECEIPT")
    for i in ids:
        with pytest.raises(SessionError):
            s.set_enabled(i, False)
    s.set_seal(ids[0], False)
    s.set_enabled(ids[0], False)
    assert "RECEIPT" in s.doc[0].get_text()
    for i in ids:
        with pytest.raises(SessionError):
            s.set_seal(i, True)


def patterned():
    """Fine coloured lines, as on a certificate, with a word on them."""
    import cv2

    yy, xx = np.mgrid[0:300, 0:700]
    wave = (np.sin((yy + 5 * np.sin(xx / 25)) * 2 * np.pi / 7) > 0.2)
    img = np.full((300, 700, 3), 250, np.uint8)
    img[wave] = (215, 190, 150)
    cv2.putText(img, "Total 4096", (180, 170), 0, 1.6, (30, 30, 30), 4, cv2.LINE_AA)
    return img


def test_text_on_a_security_pattern_is_refused_also_when_forced(tmp_path, make):  # noqa: F811
    import cv2

    img = patterned()
    quad = [[175, 125], [470, 125], [470, 180], [175, 180]]
    assert ground.patterned(img, quad)
    cv2.imwrite(str(tmp_path / "cheque.png"), img)
    s = make(tmp_path / "cheque.png")
    im = s.page_image(0)
    for force in ({}, {"force": 1}):
        rec = {"quad": quad, "chars": [], "params": {}, "origin": [0, 0], "ground": 1, **force}
        o, pix = s._raster_apply(im, rec, "Total 4096", "Total 7351", "align_left", True)
        assert o.status == "security_pattern" and pix is None
    # nor is the pattern itself taken off, which would leave the text on plain paper
    w, h = s.doc[0].rect.width, s.doc[0].rect.height
    whole = [0.1 * w, 0.1 * h, 0.9 * w, 0.9 * h]
    for force in (False, True):
        with pytest.raises(ClipError) as e:
            Clipboard(s).commit(0, 0, whole, whole, False, False, upper=True, force=force)
        assert e.value.code == "security_pattern"


def test_nothing_in_the_protocol_names_a_way_round():
    text = P.RasterEditParams.model_fields["force"].description
    assert "stays refused" in text


def test_an_edit_is_not_turned_on_again_under_a_seal_put_back(tmp_path, make):  # noqa: F811
    s = make(pdf(tmp_path, ring))
    e = lift_off(s, [25, 30, 260, 140])
    res, _ = s.commit(s.find("4096")[0][0].selection, "7351")
    s.set_enabled(res["edit_id"], False)
    s.set_enabled(e["id"], False)  # nothing changed under it
    with pytest.raises(SessionError):
        s.set_enabled(res["edit_id"], True)
    assert "4096" in s.doc[0].get_text()
