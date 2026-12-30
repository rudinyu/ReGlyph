"""An edit says what it did: a letter that was not changed keeps its shape in a font with many shapes for one
letter (as scanning software makes them), text the page draws over a picture is not edited in that picture, and
an edit after which the page would look as before is not called done."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pymupdf
import pytest

from reglyph_core.document.pdf.editor import EditStatus, PdfEditor
from reglyph_core.files import imwrite
from reglyph_core.render.raster_edit import params_to_dict
from reglyph_core.render.text_renderer import FaceRef, RenderParams, composite, render
from reglyph_core.session.edit_session import EditSession, SessionError
from reglyph_core.session.read_back import NOTHING_CHANGED, leaves_as_it_was

BUNDLED = Path(__file__).resolve().parents[2] / "fonts" / "bundled"  # there on every computer
SLANT = "1 0.08 -0.08 1"
FACE = str(BUNDLED / "LiberationSans-Regular.ttf")


def _traced_pdf(path: Path, lines: list[list[tuple[str, str]]], picture: bool = False,
                turn: str = "1 0 0 1") -> Path:
    """A page whose font calls its glyphs what they were read as: each line is a list of
    (the glyph drawn, what /ToUnicode says it is)."""
    doc = pymupdf.open()
    page = doc.new_page(width=400, height=200)
    if picture:
        pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 360, 160))
        pix.set_rect(pix.irect, (235, 235, 225))
        page.insert_image(pymupdf.Rect(20, 20, 380, 180), pixmap=pix)
    page.insert_font(fontname="F0", fontfile=FACE)
    page.insert_text((40, 60), "x", fontname="F0", fontsize=20)
    font = pymupdf.Font(fontfile=FACE)
    said = {font.has_glyph(ord(drawn)): text for line in lines for drawn, text in line}
    xref = next(f[0] for f in page.get_fonts() if f[4] == "F0")
    chars = "\n".join(f"<{g:04x}> <{t.encode('utf-16-be').hex()}>" for g, t in said.items())
    cmap = ("/CIDInit /ProcSet findresource begin 12 dict begin begincmap /CMapName /X def /CMapType 2 def "
            f"1 begincodespacerange <0000> <ffff> endcodespacerange\n{len(said)} beginbfchar\n{chars}\nendbfchar\n"
            "endcmap CMapName currentdict /CMap defineresource pop end end")
    to_unicode = doc.get_new_xref()
    doc.update_object(to_unicode, "<< >>")
    doc.update_stream(to_unicode, cmap.encode())
    doc.xref_set_key(xref, "ToUnicode", f"{to_unicode} 0 R")
    text = " ".join(f"BT /F0 20 Tf {turn} 40 {140 - 40 * i} Tm <{''.join(f'{font.has_glyph(ord(d)):04x}' for d, _ in line)}> Tj ET"
                    for i, line in enumerate(lines))
    doc.update_stream(page.get_contents()[-1], text.encode())
    doc.save(str(path))
    return path


def _same(text: str) -> list[tuple[str, str]]:
    return [(c, c) for c in text]


def _codes(e: PdfEditor, op: int = 0) -> list[int]:
    return [g.code for g in e.page_model(0).by_op[op]]


def _anchor(e: PdfEditor, op: int = 0):
    from reglyph_core.document.pdf.editor import Anchor

    text = e.op_text(0, op)
    return Anchor(0, op, 0, len(text), text)


def test_letters_that_stay_keep_their_own_shapes(tmp_path):
    # E and I are both called I, and E has the lower code: it was drawn for an I that was not touched
    f = _traced_pdf(tmp_path / "a.pdf", [_same("CORPORAT") + [("I", "I"), ("O", "O"), ("N", "N"), ("E", "I")]])
    e = PdfEditor(pymupdf.open(str(f)))
    before = _codes(e)
    a = _anchor(e)
    assert a.text == "CORPORATIONI"
    assert e.replace(a, "CORPORATINI").status == EditStatus.OK
    assert _codes(e) == before[:9] + before[10:]


def test_a_typed_letter_takes_the_shape_used_around_it_then_the_page_s_usual_one(tmp_path):
    f = _traced_pdf(tmp_path / "a.pdf", [_same("SHIP") + [("E", "I")], _same("BOAT"), _same("LIMIT")])
    e = PdfEditor(pymupdf.open(str(f)))
    i = _codes(e)[2]
    assert e.replace(_anchor(e, 1), "BIAT").status == EditStatus.OK
    assert _codes(e, 1)[1] == i  # an I on this page is mostly drawn so, though E has the lower code
    assert e.replace(_anchor(e, 0), "SHIPIS").status == EditStatus.OK
    assert _codes(e)[2] == i and len(_codes(e)) == 6


def _joined(tmp_path) -> EditSession:
    # M stands for "CH", as when two letters touched in the scan
    f = _traced_pdf(tmp_path / "a.pdf", [_same("BRAN") + [("M", "CH")] + _same("ES"), _same("HOCK")])
    return EditSession(f, tmp_path / "work")


def _parts(e: PdfEditor, op: int = 0) -> str:
    font = pymupdf.Font(fontfile=FACE)
    glyphs = {font.has_glyph(ord(c)): c for c in "ABCDEHIKMNOPRST"}
    return "".join(glyphs[g.code] for g in e.page_model(0).by_op[op] if g.part == 0)


@pytest.mark.parametrize("new, drawn", [
    ("GRANCHES".replace("G", "S"), "SRANMES"),  # the shape is not touched
    ("BRANCHE", "BRANME"), ("BRACHES", "BRAMES"), ("CHES", "MES"), ("BRANCHESCH", "BRANMESCH"),
    ("BRANHES", "BRANHES"), ("BRANCES", "BRANCES"), ("BRANCKES", "BRANCKES"),  # a letter of it goes
])
def test_a_shape_that_stands_for_two_letters_is_text_like_other_text(tmp_path, new, drawn):
    s = _joined(tmp_path)
    try:
        assert not s.editor.page_model(0).locked and s.editor.op_text(0, 0) == "BRANCHES"
        boxes = [g.bbox for g in s.editor.page_model(0).by_op[0]]
        assert all(a[2] == pytest.approx(b[0], abs=0.6) for a, b in zip(boxes, boxes[1:]))
        r, _report = s.commit(s.select(0, 60, 145), new, None, True)
        assert r["status"] == "ok" and s.editor.op_text(0, 0) == new and _parts(s.editor) == drawn
        s.undo()
        assert s.editor.op_text(0, 0) == "BRANCHES" and _parts(s.editor) == "BRANMES"
    finally:
        s.close()


def test_a_scan_put_in_a_little_askew_has_such_shapes_too(tmp_path):
    f = _traced_pdf(tmp_path / "a.pdf", [_same("BRAN") + [("M", "CH")] + _same("ES")], turn="1 0.012 -0.012 1")
    e = PdfEditor(pymupdf.open(str(f)))
    assert not e.page_model(0).locked and e.replace(_anchor(e), "BANCHES").status == EditStatus.OK
    assert e.op_text(0, 0) == "BANCHES" and _parts(e) == "BANMES"


@pytest.mark.parametrize("start, end, new, drawn", [
    (4, 5, "K", "BRANKHES"), (5, 6, "K", "BRANCKES"), (3, 5, "O", "BRAOHES"), (4, 6, "", "BRANES")])
def test_a_part_of_such_a_shape_can_be_changed(tmp_path, start, end, new, drawn):
    from reglyph_core.document.pdf.editor import Anchor, TextStyle

    s = _joined(tmp_path)
    try:
        a = Anchor(0, 0, start, end, "BRANCHES"[start:end])
        big = TextStyle(width=1.5)
        assert s.editor.replace(a, new, style=big, allow_overflow=True, dry_run=True).status == (
            EditStatus.UNSUPPORTED if (start, end) != (4, 6) or not new else EditStatus.OK)
        o = s.editor.replace(a, new, allow_overflow=True)
        assert o.status == EditStatus.OK and _parts(s.editor) == drawn
        assert s.editor.op_text(0, 0) == "BRANCHES"[:start] + new + "BRANCHES"[end:]
        assert o.anchor.text == new and (o.anchor.start, o.anchor.end) == (start, start + len(new))
    finally:
        s.close()


def test_such_a_shape_is_resized_wrapped_and_joined_with_its_neighbours(tmp_path):
    from reglyph_core.document.pdf.editor import TextStyle

    s = _joined(tmp_path)
    try:
        e = s.editor
        assert e.replace(_anchor(e), "BRANCHES", style=TextStyle(width=1.2, height=1.2),
                         allow_overflow=True).status == EditStatus.OK
        assert e.op_text(0, 0) == "BRANCHES" and _parts(e) == "BRANMES"
        e.restore_page(0)
        o = e.replace(_anchor(e), "BRANCHES", style=TextStyle(box_width_pt=75), allow_overflow=True)  # breaks at CH
        assert o.status == EditStatus.OK and o.lines == 2
        assert "".join(_parts(e, k) for k in sorted(e.page_model(0).by_op) if e.op_text(0, k) not in ("", "HOCK")) == "BRANMES"
    finally:
        s.close()
    # the word drawn by three operators
    doc = pymupdf.open(str(tmp_path / "a.pdf"))
    x = doc[0].get_contents()[-1]
    data = doc.xref_stream(x)
    i, j = data.index(b"<") + 1, data.index(b">")
    g = data[i:j]
    doc.update_stream(x, data[:i] + g[:12] + b"> Tj <" + g[12:20] + b"> Tj <" + g[20:] + data[j:])
    e = PdfEditor(doc)
    run = e.run_of(0, 0)
    assert run.text == "BRANCHES"
    assert e.replace(e.anchor_in(0, run, 0, 8), "BRONCHES").status == EditStatus.OK
    assert e.run_of(0, 0).text == "BRONCHES" and _parts(e) == "BRONMES"
    assert e.replace(e.anchor_in(0, e.run_of(0, 0), 5, 8), "KE").status == EditStatus.OK  # from within the shape
    assert e.run_of(0, 0).text == "BRONCKE"


@pytest.mark.parametrize("joined", [True, False])
def test_text_over_a_picture_is_the_page_s_own_also_when_it_cannot_be_edited(tmp_path, joined):
    # one glyph read as two letters, in text at a slant: its letters cannot be told apart
    line = _same("BRAN") + [("H", "CH") if joined else ("H", "H")]
    f = _traced_pdf(tmp_path / "a.pdf", [line, _same("BOAT")], picture=True, turn=SLANT)
    s = EditSession(f, tmp_path / "work")
    try:
        quad = [[38, 156], [130, 156], [130, 136], [38, 136]]
        assert bool(s.editor.page_model(0).locked) is joined
        with pytest.raises(SessionError, match="the page's own text"):
            s.picture_at(0, quad)
        at = s.native_in(0, quad, 60, 146)
        assert at is not None and s.picture_lines(0, [quad]) == []
        sel = s.select(0, *at)
        assert sel is not None and sel.editable is not joined
        assert s.picture_at(0, [[200, 156], [300, 156], [300, 136], [200, 136]])  # beside it: the picture's
    finally:
        s.close()


def test_a_click_beside_a_line_takes_the_part_of_it_that_can_be_edited(tmp_path):
    # both pieces stand in one line; the click is nearer to the one that cannot be edited
    f = _traced_pdf(tmp_path / "a.pdf", [_same("BRAN") + [("H", "CH")], _same("BOAT")], picture=True, turn=SLANT)
    doc = pymupdf.open(str(f))
    x = doc[0].get_contents()[-1]
    doc.update_stream(x, doc.xref_stream(x).replace(SLANT.encode() + b" 40 100 Tm", b"1 0 0 1 150 140 Tm"))
    f = tmp_path / "b.pdf"
    doc.save(str(f))
    s = EditSession(f, tmp_path / "work")
    try:
        at = s.native_in(0, [[38, 156], [220, 156], [220, 136], [38, 136]], 60, 146)
        assert at is not None and at[0] > 150 and s.select(0, *at).editable
    finally:
        s.close()


def _line(path: Path, text: str, blank_at: int):
    """A picture of ``text``, but for the character ``blank_at``, which was only thought to be there."""
    p = RenderParams(FaceRef(FACE), 40, color=(40, 35, 30))
    x, y = 60.0, 90.0
    r = render(text, p)
    img = composite(np.full((150, 700, 3), 245, np.uint8), render(text[:blank_at], p), p, (x, y))
    imwrite(path, img)
    ends = [*r.char_x[1:], r.advance]
    chars = [[c, [x + a, y - 32, x + b, y + 6], 0.99] for c, a, b in zip(text, r.char_x, ends)]
    quad = [[x, y - 32], [x + r.advance, y - 32], [x + r.advance, y + 6], [x, y + 6]]
    return {"quad": quad, "chars": chars, "params": params_to_dict(p), "origin": [x, y], "bank": True, "span": True,
            "unread": []}


def test_an_edit_that_would_leave_the_page_as_it_is_is_refused(tmp_path):
    f = tmp_path / "a.png"
    rec = _line(f, "WEIGHT 25 8", 9)
    s = EditSession(f, tmp_path / "work")
    try:
        r = s.raster_preview(0, rec, "WEIGHT 25 8", "WEIGHT 25", None, False, tmp_path / "out")
        assert (r["status"], r["detail"]) == ("no_change", NOTHING_CHANGED) and "file" not in r
        for _ in range(2):  # previewed or not
            r, _report = s.raster_commit(0, rec, "WEIGHT 25 8", "WEIGHT 25", None, False)
            assert r["status"] == "no_change" and "edit_id" not in r and not s.records
        out, _report = s.raster_commit_many([(0, rec, "WEIGHT 25 8", "WEIGHT 25")], False, lambda png, q: "WEIGHT 25")
        assert out[0]["status"] == "no_change" and not s.records
        # the same line, a character that is there
        r, _report = s.raster_commit(0, rec, "WEIGHT 25 8", "WEIGHT 2 8", None, False)
        assert r["status"] == "ok" and len(s.records) == 1
    finally:
        s.close()


def test_what_counts_as_no_change():
    a = np.full((20, 20, 3), 200, np.uint8)
    faint, seen = a.copy(), a.copy()
    faint[5, 5] = 203
    seen[5, 5] = 160
    assert leaves_as_it_was(a, a.copy(), "18", "1") and leaves_as_it_was(a, faint, "18", "1")
    assert not leaves_as_it_was(a, seen, "18", "1")
    assert not leaves_as_it_was(a, a, "1 8", "18") and not leaves_as_it_was(a, a, "18", "18")  # blanks, a colour


def _dark(doc, clip=None) -> np.ndarray:
    p = doc[0].get_pixmap(dpi=300, clip=clip)
    return np.frombuffer(p.samples, np.uint8).reshape(p.height, p.width, p.n)[..., 0] < 128


def test_a_letter_that_is_only_in_such_a_shape_is_cut_out_of_it(tmp_path):
    # no C and no H by itself: the N that stands for "HH" here is two stems, one for each
    f = _traced_pdf(tmp_path / "a.pdf", [_same("BRA") + [("N", "CH")] + _same("ES")])
    doc = pymupdf.open(str(f))
    e = PdfEditor(doc)
    before, box = _dark(doc), e.page_model(0).by_op[0][3].bbox
    from reglyph_core.document.pdf.editor import Anchor, TextStyle

    dry = e.replace(_anchor(e), "BRAHES", dry_run=True)
    assert dry.status == EditStatus.OK and not dry.fallback_font and not dry.substituted
    o = e.replace(_anchor(e), "BRAHES")
    assert o.status == EditStatus.OK and not o.fallback_font and e.op_text(0, o.anchor.op) == "BRAHES"
    after = _dark(doc)
    x = int(box[0] * 300 / 72)
    assert (before[:, :x - 2] ^ after[:, :x - 2]).mean() < 0.0005  # "BRA" looks as it did
    assert 0.75 * before.sum() < after.sum() < 0.95 * before.sum()
    # the next change of the word finds the letters, those cut out too
    word = e.page_model(0).by_op[o.anchor.op]
    o = e.replace(Anchor(0, o.anchor.op, 0, len(word), "BRAHES"), "BRACHES", allow_overflow=True)
    assert o.status == EditStatus.OK and not o.fallback_font and e.op_text(0, o.anchor.op) == "BRACHES"
    assert (before ^ _dark(doc)).mean() < 0.001  # as it was at first
    e.restore_page(0)
    o = e.replace(_anchor(e), "BRAHES", style=TextStyle(width=1.3, height=1.3), allow_overflow=True)
    assert o.status == EditStatus.OK and not o.fallback_font
    e.restore_page(0)
    assert e.replace(_anchor(e), "BRAXES").status == EditStatus.MISSING_GLYPH  # never was there
    doc.save(str(tmp_path / "b.pdf"))
    assert not (_dark(pymupdf.open(str(tmp_path / "b.pdf"))) ^ before).any()


@pytest.mark.parametrize("new", ["CORSTI", "HORSTI", "CHORTI", "CHORSI", "CHORST", "CHORSTIR"])
def test_a_word_with_two_such_shapes_keeps_its_look_when_one_is_changed(tmp_path, new):
    # neither the C and H of the first nor the S and T of the second have a shape by themselves
    f = _traced_pdf(tmp_path / "a.pdf", [[("M", "CH")] + _same("OR") + [("W", "ST")] + _same("I")])
    s = EditSession(f, tmp_path / "work")
    try:
        before, box = _dark(s.doc), s.editor.page_model(0).by_op[0][4].bbox
        r, _report = s.commit(s.select(0, 50, 145), new, None, True)
        assert r["status"] == "ok" and not r["fallback_font"] and not r["substituted"]
        assert s.editor.op_text(0, 0) == new
        if new.startswith("CHOR"):  # a first shape that was not changed looks as it did, cut or not
            x = int(box[0] * 300 / 72) - 2
            assert (before[:, :x] ^ _dark(s.doc)[:, :x]).sum() < 0.05 * before[:, :x].sum()
        s.undo()
        assert not (before ^ _dark(s.doc)).any()
    finally:
        s.close()


def test_a_shape_is_cut_where_it_has_the_least_ink():
    from reglyph_core.fonts.own_shapes import make_face, split

    # two blocks joined by a thin bar, not quite in the middle
    shape = [[(50, 0), (450, 0), (450, 300), (530, 300), (530, 0), (900, 0), (900, 700), (530, 700), (530, 340),
              (450, 340), (450, 700), (50, 700)]]
    (a, wa), (b, wb) = split(shape, 1000, "AB")
    assert 450 <= wa <= 530 and wa + wb == pytest.approx(1000)
    assert max(x for c in a for x, _ in c) == pytest.approx(wa + 10)  # no white line at a cut
    assert min(x for c in b for x, _ in c) == pytest.approx(-10)
    assert max(x for c in b for x, _ in c) == pytest.approx(900 - wa)
    assert split([], 500, "AB") is None and split([[(0, 0), (0, 5), (0, 9)]], 500, "AB") is None
    bar = [[(0, 0), (900, 0), (900, 700), (0, 700)]]  # the same ink all along: by how wide letters are
    assert [round(w) for _, w in split(bar, 900, "AB")] == [450, 450] == [round(w) for _, w in split(bar, 900, "ab")]
    assert split(bar, 900, "Ab")[0][1] > 500 and split(bar, 900, "A'")[0][1] > 650
    one, same = (make_face("*A font-7", {"A": (a, wa), " ": ([], 300)}) for _ in range(2))
    assert one == same and one.id < 0 and one.embeddable
