"""Phase 2: native PDF editing through EditSession (plan sections 4, 9, 10, 12)."""

from __future__ import annotations

import zipfile
from pathlib import Path

import pymupdf
import pypdfium2 as pdfium
import pytest

from reglyph_core.session.edit_session import EditSession, SessionError
from reglyph_core.session.xmp import NS

from .conftest import char_point


@pytest.fixture(params=["cff_identity_h", "truetype_simple"])
def sess(request, testset, tmp_path):
    path, ann = testset[request.param]
    s = EditSession(path, tmp_path / "work")
    s.ann = ann
    yield s
    s.close()


def select(s: EditSession, line: str, ch: str, mode="word", nth=0):
    x, y = char_point(s.ann, 0, line, ch, nth)
    return s.select(0, x, y, mode)


def page_words(path, pno=0):
    with pymupdf.open(str(path)) as d:
        return [(w[4], round(w[0], 2)) for w in d[pno].get_text("words")]


TOTAL = "合計金額 NT$ 12,345.67 元"


# ---------------------------------------------------------------- selection


def test_word_selection_takes_the_whole_number_with_currency(sess):
    sel = select(sess, TOTAL, "3")
    assert sel.text == "NT$ 12,345.67 元" and sel.kind == "number" and sel.editable
    x0, y0, x1, y1 = sel.rect
    assert x1 - x0 > 50 and y1 > y0  # user space: y grows upwards
    assert select(sess, TOTAL, "3", "char").text == "3"
    assert select(sess, TOTAL, "3", "line").text == TOTAL


def test_isolated_number_cell_defaults_to_right_or_decimal_alignment(sess):
    sel = select(sess, "3.50", "5")
    assert sel.text == "3.50" and sel.default_layout == "align_decimal"
    sel = select(sess, "120", "2")
    assert sel.default_layout == "align_right"
    assert select(sess, TOTAL, "3").default_layout == "align_left"  # number inside running text


def test_han_word_selection(sess):
    sel = select(sess, TOTAL, "金")
    assert sel.text == "合計金額" and sel.kind == "text"


# ---------------------------------------------------------------- commit, extraction, layout


def test_number_edit_keeps_format_and_following_text_in_place(sess, tmp_path):
    before = page_words(sess.source)
    sel = select(sess, TOTAL, "3")
    res, rep = sess.commit(sel, "2345.6")  # typed without separators: written so, and told how the document does
    assert res["status"] == "ok" and (res["text"], res["suggested"]) == ("2345.6", "NT$ 2,345.60 元")
    sess.undo()
    res, rep = sess.commit(sel, res["suggested"])
    assert res["status"] == "ok" and res["text"] == "NT$ 2,345.60 元"
    assert rep.page_revs == {0: 3}
    out = tmp_path / "out.pdf"
    sess.save_as(out)
    with pymupdf.open(str(out)) as d:
        assert "合計金額 NT$ 2,345.60 元" in d[0].get_text()
    pdf = pdfium.PdfDocument(str(out))
    assert "2,345.60" in pdf[0].get_textpage().get_text_range()
    pdf.close()
    after = dict(page_words(out))
    # the selection was "NT$ 12,345.67 元"; NT$ starts it (left-aligned edit), and
    # every word outside the selection is exactly where it was
    for word, x in before:
        if word in after and word not in ("12,345.67", "元"):
            assert abs(after[word] - x) < 0.05, word


def test_wider_text_overflow_is_reported_not_applied(sess):
    sel = select(sess, TOTAL, "3")
    huge = "1" * 90  # wider than the rest of the page
    res, rep = sess.commit(sel, huge)
    assert res["status"] == "overflow" and res["overflow_pt"] > 0 and not rep.page_revs
    assert sess.records == []
    res, _ = sess.commit(sel, huge, allow_overflow=True)
    assert res["status"] == "ok"


def test_missing_glyph_is_reported(sess):
    sel = select(sess, TOTAL, "金")
    res, _ = sess.commit(sel, "合計龘額")  # no subset in the test set has 龘
    assert res["status"] == "missing_glyph" and res["missing"] == ["龘"]
    assert sess.records == []


def test_preview_does_not_change_the_document(sess, tmp_path):
    sel = select(sess, TOTAL, "3")
    before = sess.doc[0].get_text()
    p = sess.preview(sel, "2345.6", None, 2.0, tmp_path / "pv")
    assert p["status"] == "ok" and p["file"].endswith(".png") and p["w"] > 0
    x0, y0, x1, y1 = p["rect"]
    assert x0 <= sel.rect[0] and x1 >= sel.rect[2]
    assert sess.doc[0].get_text() == before and sess.records == []


# ---------------------------------------------------------------- history


def test_undo_redo_and_toggle(sess):
    a, _ = sess.commit(select(sess, TOTAL, "3"), "NT$ 1,000.00 元")
    b, _ = sess.commit(select(sess, "稅額 Tax: 617.28", "6"), "50.00")
    text = lambda: sess.doc[0].get_text()  # noqa: E731
    assert "NT$ 1,000.00 元" in text() and "Tax: 50.00" in text()
    sess.undo()
    assert "Tax: 617.28" in text() and "NT$ 1,000.00 元" in text()
    sess.redo()
    assert "Tax: 50.00" in text()
    sess.set_enabled(a["edit_id"], False)
    assert "NT$ 12,345.67 元" in text() and "Tax: 50.00" in text()
    h = sess.history()
    assert [e["status"] for e in h["edits"]] == ["disabled", "ok"] and h["can_undo"]
    sess.undo()  # undo the toggle
    assert "NT$ 1,000.00 元" in text()


def test_editing_an_edit_amends_it(sess):
    sess.commit(select(sess, TOTAL, "3"), "NT$ 1,000.00 元")
    sel = select(sess, TOTAL, "N")  # same place on the page, now showing the edited number
    assert sel.text == "NT$ 1,000.00 元"
    sess.commit(sel, "NT$ 2,000.00 元")
    assert len(sess.records) == 1 and sess.records[0].old_text == "NT$ 12,345.67 元"
    assert "NT$ 2,000.00 元" in sess.doc[0].get_text()
    sess.undo()
    assert "NT$ 1,000.00 元" in sess.doc[0].get_text()


def test_later_edit_in_same_operator_survives_disabling_earlier_one(sess):
    line = "客戶編號：A-20251107"
    # Q is in every test subset; it is wider than A and the next glyph touches it,
    # so the overflow has to be accepted explicitly (this test is about replay)
    a, _ = sess.commit(select(sess, line, "A", "char"), "Q")
    assert a["status"] in ("ok", "overflow")  # depends on the font's widths
    if a["status"] == "overflow":
        a, _ = sess.commit(select(sess, line, "A", "char"), "Q", allow_overflow=True)
    assert a["status"] == "ok"
    b, _ = sess.commit(select(sess, line, "7", "char"), "0")  # glyph positions did not move
    assert "Q-20251100" in sess.doc[0].get_text()
    rep = sess.set_enabled(a["edit_id"], False)
    assert rep.statuses[b["edit_id"]] == "ok"
    assert "A-20251100" in sess.doc[0].get_text()


# ---------------------------------------------------------------- export


def test_save_as_refuses_the_original(sess):
    with pytest.raises(SessionError):
        sess.save_as(sess.source)


def test_save_as_writes_xmp_record_without_content(sess, tmp_path):
    sess.commit(select(sess, TOTAL, "3"), "NT$ 1,000.00 元")
    out = tmp_path / "x.pdf"
    r = sess.save_as(out)
    assert r["edits"] == 1 and r["xmp"] and not r["incremental"]
    with pymupdf.open(str(out)) as d:
        xml = d.get_xml_metadata()
    assert NS in xml and "<reglyph:EditCount>1</reglyph:EditCount>" in xml and "1,000.00" not in xml
    sess.save_as(tmp_path / "y.pdf", xmp=False)
    with pymupdf.open(str(tmp_path / "y.pdf")) as d:
        assert NS not in d.get_xml_metadata()
    # exporting must not leave the XMP record in the session document
    assert NS not in sess.doc.get_xml_metadata()


def test_signed_document_is_saved_incrementally(testset, tmp_path):
    path, ann = testset["truetype_simple"]
    signed = tmp_path / "signed.pdf"
    with pymupdf.open(str(path)) as d:
        cat = d.pdf_catalog()
        d.xref_set_key(cat, "AcroForm", "<< /Fields [] /SigFlags 3 >>")
        d.save(str(signed))
    s = EditSession(signed, tmp_path / "work")
    s.ann = ann
    assert s.is_signed
    s.commit(select(s, TOTAL, "3"), "NT$ 1,000.00 元")
    out = tmp_path / "signed-edited.pdf"
    r = s.save_as(out)
    assert r["incremental"] and r["edits"] == 1
    original = signed.read_bytes()
    assert out.read_bytes().startswith(original)  # the signed revision is intact
    with pymupdf.open(str(out)) as d:
        assert "NT$ 1,000.00 元" in d[0].get_text()
    s.close()


def test_project_round_trip(sess, tmp_path):
    a, _ = sess.commit(select(sess, TOTAL, "3"), "NT$ 1,000.00 元")
    sess.commit(select(sess, "稅額 Tax: 617.28", "6"), "50.00")
    sess.set_enabled(a["edit_id"], False)
    p = sess.save_project(tmp_path / "work1")
    assert p.endswith(".reglyph")
    with zipfile.ZipFile(p) as z:
        assert set(z.namelist()) == {"manifest.json", "edits.jsonl"}
    manifest, records = EditSession.read_project(p)
    assert manifest["source_sha256"] == sess.source_sha256 and len(records) == 2
    # the source is named relative to the project file: nothing about this machine's folders
    assert not Path(manifest["source_path"]).is_absolute() and "\\" not in manifest["source_path"]
    assert EditSession.project_source(p, manifest) == sess.source
    s2 = EditSession(sess.source, tmp_path / "work2")
    s2.load_records(records)
    t = s2.doc[0].get_text()
    assert "NT$ 12,345.67 元" in t and "Tax: 50.00" in t
    s2.close()


def test_working_copy_reflects_edits(sess):
    assert sess.work_path == sess.source
    sess.commit(select(sess, TOTAL, "3"), "NT$ 1,000.00 元")
    assert sess.work_path != sess.source and sess.work_path.exists()
    with pymupdf.open(str(sess.work_path)) as d:
        assert "NT$ 1,000.00 元" in d[0].get_text()
    assert pymupdf.open(str(sess.source))[0].get_text().count("12,345.67") == 1  # original untouched


def test_save_as_leaves_the_live_document_editable(sess, tmp_path):
    # Save As used to garbage-collect the live document, renumbering objects
    # that undo/redo rely on. Edit, save, then keep editing and undoing.
    a, _ = sess.commit(select(sess, TOTAL, "3"), "NT$ 1,000.00 元")
    sess.save_as(tmp_path / "one.pdf")
    sess.commit(select(sess, "稅額 Tax: 617.28", "6"), "50.00")
    sess.save_as(tmp_path / "two.pdf")
    sess.undo()
    sess.undo()
    assert "NT$ 12,345.67 元" in sess.doc[0].get_text() and "617.28" in sess.doc[0].get_text()
    sess.redo()
    sess.save_as(tmp_path / "three.pdf")
    with pymupdf.open(str(tmp_path / "three.pdf")) as d:
        assert "NT$ 1,000.00 元" in d[0].get_text() and NS in d.get_xml_metadata()


def test_project_source_reference(tmp_path, monkeypatch):
    from reglyph_core.session.edit_session import project_source_ref

    src = tmp_path / "docs" / "in.pdf"
    assert project_source_ref(src, tmp_path / "docs") == "in.pdf"
    assert project_source_ref(src, tmp_path / "projects") == "../docs/in.pdf"
    # projects saved before 0.1.6 hold an absolute path, which still resolves
    manifest = {"source_path": str(src)}
    assert EditSession.project_source(tmp_path / "p.reglyph", manifest) == src
    # no relative path (another Windows drive): the name alone, found beside the project
    monkeypatch.setattr("os.path.relpath", lambda *_a: (_ for _ in ()).throw(ValueError("drives")))
    assert project_source_ref(src, tmp_path) == "in.pdf"


def test_project_source_reference_never_names_folders_above_both_files(tmp_path):
    """A relative path that climbs to the top spells out the user name and folders."""
    from reglyph_core.session.edit_session import project_source_ref

    home = tmp_path / "Users" / "alice"
    src = home / "Documents" / "q.pdf"
    # within the home folder the path stays relative: nothing above home is named
    assert project_source_ref(src, home / "Desktop", home=home) == "../Documents/q.pdf"
    assert project_source_ref(src, home / "Documents" / "projects", home=home) == "../q.pdf"
    # the only common folder is above home: "../../alice/Documents/q.pdf" would name the user
    assert project_source_ref(src, tmp_path / "Users" / "bob", home=home) == "q.pdf"
    assert project_source_ref(src, tmp_path / "Volumes" / "USB", home=home) == "q.pdf"
    # the only common folder is the root of the disk
    assert project_source_ref(Path("/private/tmp/q.pdf"), Path("/Volumes/USB"), home=home) == "q.pdf"
    # outside any home folder, a shared parent is fine
    assert project_source_ref(tmp_path / "a" / "q.pdf", tmp_path / "b", home=home) == "../a/q.pdf"


def _project(tmp_path, manifest_bytes, edits_bytes, name="p.reglyph"):
    p = tmp_path / name
    with zipfile.ZipFile(p, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("manifest.json", manifest_bytes)
        z.writestr("edits.jsonl", edits_bytes)
    return p


def test_project_reading_is_bounded_and_malformed_records_are_named(sess, tmp_path):
    import json

    from reglyph_core.session import edit_session

    a, _ = sess.commit(select(sess, TOTAL, "3"), "NT$ 1,000.00 元")
    good = Path(sess.save_project(tmp_path / "good"))
    with zipfile.ZipFile(good) as z:
        manifest, edits = z.read("manifest.json"), z.read("edits.jsonl")
    EditSession.read_project(_project(tmp_path, manifest, edits))
    # a few kilobytes of deflate that inflate far beyond what a project holds
    for member in ("manifest", "edits"):
        big = b" " * (edit_session.MAX_EDITS_BYTES + 1) if member == "edits" else b" " * (edit_session.MAX_MANIFEST_BYTES + 1)
        proj = _project(tmp_path, big if member == "manifest" else manifest, big if member == "edits" else edits, f"{member}.reglyph")
        assert proj.stat().st_size < 1 << 20
        with pytest.raises(SessionError, match="larger than"):
            EditSession.read_project(proj)
    # a member whose compression zipfile does not know (or an encrypted one) is "not a project"
    odd = bytearray(_project(tmp_path, manifest, edits, "odd.reglyph").read_bytes())
    for sig, at in ((b"PK\x03\x04", 8), (b"PK\x01\x02", 10)):
        i = odd.find(sig)
        odd[i + at:i + at + 2] = (99).to_bytes(2, "little")
    (tmp_path / "odd.reglyph").write_bytes(bytes(odd))
    with pytest.raises(SessionError, match="not a ReGlyph project: NotImplementedError"):
        EditSession.read_project(tmp_path / "odd.reglyph")
    row = json.loads(edits.decode().splitlines()[0])
    for n, bad in enumerate(["[]", "null", "12", '{"id": 1}', "{", json.dumps({**row, "page": {"x": 1}}) + " x"]):
        with pytest.raises(SessionError, match="edit record 1 is malformed|not a ReGlyph project"):
            EditSession.read_project(_project(tmp_path, manifest, bad.encode() + b"\n", f"bad{n}.reglyph"))



@pytest.mark.parametrize("nominal, scale", [(1, 11), (30, 0.3), (12, 1)])
@pytest.mark.parametrize("how", ["cm", "Tm"])
def test_the_size_shown_is_the_one_on_the_page(tmp_path, nominal, scale, how):
    """Many programs name a size of 1, or a large one, and scale it by a matrix."""
    d = pymupdf.open()
    p = d.new_page(width=300, height=100)
    p.insert_text((40, 50), "x", fontsize=12, fontname="helv")
    text = f"BT /helv {nominal} Tf {{}} (Total 4096) Tj ET"
    code = f"q {scale} 0 0 {scale} 40 50 cm " + text.format("0 0 Td") + " Q" if how == "cm" \
        else text.format(f"{scale} 0 0 {scale} 40 50 Tm")
    d.update_stream(p.get_contents()[0], code.encode())
    d.save(tmp_path / "scaled.pdf")
    s = EditSession(tmp_path / "scaled.pdf", tmp_path / "work")
    try:
        (word,), _ = s.find("4096")
        x0, y0, x1, y1 = word.selection.rect
        at = s.select(0, (x0 + x1) / 2, (y0 + y1) / 2)
        assert at.text == "4096"
        assert at.font_size == word.selection.font_size == pytest.approx(nominal * scale, rel=0.01)
    finally:
        s.close()
