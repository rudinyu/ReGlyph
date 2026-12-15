"""Type3 fonts. Chrome and Skia write fonts they cannot embed (PingFang,
Hiragino, ...) as Type3 fonts, one per range of glyphs. A Type3 font used to
make the whole page unreadable ("null: subtype Type3"), so no text on it could
be found or edited. Now its codes, characters, advances and glyphs are read
from the font dictionary and its /CharProcs, so its text is found and edited
like any other, and so is everything else on the page.

Chrome draws such text one glyph at a time, each placed with Td. When the
editor opens the document those runs are joined into one TJ each, drawn
exactly where they were, so a word or a number is found and edited whole.

The fonts here are built by hand: each glyph is a filled box of its own width,
drawn by its CharProc, so nothing depends on Chrome or on installed fonts."""

from __future__ import annotations

import pymupdf
import pytest

from reglyph_core.document.pdf.editor import Anchor, EditStatus, Layout, PdfEditor
from reglyph_core.document.pdf.font_codec import UnsupportedFont, load_codec

# glyph name, character, advance in glyph space (FontMatrix 0.001, as Chrome writes it: 600 -> 0.6 em)
GLYPHS = [("g1", "2", 600), ("g2", "1", 400), ("g3", ",", 300), ("g4", "9", 600), ("g5", "5", 600),
          ("g6", "0", 600), ("g7", "A", 660)]
TEXT = "21,950"


def _charproc(w: float, drawn: bool = True, image: bool = False) -> bytes:
    if image:  # a glyph drawn only as a picture
        return (f"{w} 0 d0\nq {w} 0 0 700 0 0 cm\nBI /W 1 /H 1 /BPC 8 /CS /G ID \x00 EI Q\n").encode("latin-1")
    body = f"{w} 0 0 0 {w} 700 d1\n"
    if drawn:
        body += f"50 0 {w - 100} 700 re f\n"
    return body.encode()


def type3_pdf(path, matrix="0.001 0 0 0.001 0 0", extra_glyphs=(), with_helv=True, image_glyph=False,
              widths_scale=1.0, tail=False):
    """A page with ``TEXT`` drawn the way Chrome does it (one Tj per glyph,
    each placed with Td) in a Type3 font, and, below it, a line in Helvetica.
    ``tail``: after the run, an "A" drawn where the run left off (no Td) and
    one placed from the line start (Td), which joining must not move."""
    doc = pymupdf.open()
    page = doc.new_page(width=300, height=200)
    if with_helv:
        page.insert_text((20, 150), "Total 21,950", fontname="helv", fontsize=12)
    glyphs = list(GLYPHS) + list(extra_glyphs)
    procs = {}
    for name, _ch, w in glyphs:
        x = doc.get_new_xref()
        doc.update_object(x, "<<>>")
        doc.update_stream(x, _charproc(w, drawn=name != "gE", image=image_glyph and name == "g7"))
        procs[name] = x
    empty = doc.get_new_xref()
    doc.update_object(empty, "<<>>")
    doc.update_stream(empty, b"1000 0 0 0 0 0 d1\n")
    tu = doc.get_new_xref()
    doc.update_object(tu, "<<>>")
    cmap = ("/CIDInit /ProcSet findresource begin 12 dict begin begincmap /CMapName /T3 def\n"
            "1 begincodespacerange <00> <FF> endcodespacerange\n"
            f"{len(glyphs)} beginbfchar\n"
            + "".join(f"<{i + 1:02X}> <{ord(ch):04X}>\n" for i, (_n, ch, _w) in enumerate(glyphs))
            + "endbfchar endcmap CMapName currentdict /CMap defineresource pop end end")
    doc.update_stream(tu, cmap.encode())
    fd = doc.get_new_xref()
    doc.update_object(fd, "<< /Type /FontDescriptor /FontName /AAAAAA+BoxSans-Regular /Flags 4 "
                          "/FontBBox [0 0 1000 700] /ItalicAngle 0 /Ascent 700 /Descent 0 /CapHeight 700 /StemV 100 >>")
    widths = " ".join(f"{w * widths_scale:g}" for _n, _c, w in glyphs)
    diffs = "0 /g0 " + " ".join(f"/{n}" for n, _c, _w in glyphs)
    procs_s = " ".join(f"/{n} {x} 0 R" for n, x in procs.items()) + f" /g0 {empty} 0 R"
    font = doc.get_new_xref()
    doc.update_object(font, (
        f"<< /Type /Font /Subtype /Type3 /FontMatrix [{matrix}] /FontBBox [0 0 1000 700] "
        f"/FirstChar 0 /LastChar {len(glyphs)} /Widths [1000 {widths}] "
        f"/Encoding << /Type /Encoding /Differences [{diffs}] >> /CharProcs << {procs_s} >> "
        f"/ToUnicode {tu} 0 R /FontDescriptor {fd} 0 R /Resources << >> >>"))
    t, v = doc.xref_get_key(page.xref, "Resources")
    res = int(v.split()[0]) if t == "xref" else page.xref
    prefix = "" if t == "xref" else "Resources/"
    ft, fv = doc.xref_get_key(res, prefix + "Font")
    if ft == "xref":
        doc.xref_set_key(int(fv.split()[0]), "T3", f"{font} 0 R")
    elif ft == "dict":
        doc.xref_set_key(res, prefix + "Font/T3", f"{font} 0 R")
    else:
        doc.xref_set_key(res, prefix + "Font", f"<< /T3 {font} 0 R >>")
    # Chrome's way: one Tj per glyph, each moved to its place with Td
    code = {ch: i + 1 for i, (_n, ch, _w) in enumerate(glyphs)}
    adv = {ch: w for _n, ch, w in glyphs}
    parts = ["q BT /T3 12 Tf 1 0 0 1 20 60 Tm"]
    for i, ch in enumerate(TEXT):
        if i:
            parts.append(f"{adv[TEXT[i - 1]] * widths_scale * float(matrix.split()[0]) * 12:.4f} 0 Td")
        parts.append(f"<{code[ch]:02X}> Tj")
    if tail:
        parts += [f"<{code['A']:02X}> Tj", "30 0 Td", f"<{code['A']:02X}> Tj"]
    parts.append("ET Q")
    x = doc.get_new_xref()
    doc.update_object(x, "<<>>")
    doc.update_stream(x, "\n".join(parts).encode())
    doc.xref_set_key(page.xref, "Contents", "[" + " ".join(f"{c} 0 R" for c in [*page.get_contents(), x]) + "]")
    doc.save(path)
    return path


def _font_xref(doc):
    return next(f[0] for f in doc[0].get_fonts(full=True) if f[2] == "Type3")


def test_a_type3_font_is_read(tmp_path):
    with pymupdf.open(type3_pdf(tmp_path / "t3.pdf")) as doc:
        c = load_codec(doc, _font_xref(doc), "T3")
        assert c.subtype == "Type3" and c.program_kind == "type3"
        assert c.base_font == "AAAAAA+BoxSans-Regular"  # from the descriptor: the installed font can fill in
        assert [c.char_of(i + 1) for i in range(len(GLYPHS))] == [ch for _n, ch, _w in GLYPHS]
        assert c.width(1) == pytest.approx(600) and c.width(2) == pytest.approx(400)  # through /FontMatrix
        assert c.code_for("9") == 4 and c.code_for("Z") is None
        assert c.glyph_has_outline(1) and not c.glyph_has_outline(0)  # .notdef draws nothing
        box = c.outline(1)
        xs = [x for ct in box for x, _ in ct]
        ys = [y for ct in box for _, y in ct]
        assert (min(xs), max(xs), min(ys), max(ys)) == pytest.approx((50, 550, 0, 700))


def test_a_flipped_font_matrix_keeps_outlines_upright(tmp_path):
    """Chrome writes /FontMatrix [.001 0 0 -.001 0 0] with glyphs drawn y down."""
    with pymupdf.open(type3_pdf(tmp_path / "t3.pdf", matrix="0.001 0 0 -0.001 0 0")) as doc:
        c = load_codec(doc, _font_xref(doc), "T3")
        ys = [y for ct in c.outline(1) for _, y in ct]
        assert (min(ys), max(ys)) == pytest.approx((-700, 0))  # the box drawn 0..70 down is below the baseline


def test_a_skewed_font_matrix_is_refused_with_the_reason(tmp_path):
    with pymupdf.open(type3_pdf(tmp_path / "t3.pdf", matrix="0.001 0.0002 0 0.001 0 0")) as doc:
        with pytest.raises(UnsupportedFont, match="Type 3"):
            load_codec(doc, _font_xref(doc), "T3")


def test_a_glyph_drawn_only_as_an_image_counts_as_no_glyph(tmp_path):
    with pymupdf.open(type3_pdf(tmp_path / "t3.pdf", image_glyph=True)) as doc:
        c = load_codec(doc, _font_xref(doc), "T3")
        assert c.char_of(7) == "A" and not c.glyph_has_outline(7) and c.code_for("A") is None


def test_a_type3_font_no_longer_blocks_the_page(tmp_path):
    """The Helvetica line beside the Type3 text is found and edited."""
    with pymupdf.open(type3_pdf(tmp_path / "t3.pdf")) as doc:
        ed = PdfEditor(doc)
        m = ed.page_model(0)
        assert m.problem is None
        texts = [ed.op_text(0, op.ordinal) for op in m.ops]
        assert "Total 21,950" in texts
        op = texts.index("Total 21,950")
        o = ed.replace(Anchor(0, op, 6, 12, "21,950"), "22,950", Layout.ALIGN_LEFT)
        assert o.status == EditStatus.OK, o.detail


def test_a_type3_glyph_is_edited_with_the_font_s_own_glyph(tmp_path):
    src = type3_pdf(tmp_path / "t3.pdf")
    with pymupdf.open(src) as doc:
        ed = PdfEditor(doc)
        m = ed.page_model(0)
        texts = [ed.op_text(0, op.ordinal) for op in m.ops]
        op = texts.index("21,950")
        assert ed.replace(Anchor(0, op, 3, 4, "9"), "2", Layout.ALIGN_LEFT).status == EditStatus.OK  # same width
        out = tmp_path / "out.pdf"
        ed.save_copy(out)
    with pymupdf.open(out) as d:
        # still drawn in the Type3 font, now reading 21,250
        type3 = "".join(chr(c[0]) for s in d[0].get_texttrace() if s["font"].startswith("Type3") for c in s["chars"])
        assert type3 == "21,250"


def test_a_character_the_type3_font_lacks_is_reported(tmp_path):
    """Without a font index there is no fallback: the edit is refused, naming the font."""
    with pymupdf.open(type3_pdf(tmp_path / "t3.pdf")) as doc:
        ed = PdfEditor(doc)
        texts = [ed.op_text(0, op.ordinal) for op in ed.page_model(0).ops]
        o = ed.replace(Anchor(0, texts.index("21,950"), 3, 4, "9"), "7", Layout.ALIGN_LEFT)
        assert o.status == EditStatus.MISSING_GLYPH and "BoxSans-Regular" in o.detail and o.missing == ["7"]


def _render(path, dpi):
    with pymupdf.open(path) as d:
        return d[0].get_pixmap(dpi=dpi).samples


def _origins(path, type3_only=False):
    with pymupdf.open(path) as d:
        return [(chr(c[0]), c[2]) for s in d[0].get_texttrace() for c in s["chars"]
                if not type3_only or s["font"].startswith("Type3")]


def test_a_run_of_one_glyph_operators_is_joined_and_draws_the_same(tmp_path):
    src = type3_pdf(tmp_path / "t3.pdf", tail=True)
    out = tmp_path / "joined.pdf"
    with pymupdf.open(src) as doc:
        ed = PdfEditor(doc)
        assert ed.joined_runs == 1
        texts = [ed.op_text(0, op.ordinal) for op in ed.page_model(0).ops]
        assert "21,950" in texts and "1" not in texts  # one operator now
        doc.save(out)
    for dpi in (72, 300):
        assert _render(out, dpi) == _render(src, dpi)
    # every glyph where it was, the two after the run included: the one drawn
    # where the run left off, and the one placed from the line start
    for (ca, pa), (cb, pb) in zip(_origins(src), _origins(out), strict=True):
        assert ca == cb and pa == pytest.approx(pb, abs=1e-3)


def test_a_joined_run_is_edited_whole(tmp_path):
    """A wider character pushes the rest of the number along; what follows the
    run stays where it was."""
    src = type3_pdf(tmp_path / "t3.pdf", tail=True)
    with pymupdf.open(src) as doc:
        ed = PdfEditor(doc)
        texts = [ed.op_text(0, op.ordinal) for op in ed.page_model(0).ops]
        op = texts.index("21,950")
        assert ed.replace(Anchor(0, op, 0, 6, "21,950"), "22,950", Layout.ALIGN_LEFT,
                          allow_overflow=True).status == EditStatus.OK
        out = tmp_path / "out.pdf"
        ed.save_copy(out)
    before, after = _origins(src, type3_only=True), _origins(out, type3_only=True)
    assert "".join(c for c, _ in after[:6]) == "22,950"
    # "1" (0.4 em) became "2" (0.6 em): the four glyphs after it move 0.2 em (2.4 pt at 12 pt)
    for (_, p0), (_, p1) in zip(before[2:6], after[2:6]):
        assert p1[0] - p0[0] == pytest.approx(2.4, abs=1e-3)
    # the two "A"s after the run did not move, and neither did the Helvetica line
    for (c0, p0), (c1, p1) in zip(before[6:], after[6:], strict=True):
        assert c0 == c1 and p1 == pytest.approx(p0, abs=1e-3)
    helv = [o for o in _origins(src) if o not in _origins(src, type3_only=True)]
    assert [o for o in _origins(out) if o not in _origins(out, type3_only=True)] == helv


def test_find_sees_a_joined_run(tmp_path):
    from reglyph_core.session.edit_session import EditSession

    s = EditSession(type3_pdf(tmp_path / "t3.pdf"), tmp_path / "work")
    try:
        hits = s.find("21,950")
        assert len(hits) == 2  # the Type3 run and the Helvetica line
    finally:
        s.close()


def test_runs_whose_widths_are_not_whole_are_left_alone(tmp_path):
    """MuPDF rounds widths and other viewers do not, so a joined run would not
    draw the same everywhere."""
    src = type3_pdf(tmp_path / "t3.pdf", widths_scale=1.0005)
    with pymupdf.open(src) as doc:
        ed = PdfEditor(doc)
        assert ed.joined_runs == 0
        assert [ed.op_text(0, op.ordinal) for op in ed.page_model(0).ops].count("1") == 1


def test_runs_mupdf_would_draw_otherwise_are_left_alone(tmp_path):
    """MuPDF works a Type3 width out as a * W * 1000 in 32-bit floats and cuts
    it to a whole number: with /FontMatrix 0.01 a width of 60 comes out 599,
    not 600. Such a run is not joined."""
    src = type3_pdf(tmp_path / "t3.pdf", matrix="0.01 0 0 0.01 0 0", widths_scale=0.1)
    with pymupdf.open(src) as doc:
        c = load_codec(doc, _font_xref(doc), "T3")
        assert c.width(1) == pytest.approx(600) and c.mupdf_width(1) == 599
        ed = PdfEditor(doc)
        assert ed.joined_runs == 0
