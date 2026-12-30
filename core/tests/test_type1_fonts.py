"""Editing text set in Type 1 fonts: the non-embedded standard fonts and embedded CFF."""

from pathlib import Path

import pymupdf
import pytest

from reglyph_core.document.pdf.editor import EditStatus, PdfEditor
from reglyph_core.document.pdf.font_codec import UnsupportedFont, load_codec
from reglyph_core.fonts.substitute import _classify


def make(fontname="tiro", text="Total 109,800 due"):
    doc = pymupdf.open()
    doc.new_page().insert_text((72, 100), text, fontname=fontname, fontsize=14)
    return pymupdf.open("pdf", doc.tobytes())


def embed_cff(doc, encoding="/WinAnsiEncoding"):
    """Turn the page's standard font into an embedded Type1C font."""
    font = doc[0].get_fonts()[0][0]
    program = doc.get_new_xref()
    doc.update_object(program, "<</Subtype/Type1C>>")
    doc.update_stream(program, pymupdf.Font("tiro").buffer)
    desc = doc.get_new_xref()
    doc.update_object(desc, "<</Type/FontDescriptor/FontName/ABCDEF+NimbusRoman-Regular/Flags 32"
                            "/FontBBox[-168 -281 1000 924]/ItalicAngle 0/Ascent 683/Descent -217"
                            f"/CapHeight 662/StemV 80/FontFile3 {program} 0 R>>")
    widths = " ".join(str(round(pymupdf.Font("tiro").glyph_advance(c) * 1000)) for c in range(32, 127))
    enc = f"/Encoding{encoding}" if encoding else ""
    doc.update_object(font, "<</Type/Font/Subtype/Type1/BaseFont/ABCDEF+NimbusRoman-Regular"
                            f"/FirstChar 32/LastChar 126/Widths[{widths}]{enc}/FontDescriptor {desc} 0 R>>")
    return pymupdf.open("pdf", doc.tobytes())


def replace(doc, old, new):
    editor = PdfEditor(doc)
    model = editor.page_model(0)
    assert not model.problem, model.problem
    line = "".join(g.char for g in model.by_op[0])
    i = line.index(old)
    from reglyph_core.document.pdf.editor import Anchor

    return editor.replace(Anchor(0, 0, i, i + len(old), old), new)


@pytest.mark.parametrize("fontname", ["tiro", "tibi", "helv", "cour"])
def test_standard_font_text_is_edited_in_place(fontname):
    doc = make(fontname)
    before = doc[0].get_text("words")
    out = replace(doc, "109,800", "109,810")
    assert out.status == EditStatus.OK, out.message
    saved = pymupdf.open("pdf", doc.tobytes())
    assert saved[0].get_text().strip() == "Total 109,810 due"
    assert saved[0].get_fonts()[0][1] == "n/a"  # nothing was embedded
    assert saved[0].get_text("words")[-1][0] == pytest.approx(before[-1][0], abs=0.05)


@pytest.mark.parametrize("encoding", ["/WinAnsiEncoding", "", "/StandardEncoding"])
def test_embedded_cff_type1_is_edited(encoding):
    doc = embed_cff(make(), encoding)
    out = replace(doc, "109,800", "119,811")
    assert out.status == EditStatus.OK, out.message
    assert pymupdf.open("pdf", doc.tobytes())[0].get_text().strip() == "Total 119,811 due"


def test_standard_widths_match_the_renderer():
    doc = make()
    xref = doc[0].get_fonts()[0][0]
    codec = load_codec(doc, xref, "tiro")
    for ch in "0123456789Wi,. ":
        want = pymupdf.Font("tiro").glyph_advance(ord(ch)) * 1000
        assert codec.width(codec.code_for(ch)) == pytest.approx(want, abs=0.5)


def test_standard_encoding_quotes():
    doc = make()
    xref = doc[0].get_fonts()[0][0]
    doc.xref_set_key(xref, "Encoding", "null")
    codec = load_codec(doc, xref, "tiro")
    assert codec.to_unicode[39] == "’" and codec.to_unicode[96] == "‘"


def test_missing_character_is_reported():
    out = replace(make(), "109,800", "109,8一")
    assert out.status == EditStatus.MISSING_GLYPH
    assert out.missing == ["一"]


def test_other_non_embedded_type1_is_refused():
    doc = make()
    xref = doc[0].get_fonts()[0][0]
    doc.xref_set_key(xref, "BaseFont", "/Garamond")
    with pytest.raises(UnsupportedFont):
        load_codec(doc, xref, "tiro")


def test_characters_a_font_cannot_get_are_drawn_by_a_substitute(tmp_path):
    from reglyph_core.document.pdf.editor import Anchor
    from reglyph_core.fonts.embed import FallbackFonts
    from reglyph_core.fonts.index import FontIndex

    songti = Path("/System/Library/Fonts/Supplemental/Songti.ttc")
    if not songti.exists():
        pytest.skip("Songti not installed")
    (tmp_path / "fonts").mkdir()
    (tmp_path / "fonts" / songti.name).symlink_to(songti)
    index = FontIndex(tmp_path / "fonts.db", [tmp_path / "fonts"])
    index.rebuild()
    doc = make("tiro")
    editor = PdfEditor(doc, FallbackFonts(doc, index))
    line = editor.op_text(0, 0)
    i = line.index("109,800")
    out = editor.replace(Anchor(0, 0, i, i + 7, "109,800"), "壹万")
    assert out.status == EditStatus.OK, out.detail
    assert out.substituted and out.fallback_font == "STSongti-TC-Regular"
    assert pymupdf.open("pdf", doc.tobytes())[0].get_text().replace("\n", "").strip() == "Total 壹万 due"
    # nothing installed has this one: refused, with the reason
    out = editor.replace(Anchor(0, editor.page_model(0).ops.__len__() - 1, 0, 1, " "), "\U000f0000")
    assert out.status == EditStatus.MISSING_GLYPH and "no installed substitute" in out.detail


def _make_test_font(path: Path, postscript_name: str, chars: str = "Ω", fs_type: int = 0,
                    box: tuple[int, int] = (0, 700)) -> Path:
    """Build a tiny embeddable TrueType face for deterministic fallback tests."""
    from fontTools.fontBuilder import FontBuilder
    from fontTools.pens.ttGlyphPen import TTGlyphPen

    glyphs = {32: "space"}
    for ch in sorted(set(chars)):
        if not ch.isspace():
            glyphs[ord(ch)] = f"uni{ord(ch):04X}"
    order = [".notdef", "space", *(name for code, name in glyphs.items() if code != 32)]
    family = postscript_name.rsplit("-", 1)[0]
    fb = FontBuilder(1000, isTTF=True)
    fb.setupGlyphOrder(order)
    fb.setupCharacterMap(glyphs)
    outlines = {}
    for name in order:
        pen = TTGlyphPen(None)
        if name != "space":
            pen.moveTo((60, box[0]))
            pen.lineTo((540, box[0]))
            pen.lineTo((540, box[1]))
            pen.lineTo((60, box[1]))
            pen.closePath()
        outlines[name] = pen.glyph()
    fb.setupGlyf(outlines)
    fb.setupHorizontalMetrics({name: (250 if name == "space" else 600, 0) for name in order})
    fb.setupHorizontalHeader(ascent=800, descent=-200)
    fb.setupNameTable({"familyName": family, "styleName": "Regular", "uniqueFontIdentifier": postscript_name,
                       "fullName": f"{family} Regular", "psName": postscript_name})
    fb.setupOS2(sTypoAscender=800, sTypoDescender=-200, usWinAscent=800, usWinDescent=200, fsType=fs_type)
    fb.setupPost()
    fb.setupMaxp()
    fb.setupHead()
    path.parent.mkdir(parents=True, exist_ok=True)
    fb.save(path)
    return path


def _test_index(tmp_path, fonts: list[tuple[str, str, int]]):
    from reglyph_core.fonts.index import FontIndex

    font_dir = tmp_path / "fonts"
    for name, chars, fs_type in fonts:
        _make_test_font(font_dir / f"{name}.ttf", name, chars, fs_type)
    index = FontIndex(tmp_path / "fonts.sqlite", [font_dir])
    index.rebuild()
    return index, font_dir


def test_preferred_installed_face_wins_over_automatic_list(tmp_path):
    from reglyph_core.fonts.embed import FallbackFonts

    index, _ = _test_index(tmp_path, [("UserPreferred-Regular", "Ω", 0),
                                      ("LiberationSerif-Regular", "Ω", 0)])
    doc = pymupdf.open()
    face, widths, substituted, reason = FallbackFonts(doc, index).choose(
        "Times-Roman", "Ω", "UserPreferred-Regular")
    assert face and face.postscript_name == "UserPreferred-Regular"
    assert widths and substituted and reason == ""
    doc.close()


def test_installed_copy_of_original_still_precedes_user_preference(tmp_path):
    from reglyph_core.fonts.embed import FallbackFonts

    index, _ = _test_index(tmp_path, [("Times-Roman", "Ω", 0),
                                      ("UserPreferred-Regular", "Ω", 0),
                                      ("LiberationSerif-Regular", "Ω", 0)])
    doc = pymupdf.open()
    face, widths, substituted, reason = FallbackFonts(doc, index).choose(
        "Times-Roman", "Ω", "UserPreferred-Regular")
    assert face and face.postscript_name == "Times-Roman"
    assert widths and not substituted and reason == ""
    doc.close()


@pytest.mark.parametrize("preferred_chars,fs_type", [("x", 0), ("Ω", 0x0002)])
def test_unusable_preference_falls_through_to_automatic(tmp_path, preferred_chars, fs_type):
    from reglyph_core.fonts.embed import FallbackFonts

    index, _ = _test_index(tmp_path, [("UserPreferred-Regular", preferred_chars, fs_type),
                                      ("LiberationSerif-Regular", "Ω", 0)])
    doc = pymupdf.open()
    face, widths, substituted, reason = FallbackFonts(doc, index).choose(
        "Times-Roman", "Ω", "UserPreferred-Regular")
    assert face and face.postscript_name == "LiberationSerif-Regular"
    assert widths and substituted and reason == ""
    doc.close()


def test_replay_and_project_keep_the_preferred_face(tmp_path):
    from dataclasses import asdict

    from reglyph_core.session.edit_session import EditRecord, EditSession, Selection

    index, _ = _test_index(tmp_path, [("UserPreferred-Regular", "Ω", 0),
                                      ("LiberationSerif-Regular", "Ω", 0)])
    source = tmp_path / "source.pdf"
    source.write_bytes(make().tobytes())
    session = EditSession(source, tmp_path / "work", font_index=index)
    old = "109,800"
    text = session.editor.op_text(0, 0)
    start = text.index(old)
    selection = Selection(0, 0, start, start + len(old), old, "text", (0, 0, 100, 100),
                          "Times-Roman", 14, False, True)

    result, _ = session.commit(selection, "Ω", preferred_font="UserPreferred-Regular")
    assert result["status"] == "ok" and result["fallback_font"] == "UserPreferred-Regular"
    record = session.records[0]
    assert record.preferred_font == "UserPreferred-Regular"
    project = Path(session.save_project(tmp_path / "preferred.reglyph"))
    _, records = EditSession.read_project(project)
    assert records[0].preferred_font == "UserPreferred-Regular"
    legacy_record = asdict(records[0])
    legacy_record.pop("preferred_font")
    assert EditRecord(**legacy_record).preferred_font is None

    session.set_enabled(record.id, False)
    session.set_enabled(record.id, True)
    assert "Total Ω due" in session.doc[0].get_text().replace("\n", "")
    assert any(font[3].endswith("+UserPreferred-Regular") for font in session.doc[0].get_fonts())
    session.close()


def test_pdf_edit_rpcs_pass_and_record_the_preferred_face(tmp_path):
    import json
    import zipfile

    from .test_rpc import Client

    font_dir = tmp_path / "fonts"
    _make_test_font(font_dir / "UserPreferred-Regular.ttf", "UserPreferred-Regular")
    _make_test_font(font_dir / "LiberationSerif-Regular.ttf", "LiberationSerif-Regular")
    source = tmp_path / "source.pdf"
    source.write_bytes(make().tobytes())
    with pymupdf.open(str(source)) as doc:
        word = next(w for w in doc[0].get_text("words") if w[4] == "109,800")
        point = pymupdf.Point((word[0] + word[2]) / 2, (word[1] + word[3]) / 2)
        point *= ~doc[0].transformation_matrix

    client = Client(tmp_path / "cache", {"REGLYPH_FONT_DIRS": str(font_dir)})
    try:
        client.wait(lambda message: message.get("method") == "core.ready")
        client.call("fonts.rebuild", timeout=120)
        doc_id = client.call("session.open", path=str(source))["result"]["doc_id"]
        selection = client.call("edit.select", doc_id=doc_id, page=0, x=point.x, y=point.y,
                                mode="word")["result"]["selection"]
        assert selection["text"] == "109,800"

        preview = client.call("edit.preview", doc_id=doc_id, selection=selection, text="Ω",
                              preferred_font="UserPreferred-Regular")["result"]
        assert preview["status"] == "ok" and preview["fallback_font"] == "UserPreferred-Regular"
        commit = client.call("edit.commit", doc_id=doc_id, selection=selection, text="Ω",
                             preferred_font="UserPreferred-Regular")["result"]
        assert commit["status"] == "ok" and commit["fallback_font"] == "UserPreferred-Regular"

        matches = client.call("edit.find", doc_id=doc_id, query="due")["result"]["matches"]
        check = client.call("edit.replace_all", doc_id=doc_id,
                            selections=[match["selection"] for match in matches], text="Ω",
                            dry_run=True, preferred_font="UserPreferred-Regular")["result"]
        assert check["results"][0]["status"] == "ok"
        assert check["results"][0]["fallback_font"] == "UserPreferred-Regular"
        applied = client.call("edit.replace_all", doc_id=doc_id,
                              selections=[match["selection"] for match in matches], text="Ω",
                              dry_run=False, preferred_font="UserPreferred-Regular")["result"]
        assert applied["results"][0]["status"] == "ok"
        project = client.call("project.save", doc_id=doc_id, path=str(tmp_path / "rpcs.reglyph"))["result"]["path"]
    finally:
        client.close()

    with zipfile.ZipFile(project) as archive:
        records = [json.loads(line) for line in archive.read("edits.jsonl").decode("utf-8").splitlines()]
    assert len(records) == 2
    assert all(record["preferred_font"] == "UserPreferred-Regular" for record in records)


def test_fonts_covering_rpc_lists_sorted_embeddable_unique_faces(tmp_path):
    from .test_rpc import Client

    font_dir = tmp_path / "fonts"
    _make_test_font(font_dir / "Zeta-Regular.ttf", "Zeta-Regular")
    _make_test_font(font_dir / "Alpha-Regular.ttf", "Alpha-Regular")
    _make_test_font(font_dir / "Alpha-copy.ttf", "Alpha-Regular")
    _make_test_font(font_dir / "Restricted-Regular.ttf", "Restricted-Regular", fs_type=0x0002)
    client = Client(tmp_path / "cache", {"REGLYPH_FONT_DIRS": str(font_dir)})
    try:
        client.wait(lambda message: message.get("method") == "core.ready")
        assert "result" in client.call("fonts.rebuild", timeout=120)
        result = client.call("fonts.covering", text="Ω")["result"]["faces"]
    finally:
        client.close()

    names = [face["postscript_name"] for face in result]
    assert names == ["Alpha-Regular", "Zeta-Regular"]
    assert all(set(face) == {"postscript_name", "family", "style"} for face in result)


@pytest.mark.parametrize("base, want", [("PMingLiU", ("serif", "TC")), ("SimHei", ("sans", "SC")),
                                        ("DFKaiShu-SB-Estd-BF", ("kai", "TC")), ("Times-Roman", ("serif", "TC"))])
def test_the_substitute_keeps_the_class_of_the_original(base, want):
    assert _classify(base, wide=True) == want


@pytest.mark.parametrize("base, text, installed, want", [
    ("PMingLiU", "壹", ["STSongti-TC-Regular", "PMingLiU", "SimSun"], "SimSun"),
    ("MicrosoftJhengHei", "壹", ["SourceHanSansTC-Regular", "SimHei"], "SimHei"),
    ("PMingLiU", "壹", ["STSongti-TC-Regular"], "STSongti-TC-Regular"),
    # amounts: of a serif or unknown font Times New Roman first, of a sans or typewriter font its own kind
    ("PMingLiU", "¥1,000.50", ["ArialMT", "SimHei", "STXihei", "TimesNewRomanPSMT"], "TimesNewRomanPSMT"),
    ("DFKaiShu-SB-Estd-BF", "1,000", ["ArialMT", "STXihei", "TimesNewRomanPSMT"], "TimesNewRomanPSMT"),
    ("F1", "1,000", ["ArialMT", "SimHei", "STXihei", "TimesNewRomanPSMT"], "TimesNewRomanPSMT"),
    ("F1", "1,000", ["ArialMT", "SimHei", "STXihei"], "STXihei"),
    ("F1", "1,000", ["ArialMT", "SimHei", "STHeitiTC-Light"], "STHeitiTC-Light"),
    ("F1", "1,000", ["ArialMT", "SimHei"], "SimHei"),
    ("F1", "1,000", ["ArialMT"], "ArialMT"),
    ("Arial", "¥1,000.50", ["ArialMT", "SimHei", "STXihei", "TimesNewRomanPSMT"], "ArialMT"),
    ("Arial", "1,000", ["SimHei", "TimesNewRomanPSMT"], "SimHei"),
    ("MicrosoftJhengHeiRegular", "3850", ["ArialMT", "SimHei", "STXihei", "TimesNewRomanPSMT"], "STXihei"),
    ("微軟正黑體", "3850", ["ArialMT", "TimesNewRomanPSMT"], "ArialMT"),
    ("CourierNewPSMT", "3850", ["ArialMT", "CourierNewPSMT", "TimesNewRomanPSMT"], "CourierNewPSMT"),
    ("Arial", "No. 1", ["ArialMT", "TimesNewRomanPSMT"], "ArialMT"),
    # fonts whose names do not say sans, serif or typewriter
    *[(name, "3850", ["ArialMT", "CourierNewPSMT", "TimesNewRomanPSMT"], want) for want, names in {
        "ArialMT": ("DengXian", "等线", "DengXian-Bold", "SegoeUI", "TrebuchetMS", "Aptos", "Roboto-Regular",
                    "Lato-Regular", "Frutiger-Roman", "YouYuan"),
        "CourierNewPSMT": ("Menlo-Regular", "SourceCodePro-Regular"),
        "TimesNewRomanPSMT": ("MS-PMincho", "BookAntiqua", "Baskerville", "PrinterSerif")}.items() for name in names],
    ("DengXian", "体", ["SimHei", "SimSun"], "SimHei"),
])
def test_substitute_preference_order(tmp_path, base, text, installed, want):
    from reglyph_core.fonts.substitute import substitute

    index, _ = _test_index(tmp_path, [(name, text, 0) for name in installed])
    face = substitute(index, base, text)
    assert face and face.postscript_name == want



def _box(x0, y0, x1, y1):
    return [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]


def test_size_match_scales_and_shifts_to_the_original():
    from reglyph_core.fonts.shape import match_size

    m = match_size([([_box(100, -20, 900, 780)], [_box(0, -80, 1000, 920)])])
    assert m.scale == 0.8
    assert m.shift == pytest.approx(380 - 0.8 * 420)
    # flat glyphs say nothing; tiny differences are left alone
    assert match_size([([_box(0, 300, 900, 380)], [_box(0, 0, 900, 900)])]).scale == 1.0
    assert match_size([([_box(0, 0, 900, 800)], [_box(0, 0, 900, 805)])]) == match_size([])


@pytest.mark.parametrize("horizontal, want", [(30, "serif"), (85, "sans")])
def test_class_is_read_from_stroke_contrast(horizontal, want):
    from reglyph_core.fonts.shape import class_from_strokes

    glyph = [_box(100, 0, 190, 800), _box(500, 0, 590, 800), _box(190, 100, 500, 100 + horizontal),
             _box(190, 600, 500, 600 + horizontal)]
    assert class_from_strokes([("圓", glyph), ("角", glyph)]) == want
    assert class_from_strokes([("1", glyph)]) is None  # digits do not tell


def test_a_name_that_says_nothing_follows_the_strokes():
    assert _classify("F1", True, "sans") == ("sans", "TC")
    assert _classify("PMingLiU", True, "sans") == ("serif", "TC")


def test_text_rise_is_tracked():
    from reglyph_core.document.pdf.content_stream import text_ops

    ops, _ = text_ops([b"BT /F1 10 Tf 3 Ts 1 Tc (a) Tj q 5 Ts (b) Tj Q (c) Tj ET"])
    assert [o.state.rise for o in ops] == [3, 5, 3]


@pytest.mark.parametrize("name,encoding,want", [
    ("楷体", "gb18030", "Kaiti"), ("楷体", "utf-8", "Kaiti"), ("標楷體", "big5", "DFKaiShu-SB"), ("宋体", "gb18030", "SimSun"),
    ("微軟正黑體", "big5", "SimHei"), ("新細明體", "big5", "SimSun"), ("仿宋_GB2312", "gb18030", "SimSun")])
def test_a_font_with_a_chinese_name_keeps_its_class(tmp_path, name, encoding, want):
    from reglyph_core.document.pdf.font_codec import load_codec
    from reglyph_core.fonts.report import document_fonts
    from reglyph_core.fonts.substitute import substitute

    index, _ = _test_index(tmp_path, [(n, "合", 0) for n in ("Kaiti", "DFKaiShu-SB", "SimSun", "SimHei")])
    path = tmp_path / "named.pdf"
    with pymupdf.open() as doc:
        doc.new_page().insert_text((50, 50), "abc")
        xref = doc[0].get_fonts()[0][0]
        doc.xref_set_key(xref, "BaseFont", "/" + "".join(f"#{b:02X}" for b in name.encode(encoding)))
        doc.xref_set_key(xref, "Subtype", "/TrueType")
        doc.save(path)
    with pymupdf.open(path) as doc:
        xref = doc[0].get_fonts()[0][0]
        assert load_codec(doc, xref, "F").base_font == name
    assert [f.name for f in document_fonts(str(path), index)] == [name]
    assert substitute(index, name, "合").postscript_name == want


@pytest.mark.parametrize("rise", [0, 2])
def test_a_substitute_is_drawn_at_the_size_of_the_original(tmp_path, rise):
    """The substitute's digits are twice as tall as the original's would need:
    it is set smaller and raised, and the following text does not move."""
    from reglyph_core.document.pdf.editor import Anchor
    from reglyph_core.fonts.embed import FallbackFonts
    from reglyph_core.fonts.index import FontIndex

    _make_test_font(tmp_path / "fonts" / "tall.ttf", "TimesNewRomanPSMT", "01789", box=(-100, 900))
    index = FontIndex(tmp_path / "fonts.sqlite", [tmp_path / "fonts"])
    index.rebuild()
    doc = make("tiro")
    if rise:
        xref = doc[0].get_contents()[-1]
        doc.update_stream(xref, doc.xref_stream(xref).replace(b"BT", b"BT 2 Ts"))
    editor = PdfEditor(doc, FallbackFonts(doc, index))
    codec = editor.codec_for(0, editor.page_model(0).ops[0])
    codec.code_for_original = codec.code_for
    codec.code_for = lambda ch: None if ch == "7" else codec.code_for_original(ch)
    own = editor._own_glyphs(0, editor.page_model(0).ops[0].state.font)
    face = index.by_postscript_name("TimesNewRomanPSMT")
    want = editor._match_size(own, face, "7")
    assert want.scale == 0.75 and want.shift > 0
    before = doc[0].get_text("words")[-1]
    line = editor.op_text(0, 0)
    i = line.index("109,800")
    out = editor.replace(Anchor(0, 0, i, i + 1, "1"), "7")
    assert out.status == EditStatus.OK, out.detail
    data = b"".join(doc.xref_stream(x) for x in doc[0].get_contents())
    assert f"{14 * want.scale:.3f}".rstrip("0").rstrip(".").encode() + b" Tf" in data
    assert f"{rise + want.shift * 14 / 1000:.3f}".rstrip("0").rstrip(".").encode() + b" Ts" in data
    assert f"{rise} Ts".encode() in data
    assert doc[0].get_text("words")[-1][0] == pytest.approx(before[0], abs=0.05)


@pytest.mark.parametrize("layout", ["align_left", "fit_box"])
def test_resized_full_width_characters_keep_their_pitch(tmp_path, layout):
    from reglyph_core.document.pdf.editor import Anchor, Layout
    from reglyph_core.fonts.embed import FallbackFonts
    from reglyph_core.fonts.shape import SizeMatch

    index, _ = _test_index(tmp_path, [("SimSun", "壹万", 0)])
    doc = make("tiro")
    editor = PdfEditor(doc, FallbackFonts(doc, index))
    editor._match_size = lambda *a: SizeMatch(0.8, 0.0)
    line = editor.op_text(0, 0)
    i = line.index("109,800")
    before = doc[0].get_text("words")[-1][0]
    out = editor.replace(Anchor(0, 0, i, i + 7, "109,800"), "壹万", Layout(layout), allow_overflow=True)
    assert out.status == EditStatus.OK, out.detail
    chars = [c for b in doc[0].get_text("rawdict")["blocks"] for ln in b["lines"] for s in ln["spans"]
             for c in s["chars"]]
    new = [c for c in chars if c["c"] in "壹万"]
    if layout == "align_left":  # the test font advances 600/1000 em at the original 14 pt
        assert new[1]["origin"][0] - new[0]["origin"][0] == pytest.approx(0.6 * 14, abs=0.02)
    assert doc[0].get_text("words")[-1][0] == pytest.approx(before, abs=0.05)


@pytest.mark.parametrize("base, text, installed, want", [
    ("PMingLiU", "壹", ["STSongti-TC-Regular", "NotoSerifCJKtc-Regular"], "NotoSerifCJKtc-Regular"),
    ("SimHei", "壹", ["PingFangSC-Regular", "NotoSansCJKtc-Regular"], "PingFangSC-Regular"),
    ("STXihei", "壹", ["NotoSansCJKtc-Regular", "NotoSansCJKtc-Light"], "NotoSansCJKtc-Light"),
    ("PMingLiU", "1,000", ["ArialMT", "LiberationSerif"], "LiberationSerif"),
    ("Arial", "1,000", ["LiberationSans", "LiberationSerif"], "LiberationSans"),
])
def test_bundled_faces_stand_in(tmp_path, base, text, installed, want):
    from reglyph_core.fonts.substitute import substitute

    index, _ = _test_index(tmp_path, [(name, text, 0) for name in installed])
    assert substitute(index, base, text).postscript_name == want


HEI = {"SimHei": 75, "NotoSansCJKtc-Light": 48, "NotoSansCJKtc-Regular": 74, "NotoSansCJKtc-Bold": 115}


@pytest.mark.parametrize("original, stem, installed, want", [
    # Microsoft JhengHei is thinner than SimHei when regular, and thicker when bold
    ("MicrosoftJhengHeiRegular", 53, list(HEI), "NotoSansCJKtc-Light"),
    ("MicrosoftYaHei-Bold", 125, list(HEI), "NotoSansCJKtc-Bold"),
    # as heavy as the first of the list: that one, as before
    ("SourceHanSansTC-Regular", 74, list(HEI), "SimHei"),
    # nothing near: the nearest there is
    ("MicrosoftJhengHeiRegular", 53, ["SimHei", "NotoSansCJKtc-Bold"], "SimHei"),
    ("MicrosoftYaHei-Bold", 160, ["SimHei", "NotoSansCJKtc-Bold"], "NotoSansCJKtc-Bold"),
])
def test_the_substitute_is_as_heavy_as_the_original(tmp_path, original, stem, installed, want):
    from reglyph_core.fonts.substitute import substitute

    index, _ = _test_index(tmp_path, [(name, "涨", 0) for name in installed])
    face = substitute(index, original, "涨", None, lambda f: (stem, HEI[f.postscript_name]))
    assert face.postscript_name == want


DIGITS = {"STXihei": 75, "NotoSansCJKtc-Light": 60, "SimHei": 84, "ArialMT": 93, "Arial-BoldMT": 140,
          "ArialNarrow-Bold": 117, "TimesNewRomanPSMT": 82}


@pytest.mark.parametrize("original, looks, stem, without, want", [
    ("MicrosoftJhengHeiRegular", None, 82, (), "STXihei"),
    ("MicrosoftJhengHeiRegular", None, 82, ("STXihei",), "SimHei"),  # the light one is much thinner
    ("MicrosoftJhengHeiRegular", None, 82, ("STXihei", "SimHei"), "ArialMT"),
    ("MicrosoftJhengHeiBold", None, 125, (), "Arial-BoldMT"),  # not the narrow one, though nearer
    ("Arial", None, 93, (), "ArialMT"),
    ("F1", "sans", 93, (), "ArialMT"),  # a sans by its strokes, with no name
    ("F1", "serif", 82, (), "TimesNewRomanPSMT"),
    ("PMingLiU", None, 82, (), "TimesNewRomanPSMT"),
])
def test_the_digits_of_a_sans_font_are_as_heavy_as_the_original(tmp_path, original, looks, stem, without, want):
    from reglyph_core.fonts.substitute import substitute

    index, _ = _test_index(tmp_path, [(name, "0358", 0) for name in DIGITS if name not in without])
    face = substitute(index, original, "3850", looks, lambda f: (stem, DIGITS[f.postscript_name]))
    assert face.postscript_name == want


@pytest.mark.parametrize("original, want", [("MicrosoftJhengHeiBold", "NotoSansCJKtc-Bold"),
                                            ("MicrosoftJhengHeiRegular", "SimHei")])
def test_without_strokes_to_measure_a_bold_name_gets_a_bold_face(tmp_path, original, want):
    from reglyph_core.fonts.substitute import substitute

    index, _ = _test_index(tmp_path, [(name, "涨", 0) for name in HEI])
    assert substitute(index, original, "涨").postscript_name == want
    assert substitute(index, original, "涨", None, lambda f: None).postscript_name == want


def test_strokes_are_measured_on_the_characters_both_fonts_have(monkeypatch):
    from types import SimpleNamespace

    from reglyph_core.fonts import embed

    def bars(width):  # two upright strokes
        return [_box(x, 0, x + width, 800) for x in (100, 600)]

    monkeypatch.setattr(embed, "outlines", lambda face, chars: {c: bars(110) for c in chars if c == "船"})
    stems = embed._stems({"船": bars(50), "價": bars(90), "A": bars(10)}, "合")
    assert stems(SimpleNamespace(path="a test face", index=0)) == pytest.approx((50, 110))
    assert embed._stems({"A": bars(10)}, "合") is None  # nothing Chinese to go by


def test_digits_are_compared_by_the_digits_of_the_original(monkeypatch):
    from types import SimpleNamespace

    from reglyph_core.fonts import embed

    def bars(width):
        return [_box(x, 0, x + width, 800) for x in (100, 600)]

    monkeypatch.setattr(embed, "outlines", lambda face, chars: {c: bars(75) for c in chars})
    own = {"元": bars(50), "3": bars(82), "A": bars(10)}
    assert embed._stems(own, "3850")(SimpleNamespace(path="a digits face", index=0)) == pytest.approx((82, 75))
    assert embed._stems({"元": bars(50), "A": bars(10)}, "3850") is None  # no digit to go by


def test_an_edit_chooses_the_face_by_the_strokes_on_the_page(tmp_path, monkeypatch):
    from reglyph_core.fonts import embed

    def bars(width):
        return [_box(x, 0, x + width, 800) for x in (100, 600)]

    index, _ = _test_index(tmp_path, [(name, "涨船", 0) for name in HEI])
    monkeypatch.setattr(embed, "outlines", lambda face, chars: {c: bars(HEI[face.postscript_name]) for c in chars})
    doc = pymupdf.open()
    fonts = embed.FallbackFonts(doc, index)
    for stem, want in ((53, "NotoSansCJKtc-Light"), (75, "SimHei"), (125, "NotoSansCJKtc-Bold")):
        face, _, substituted, _ = fonts.choose("MicrosoftJhengHeiRegular", "涨", None, "sans", {"船": bars(stem)})
        assert (face.postscript_name, substituted) == (want, True)
    doc.close()


def test_a_batch_writes_each_font_once(tmp_path, monkeypatch):
    from reglyph_core.fonts import embed

    index, _ = _test_index(tmp_path, [("SimHei", "涨船价", 0)])
    written = []
    write = embed.FallbackFonts._write
    monkeypatch.setattr(embed.FallbackFonts, "_write", lambda self, fb, chars: (written.append(set(chars)),
                                                                                write(self, fb, chars))[1])
    doc = pymupdf.open()
    page = doc.new_page()
    fonts, face = embed.FallbackFonts(doc, index), index.by_postscript_name("SimHei")
    fonts.ahead = set("涨船价 Ω")  # Ω: for another font, this one lacks it
    for c in "涨船价":
        assert c in fonts.prepare(page, face, c).codes
    assert written == [set("涨船价")]
    doc.close()


def test_replacing_all_writes_the_substitute_once(tmp_path, monkeypatch):
    from reglyph_core.fonts import embed
    from reglyph_core.session.edit_session import EditSession

    index, _ = _test_index(tmp_path, [("SimHei", "涨船价", 0)])
    doc = pymupdf.open()
    page = doc.new_page()
    for i in range(3):
        page.insert_text((72, 100 + 40 * i), f"item {i}", fontname="helv", fontsize=14)
    doc.save(tmp_path / "a.pdf")
    doc.close()
    written = []
    write = embed.FallbackFonts._write
    monkeypatch.setattr(embed.FallbackFonts, "_write", lambda self, fb, chars: (written.append(set(chars)),
                                                                                write(self, fb, chars))[1])
    (tmp_path / "work").mkdir()
    s = EditSession(tmp_path / "a.pdf", tmp_path / "work", font_index=index)
    found, _ = s.find("item")
    results, _ = s.replace_all([m.selection for m in found], "", allow_overflow=True, texts=list("涨船价"))
    assert [r["status"] for r in results] == ["ok"] * 3
    assert written == [set("涨船价")]
    s.close()


def test_bundled_fonts_are_indexed_unless_folders_are_given(monkeypatch):
    from reglyph_core.fonts.index import bundled_font_dir, default_font_dirs

    monkeypatch.delenv("REGLYPH_FONT_DIRS", raising=False)
    assert default_font_dirs()[-1] == bundled_font_dir()
    monkeypatch.setenv("REGLYPH_FONT_DIRS", "/nowhere")
    assert bundled_font_dir() not in default_font_dirs()
