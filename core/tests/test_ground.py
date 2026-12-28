"""What lies under text in a picture (ADR 0024, step 1): "ok" only when the old text is gone and
the ground behind it looks as it did; security printing is left alone."""

from __future__ import annotations

from types import SimpleNamespace

import cv2
import numpy as np
import pytest

from reglyph_core.ocr.models import find_models
from reglyph_core.render import ground
from reglyph_core.render.raster_edit import LineGeometry, apply
from reglyph_core.render.text_renderer import RenderParams, composite, render
from reglyph_core.session.edit_session import EditSession

from .test_raster_phase6 import OLD, SANS, FaceRef, _paper, client, ocr_line, ok, write_png  # noqa: F401

pytestmark = pytest.mark.skipif(not SANS.exists(), reason="test fonts missing")
H, W = 300, 1500
AT = (90.3, 150.6)


def security_print(kind: str, scale: float = 1.0) -> np.ndarray:
    """Fine coloured lines, as on certificates and cheques."""
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
    if kind == "tint":
        s = 226 + 14 * np.sin((yy + 6 * np.sin(xx / 31)) * 2 * np.pi / (6 * scale))
        img = np.stack([s + 6, s, 0.5 * s + 110], -1)
    else:
        img = np.full((H, W, 3), 238, np.float32)
        x = np.arange(0, W + 4, 4)
        for k in range(-20, 60):
            for phase, colour in ((0, (190, 170, 110)), (np.pi, (130, 150, 205))):
                y = k * 8 * scale + 24 * np.sin(x / 47 + phase) + 11 * np.sin(x / 19 + k * 0.22)
                cv2.polylines(img, [np.stack([x, y], -1).astype(np.int32)], False, colour, 1, cv2.LINE_AA)
    return noisy(img)


def noisy(img: np.ndarray) -> np.ndarray:
    return np.clip(img + np.random.default_rng(3).normal(0, 2, img.shape), 0, 255).astype(np.uint8)


def wood() -> np.ndarray:
    """Streaks along the line: no plane, and nowhere the same twice."""
    rng = np.random.default_rng(1)
    g = cv2.GaussianBlur(rng.normal(0, 1, (H, W)).astype(np.float32), (0, 0), sigmaX=60, sigmaY=1.5)
    g = 200 + g / g.std() * 9
    return noisy(np.stack([g - 60, g - 20, g + 10], -1))


def line_on(bg: np.ndarray, shadow: bool = False, colour=(40, 35, 30)):
    p = RenderParams(FaceRef(str(SANS)), 46, color=colour)
    r = render(OLD, p)
    img = bg
    if shadow:
        soft = composite(np.full_like(bg, 255), r, p.with_(color=(0, 0, 0)), (AT[0] + 7, AT[1] + 8))
        soft = cv2.GaussianBlur(soft, (0, 0), 2).astype(np.float32) / 255
        img = (bg * (0.8 + 0.2 * soft)).astype(np.uint8)
    img = composite(img, r, p, AT)
    chars = []
    for i, ch in enumerate(OLD):
        a, b = r.char_x[i], r.char_x[i + 1] if i + 1 < len(OLD) else r.advance
        chars.append((ch, (AT[0] + a, AT[1] - 40, AT[0] + b, AT[1] + 8), 0.99))
    x0, x1, y0, y1 = AT[0], AT[0] + r.advance, AT[1] - 40, AT[1] + 8
    return img, LineGeometry(((x0, y0), (x1, y0), (x1, y1), (x0, y1)), tuple(chars)), p


def edit(img, geo, p, new: str, checked: bool):
    with ground.scope(checked):
        return apply(img, geo, OLD, new, p, AT, "align_left", span=True)


@pytest.mark.parametrize("scale", [0.8, 1.0, 1.5])
@pytest.mark.parametrize("kind", ["tint", "guilloche"])
def test_security_printing_is_told(kind, scale):
    bg = security_print(kind, scale)
    for img in (bg, np.repeat(cv2.cvtColor(bg, cv2.COLOR_BGR2GRAY)[..., None], 3, 2) if kind == "guilloche" else bg):
        shown, geo, _ = line_on(img)
        assert ground.patterned(shown, geo.quad)


def ruled() -> np.ndarray:
    bg = np.full((H, W, 3), 240, np.uint8)
    for y in range(10, H, 40):
        cv2.line(bg, (0, y), (W, y), (60, 60, 60), 2)
    for x in range(20, W, 130):
        cv2.line(bg, (x, 0), (x, H), (60, 60, 60), 2)
    return noisy(bg)


@pytest.mark.parametrize("paper", ["weave", "fibres", "blotches", "dark", "ruled", "wood"])
def test_paper_and_tables_are_not_taken_for_security_printing(paper):
    bg = ruled() if paper == "ruled" else wood() if paper == "wood" else _paper(paper)
    shown, geo, _ = line_on(bg)
    assert not ground.patterned(shown, geo.quad)


@pytest.mark.parametrize("ground_, ink", [((115, 64, 38), (40, 60, 210)), ((60, 60, 170), (60, 150, 60)),
                                          ((200, 120, 30), (40, 60, 210)), ((250, 250, 250), (60, 220, 250))])
def test_coloured_text_on_a_coloured_band_is_not_a_pattern(ground_, ink):
    """A logo: red on dark blue is about as light as its ground."""
    shown, geo, _ = line_on(noisy(np.full((H, W, 3), ground_, np.float32)), colour=ink)
    assert not ground.patterned(shown, geo.quad)
    assert not ground.patterned(shown[80:200, 60:760], [(x - 60, y - 80) for x, y in geo.quad])


@pytest.mark.parametrize("text", ["圖畫書籍體驗護照關於醫療器材製造廠商備註", "Total amount service quantity 12,345.67 price each"])
@pytest.mark.parametrize("ground_, ink", [((115, 64, 38), (40, 60, 210)), ((200, 120, 30), (40, 60, 210)),
                                          ((250, 250, 250), (170, 170, 170)), ((250, 250, 250), (60, 170, 250))])
@pytest.mark.parametrize("size", [20, 29, 33])
def test_pale_or_coloured_lines_beside_the_text_are_not_a_pattern(size, ground_, ink, text):
    dark = np.mean(ground_) < 150
    shown, geo, _ = line_on(noisy(np.full((H, W, 3), ground_, np.float32)), colour=(250,) * 3 if dark else (30,) * 3)
    p = RenderParams(FaceRef(str(SANS)), size, color=ink)
    for y in (150 - size * 0.4 - 34, 150 + size * 1.4, 150 + size * 2.8, 150 + size * 4.2):
        shown = composite(shown, render(text, p), p, (90, y))
    assert not ground.patterned(shown, geo.quad)


def fake_apply(raster: dict, img: np.ndarray, geo, new: str):
    """``EditSession._raster_apply`` with a stand-in for the edit itself."""
    called = []
    me = SimpleNamespace(_raster_edit=lambda *a, **k: called.append(ground.checked()) or ("edited", None))
    raster = {"quad": [list(v) for v in geo.quad], **raster}
    return EditSession._raster_apply(me, SimpleNamespace(pixels=img), raster, OLD, new, "align_left", False), called


def test_an_edit_over_security_printing_is_refused_but_an_old_one_replays():
    img, geo, _ = line_on(security_print("guilloche"))
    (o, out), called = fake_apply({"ground": 1}, img, geo, "9")
    assert o.status == "security_pattern" and out is None and not called
    (o, _), called = fake_apply({}, img, geo, "9")  # recorded before this was looked at
    assert o == "edited" and called == [False]
    assert not ground.checked()
    img, geo, _ = line_on(_paper("weave"))
    (o, _), called = fake_apply({"ground": 1}, img, geo, "9")
    assert o == "edited" and called == [True]


def test_a_shadow_that_would_stay_is_refused():
    img, geo, p = line_on(noisy(np.full((H, W, 3), 225, np.float32)), shadow=True)
    before, left = edit(img, geo, p, "", False)
    o, out = edit(img, geo, p, "", True)
    assert before.status == "ok" and left is not None
    assert o.status == "complex_background" and out is None


def test_a_flat_patch_that_would_show_is_refused():
    img, geo, p = line_on(wood())
    before, patched = edit(img, geo, p, "", False)
    o, out = edit(img, geo, p, "", True)
    assert before.status == "ok" and patched is not None
    assert o.status == "complex_background" and out is None


def photo() -> np.ndarray:
    """A ground of strong blotches nothing continues: neither a plane, a clone nor PatchMatch."""
    rng = np.random.default_rng(4)
    big = cv2.resize(rng.uniform(120, 250, (6, 16, 3)).astype(np.float32), (W, H), interpolation=cv2.INTER_CUBIC)
    return noisy(np.clip(big, 0, 255))


@pytest.mark.parametrize("bg,shadow", [("shadow", True), ("wood", False), ("photo", False)])
def test_a_refused_ground_is_edited_when_the_user_wants_it_anyway(bg, shadow):
    """"Edit anyway" (ADR 0026): the old text goes, however the ground then looks."""
    plain = {"shadow": lambda: noisy(np.full((H, W, 3), 225, np.float32)), "wood": wood, "photo": photo}[bg]()
    img, geo, p = line_on(plain, shadow=shadow)
    o, _ = edit(img, geo, p, "", True)
    assert o.status == "complex_background"
    with ground.scope(True, forced=True):
        o, out = apply(img, geo, OLD, "", p, AT, "align_left", span=True)
    assert o.status == "ok" and out is not None
    assert not ground.forced()  # for that edit only
    left = np.abs(out.astype(int) - plain.astype(int)).max(axis=2)
    there = np.abs(img.astype(int) - plain.astype(int)).max(axis=2)
    assert (left > 60).sum() < 0.12 * (there > 60).sum()


@pytest.mark.parametrize("paper", ["plain", "weave", "fibres", "ruled"])
def test_ordinary_paper_comes_out_as_before(paper):
    bg = {"plain": lambda: noisy(np.full((H, W, 3), 236, np.float32)), "ruled": ruled}.get(paper, lambda: _paper(paper))()
    img, geo, p = line_on(bg)
    for new in (OLD.replace("12,345.67", "76,543.21"), OLD.replace("5", ""), ""):
        a, b = edit(img, geo, p, new, False), edit(img, geo, p, new, True)
        if paper == "fibres" and not new:  # was left with a flat patch as wide as the line
            assert b[0].status == "complex_background"
            continue
        assert a[0].status == b[0].status
        assert a[1] is None and b[1] is None or np.array_equal(a[1], b[1])


def test_the_scope_ends_with_the_edit():
    with ground.scope(True):
        with ground.scope(zoom=3):
            assert ground.checked()
        with ground.scope(False):
            assert not ground.checked()
        assert ground.checked()
    assert not ground.checked()


@pytest.mark.skipif(find_models() is None, reason="models missing")
def test_security_printing_end_to_end(client, tmp_path):  # noqa: F811
    img, _, _ = line_on(security_print("tint"), colour=(20, 18, 16))
    doc = ok(client.call("session.open", path=str(write_png(tmp_path / "bond.png", img))))["doc_id"]
    line = ocr_line(client, doc)
    new = line["text"].replace("3", "8")
    for call in ("raster.preview", "raster.commit"):
        r = ok(client.call(call, doc_id=doc, page=0, line=line, text=new, fonts=["SourceHanSansTC-Regular"], timeout=180))
        assert r["status"] == "security_pattern", r
