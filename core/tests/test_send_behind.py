"""Send a drawing behind the text it covers (document/pdf/zorder.py and the
session's send_behind edits).

The pages are built from hand-written content streams in a built-in font, so
these tests need no test fonts. Each case gives the stream as found and the
stream as it should look after the moves; the result is rendered and compared
with it pixel by pixel."""

from __future__ import annotations

import json

import numpy as np
import pymupdf
import pytest

from reglyph_core.document.pdf import zorder
from reglyph_core.session.edit_session import EditSession


RGB = bytes(np.random.default_rng(1).integers(0, 200, 12, dtype=np.uint8))


def photo(w=60, h=20):
    y, x = np.mgrid[0:h, 0:w]
    a = np.stack([(x * 4) % 200, (y * 9) % 200, ((x + y) * 3) % 200], -1).astype(np.uint8)
    return pymupdf.Pixmap(pymupdf.csRGB, w, h, a.tobytes(), False)


def page_with(stream: bytes, *, rotate=0, extra=None, forms=None):
    d = pymupdf.open()
    p = d.new_page(width=595, height=842)
    p.insert_font(fontname="helv")
    p.insert_image(pymupdf.Rect(0, 0, 10, 10), pixmap=photo())  # registers /fzImg0
    names = {"IMG": p.get_images(full=True)[0][7]}
    if extra:
        names.update(extra(d, p))
    r = int(d.xref_get_key(p.xref, "Resources")[1].split()[0])
    for fname, (fs, matrix) in (forms or {}).items():
        x = d.get_new_xref()
        mat = f" /Matrix [{matrix}]" if matrix else ""
        d.update_object(x, f"<< /Type /XObject /Subtype /Form /BBox [0 0 595 842]{mat} /Resources {r} 0 R >>")
        fs = fs.replace(b"/IMG ", b"/" + names["IMG"].encode() + b" ")
        d.update_stream(x, fs)
        xo = d.xref_get_key(r, "XObject")[1]
        d.xref_set_key(r, "XObject", xo[:-2] + f" /{fname} {x} 0 R >>")
    s = stream
    for k, v in names.items():
        s = s.replace(b"/" + k.encode() + b" ", b"/" + v.encode() + b" ")
    xs = p.get_contents()
    d.update_stream(xs[0], s)
    for x in xs[1:]:
        d.update_stream(x, b"")
    if rotate:
        p.set_rotation(rotate)
    return d


def res(d, p):
    return int(d.xref_get_key(p.xref, "Resources")[1].split()[0])


def add_gs(d, p):
    g = d.get_new_xref()
    d.update_object(g, "<< /Type /ExtGState /ca 0.5 /CA 0.5 >>")
    d.xref_set_key(res(d, p), "ExtGState", f"<< /GSA {g} 0 R >>")
    return {"GSA": "GSA"}


def add_oc(d, p):
    oc = d.add_ocg("Stamp", on=True)
    d.xref_set_key(res(d, p), "Properties", f"<< /OCN {oc} 0 R >>")
    return {"OCN": "OCN"}


def add_mask(d, p):
    x = d.get_new_xref()
    d.update_object(x, "<< /Type /XObject /Subtype /Image /Width 8 /Height 2 /ImageMask true "
                       "/BitsPerComponent 1 /Decode [1 0] >>")
    d.update_stream(x, b"\xff\xff", compress=False)
    r = res(d, p)
    xo = d.xref_get_key(r, "XObject")[1]
    d.xref_set_key(r, "XObject", xo[:-2] + f" /MSK {x} 0 R >>")
    return {"MSK": "MSK"}


def add_form(d, p):
    src = pymupdf.open()
    sp = src.new_page(width=200, height=40)
    sp.insert_image(sp.rect, pixmap=photo())
    p.show_pdf_page(pymupdf.Rect(70, 100, 290, 140), src, 0)
    return {"FRM": p.get_xobjects()[0][1]}


T1 = b"BT /helv 24 Tf 1 0 0 1 80 700 Tm (SECRET 12,500) Tj ET\n"
T2 = b"BT /helv 24 Tf 1 0 0 1 80 650 Tm (Second line) Tj ET\n"
IM = b"q 260 0 0 40 70 690 cm /IMG Do Q\n"
IM2 = b"q 260 0 0 80 70 640 cm /IMG Do Q\n"
INL = b"q 260 0 0 40 70 690 cm BI /W 2 /H 2 /CS /RGB /BPC 8 ID " + RGB + b" EI Q\n"
FLIP_BG = b"q 1 0 0 -1 0 842 cm 1 1 0.8 rg 0 0 595 842 re f\n"
FT1 = b"BT /helv 24 Tf 1 0 0 -1 80 142 Tm (SECRET 12,500) Tj ET\n"
FIM = b"q 260 0 0 -40 70 152 cm /IMG Do Q\n"

CASES = [
    # name, stream as found, as it should be after the moves (stream, or (stream, setup)), setup,
    # what happens: "moved", "refused" or None (nothing hides text)
    ("simple", T1 + IM, IM + T1, {}, "moved"),
    ("flipped page, background first", FLIP_BG + FT1 + FIM + b"Q\n", FLIP_BG + FIM + FT1 + b"Q\n", {}, "moved"),
    ("clipped image", T1 + b"q 70 690 120 40 re W n " + IM + b"Q\n",
     b"q 70 690 120 40 re W n " + IM + b"Q\n" + T1, {}, "moved"),
    ("ExtGState alpha", T1 + b"q /GSA gs " + IM + b"Q\n", b"q /GSA gs " + IM + b"Q\n" + T1,
     {"extra": add_gs}, "moved"),
    ("inline image", T1 + INL, INL + T1, {}, "moved"),
    ("rotated page", T1 + IM, IM + T1, {"rotate": 90}, "moved"),
    ("optional content layer", T1 + b"/OC /OCN BDC " + IM + b"EMC\n", b"/OC /OCN BDC " + IM + b"EMC\n" + T1,
     {"extra": add_oc}, "moved"),
    ("two lines, two text objects", T1 + T2 + IM2, IM2 + T1 + T2, {}, "moved"),
    ("same image twice", T1 + IM + b"q 100 0 0 30 300 300 cm /IMG Do Q\n",
     IM + T1 + b"q 100 0 0 30 300 300 cm /IMG Do Q\n", {}, "moved"),
    ("text drawn after image (not covered)", IM + T1, IM + T1, {}, None),
    ("stencil mask, colour set outside", T1 + b"1 0 0 rg q 260 0 0 40 70 690 cm /MSK Do Q\n",
     b"q 1 0 0 rg q 260 0 0 40 70 690 cm /MSK Do Q Q\n" + T1, {"extra": add_mask}, "moved"),
    ("stencil mask, colour inside", T1 + b"q 1 0 0 rg 260 0 0 40 70 690 cm /MSK Do Q\n",
     b"q 1 0 0 rg 260 0 0 40 70 690 cm /MSK Do Q\n" + T1, {"extra": add_mask}, "moved"),
    ("bare Do under outer cm", T1 + b"q 2 0 0 2 0 0 cm 130 0 0 20 35 345 cm /IMG Do 0 0 1 rg 0.9 0.1 0.05 0.3 re f Q\n",
     b"q 2 0 0 2 0 0 cm 130 0 0 20 35 345 cm /IMG Do Q\n" + T1 + b"q 2 0 0 2 0 0 cm 130 0 0 20 35 345 cm 0 0 1 rg 0.9 0.1 0.05 0.3 re f Q\n",
     {}, "moved"),
    ("shape drawn between text and image", T1 + b"0 0 1 rg 60 695 30 10 re f\n" + IM,
     IM + T1 + b"0 0 1 rg 60 695 30 10 re f\n", {}, "moved"),
    ("image in a form (show_pdf_page)", T1 + b"q 1 0 0 1 0 0 cm /FRM Do Q\n", b"q 1 0 0 1 0 0 cm /FRM Do Q\n" + T1,
     {"extra": add_form}, "moved"),
    ("form holding only the image", T1 + b"q /FA Do Q\n", b"q /FA Do Q\n" + T1, {"forms": {"FA": (IM, None)}}, "moved"),
    ("text and image in one wrapping form", b"q /FA Do Q\n", (b"q /FA Do Q\n", {"forms": {"FA": (IM + T1, None)}}),
     {"forms": {"FA": (T1 + IM, None)}}, "moved"),
    ("text in a form, image on the page", b"q /FA Do Q\n" + IM, IM + b"q /FA Do Q\n", {"forms": {"FA": (T1, None)}},
     "moved"),
    ("stamp form: image with its own label", T1 + b"q /FA Do Q\n", b"q /FA Do Q\n" + T1,
     {"forms": {"FA": (IM + b"BT /helv 10 Tf 1 0 0 1 75 735 Tm (APPROVED) Tj ET\n", None)}}, "moved"),
    ("nested: wrapper form, inner image form", b"q /FA Do Q\n",
     (b"q /FA Do Q\n", {"forms": {"FA": (b"q /FB Do Q\n" + T1, None), "FB": (IM, None)}}),
     {"forms": {"FA": (T1 + b"q /FB Do Q\n", None), "FB": (IM, None)}}, "moved"),
    ("form with a Matrix", b"q /FA Do Q\n", (b"q /FA Do Q\n", {"forms": {"FA": (IM + T1, "0.5 0 0 0.5 20 30")}}),
     {"forms": {"FA": (T1 + IM, "0.5 0 0 0.5 20 30")}}, "moved"),
    ("second image covers text of a moved form", T1 + b"q /FA Do Q\nq 260 0 0 40 70 590 cm /IMG Do Q\n",
     b"q 260 0 0 40 70 590 cm /IMG Do Q\nq /FA Do Q\n" + T1,
     {"forms": {"FA": (IM + b"BT /helv 24 Tf 1 0 0 1 80 600 Tm (Slide title) Tj ET\n", None)}}, "moved"),
    ("clipped away from the text", T1 + b"q 70 600 260 60 re W n q 260 0 0 140 70 600 cm /IMG Do Q Q\n", None, {}, None),
    # --- shapes ---
    ("white box, bare, colour outside", T1 + b"1 1 1 rg 70 690 260 40 re f\n",
     b"q 1 1 1 rg 70 690 260 40 re f Q\n" + T1, {}, "moved"),
    ("white box in q/Q", T1 + b"q 1 1 1 rg 70 690 260 40 re f Q\n", b"q 1 1 1 rg 70 690 260 40 re f Q\n" + T1,
     {}, "moved"),
    ("green triangle", T1 + b"0 0.5 0 rg 60 680 m 340 680 l 340 740 l 60 740 l h f\n",
     b"q 0 0.5 0 rg 60 680 m 340 680 l 340 740 l 60 740 l h f Q\n" + T1, {}, "moved"),
    ("diagonal half covering", T1 + b"0 0 0.6 rg 60 680 m 340 680 l 340 745 l h f\n",
     b"q 0 0 0.6 rg 60 680 m 340 680 l 340 745 l h f Q\n" + T1, {}, "moved"),
    ("shape whose box, not body, covers text", T1 + b"0 0 0.6 rg 60 680 m 62 680 l 340 745 l h f\n", None, {}, None),
    ("half-transparent box", T1 + b"q /GSA gs 1 1 0 rg 70 690 260 40 re f Q\n", None, {"extra": add_gs}, None),
    ("fill and stroke (B)", T1 + b"1 1 1 rg 0 0 1 RG 2 w 70 690 260 40 re B\n",
     b"q 1 1 1 rg 0 0 1 RG 2 w 70 690 260 40 re B Q\n" + T1, {}, "moved"),
    ("named colour space", T1 + b"/DeviceGray cs 0.9 sc 70 690 260 40 re f\n",
     b"q /DeviceGray cs 0.9 sc 70 690 260 40 re f Q\n" + T1, {}, "moved"),
    ("clip box and fill in one q/Q", T1 + b"q 1 1 1 rg 70 690 260 40 re W f 0 0 1 rg 0 0 595 842 re f Q\n",
     b"q 1 1 1 rg 70 690 260 40 re W f 0 0 1 rg 0 0 595 842 re f Q\n" + T1, {}, "moved"),
    ("box that is also a clip, bare", T1 + b"1 1 1 rg 70 690 260 40 re W f 0 0 1 rg 300 300 20 20 re f\n",
     None, {}, "refused"),
    ("thick white stroke (not handled)", T1 + b"1 1 1 RG 30 w 70 708 m 330 708 l S\n", None, {}, None),
    ("background box drawn first", b"1 1 0.8 rg 70 690 260 40 re f 0 g\n" + T1, None, {}, None),
    ("white box in a form", T1 + b"q /FA Do Q\n", b"q /FA Do Q\n" + T1,
     {"forms": {"FA": (b"1 1 1 rg 70 690 260 40 re f\n", None)}}, "moved"),
    ("box and image both cover", T1 + IM + b"1 1 1 rg 70 690 120 40 re f\n",
     IM + b"q 1 1 1 rg 70 690 120 40 re f Q\n" + T1, {}, "moved"),
    ("text drawn again over the box", T1 + b"1 1 0.7 rg 70 690 260 40 re f 0 g\n" + T1, None, {}, None),
    ("same form drawn twice", b"q /FA Do Q q 1 0 0 1 0 -300 cm /FA Do Q\n",
     (b"q /FA Do Q q 1 0 0 1 0 -300 cm /FA Do Q\n", {"forms": {"FA": (IM + T1, None)}}),
     {"forms": {"FA": (T1 + IM, None)}}, "moved"),
    ("tagged (Word-like)", b"/P <</MCID 0>> BDC " + T1 + b"EMC /Figure <</MCID 1>> BDC " + IM + b"EMC\n",
     b"/Figure <</MCID 1>> BDC " + IM + b"EMC /P <</MCID 0>> BDC " + T1 + b"EMC\n", {}, "moved"),
]




def render(d, pno=0, dpi=96):
    pix = d[pno].get_pixmap(dpi=dpi, alpha=False)
    return np.frombuffer(pix.samples, np.uint8).reshape(pix.h, pix.w, pix.n).astype(int)


def move_all(doc, pno=0, limit=20):
    """Move every movable cover, one at a time (each move looks at the page again)."""
    outcomes = []
    for _ in range(limit):
        movable = [c for c in zorder.find_covers(doc, pno) if not c.reason]
        if not movable:
            break
        outcomes.append(zorder.send_behind(doc, pno, movable[0].target))
    return outcomes


@pytest.mark.parametrize("case", CASES, ids=[c[0] for c in CASES])
def test_send_behind_case(case):
    name, before, expected, setup, want = case
    doc = page_with(before, **setup)
    text = doc[0].get_text()
    first = zorder.find_covers(doc, 0)
    if want is None:
        assert first == []
        return
    if want == "refused":
        assert any(c.reason for c in first)
        return
    outcomes = move_all(doc, 0)
    assert outcomes and all(o.status == "ok" for o in outcomes)
    saved = pymupdf.open("pdf", doc.tobytes())  # read back what was written
    assert zorder.find_covers(saved, 0) == []
    ref = page_with(expected[0], **expected[1]) if isinstance(expected, tuple) else page_with(expected, **setup)
    assert np.abs(render(saved) - render(ref)).max() <= 2, name
    # the same words (a moved form that has text of its own changes only their order)
    assert sorted(saved[0].get_text().split()) == sorted(text.split())


def test_a_cover_names_the_text_it_hides_and_its_colour():
    (c,) = zorder.find_covers(page_with(T1 + b"1 1 1 rg 70 690 260 40 re f\n"), 0)
    assert (c.kind, c.text, c.colour, c.reason) == ("shape", "SECRET 12,500", (1.0, 1.0, 1.0), "")
    (c,) = zorder.find_covers(page_with(T1 + IM), 0)
    assert (c.kind, c.colour) == ("image", None)


def test_a_target_still_names_its_drawing_after_another_move():
    doc = page_with(T1 + T2 + b"1 1 1 rg 70 690 260 40 re f\n" + b"0 0 1 rg 70 640 260 40 re f\n")
    a, b = zorder.find_covers(doc, 0)
    assert zorder.send_behind(doc, 0, b.target).status == "ok"
    assert zorder.send_behind(doc, 0, a.target).status == "ok"
    assert zorder.send_behind(doc, 0, a.target).status == "conflict"  # moved: it hides nothing now
    assert zorder.send_behind(doc, 0, dict(a.target, sha1="0" * 40)).status == "conflict"


def test_a_form_other_pages_draw_is_not_changed():
    doc = page_with(b"q /FA Do Q\n", forms={"FA": (T1 + IM, None)})
    (c,) = zorder.find_covers(doc, 0)
    assert c.reason == ""
    other = doc.new_page(width=595, height=842)  # draws the same form, with the same resources
    doc.xref_set_key(other.xref, "Resources", doc.xref_get_key(doc[0].xref, "Resources")[1])
    other.insert_text((0, 0), " ")
    doc.update_stream(doc[1].get_contents()[0], b"q /FA Do Q\n")
    (c,) = zorder.find_covers(doc, 0)
    assert "other pages" in c.reason
    assert zorder.send_behind(doc, 0, c.target).status == "unsupported"


def test_keep_is_told_each_stream_before_it_changes():
    doc = page_with(b"q /FA Do Q\n", forms={"FA": (T1 + IM, None)})
    form = doc[0].get_xobjects()[0][0]
    before = doc.xref_stream(form)
    kept = {}
    (c,) = zorder.find_covers(doc, 0)
    assert zorder.send_behind(doc, 0, c.target, keep=lambda x: kept.setdefault(x, doc.xref_stream(x))).status == "ok"
    assert kept == {form: before} and doc.xref_stream(form) != before


# ---------------------------------------------------------------- the session


AMOUNT = "Amount 12,500 due"


@pytest.fixture
def boxed(tmp_path):
    """A session on a page whose amount is hidden under a white box drawn after it."""
    path = tmp_path / "boxed.pdf"
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_font(fontname="NS", fontbuffer=pymupdf.Font("helv").buffer)  # embedded, so it can be edited
    page.insert_text((80, 120), AMOUNT, fontname="NS", fontsize=20)
    page.draw_rect(pymupdf.Rect(70, 100, 300, 128), color=None, fill=(1, 1, 1))
    doc.save(path)
    doc.close()
    s = EditSession(path, tmp_path / "work")
    yield s
    s.close()


def _user(s, x, y):
    p = pymupdf.Point(x, y) * ~s.doc[0].transformation_matrix
    return p.x, p.y


def _visible_text(path_or_doc, clip=pymupdf.Rect(70, 100, 300, 128)) -> int:
    """Dark pixels in the box: none while the box hides the text."""
    doc = pymupdf.open(path_or_doc) if not isinstance(path_or_doc, pymupdf.Document) else path_or_doc
    pix = doc[0].get_pixmap(clip=clip, alpha=False)
    return int((np.frombuffer(pix.samples, np.uint8) < 128).sum())


def test_session_lists_moves_previews_and_undoes(boxed, tmp_path):
    s = boxed
    assert s.covers_at(0, *_user(s, 300, 400)) == []  # no hidden text there
    (c,) = s.covers_at(0, *_user(s, 150, 113))
    assert (c["kind"], c["colour"], c["text"], c["movable"]) == ("shape", [1.0, 1.0, 1.0], AMOUNT, True)
    assert _visible_text(s.doc) == 0

    pv = s.send_behind_preview(0, c["target"], 2.0, tmp_path / "previews")
    assert pv["status"] == "ok" and _visible_text(pymupdf.open(pv["file"]), None) > 0
    assert _visible_text(s.doc) == 0  # a preview keeps nothing

    res, rep = s.send_behind(0, c["target"])
    assert res["status"] == "ok" and rep.page_revs == {0: 1}
    assert _visible_text(s.doc) > 0 and s.covers_at(0, *_user(s, 150, 113)) == []
    (e,) = s.history()["edits"]
    assert (e["engine"], e["kind"], e["old_text"], e["new_text"], e["status"], e["colour"]) == \
        ("send_behind", "shape", AMOUNT, AMOUNT, "ok", [1.0, 1.0, 1.0])
    # the same target again: nothing hides the text any more
    assert s.send_behind(0, c["target"])[0]["status"] == "conflict"

    s.undo()
    assert _visible_text(s.doc) == 0 and len(s.covers_at(0, *_user(s, 150, 113))) == 1
    s.redo()
    assert _visible_text(s.doc) > 0
    s.set_enabled(e["id"], False)
    assert _visible_text(s.doc) == 0
    s.set_enabled(e["id"], True)
    assert _visible_text(s.doc) > 0


def test_a_text_edit_and_a_move_on_one_page_replay_together(boxed, tmp_path):
    s = boxed
    (c,) = s.covers_at(0, *_user(s, 160, 113))
    s.send_behind(0, c["target"])
    sel = s.select(0, *_user(s, 160, 113))
    assert sel.text == "12,500"
    out, _ = s.commit(sel, "13,500")
    assert out["status"] == "ok"
    assert [e["status"] for e in s.history()["edits"]] == ["ok", "ok"]
    assert "Amount 13,500 due" in s.doc[0].get_text()
    s.undo()  # the text edit: the move stays
    assert "12,500" in s.doc[0].get_text() and _visible_text(s.doc) > 0


def test_a_saved_copy_shows_the_text_and_passes_the_check(boxed, tmp_path):
    s = boxed
    (c,) = s.covers_at(0, *_user(s, 150, 113))
    s.send_behind(0, c["target"])
    out = tmp_path / "shown.pdf"
    r = s.save_as(out)
    assert r["edits"] == 1 and r["conflicts"] == []
    assert _visible_text(out) > 0 and AMOUNT in pymupdf.open(out)[0].get_text()
    v = s.verify_saved(out)
    assert v["ok"] and v["outside"] == [] and v["text"] == []


def test_a_project_keeps_the_move(boxed, tmp_path):
    s = boxed
    (c,) = s.covers_at(0, *_user(s, 150, 113))
    s.send_behind(0, c["target"])
    proj = tmp_path / "boxed.reglyph"
    s.save_project(proj)
    manifest, records = EditSession.read_project(proj)
    assert records[0].engine == "send_behind" and records[0].target["kind"] == "shape"
    fresh = EditSession(s.source, tmp_path / "work2")
    try:
        rep = fresh.load_records(records)
        assert rep.statuses == {records[0].id: "ok"} and _visible_text(fresh.doc) > 0
    finally:
        fresh.close()


def test_a_bad_target_is_refused(boxed):
    from reglyph_core.session.edit_session import SessionError

    with pytest.raises(SessionError):
        boxed.send_behind(0, "not json")
    assert boxed.send_behind(0, json.dumps({"stream": "page"}))[0]["status"] == "conflict"


def test_send_behind_over_rpc(tmp_path):
    """The flow the UI uses: a click on hidden text lists what hides it; a preview; the move."""
    from .test_rpc import Client

    path = tmp_path / "boxed.pdf"
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((80, 120), AMOUNT, fontname="helv", fontsize=20)
    page.draw_rect(pymupdf.Rect(70, 100, 300, 128), color=None, fill=(1, 1, 1))
    doc.save(path)
    doc.close()
    c = Client(tmp_path / "cache" / "tiles")
    try:
        c.wait(lambda m: m.get("method") == "core.ready")
        doc_id = c.call("session.open", path=str(path))["result"]["doc_id"]
        x, y = 150, 842 - 113  # user space of the hidden amount
        r = c.call("edit.select", doc_id=doc_id, page=0, x=x, y=y)["result"]
        (cover,) = r["covers"]
        assert cover["kind"] == "shape" and cover["text"] == AMOUNT and cover["movable"]
        pv = c.call("edit.send_behind_preview", doc_id=doc_id, page=0, target=cover["target"])["result"]
        assert pv["status"] == "ok" and pv["file"]
        res = c.call("edit.send_behind", doc_id=doc_id, page=0, target=cover["target"])["result"]
        assert res["status"] == "ok" and res["changes"]["page_revs"] == {"0": 1}
        (e,) = res["changes"]["history"]["edits"]
        assert (e["engine"], e["kind"], e["colour"]) == ("send_behind", "shape", [1.0, 1.0, 1.0])
        assert c.call("edit.select", doc_id=doc_id, page=0, x=x, y=y)["result"]["covers"] == []
        bad = c.call("edit.send_behind", doc_id=doc_id, page=0, target="{")
        assert "error" in bad
    finally:
        c.close()
