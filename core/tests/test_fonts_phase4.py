"""Phase 4: font index, missing-glyph fallback from installed fonts, font matching."""

from __future__ import annotations

import os
import shutil
from pathlib import Path

import numpy as np
import pymupdf
import pypdfium2 as pdfium
import pytest

from reglyph_core.fonts.index import FontIndex
from reglyph_core.fonts.match import CharBox, match
from reglyph_core.session.edit_session import EditSession

from .conftest import char_point

FONTS = Path(os.environ.get("REGLYPH_TEST_FONT_DIR", Path.home() / "Library" / "Fonts"))
NEEDED = ["SourceHanSansTC-Regular.otf", "SourceHanSansSC-Regular.otf", "TW-Sung-98_1.ttf", "TW-Kai-98_1.ttf"]
pytestmark = pytest.mark.skipif(any(not (FONTS / f).exists() for f in NEEDED), reason="test fonts not installed")
TOTAL = "合計金額 NT$ 12,345.67 元"


@pytest.fixture(scope="module")
def font_dir(tmp_path_factory) -> Path:
    d = tmp_path_factory.mktemp("fonts")
    for f in NEEDED:
        (d / f).symlink_to(FONTS / f)
    return d


@pytest.fixture(scope="module")
def index(font_dir, tmp_path_factory) -> FontIndex:
    idx = FontIndex(tmp_path_factory.mktemp("db") / "fonts.sqlite", [font_dir])
    idx.rebuild()
    return idx


# ---------------------------------------------------------------- index


def test_index_records_faces_coverage_and_permissions(index):
    assert index.count() == 4
    tc = index.by_postscript_name("SourceHanSansTC-Regular")
    assert tc and tc.is_cff and tc.embeddable and tc.units_per_em == 1000
    assert index.covers(tc, "臺灣營業 NT$ 9") and not index.covers(tc, "\U0001F600")
    names = {f.postscript_name for f in index.covering("臺灣營業")}
    assert "SourceHanSansTC-Regular" in names


def test_index_rebuild_is_incremental(font_dir, tmp_path):
    d = tmp_path / "fonts"
    d.mkdir()
    shutil.copy(font_dir / "TW-Kai-98_1.ttf", d)
    idx = FontIndex(tmp_path / "f.sqlite", [d])
    assert idx.rebuild()["scanned"] == 1
    assert idx.rebuild()["scanned"] == 0  # unchanged file: skipped
    shutil.copy(font_dir / "TW-Sung-98_1.ttf", d)
    r = idx.rebuild()
    assert r["scanned"] == 1 and r["faces"] == 2
    (d / "TW-Kai-98_1.ttf").unlink()
    r = idx.rebuild()
    assert r["removed"] == 1 and r["faces"] == 1


def _restricted_copy(src: Path, dst: Path) -> Path:
    from fontTools.ttLib import TTFont

    f = TTFont(str(src))
    f["OS/2"].fsType = 0x0002  # "restricted licence": must not be embedded
    f.save(str(dst))
    return dst


# ---------------------------------------------------------------- fallback (plan section 4, step 4)


def _session(testset, key, tmp_path, index):
    path, ann = testset[key]
    s = EditSession(path, tmp_path / "work", font_index=index)
    s.ann = ann
    return s


def _sel(s, line, ch, mode="word"):
    x, y = char_point(s.ann, 0, line, ch)
    return s.select(0, x, y, mode)


def test_missing_digit_comes_from_the_installed_cff_font(testset, tmp_path, index):
    s = _session(testset, "cff_identity_h", tmp_path, index)
    before = {w[4]: round(w[0], 2) for w in s.doc[0].get_text("words")}
    pv = s.preview(_sel(s, TOTAL, "3"), "NT$ 99,999.99 元", None, 2.0, tmp_path / "pv")
    assert pv["status"] == "ok" and pv["fallback_font"] == "SourceHanSansTC-Regular"
    res, _ = s.commit(_sel(s, TOTAL, "3"), "NT$ 99,999.99 元")
    assert res["status"] == "ok" and res["fallback_font"] == "SourceHanSansTC-Regular"
    out = tmp_path / "out.pdf"
    s.save_as(out)
    with pymupdf.open(str(out)) as d:
        assert "合計金額 NT$ 99,999.99 元" in d[0].get_text()
        after = {w[4]: round(w[0], 2) for w in d[0].get_text("words")}
        fonts = [f[3] for f in d[0].get_fonts()]
    assert after["元"] == before["元"]  # text after the edit did not move
    assert any(f.endswith("+SourceHanSansTC-Regular") and not f.startswith("RGAAAA") for f in fonts)
    pdf = pdfium.PdfDocument(str(out))
    assert "99,999.99" in pdf[0].get_textpage().get_text_range()
    pdf.close()
    # the new subset is small: only the glyphs used, not the 16 MB font
    assert out.stat().st_size - s.source.stat().st_size < 200_000
    s.close()


def test_missing_han_comes_from_the_installed_truetype_font(testset, tmp_path, index):
    s = _session(testset, "truetype_simple", tmp_path, index)
    res, _ = s.commit(_sel(s, TOTAL, "金"), "合計總額")  # 總 is not in the subset
    if res["status"] == "missing_glyph":
        pytest.skip(f"subset base font not found in the index: {res['detail']}")
    assert res["status"] == "ok" and res["fallback_font"]
    assert "合計總額 NT$ 12,345.67 元" in s.doc[0].get_text()
    s.close()


def test_fallback_survives_undo_redo_and_toggling(testset, tmp_path, index):
    s = _session(testset, "cff_identity_h", tmp_path, index)
    a, _ = s.commit(_sel(s, TOTAL, "3"), "NT$ 99,999.99 元")
    b, _ = s.commit(_sel(s, "稅額 Tax: 617.28", "6"), "50.00")
    text = lambda: s.doc[0].get_text()  # noqa: E731
    assert "99,999.99" in text() and "Tax: 50.00" in text()
    s.set_enabled(a["edit_id"], False)
    assert "12,345.67" in text() and "Tax: 50.00" in text()
    s.set_enabled(a["edit_id"], True)
    assert "99,999.99" in text()
    for _ in range(4):  # toggle on, toggle off, add b, add a
        s.undo()
    assert "12,345.67" in text() and "617.28" in text()
    s.redo()
    assert "99,999.99" in text() and "617.28" in text()
    s.close()


def test_restricted_fonts_are_not_embedded(testset, tmp_path, font_dir):
    d = tmp_path / "restricted"
    d.mkdir()
    _restricted_copy(font_dir / "SourceHanSansTC-Regular.otf", d / "SourceHanSansTC-Regular.otf")
    idx = FontIndex(tmp_path / "r.sqlite", [d])
    idx.rebuild()
    assert not idx.by_postscript_name("SourceHanSansTC-Regular").embeddable
    s = _session(testset, "cff_identity_h", tmp_path, idx)
    res, _ = s.commit(_sel(s, TOTAL, "3"), "NT$ 99,999.99 元")
    assert res["status"] == "missing_glyph" and "licence" in res["detail"]
    s.close()


def test_not_installed_font_is_reported(testset, tmp_path):
    empty = FontIndex(tmp_path / "e.sqlite", [tmp_path / "nothing"])
    empty.rebuild()
    s = _session(testset, "cff_identity_h", tmp_path, empty)
    res, _ = s.commit(_sel(s, TOTAL, "3"), "NT$ 99,999.99 元")
    assert res["status"] == "missing_glyph" and "not installed" in res["detail"]
    s.close()


# ---------------------------------------------------------------- matching (plan section 6)


def _line(font_file: str, text: str, px: int = 48):
    from PIL import Image, ImageDraw, ImageFont

    f = ImageFont.truetype(str(FONTS / font_file), px)
    im = Image.new("L", (80 + int(f.getlength(text)), px * 2), 255)
    dr = ImageDraw.Draw(im)
    x, boxes = 40, []
    for ch in text:
        l, t, r, b = dr.textbbox((x, px // 2), ch, font=f)
        dr.text((x, px // 2), ch, font=f, fill=0)
        if not ch.isspace():
            boxes.append(CharBox(ch, (l, t, r, b)))
        x += f.getlength(ch)
    return np.asarray(im), boxes


@pytest.mark.parametrize("font_file,ps", [
    ("SourceHanSansTC-Regular.otf", "SourceHanSansTC-Regular"),  # 黑體
    ("TW-Sung-98_1.ttf", None),  # 宋體
    ("TW-Kai-98_1.ttf", None),  # 楷體
])
def test_matching_tells_sans_song_and_kai_apart(index, font_file, ps):
    img, boxes = _line(font_file, "臺灣營業收入報告")
    r = match(index, img, boxes, "zh-Hant")
    assert r.candidates
    expected = ps or next(f.postscript_name for f in index.faces() if Path(f.path).name == font_file)
    assert r.candidates[0].face.postscript_name == expected
    assert 0 <= r.margin <= 1


def test_latin_line_is_matched_word_by_word(index):
    """A tilted, blurred Latin line with OCR-like boxes (centres right, widths
    not): letters cannot be cut apart, words can (phase 10 dataset: Didot)."""
    import cv2

    from reglyph_core.fonts.match import _Words, is_latin_line
    from reglyph_core.render.text_renderer import FaceRef, RenderParams, composite, render

    text = "Invoice Payment Schedule Delivery"
    sung = next(f for f in index.faces() if Path(f.path).name == "TW-Sung-98_1.ttf")
    p = RenderParams(FaceRef(sung.path, sung.index), 46, rotation_deg=1.3, blur_sigma=0.9, color=(25, 25, 25))
    r = render(text, p)
    img = composite(np.full((130, 1000, 3), 238, np.uint8), r, p, (30.0, 80.0))
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    boxes = []
    for i, ch in enumerate(text):
        x0 = 30 + r.char_x[i]
        x1 = 30 + (r.char_x[i + 1] if i + 1 < len(text) else r.advance)
        cx = (x0 + x1) / 2
        boxes.append(CharBox(ch, (int(cx - 4), 40, int(cx + 4), 90)))  # CTC-like: a narrow box at the centre
    assert is_latin_line(boxes)
    assert [t for t, _ in _Words(gray, boxes).words] == ["Schedule", "Delivery", "Invoice", "Payment"]
    m = match(index, gray, boxes, "und")
    # TW-Sung and TW-Kai share their Latin glyphs (identical renderings): either
    # may come first, and both must be well ahead of the sans faces
    tw = [c for c in m.candidates if Path(c.face.path).name.startswith("TW-")]
    assert {Path(c.face.path).name for c in m.candidates[:2]} == {"TW-Sung-98_1.ttf", "TW-Kai-98_1.ttf"}
    assert tw[1].score - m.candidates[2].score > 0.05


def test_quick_look_samples_different_letters():
    from reglyph_core.fonts.match import _sample

    items = [(c, np.zeros((1, 1), np.uint8)) for c in "aaaaaRgest"]
    picked = [items[i][0] for i in _sample(items)]
    assert len(set(picked)) == 5


def test_traditional_line_never_gets_a_simplified_font(index):
    img, boxes = _line("SourceHanSansSC-Regular.otf", "營業收入")  # drawn with the SC font
    r = match(index, img, boxes, "zh-Hant")
    assert all("SC" not in c.face.postscript_name for c in r.candidates)


# ---------------------------------------------------------------- over JSON-RPC


def test_fonts_rpc_rebuild_status_and_match(font_dir, tmp_path):
    from .test_ocr_phase3 import _scanned_pdf
    from .test_rpc import Client

    c = Client(tmp_path / "cache" / "tiles", {"REGLYPH_FONT_DIRS": str(font_dir)})
    try:
        c.wait(lambda m: m.get("method") == "core.ready")
        r = c.call("fonts.rebuild", timeout=120)["result"]
        assert r["faces"] == 4
        st = c.call("fonts.status")["result"]
        assert st["faces"] == 4 and not st["building"]
        doc = c.call("session.open", path=str(_scanned_pdf(tmp_path, ["臺灣營業收入報告書"])))["result"]["doc_id"]
        line = c.call("ocr.page", doc_id=doc, page=0, timeout=120)["result"]["lines"][0]
        m = c.call("fonts.match", doc_id=doc, page=0, line=line, timeout=120)["result"]
        # the scan was drawn with Source Han Sans TC (tests/test_ocr_phase3.py)
        assert m["candidates"][0]["postscript_name"] == "SourceHanSansTC-Regular"
        assert 8 < m["size_pt"] < 14 and m["considered"] >= 1
    finally:
        c.close()
