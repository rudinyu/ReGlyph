"""Phase 5: text renderer, inverse rendering, layout placement, level-4 re-ranking."""

from __future__ import annotations

import os
from pathlib import Path

import numpy as np
import pytest

from reglyph_core.render.inverse import fit, rerank
from reglyph_core.render.layout import place
from reglyph_core.render.text_renderer import FaceRef, RenderParams, composite, render

FONTS = Path(os.environ.get("REGLYPH_TEST_FONT_DIR", Path.home() / "Library" / "Fonts"))
SANS, KAI = FONTS / "SourceHanSansTC-Regular.otf", FONTS / "TW-Kai-98_1.ttf"
pytestmark = pytest.mark.skipif(not SANS.exists() or not KAI.exists(), reason="test fonts not installed")
TEXT = "合計金額 NT$ 12,345.67 元"


def face(p=SANS):
    return FaceRef(str(p))


# ---------------------------------------------------------------- renderer


def test_rendering_is_deterministic_and_scales():
    p = RenderParams(face(), 40)
    a, b = render(TEXT, p), render(TEXT, p)
    assert np.array_equal(a.coverage, b.coverage) and a.origin == b.origin
    big = render(TEXT, p.with_(size_px=80))
    assert abs(big.advance - 2 * a.advance) < 1.0
    assert abs(render(TEXT, p.with_(h_scale=0.8)).advance - 0.8 * a.advance) < 1.0
    tracked = render(TEXT, p.with_(tracking_px=3))
    assert abs(tracked.advance - (a.advance + 3 * len(TEXT))) < 1.0
    assert all(x0 < x1 for x0, x1 in zip(a.char_x, a.char_x[1:]))


def test_rotation_and_blur_keep_the_ink():
    p = RenderParams(face(), 40)
    ink = render(TEXT, p).coverage.sum()
    assert abs(render(TEXT, p.with_(rotation_deg=5)).coverage.sum() - ink) / ink < 0.03
    assert abs(render(TEXT, p.with_(blur_sigma=1.2)).coverage.sum() - ink) / ink < 0.03


# ---------------------------------------------------------------- inverse rendering


def _scene(truth: RenderParams, at=(30.3, 72.6), noise=4.0, seed=1):
    bg = np.full((110, 760, 3), (235, 240, 245), np.uint8)
    r = render(TEXT, truth)
    img = composite(bg, r, truth, at)
    img = np.clip(img + np.random.default_rng(seed).normal(0, noise, img.shape), 0, 255).astype(np.uint8)
    chars = [(ch, (at[0] + r.char_x[i], 10, at[0] + (r.char_x[i + 1] if i + 1 < len(TEXT) else r.advance), 100))
             for i, ch in enumerate(TEXT)]
    return img, chars


@pytest.mark.parametrize("truth", [
    RenderParams(face(), 40, color=(60, 40, 20)),
    RenderParams(face(), 46, h_scale=0.9, tracking_px=2.5, rotation_deg=1.2, blur_sigma=0.9, color=(30, 30, 140)),
])
def test_inverse_rendering_recovers_the_parameters(truth):
    img, chars = _scene(truth)
    r = fit(img, TEXT, chars, truth.face)
    p = r.params
    assert abs(p.size_px - truth.size_px) / truth.size_px < 0.03
    assert abs(p.h_scale - truth.h_scale) < 0.03
    assert abs(p.tracking_px - truth.tracking_px) < 1.0
    assert abs(p.rotation_deg - truth.rotation_deg) < 0.3
    assert abs(p.blur_sigma - truth.blur_sigma) < 0.5
    assert all(abs(a - b) <= 25 for a, b in zip(p.color, truth.color))
    assert abs(r.origin[0] - 30.3) < 1.0 and abs(r.origin[1] - 72.6) < 1.0
    assert r.residual < 0.15


def test_level4_rerank_prefers_the_true_font(tmp_path):
    from reglyph_core.fonts.index import FontIndex

    d = tmp_path / "fonts"
    d.mkdir()
    for f in (SANS, KAI):
        (d / f.name).symlink_to(f)
    idx = FontIndex(tmp_path / "f.sqlite", [d])
    idx.rebuild()
    img, chars = _scene(RenderParams(face(KAI), 42, color=(20, 20, 20)))
    cands = sorted(idx.faces(), key=lambda f: f.postscript_name != "SourceHanSansTC-Regular")  # wrong one first
    ranked = rerank(img, TEXT, chars, cands, idx)
    assert Path(next(f for f in idx.faces() if f.id == ranked[0].face_id).path).name == KAI.name
    assert ranked[0].appearance < ranked[1].appearance


def test_rerank_keeps_a_blurred_ming_face(tmp_path):
    """Blur takes a Ming (Sung) face's thin strokes below the ink threshold, so
    its ink mask looks like a sans face's; the grayscale comparison still sees
    them (phase 10 dataset: TW-Sung lines re-rendered in Source Han Sans)."""
    from reglyph_core.fonts.index import FontIndex

    sung = FONTS / "TW-Sung-98_1.ttf"
    if not sung.exists():
        pytest.skip("TW-Sung not installed")
    d = tmp_path / "fonts"
    d.mkdir()
    for f in (SANS, sung):
        (d / f.name).symlink_to(f)
    idx = FontIndex(tmp_path / "f.sqlite", [d])
    idx.rebuild()
    img, chars = _scene(RenderParams(face(sung), 44, blur_sigma=1.0, color=(110, 30, 20)))
    ranked = rerank(img, TEXT, chars, list(idx.faces()), idx)
    assert Path(next(f for f in idx.faces() if f.id == ranked[0].face_id).path).name == sung.name


def test_a_long_uneven_line_in_kai_is_not_taken_for_song(tmp_path):
    """Justified lines leave room between the characters, not quite evenly: no fit of the whole
    line meets them all, and beside their places thin strokes cost less than the right ones."""
    from reglyph_core.fonts.index import FontIndex

    sung, text = FONTS / "TW-Sung-98_1.ttf", "申請人應於期限內提出書面文件並檢附相關證明資料送交主管機關審核"
    if not sung.exists():
        pytest.skip("TW-Sung not installed")
    d = tmp_path / "fonts"
    d.mkdir()
    for f in (KAI, sung):
        (d / f.name).symlink_to(f)
    idx = FontIndex(tmp_path / "f.sqlite", [d])
    idx.rebuild()
    p, x, chars = RenderParams(face(KAI), 34, color=(25, 25, 25), blur_sigma=0.6), 20.0, []
    img = np.full((80, 1420, 3), 252, np.uint8)
    for i, c in enumerate(text):
        img = composite(img, render(c, p), p, (x, 54.0))
        chars.append((c, (x, 54 - 0.88 * 34, x + 34, 54 + 0.14 * 34)))
        x += 34 * (1.18 + (0.1 if i % 9 < 4 else 0.0))
    ranked = rerank(img, text, chars, list(idx.faces()), idx)
    assert Path(next(f for f in idx.faces() if f.id == ranked[0].face_id).path).name == KAI.name
    assert ranked[0].alike and not ranked[-1].alike


def test_rotation_ignores_centred_punctuation():
    """Taiwanese 、 and ： sit in the middle of their cells; their ink bottoms are
    not the baseline (a 0.6 degree tilt was measured on a level line)."""
    from reglyph_core.render.inverse import measure

    sung = FONTS / "TW-Sung-98_1.ttf"
    if not sung.exists():
        pytest.skip("TW-Sung not installed")
    text = "建物登記、戶役政、核發、建號：29.2%"
    p = RenderParams(face(sung), 44, color=(20, 20, 20))
    r = render(text, p)
    img = composite(np.full((110, 900, 3), 240, np.uint8), r, p, (20.0, 72.0))
    chars = [(ch, (20 + r.char_x[i], 10, 20 + (r.char_x[i + 1] if i + 1 < len(text) else r.advance), 100))
             for i, ch in enumerate(text)]
    m = measure(img, chars)
    assert abs(m.rotation_deg) < 0.15
    assert abs(m.ink_height - 44 * 0.8) < 44 * 0.2  # a Han character's height, not a mark's


# ---------------------------------------------------------------- layout


def test_layout_modes():
    p = RenderParams(face(), 40)
    left = place("12,345.67", "99,999,999.00", p, (100, 50), "align_left")
    right = place("12,345.67", "99,999,999.00", p, (100, 50), "align_right")
    old_w = render("12,345.67", p).advance
    assert left.origin == (100, 50) and abs(right.origin[0] + right.width - (100 + old_w)) < 0.5
    dec = place("12,345.67", "9.5", p, (100, 50), "align_decimal")
    old_dot = render("12,345.67", p).char_x[6]
    new_dot = render("9.5", p).char_x[1]
    assert abs(dec.origin[0] + new_dot - (100 + old_dot)) < 0.5
    fitb = place("12,345.67", "99,999,999.00", p, (100, 50), "fit_box")
    assert abs(fitb.width - old_w) < 1.0 and fitb.params.h_scale >= 0.85 - 1e-9
    tight = place("12,345.67", "99,999,999.00", p, (100, 50), "align_left", free_right=5)
    assert tight.overflow_px > 0


# ---------------------------------------------------------------- over JSON-RPC


def test_render_fit_rpc_reproduces_a_scanned_line(tmp_path):
    from .test_ocr_phase3 import _scanned_pdf
    from .test_rpc import Client

    d = tmp_path / "fonts"
    d.mkdir()
    for f in (SANS, KAI):
        (d / f.name).symlink_to(f)
    c = Client(tmp_path / "cache" / "tiles", {"REGLYPH_FONT_DIRS": str(d)})
    try:
        c.wait(lambda m: m.get("method") == "core.ready")
        c.call("fonts.rebuild", timeout=120)
        doc = c.call("session.open", path=str(_scanned_pdf(tmp_path, ["臺灣營業收入報告書"])))["result"]["doc_id"]
        line = c.call("ocr.page", doc_id=doc, page=0, timeout=120)["result"]["lines"][0]
        m = c.call("render.fit", doc_id=doc, page=0, line=line,
                   fonts=["TW-Kai-98_1", "SourceHanSansTC-Regular"], timeout=120)
        r = m["result"]
        assert r["font"] == "SourceHanSansTC-Regular"  # re-ranking corrects the order given
        assert r["quality"] in ("good", "fair") and Path(r["file"]).exists()
        assert 10 < r["size_pt"] < 12.5  # 46 px at 300 dpi = 11 pt
        assert r["color"].startswith("#0") or r["color"] == "#000000" or int(r["color"][1:3], 16) < 60
    finally:
        c.close()


def test_tilted_long_line_starts_from_the_right_size():
    """A 2-degree tilt over a long line must not inflate the measured size
    (phase 10 dataset: initial sizes were 30 % too large)."""
    import cv2

    from reglyph_core.render.inverse import _extent_per_em, _line_extent, measure

    text = TEXT + TEXT
    truth = RenderParams(face(), 44, color=(30, 30, 30))
    bg = np.full((160, 1500, 3), 240, np.uint8)
    r = render(text, truth)
    img = composite(bg, r, truth, (40.0, 100.0))
    m = cv2.getRotationMatrix2D((750, 80), 2.0, 1.0)
    img = cv2.warpAffine(img, m, (1500, 160), borderMode=cv2.BORDER_REPLICATE)
    chars = [(ch, (40 + r.char_x[i], 20, 40 + (r.char_x[i + 1] if i + 1 < len(text) else r.advance), 140))
             for i, ch in enumerate(text)]
    meas = measure(img, chars)
    size0 = _line_extent(meas.ink, meas.rotation_deg) / _extent_per_em(face(), text)
    assert abs(size0 - 44) / 44 < 0.06
    assert abs(_line_extent(meas.ink) / _extent_per_em(face(), text) - 44) / 44 > 0.15  # straight up and down: wrong


def test_two_characters_set_wide_apart_in_a_small_cell(tmp_path):
    """"金　額" in a form, with the cell's lines around it: the text stays on its own row and
    keeps the room between its characters."""
    import cv2

    p = RenderParams(face(), 14, tracking_px=16, color=(30, 30, 30))
    img = np.full((34, 62, 3), 255, np.uint8)
    r = render("金額", p)
    img = composite(img, r, p, (8.0, 22.0))
    img[2:4], img[30:32], img[:, 2:4], img[:, 58:60] = 0, 0, 0, 0
    chars = [(c, (8 + r.char_x[i], 9, 8 + r.char_x[i] + 14, 25)) for i, c in enumerate("金額")]
    got = fit(img, "金額", chars, face())
    assert got.params.size_px == pytest.approx(14, rel=0.1)
    assert got.params.tracking_px == pytest.approx(16, abs=2.5)
    assert got.origin[0] == pytest.approx(8, abs=1.5) and got.origin[1] == pytest.approx(22, abs=1.5)
    assert not cv2.absdiff(got.measured.ink[:, 58:60], np.zeros((34, 2), np.uint8)).any()


def test_dirt_above_a_line_does_not_make_its_letters_larger():
    p = RenderParams(face(), 30, color=(30, 30, 30))
    img = np.full((90, 420, 3), 250, np.uint8)
    r = render("Place of Delivery", p)
    img = composite(img, r, p, (20.0, 60.0))
    img[4:12, 60:75], img[80:86, 200:220] = 60, 60  # the rows beside it
    chars = [(c, (20 + r.char_x[i], 32, 20 + (r.char_x[i + 1] if i + 1 < len(r.char_x) else r.advance), 68))
             for i, c in enumerate("Place of Delivery")]
    got = fit(img, "Place of Delivery", chars, face())
    assert got.params.size_px == pytest.approx(30, rel=0.12)
    assert got.origin[1] == pytest.approx(60, abs=3)


def test_a_picture_with_only_a_rule_has_no_text():
    from reglyph_core.render.inverse import NoInk, measure

    img = np.full((40, 300, 3), 255, np.uint8)
    img[30:32] = 0
    with pytest.raises(NoInk):
        measure(img, [(c, (10 + 20 * i, 5, 30 + 20 * i, 28)) for i, c in enumerate("金額合計")])
