"""Phase 6: editing text in images and scanned PDFs (plan section 12 MVP)."""

from __future__ import annotations

import hashlib
import os
from pathlib import Path

import cv2
import numpy as np
import pymupdf
import pytest

from reglyph_core.ocr.models import find_models
from reglyph_core.render.text_renderer import FaceRef, RenderParams, composite, render

from .test_rpc import Client

FONTS = Path(os.environ.get("REGLYPH_TEST_FONT_DIR", Path.home() / "Library" / "Fonts"))
SANS = FONTS / "SourceHanSansTC-Regular.otf"
pytestmark = pytest.mark.skipif(find_models() is None or not SANS.exists(), reason="models or test fonts missing")
OLD = "合計金額 NT$ 12,345.67 元"


def scene(texture: float = 0.0, neighbour: str | None = None, seed: int = 0, blob: float = 3,
          text: str = OLD) -> np.ndarray:
    """A 300-dpi 'scan': light gradient, grain, a table rule under the line;
    ``texture``: spread of blotches of about ``blob`` px."""
    H, W = 260, 1500
    yy, xx = np.mgrid[0:H, 0:W]
    bg = np.stack([228 + xx * 0.012, 234 + yy * 0.03, 240 - xx * 0.008], -1)
    rng = np.random.default_rng(seed)
    img = bg + rng.normal(0, 3, bg.shape)
    if texture:
        blobs = cv2.GaussianBlur(rng.normal(0, 1, (H, W)).astype(np.float32), (0, 0), blob)
        img += (blobs / blobs.std() * texture)[..., None]
    img = np.clip(img, 0, 255).astype(np.uint8)
    cv2.line(img, (60, 168), (1440, 168), (70, 70, 70), 2)
    p = RenderParams(FaceRef(str(SANS)), 46, color=(40, 35, 30))
    img = composite(img, render(text, p), p, (90.3, 150.6))
    if neighbour:
        img = composite(img, render(neighbour, p), p, (760.0, 150.6))
    return img


def write_png(path: Path, img: np.ndarray) -> Path:
    pix = pymupdf.Pixmap(pymupdf.csRGB, img.shape[1], img.shape[0], cv2.cvtColor(img, cv2.COLOR_BGR2RGB).tobytes(), False)
    pix.set_dpi(300, 300)
    pix.save(str(path))
    return path


def as_scanned_pdf(png: Path, out: Path) -> Path:
    img = cv2.imread(str(png))
    doc = pymupdf.open()
    page = doc.new_page(width=img.shape[1] * 72 / 300, height=img.shape[0] * 72 / 300)
    page.insert_image(page.rect, filename=str(png))
    doc.save(str(out))
    return out


def sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


@pytest.fixture
def client(tmp_path):
    d = tmp_path / "fonts"
    d.mkdir()
    (d / SANS.name).symlink_to(SANS)
    c = Client(tmp_path / "cache" / "tiles", {"REGLYPH_FONT_DIRS": str(d)})
    c.wait(lambda m: m.get("method") == "core.ready")
    c.call("fonts.rebuild", timeout=120)
    yield c
    c.close()


def ok(m):
    assert "result" in m, m
    return m["result"]


def ocr_line(c, doc):
    lines = ok(c.call("ocr.page", doc_id=doc, page=0, timeout=180))["lines"]
    return max(lines, key=lambda ln: len(ln["text"]))


def norm(t: str) -> str:
    return t.replace(" ", "")


@pytest.mark.parametrize("kind", ["png", "pdf"])
def test_edit_image_text_end_to_end(client, tmp_path, kind):
    png = write_png(tmp_path / "scan.png", scene())
    src = png if kind == "png" else as_scanned_pdf(png, tmp_path / "scan.pdf")
    before = sha(src)
    info = ok(client.call("session.open", path=str(src)))
    doc = info["doc_id"]
    assert info["kind"] == ("image" if kind == "png" else "pdf")
    line = ocr_line(client, doc)
    assert "12" in line["text"]
    new = OLD.replace("12,345.67", "99,999.00")
    pv = ok(client.call("raster.preview", doc_id=doc, page=0, line=line, text=new,
                        fonts=["SourceHanSansTC-Regular"], timeout=180))
    assert pv["status"] == "ok" and Path(pv["file"]).exists()
    res = ok(client.call("raster.commit", doc_id=doc, page=0, line=line, text=new,
                         fonts=["SourceHanSansTC-Regular"], timeout=180))
    assert res["status"] == "ok" and res["changes"]["page_revs"] == {"0": 1}
    assert res["changes"]["history"]["edits"][0]["new_text"] == new
    # the page now reads the new text (OCR of the edited page)
    after = ocr_line(client, doc)
    assert "99,999.00" in after["text"].replace(" ", "") or "99999.00" in norm(after["text"])
    # export, and the original never changes
    outs = [tmp_path / f"out.{e}" for e in (("png", "jpg", "pdf") if kind == "png" else ("pdf",))]
    for o in outs:
        rep = ok(client.call("session.save_as", doc_id=doc, path=str(o), timeout=120))
        assert rep["edits"] == 1 and o.exists() and o.stat().st_size > 1000
    assert sha(src) == before
    # undo restores the original pixels (for PDFs: the original image object, byte for byte)
    ok(client.call("edit.undo", doc_id=doc, timeout=120))
    back = ocr_line(client, doc)
    assert "12" in back["text"] and "99,999" not in back["text"]


def _apply_scene(rotation: float, new_text: str, span: bool = True):
    """A line drawn with known parameters, edited by raster_edit.apply directly,
    and the ideal result (the new text drawn with the same parameters)."""
    from reglyph_core.render.raster_edit import LineGeometry, apply

    p = RenderParams(FaceRef(str(SANS)), 46, rotation_deg=rotation, color=(40, 35, 30))
    origin = (90.3, 150.6)
    bg = np.full((260, 1500, 3), (232, 236, 240), np.uint8)
    r = render(OLD, p)
    img = composite(bg, r, p, origin)
    ideal = composite(bg, render(new_text, p), p, origin)
    a = np.radians(rotation)

    def pen(d):
        return origin[0] + d * np.cos(a), origin[1] - d * np.sin(a)

    chars = []
    for i, ch in enumerate(OLD):
        d0, d1 = r.char_x[i], (r.char_x[i + 1] if i + 1 < len(OLD) else r.advance)
        (xa, ya), (xb, yb) = pen(d0), pen(d1)
        chars.append((ch, (min(xa, xb), min(ya, yb) - 40, max(xa, xb), max(ya, yb) + 8), 0.99))
    (lx, ly), (rx, ry) = pen(0), pen(r.advance)
    quad = ((lx, ly - 40), (rx, ry - 40), (rx, ry + 8), (lx, ly + 8))
    o, out = apply(img, LineGeometry(quad, tuple(chars)), OLD, new_text, p, origin, "align_left", span=span)
    assert o.status == "ok"
    return img, out, ideal, r, pen


def test_digit_face_aspect_uses_reliable_source_figures():
    from reglyph_core.render.raster_edit import digit_aspect_error

    text = "2269"
    p = RenderParams(FaceRef(str(SANS)), 46, color=(0, 0, 0))
    origin = (40.0, 90.0)
    bg = np.full((150, 360, 3), 255, np.uint8)
    fitted = render(text, p)
    image = composite(bg, fitted, p, origin)
    chars = []
    for i, ch in enumerate(text):
        left = fitted.char_x[i]
        right = fitted.char_x[i + 1] if i + 1 < len(text) else fitted.advance
        chars.append((ch, (origin[0] + left, 35.0, origin[0] + right, 105.0)))

    source_error, source_count = digit_aspect_error(image, text, chars, p)
    narrow_error, narrow_count = digit_aspect_error(image, text, chars, p.with_(h_scale=0.55))

    assert source_count == narrow_count >= 3
    assert source_error < 0.2
    assert narrow_error > source_error + 0.3


@pytest.mark.parametrize("rotation", [0.0, 1.5])
def test_only_the_changed_characters_are_redrawn(rotation):
    """Changing the number keeps every other pixel of the line (the scan itself),
    and the new digits sit on the tilted baseline where the ideal ones are."""
    new = OLD.replace("12,345.67", "76,543.21")
    img, out, ideal, r, pen = _apply_scene(rotation, new)
    i0, i1 = OLD.index("1"), OLD.index("7") + 1
    xa = pen(r.char_x[i0])[0] - 2
    xb = pen(r.char_x[i1])[0] + 2
    left, right = (slice(None), slice(0, int(xa))), (slice(None), slice(int(np.ceil(xb)), None))
    assert np.array_equal(out[left], img[left]) and np.array_equal(out[right], img[right])
    mid = (slice(None), slice(int(xa), int(np.ceil(xb))))
    g = [cv2.cvtColor(x[mid], cv2.COLOR_BGR2GRAY).astype(np.float32) for x in (out, ideal, img)]
    err = np.abs(g[0] - g[1]).mean()
    assert err < 0.25 * np.abs(g[2] - g[1]).mean()  # far closer to the ideal than the old number is

    def centroid_y(x):
        ink = x < 140
        return np.nonzero(ink)[0].mean()

    assert abs(centroid_y(g[0]) - centroid_y(g[1])) < 1.0


def test_a_poor_fit_does_not_fade_a_redrawn_line():
    """A fit with a substitute font can come out lighter and blurrier than the
    print (it makes up for the shapes). The line redrawn whole is still inked
    like the line itself, not like that fit."""
    from reglyph_core.render.raster_edit import LineGeometry, apply

    p = RenderParams(FaceRef(str(SANS)), 46, color=(40, 35, 30))
    origin = (90.3, 150.6)
    bg = np.full((260, 1500, 3), (232, 236, 240), np.uint8)
    r = render(OLD, p)
    img = composite(bg, r, p, origin)
    chars = []
    for i, ch in enumerate(OLD):
        d1 = r.char_x[i + 1] if i + 1 < len(OLD) else r.advance
        chars.append((ch, (origin[0] + r.char_x[i], origin[1] - 40, origin[0] + d1, origin[1] + 8), 0.99))
    quad = ((origin[0], origin[1] - 40), (origin[0] + r.advance, origin[1] - 40),
            (origin[0] + r.advance, origin[1] + 8), (origin[0], origin[1] + 8))
    poor = p.with_(color=(120, 118, 116), blur_sigma=2.5)
    new = OLD.replace("12,345.67", "76,543.21")
    o, out = apply(img, LineGeometry(quad, tuple(chars)), OLD, new, poor, origin, "align_left")
    assert o.status == "ok"

    def core(x):
        g = cv2.cvtColor(x, cv2.COLOR_BGR2GRAY).astype(np.float32)
        ink = g[g < 180]
        return float(np.median(ink[ink <= np.percentile(ink, 30)])), int((g < 140).sum())

    (was, was_n), (now, now_n) = core(img), core(out)
    assert now < was + 20  # as dark as the print, not the fit's grey
    assert now_n > 0.7 * was_n  # nor thinned to make up for the fit's blur


def test_saved_png_has_the_edit_and_keeps_resolution(client, tmp_path):
    png = write_png(tmp_path / "scan.png", scene())
    doc = ok(client.call("session.open", path=str(png)))["doc_id"]
    line = ocr_line(client, doc)
    new = OLD.replace("12,345.67", "45,678.90")
    ok(client.call("raster.commit", doc_id=doc, page=0, line=line, text=new, fonts=["SourceHanSansTC-Regular"],
                   timeout=180))
    out = tmp_path / "edited.png"
    ok(client.call("session.save_as", doc_id=doc, path=str(out)))
    d = pymupdf.open(str(out))
    assert d[0].rect == pymupdf.open(str(png))[0].rect  # same dpi -> same page size
    edited = cv2.imread(str(out))
    orig = cv2.imread(str(png))
    diff = cv2.absdiff(edited, orig).max(axis=2) > 25
    ys, xs = np.nonzero(diff)
    # only the line changed: everything outside the line band is identical
    assert ys.min() > 100 and ys.max() < 175 and not diff[:100].any() and not diff[180:].any()
    # the table rule under the line survives
    assert (cv2.cvtColor(edited, cv2.COLOR_BGR2GRAY)[167:170, 300:1400] < 120).mean() > 0.9


def test_blotchy_background_is_repaired(client, tmp_path):
    """Irregular blotches (no single clean patch fits): content-aware fill."""
    png = write_png(tmp_path / "tex.png", scene(texture=30))
    doc = ok(client.call("session.open", path=str(png)))["doc_id"]
    line = ocr_line(client, doc)
    pv = ok(client.call("raster.preview", doc_id=doc, page=0, line=line, text=OLD.replace("12", "99"),
                        fonts=["SourceHanSansTC-Regular"], timeout=180))
    assert pv["status"] == "ok" and pv["file"]


def test_dark_blotches_are_refused(client, tmp_path):
    """Background blotches as dark as the text cannot be told apart from it."""
    png = write_png(tmp_path / "tex.png", scene(texture=75, blob=12))
    doc = ok(client.call("session.open", path=str(png)))["doc_id"]
    line = ocr_line(client, doc)
    assert line["text"].replace(" ", "") == OLD.replace(" ", "")
    pv = ok(client.call("raster.preview", doc_id=doc, page=0, line=line, text=OLD.replace("12", "99"),
                        fonts=["SourceHanSansTC-Regular"], timeout=180))
    assert pv["status"] == "complex_background" and pv["file"] is None


def test_lighter_blotches_beside_the_text_are_edited(client, tmp_path):
    """Blotches that stay apart from the strokes are background. They used to be
    refused for the wrong reason: the fit counted those above and below the line
    as its ink, fitted the line far too large, and the oversized area to erase
    could not be filled. The digits are now redrawn close to the ideal result."""
    new = OLD.replace("12", "99")
    src, ideal = scene(texture=45, blob=12), scene(texture=45, blob=12, text=new)
    png = write_png(tmp_path / "tex.png", src)
    doc = ok(client.call("session.open", path=str(png)))["doc_id"]
    line = ocr_line(client, doc)
    res = ok(client.call("raster.commit", doc_id=doc, page=0, line=line, text=new,
                         fonts=["SourceHanSansTC-Regular"], timeout=180))
    assert res["status"] == "ok"
    out = tmp_path / "out.png"
    ok(client.call("session.save_as", doc_id=doc, path=str(out)))
    edited = cv2.imread(str(out))
    box = (slice(95, 150), slice(370, 445))  # the two changed digits

    def g(a):
        return cv2.cvtColor(a, cv2.COLOR_BGR2GRAY).astype(np.float32)[box]

    assert np.abs(g(edited) - g(ideal)).mean() < 0.4 * np.abs(g(src) - g(ideal)).mean()


def test_overflow_into_the_next_column_is_reported(client, tmp_path):
    png = write_png(tmp_path / "cols.png", scene(neighbour="備註"))
    doc = ok(client.call("session.open", path=str(png)))["doc_id"]
    lines = ok(client.call("ocr.page", doc_id=doc, page=0, timeout=180))["lines"]
    line = next(ln for ln in lines if "12" in ln["text"])
    long = OLD.replace("12,345.67", "12,345,678,901.23")
    pv = ok(client.call("raster.preview", doc_id=doc, page=0, line=line, text=long,
                        fonts=["SourceHanSansTC-Regular"], timeout=180))
    assert pv["status"] == "overflow" and pv["overflow_px"] > 0


def test_raster_edits_round_trip_through_a_project(client, tmp_path):
    png = write_png(tmp_path / "scan.png", scene())
    doc = ok(client.call("session.open", path=str(png)))["doc_id"]
    line = ocr_line(client, doc)
    new = OLD.replace("12,345.67", "99,999.00")
    ok(client.call("raster.commit", doc_id=doc, page=0, line=line, text=new, fonts=["SourceHanSansTC-Regular"],
                   timeout=180))
    proj = ok(client.call("project.save", doc_id=doc, path=str(tmp_path / "p.reglyph")))["path"]
    ok(client.call("edit.undo", doc_id=doc))
    opened = ok(client.call("project.open", path=proj, timeout=180))
    assert [e["new_text"] for e in opened["changes"]["history"]["edits"]] == [new]


def test_font_match_on_a_ruled_scan_finds_the_font(tmp_path):
    """OCR boxes on a scan with a table rule under the line: the rule must not
    hide the gaps between characters, and digits must not be cut across."""
    from reglyph_core.fonts.index import FontIndex
    from reglyph_core.fonts.match import CharBox, _snap_to_gaps, _binarize, match
    from reglyph_core.ocr.pipeline import OcrPipeline

    img = scene()
    line = OcrPipeline(find_models()).run(img)[0]
    assert line.text == OLD
    chars = [CharBox(c.char, (min(p[0] for p in c.quad), min(p[1] for p in c.quad),
                              max(p[0] for p in c.quad), max(p[1] for p in c.quad))) for c in line.chars]
    gray = cv2.GaussianBlur(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY), (3, 3), 0)
    boxes = dict(zip((c.char for c in chars), _snap_to_gaps(_binarize(gray), chars)))
    dot = boxes["."]
    assert dot[2] - dot[0] < 12  # the period alone, not half a digit

    d = tmp_path / "fonts"
    d.mkdir()
    for f in (SANS, FONTS / "TW-Sung-98_1.ttf"):
        (d / f.name).symlink_to(f)
    idx = FontIndex(tmp_path / "f.sqlite", [d])
    idx.rebuild()
    r = match(idx, gray, chars, "zh-Hant", snap_boxes=True)
    assert r.candidates[0].face.postscript_name == "SourceHanSansTC-Regular"
    assert r.candidates[0].score - r.candidates[1].score > 0.1
    assert abs(r.px_per_em - 46) / 46 < 0.05


def _paper(kind: str, H: int = 300, W: int = 1500) -> np.ndarray:
    rng = np.random.default_rng(0)
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
    base = np.full((H, W), 225.0, np.float32)
    if kind == "dark":
        b = cv2.GaussianBlur(rng.normal(0, 1, (H, W)).astype(np.float32), (0, 0), 12)
        base += b / b.std() * 40 - 20
    elif kind == "weave":
        base += 12 * np.sin(xx * 2 * np.pi / 7) * np.sin(yy * 2 * np.pi / 7) + 8 * np.sin((xx + yy) * 2 * np.pi / 23)
    else:
        b = cv2.GaussianBlur(rng.normal(0, 1, (H, W)).astype(np.float32), (0, 0), 2 if kind == "fibres" else 3)
        base += b / b.std() * (16 if kind == "fibres" else 30)
    base += rng.normal(0, 3, (H, W))
    return np.clip(np.stack([base, base + 4, base - 6], -1), 0, 255).astype(np.uint8)


@pytest.mark.parametrize("kind,ok_", [("weave", True), ("fibres", True), ("blotches", True), ("dark", False)])
def test_textured_paper_is_repaired(kind, ok_):
    """Woven or fibrous paper: the pattern continues behind the new digits,
    close to the paper that was really there. Blotches no single patch fits:
    content-aware fill, so the texture goes on with the same strength and no
    trace of the old digits. Blotches as dark as the ink: refused."""
    from reglyph_core.render.raster_edit import LineGeometry, apply

    p = RenderParams(FaceRef(str(SANS)), 46, color=(40, 35, 30))
    origin = (90.3, 150.6)
    bg = _paper(kind)
    r = render(OLD, p)
    img = composite(bg, r, p, origin)
    new = OLD.replace("12,345.67", "76,543.21")
    ideal = composite(bg, render(new, p), p, origin)
    chars = []
    for i, ch in enumerate(OLD):
        d0, d1 = r.char_x[i], (r.char_x[i + 1] if i + 1 < len(OLD) else r.advance)
        chars.append((ch, (origin[0] + d0, origin[1] - 40, origin[0] + d1, origin[1] + 8), 0.99))
    quad = ((origin[0], origin[1] - 40), (origin[0] + r.advance, origin[1] - 40),
            (origin[0] + r.advance, origin[1] + 8), (origin[0], origin[1] + 8))
    o, out = apply(img, LineGeometry(quad, tuple(chars)), OLD, new, p, origin, "align_left", span=True)
    if not ok_:
        assert o.status == "complex_background" and out is None
        return
    assert o.status == "ok"
    i0, i1 = OLD.index("1"), OLD.index("7") + 1
    xa, xb = int(origin[0] + r.char_x[i0]) - 4, int(origin[0] + r.char_x[i1]) + 4
    assert np.array_equal(out[:, :xa - 12], img[:, :xa - 12])  # left of the number: untouched
    if kind == "blotches":
        # the true blotches behind the old digits cannot be known: where the
        # old digits were and no new ink is, the repaired background must
        # have the real paper's brightness and contrast
        old_ink = cv2.dilate((cv2.absdiff(img, bg).max(axis=2) > 20).astype(np.uint8), np.ones((5, 5), np.uint8)) > 0
        new_ink = cv2.dilate((cv2.absdiff(ideal, bg).max(axis=2) > 20).astype(np.uint8), np.ones((9, 9), np.uint8)) > 0
        g = cv2.cvtColor(out, cv2.COLOR_BGR2GRAY).astype(np.float32)
        pg = cv2.cvtColor(bg, cv2.COLOR_BGR2GRAY).astype(np.float32)
        band = np.zeros_like(old_ink)
        band[100:170, xa:xb] = True
        rep = band & old_ink & ~new_ink
        assert rep.sum() > 150
        # within the paper's own blotch contrast (its darkest blotches are
        # read as ink and not copied, so the fill runs a little light)
        assert abs(g[rep].mean() - pg[rep].mean()) < 0.5 * pg[band].std()
        assert 0.7 < g[rep].std() / pg[rep].std() < 1.3  # the texture goes on, not a flat patch
        return
    g = [cv2.GaussianBlur(cv2.cvtColor(x, cv2.COLOR_BGR2GRAY), (0, 0), 1)[100:170, xa:xb].astype(np.float32)
         for x in (out, ideal, img)]
    assert np.abs(g[0] - g[1]).mean() < 0.4 * np.abs(g[2] - g[1]).mean()


@pytest.mark.parametrize("over_number", [True, False])
def test_text_under_a_seal_is_not_changed(over_number):
    """A red seal over the characters to change: refused (it would mean
    repainting the seal). A seal elsewhere on the line does not matter."""
    from reglyph_core.render.raster_edit import LineGeometry, apply

    p = RenderParams(FaceRef(str(SANS)), 46, color=(40, 35, 30))
    origin = (90.3, 150.6)
    r = render(OLD, p)
    img = composite(np.full((300, 1500, 3), (232, 236, 240), np.uint8), r, p, origin)
    cx = origin[0] + (r.char_x[OLD.index("3")] if over_number else r.char_x[1])
    seal = img.copy()
    cv2.circle(seal, (int(cx), 135), 60, (40, 40, 210), 6)
    cv2.putText(seal, "OK", (int(cx) - 30, 150), cv2.FONT_HERSHEY_SIMPLEX, 1.2, (40, 40, 210), 4)
    img = cv2.addWeighted(img, 0.35, seal, 0.65, 0)
    chars = []
    for i, ch in enumerate(OLD):
        d0, d1 = r.char_x[i], (r.char_x[i + 1] if i + 1 < len(OLD) else r.advance)
        chars.append((ch, (origin[0] + d0, origin[1] - 40, origin[0] + d1, origin[1] + 8), 0.99))
    quad = ((origin[0], origin[1] - 40), (origin[0] + r.advance, origin[1] - 40),
            (origin[0] + r.advance, origin[1] + 8), (origin[0], origin[1] + 8))
    o, out = apply(img, LineGeometry(quad, tuple(chars)), OLD, OLD.replace("12,345.67", "76,543.21"), p, origin,
                   "align_left", span=True)
    assert o.status == ("stamp" if over_number else "ok")
    assert (out is None) == over_number
    # the check is a guess: the user may judge there is no seal and edit anyway
    o, out = apply(img, LineGeometry(quad, tuple(chars)), OLD, OLD.replace("12,345.67", "76,543.21"), p, origin,
                   "align_left", span=True, ignore_stamp=True)
    assert o.status == "ok" and out is not None


def _red_text(frame):
    img = np.full((460, 600, 3), 255, np.uint8)
    cv2.putText(img, "TOTAL 1,234.00", (110, 240), 0, 1.4, (30, 30, 200), 3)
    red = (30, 30, 200)
    if frame == "turned":
        box = cv2.boxPoints(((285, 228), (420, 150), -12))
        cv2.polylines(img, [box.astype(np.int32)], True, red, 5)
    elif frame == "round":
        cv2.circle(img, (285, 228), 215, red, 5)
    elif frame == "oval":
        cv2.ellipse(img, (285, 228), (250, 110), 0, 0, 360, red, 5)
    elif frame == "square":
        cv2.rectangle(img, (75, 30), (500, 430), red, 5)
    elif frame == "level":
        cv2.rectangle(img, (80, 170), (480, 290), red, 5)
    elif frame == "underline":
        cv2.line(img, (80, 270), (480, 270), red, 4)
    return img, np.array([[108, 205], [450, 205], [450, 252], [108, 252]], np.float32)


@pytest.mark.parametrize("frame, sealed", [("turned", True), ("round", True), ("oval", True), ("square", True),
                                           ("level", False), ("underline", False), ("none", False)])
def test_only_stamp_shaped_frames_make_red_text_a_seal(frame, sealed):
    from reglyph_core.ocr.seals import seal_content

    img, quad = _red_text(frame)
    assert seal_content(img, (200, 228), quad) is sealed


def test_a_seals_own_text_is_known_and_not_edited():
    from reglyph_core.ocr.seals import seal_content
    from reglyph_core.render.raster_edit import LineGeometry, apply

    img, quad = _red_text("turned")
    assert not seal_content(img, (560, 440), None)  # bare paper
    box = cv2.boxPoints(((285, 228), (420, 150), -12))
    corner = box[np.argmin(box.sum(axis=1))]
    on_frame = (int(round(corner[0])), int(round(corner[1])))
    assert seal_content(img, on_frame)  # a click on the frame, nothing read there
    crossed = img.copy()
    cv2.rectangle(crossed, (on_frame[0] - 4, on_frame[1] - 7), (on_frame[0] + 4, on_frame[1] + 7), (20, 20, 20), -1)
    assert not seal_content(crossed, on_frame)  # black print the frame runs across
    black = img.copy()
    cv2.putText(black, "TOTAL 1,234.00", (110, 240), 0, 1.4, (0, 0, 0), 4)
    assert not seal_content(black, (200, 228), quad)  # black print inside a frame
    geo = LineGeometry(tuple(map(tuple, quad.tolist())), tuple(
        (c, (110 + 24 * i, 207, 132 + 24 * i, 250), 1.0) for i, c in enumerate("TOTAL 1,234.00")))
    p = RenderParams(FaceRef(str(SANS)), 40, color=(30, 30, 200))
    for ignore in (False, True):
        o, pix = apply(img, geo, "TOTAL 1,234.00", "TOTAL 1,239.00", p, (110, 240), "align_left", ignore_stamp=ignore)
        assert o.status == "seal_text" and pix is None


def test_a_scanned_page_after_a_native_first_page_can_be_edited(client, tmp_path):
    """Whether a PDF is a scan used to be judged from its first page alone, so a scan
    behind a native cover page could be read but never edited."""
    png = write_png(tmp_path / "scan.png", scene())
    img = cv2.imread(str(png))
    doc = pymupdf.open()
    doc.new_page().insert_text((72, 72), "Cover page", fontname="helv")
    page = doc.new_page(width=img.shape[1] * 72 / 300, height=img.shape[0] * 72 / 300)
    page.insert_image(page.rect, filename=str(png))
    src = tmp_path / "mixed.pdf"
    doc.save(src)
    doc_id = ok(client.call("session.open", path=str(src)))["doc_id"]
    assert [ok(client.call("page.kind", doc_id=doc_id, page=i))["scanned"] for i in (0, 1)] == [False, True]
    lines = ok(client.call("ocr.page", doc_id=doc_id, page=1, timeout=120))["lines"]
    line = max(lines, key=lambda ln: len(ln["text"]))
    new = line["text"].replace("12", "98", 1)
    pv = ok(client.call("raster.preview", doc_id=doc_id, page=1, line=line, text=new,
                        fonts=["SourceHanSansTC-Regular"], timeout=180))
    assert pv["status"] == "ok"
    m = client.call("raster.preview", doc_id=doc_id, page=0, line=line, text=new,
                    fonts=["SourceHanSansTC-Regular"], timeout=60)
    assert "error" in m  # the native cover page is still not an image to edit


def test_a_line_without_characters_is_refused_cleanly(client, tmp_path):
    """A mark the recogniser read as nothing (an empty line) is refused as invalid,
    not answered with an internal error from deep in the fit."""
    png = write_png(tmp_path / "scan.png", scene())
    doc = ok(client.call("session.open", path=str(png)))["doc_id"]
    empty = {"text": "", "quad": [[20, 30], [26, 30], [26, 40], [20, 40]], "confidence": 0.5, "chars": []}
    for method, extra in (("raster.preview", {"text": "x"}), ("raster.commit", {"text": "x"}), ("fonts.match", {})):
        m = client.call(method, doc_id=doc, page=0, line=empty, timeout=60, **extra)
        assert m.get("error", {}).get("code") == -32602, (method, m)


SC = FONTS / "SourceHanSansSC-Regular.otf"


@pytest.mark.skipif(not SC.exists(), reason="Simplified Chinese test font missing")
def test_the_neighbouring_ocr_line_keeps_its_ink():
    """OCR reads 「如」 and 「《合同》终止，」 as two lines. Editing the second
    erased the first: 「《」 is drawn off-centre in its cell, its cell reaches
    into 「如」, and every ink piece went to the nearest character of the line
    being edited. Ink beside the line's first and last boxes is now kept."""
    from reglyph_core.render.raster_edit import LineGeometry, apply

    p = RenderParams(FaceRef(str(SC)), 46, color=(30, 30, 30))
    whole, first = "如《合同》终止，", 1  # the edited line starts after 「如」
    origin = (90.0, 150.0)
    bg = np.full((260, 900, 3), (245, 245, 245), np.uint8)
    r = render(whole, p)
    img = composite(bg, r, p, origin)
    ends = r.char_x[1:] + [r.advance]
    chars = tuple((ch, (origin[0] + a, origin[1] - 42, origin[0] + b, origin[1] + 6), 0.99)
                  for ch, a, b in list(zip(whole, r.char_x, ends))[first:])
    old = whole[first:]
    new = "终止《合同》，"
    q = ((chars[0][1][0], origin[1] - 42), (chars[-1][1][2], origin[1] - 42),
         (chars[-1][1][2], origin[1] + 6), (chars[0][1][0], origin[1] + 6))
    o, out = apply(img, LineGeometry(q, chars), old, new, p, (origin[0] + r.char_x[first], origin[1]),
                   "align_left", span=True)
    assert o.status == "ok"
    ru = (slice(90, 165), slice(int(origin[0]), int(origin[0] + r.char_x[1]) - 2))  # 「如」 up to its cell end
    g = [cv2.cvtColor(x, cv2.COLOR_BGR2GRAY)[ru] for x in (img, out)]
    assert (g[0] < 128).sum() > 100  # the glyph is there
    assert (np.abs(g[0].astype(int) - g[1].astype(int)) > 25).sum() <= 0.05 * (g[0] < 128).sum()


def _bitmap_amount():
    """Ink runs of "￥2,269.43元" in a bitmap face: the 2 and the comma touch."""
    ink = np.zeros((30, 240), np.uint8)
    for a, b in [(10, 26), (32, 42), (56, 66), (68, 78), (80, 90), (92, 96), (104, 114), (116, 126), (128, 150)]:
        ink[8:24, a:b] = 255
    ink[20:27, 42:48] = 255  # the comma, starting where the 2 ends
    cells = [(10, 26), (32, 42), (42, 48), (56, 66), (68, 78), (80, 90), (92, 96), (104, 114), (116, 126), (128, 150)]
    return ink, [(float(a), 8.0, float(b), 24.0) for a, b in cells]


def test_touching_comma_does_not_shift_later_characters():
    """The missing run is "2,", not the widest one (the Han character at the
    end), so no character after the comma is read a cell off."""
    from reglyph_core.render.raster_edit import _token_boxes

    ink, boxes = _bitmap_amount()
    assert ink.any(axis=0)[32:48].all()  # one run, or this tests nothing
    seg = _token_boxes(ink, boxes, "￥2,269.43元", [1, 3], (0, 30), 16.0)
    assert seg is not None and len(seg) == 10
    for k, b in enumerate(boxes):
        assert abs(seg[k][0] - b[0]) <= 2 and abs(seg[k][1] - b[2]) <= 2, (k, seg[k], b)


def test_a_removed_comma_is_not_kept_with_the_digit_it_touches():
    from reglyph_core.render.raster_edit import _ownership, _touching_points

    ink, boxes = _bitmap_amount()
    erase, keep = _ownership(ink, *_touching_points(ink, boxes, "￥2,269.43元", {2}, (0, 30), 16.0))
    assert (erase[20:27, 44:48] > 0).all() and not keep[20:27, 44:48].any()
    assert (keep[8:24, 32:40] > 0).all()  # the 2 stays


def _drawn_apart(text: str, new: str, p: RenderParams, pitch: float, x0: float = 60.0):
    """``text`` printed at its own pitch, edited with a fit ``p`` of another pitch."""
    from reglyph_core.render.raster_edit import LineGeometry, apply

    img = np.full((120, int(x0 + pitch * len(text) + 80), 3), 255, np.uint8)
    chars = []
    for i, ch in enumerate(text):
        img = composite(img, render(ch, p), p, (x0 + i * pitch, 70.0))
        chars.append((ch, (x0 + i * pitch, 70 - p.size_px, x0 + i * pitch + p.size_px, 78.0), 0.99))
    x1 = x0 + pitch * len(text)
    quad = ((x0, 70 - p.size_px), (x1, 70 - p.size_px), (x1, 78), (x0, 78))
    o, out = apply(img, LineGeometry(quad, tuple(chars)), text, new, p, (x0, 70.0), "align_left", span=True)
    assert o.status == "ok", o
    return img, out


@pytest.mark.parametrize("changed", [(1, 11), (0, 1, 2, 11)])
def test_han_replacements_land_in_their_cells_when_the_fit_drifts(changed):
    """The print is wider spaced than the fit, so the fit is further off with
    every character. (0, 1, 2, 11): the median offset alone looks small."""
    old = "人民币贰仟贰佰陆拾玖元肆角叁分"
    new = "".join("壹" if i in changed else c for i, c in enumerate(old))
    p = RenderParams(FaceRef(str(FONTS / "SourceHanSansSC-Regular.otf")), 30, color=(0, 0, 0))
    pitch = 33.0
    _, out = _drawn_apart(old, new, p, pitch)
    want = np.full_like(out, 255)
    for i, ch in enumerate(new):
        want = composite(want, render(ch, p), p, (60.0 + i * pitch, 70.0))
    for i in range(len(new)):
        x = slice(int(60 + i * pitch), int(60 + (i + 1) * pitch))
        a, b = (cv2.cvtColor(v[30:90, x], cv2.COLOR_BGR2GRAY) < 128 for v in (out, want))
        ca, cb = (np.nonzero(v)[1].mean() for v in (a, b))
        assert abs(ca - cb) < 0.1 * pitch, (i, new[i], ca, cb)
        assert abs(int(a.sum()) - int(b.sum())) < 0.25 * b.sum(), (i, new[i])


def test_marks_and_numbers_between_changed_han_stay_as_they_are():
    """Han for Han: the comma and the A4 between them are not redrawn, and each new
    character stands where the old one did, however uneven the line's blanks are."""
    from reglyph_core.render.raster_edit import LineGeometry, apply

    p = RenderParams(FaceRef(str(SANS)), 40, color=(20, 20, 20))
    old, new = "確認A4紙張，開始裝訂", "确认A4纸张，开始装订"
    img, x, chars = np.full((120, 700, 3), 245, np.uint8), 60.0, []
    for c in old:
        x += 14 if c in "A紙" else 0  # a blank before and after the A4
        x -= 12 if c == "開" else 0  # and a mark set close
        r = render(c, p)
        img = composite(img, r, p, (x, 75.0))
        chars.append((c, (x, 35.0, x + r.advance, 88.0), 0.99))
        x += r.advance
    quad = ((60, 33), (x, 33), (x, 90), (60, 90))
    fit = p.with_(tracking_px=(x - 60 - render(old, p).advance) / len(old))  # the line's even pitch
    o, out = apply(img, LineGeometry(quad, tuple(chars)), old, new, fit, (60.0, 75.0), "align_left", span=True)
    assert o.status == "ok"

    def ink(im, box):
        cols = np.nonzero((im[35:90, int(box[0]) - 3:int(box[2]) + 3].min(axis=2) < 130).any(axis=0))[0]
        return (cols[0] + cols[-1]) / 2

    for a, b, (_c, box, _f), after in zip(old, new, chars, [*chars[1:], chars[-1]]):
        x0, x1 = int(box[0]) + 3, int(min(box[2], max(box[0] + 20, after[1][0]))) - 3
        if a == b:
            assert np.array_equal(img[:, x0:x1], out[:, x0:x1]), a
        else:
            assert abs(ink(img, box) - ink(out, box)) < 5, (a, b)


def test_new_digits_are_as_dark_as_the_digits_beside_them():
    """A bold print fitted with a thin face at screen resolution: the new
    digits must not come out as a pale ghost."""
    from reglyph_core.render.raster_edit import LineGeometry, apply

    old, new = "226943", "226913"
    heavy = RenderParams(FaceRef(str(FONTS / "SourceHanSansTC-Bold.otf")), 20, color=(20, 20, 20), blur_sigma=0.6)
    thin = heavy.with_(face=FaceRef(str(FONTS / "SourceHanSansTC-Light.otf")))
    r = render(old, heavy)
    img = composite(np.full((70, 200, 3), 255, np.uint8), r, heavy, (40.0, 45.0))
    ends = [*r.char_x[:len(old)], r.advance]
    chars = tuple((c, (40 + ends[i], 28.0, 40 + ends[i + 1], 47.0), 0.99) for i, c in enumerate(old))
    quad = ((40, 24), (40 + r.advance, 24), (40 + r.advance, 49), (40, 49))
    o, out = apply(img, LineGeometry(quad, chars), old, new, thin, (40.0, 45.0), "align_left", span=True)
    assert o.status == "ok"
    ideal = composite(np.full_like(img, 255), render(new, heavy), heavy, (40.0, 45.0))
    x = slice(int(40 + ends[4]), int(40 + ends[5]))
    mass, want = (float((255 - cv2.cvtColor(v[:, x], cv2.COLOR_BGR2GRAY).astype(np.float32)).sum()) for v in (out, ideal))
    assert 0.75 * want < mass < 1.35 * want, mass / want


def _edit_amount(old: str, new: str, source: str, fit: str, size: int, blur: float, squeeze: float = 0.0):
    """``old`` printed in one face and edited with another: (ideal, result,
    cells), each cell the columns of one character."""
    from reglyph_core.render.raster_edit import LineGeometry, apply

    p = RenderParams(FaceRef(str(FONTS / source)), size, color=(20, 20, 20), blur_sigma=blur)

    def draw(text):
        x, cells = size * 2.0, []
        img = np.full((size * 4, size * (len(old) + 6), 3), 250, np.uint8)
        for ch in text:
            r = render(ch, p)
            img = composite(img, r, p, (x, size * 2.5))
            cells.append((x, x + r.advance + squeeze * size))
            x = cells[-1][1]
        return img, cells

    img, cells = draw(old)
    ideal, _ = draw(new)
    y0, y1 = size * 1.5, size * 2.8
    chars = tuple((c, (a, y0, b, y1), 0.99) for c, (a, b) in zip(old, cells))
    quad = ((cells[0][0], y0), (cells[-1][1], y0), (cells[-1][1], y1), (cells[0][0], y1))
    q = p.with_(face=FaceRef(str(FONTS / fit)))
    q = q.with_(h_scale=(cells[-1][1] - cells[0][0]) / render(old, q).advance)
    o, out = apply(img, LineGeometry(quad, chars), old, new, q, (cells[0][0], size * 2.5), "align_left", span=True)
    assert o.status == "ok", o
    return ideal, out, cells


@pytest.mark.parametrize("old,new,source,fit,size,blur,squeeze", [
    # digits run together by blur, or set tight: one run holds most of the number
    ("￥663,613.22元", "￥253,613.26元", "SourceHanSansSC-Regular.otf", "TW-Sung-98_1.ttf", 15, 0.8, 0.0),
    ("￥282,561.63元", "￥192,661.23元", "SourceHanSansSC-Regular.otf", "SourceHanSansTC-Bold.otf", 32, 0.5, -0.08),
    ("￥69,180.79元", "￥99,380.99元", "SourceHanSansSC-Regular.otf", "SourceHanSansSC-Regular.otf", 15, 0.8, -0.08),
    # thin strokes that never reach half coverage
    ("￥777,030.18元", "￥740,090.64元", "TW-Sung-98_1.ttf", "TW-Sung-98_1.ttf", 15, 0.8, 0.0),
])
def test_small_blurred_amounts_come_out_as_the_number_typed(old, new, source, fit, size, blur, squeeze):
    ideal, out, cells = _edit_amount(old, new, source, fit, size, blur, squeeze)

    def dark(v):
        g = 250 - cv2.cvtColor(v, cv2.COLOR_BGR2GRAY).astype(np.float32)
        return cv2.GaussianBlur(np.clip(g, 0, None), (0, 0), 0.08 * size)

    a, b = dark(out), dark(ideal)
    for i, (x0, x1) in enumerate(cells):
        x = slice(int(x0), int(np.ceil(x1)))
        if new[i].isdigit():
            assert np.abs(a[:, x] - b[:, x]).sum() < 0.5 * b[:, x].sum(), (i, new[i])
    top = slice(0, int(1.45 * size))  # nothing drawn far above the line (a giant digit)
    assert a[top].sum() <= b[top].sum() + 100  # gray levels in all: less than half a black pixel


def test_han_drift_ignores_box_noise_and_a_cell_gap():
    from reglyph_core.render.raster_edit import _han_drift

    text = "人民币贰仟贰佰陆拾玖元"
    noise = [2, -2, 1, -1, 2, -2, 1, 0, -2, 2, -1]
    offsets = [-30.0] * 3 + [25 - 2.5 * k for k in range(8)]  # the amount sits in its own cell
    d = _han_drift(text, [a + b for a, b in zip(offsets, noise)])
    for i in range(5, len(text)):
        assert abs(d[i] - offsets[i]) < 2.5, (i, d[i], offsets[i])


def test_a_donor_scaled_to_nothing_does_not_crash():
    import base64

    from reglyph_core.render.raster_edit import _donor_alpha

    png = cv2.imencode(".png", np.full((40, 20), 255, np.uint8))[1].tobytes()
    assert _donor_alpha({"png": base64.b64encode(png).decode(), "ink_h": 200}, 1.0)[0].size


def _amount_line(old: str, new: str, mode: str = "align_left", allow_overflow: bool = False, wall: bool = False):
    """An amount printed in one face, its fit in another (bold) face."""
    from reglyph_core.render.raster_edit import LineGeometry, apply

    p = RenderParams(FaceRef(str(SANS)), 32, color=(20, 20, 20))
    r = render(old, p)
    img = composite(np.full((90, 500, 3), 245, np.uint8), r, p, (150.0, 60.0))
    if wall:  # the edge of the table cell, just right of the amount
        cv2.line(img, (int(150 + r.advance) + 8, 5), (int(150 + r.advance) + 8, 85), (20, 20, 20), 2)
    ends = [*r.char_x[:len(old)], r.advance]
    chars = tuple((c, (150 + ends[i], 30.0, 150 + ends[i + 1], 68.0), 0.99) for i, c in enumerate(old))
    quad = ((150, 28), (150 + r.advance, 28), (150 + r.advance, 68), (150, 68))
    q = p.with_(face=FaceRef(str(FONTS / "SourceHanSansTC-Bold.otf")))
    q = q.with_(h_scale=r.advance / render(old, q).advance)
    o, out = apply(img, LineGeometry(quad, chars), old, new, q, (150.0, 60.0), mode, allow_overflow, span=True)
    return o, img, out, [150 + e for e in ends]


def _same_up_to_shift(a: np.ndarray, b: np.ndarray, shifts) -> int | None:
    """The shift by which the columns ``a`` appear in ``b``, pixel for pixel."""
    x0, x1, img = a
    for dx in shifts:
        if np.abs(img[:, x0:x1].astype(int) - b[:, x0 + dx:x1 + dx]).max() <= 2:
            return dx
    return None


@pytest.mark.parametrize("new,first", [("¥12,269.43元", 1), ("¥269.43元", 4), ("¥102,269.43元", 1), ("¥69.43元", 4)])
def test_digits_added_or_removed_move_the_rest_of_the_line_as_it_is(new, first):
    """What follows the change is the print itself, not a redrawing."""
    old = "¥2,269.43元"
    o, img, out, ends = _amount_line(old, new)
    assert o.status == "ok"
    digit = ends[4] - ends[3]
    n = len(new) - len(old)
    dx = _same_up_to_shift((int(ends[first]) + 1, int(ends[-1]), img), out, range(-90, 90))
    assert dx is not None, "the tail was redrawn"
    comma = ends[3] - ends[2]
    want = n * digit if n > 0 else {-2: -(digit + comma), -3: -(2 * digit + comma)}[n]
    assert abs(dx - want) <= 2, (dx, want)
    assert np.array_equal(out[:, :int(ends[1]) - 1], img[:, :int(ends[1]) - 1])  # the ¥ is untouched
    right = int(ends[-1]) + dx + 3
    assert (out[:, right:] > 235).all()  # nothing of the old line left behind


def test_right_aligned_amounts_grow_to_the_left():
    o, img, out, ends = _amount_line("2,269.43", "12,269.43", "align_right")
    assert o.status == "ok"
    assert _same_up_to_shift((int(ends[0]) + 1, int(ends[-1]), img), out, range(-2, 3)) in (-1, 0, 1)


def test_an_amount_too_long_for_its_cell_is_still_refused():
    o, _, out, _ = _amount_line("¥2,269.43", "¥1,232,269.43", wall=True)
    assert o.status == "overflow" and out is None and o.overflow_px > 20


def test_one_han_character_is_centred_where_the_old_one_was():
    """A fit a few pixels off (less than would be noticed as a drift) with
    noisy OCR boxes: the old glyph's ink says where the new one goes."""
    from reglyph_core.render.raster_edit import LineGeometry, apply

    old, new = "贰仟贰佰陆拾玖元肆角叁分", "贰仟贰佰陆拾捌元肆角叁分"
    p = RenderParams(FaceRef(str(FONTS / "SourceHanSansSC-Regular.otf")), 30, color=(0, 0, 0))
    r = render(old, p)
    white = np.full((100, 480, 3), 255, np.uint8)
    img = composite(white, r, p, (60.0, 65.0))
    chars = tuple((c, (60 + i * 30 + (-1) ** i * 2, 36.0, 90 + i * 30 + (-1) ** i * 2, 72.0), 0.99)
                  for i, c in enumerate(old))
    quad = ((60, 36), (420, 36), (420, 72), (60, 72))
    o, out = apply(img, LineGeometry(quad, chars), old, new, p, (56.5, 65.0), "align_left", span=True)
    assert o.status == "ok"
    i = new.index("捌")
    x = slice(60 + 30 * i - 2, 60 + 30 * (i + 1) + 2)
    ideal = composite(white, render(new, p), p, (60.0, 65.0))
    ca, cb = (np.nonzero(cv2.cvtColor(v[:, x], cv2.COLOR_BGR2GRAY) < 128)[1].mean() for v in (out, ideal))
    assert abs(ca - cb) <= 1.0, (ca, cb)


@pytest.mark.parametrize("fit,skew_px", [("SourceHanSansTC-Bold.otf", 1.0), ("SourceHanSansTC-Regular.otf", 1.5),
                                         ("TW-Sung-98_1.ttf", 1.0)])
def test_new_digits_stand_on_one_line_with_the_old_ones(fit, skew_px):
    """2,269.43 -> 4,555.43 in a screenshot: each 5 stood up to a pixel higher or
    lower than the next. The OCR box of the line tilts a little; the print
    does not."""
    from reglyph_core.render.raster_edit import LineGeometry, _extent, apply

    old, new = "2,269.43", "4,555.43"
    p = RenderParams(FaceRef(str(FONTS / "SourceHanSansSC-Regular.otf")), 22, color=(20, 20, 20), blur_sigma=0.4)
    r = render(old, p)
    img = composite(np.full((70, 240, 3), 252, np.uint8), r, p, (60.0, 44.0))
    ends = [60 + x for x in (*r.char_x[:len(old)], r.advance)]
    chars = tuple((c, (ends[i], 24.0, ends[i + 1], 50.0), 0.99) for i, c in enumerate(old))
    quad = ((60, 22), (ends[-1], 22 + skew_px), (ends[-1], 50 + skew_px), (60, 50))
    q = p.with_(face=FaceRef(str(FONTS / fit)), rotation_deg=1.0)
    q = q.with_(h_scale=r.advance / render(old, q).advance)
    o, out = apply(img, LineGeometry(quad, chars), old, new, q, (60.0, 44.6), "align_left", span=True)
    assert o.status == "ok"

    def middles(v, text):
        g = (252 - cv2.cvtColor(v, cv2.COLOR_BGR2GRAY).astype(np.float32)) / 252
        e = {i: _extent(g[:, int(round(ends[i])):int(round(ends[i + 1]))]) for i, c in enumerate(text) if c.isdigit()}
        return {i: (a + b) / 2 for i, (a, b) in e.items()}

    was, now = middles(img, old), middles(out, new)
    line = float(np.median(list(was.values())))
    fives = [now[i] for i in (2, 3, 4)]
    assert max(fives) - min(fives) < 0.35, fives
    assert all(abs(y - line) < 0.5 for y in fives), (fives, line)


def _small_cell(text: str, face: str, size: int = 9, rules: bool = True):
    """Small print in a tight table cell of a white form: rules with soft
    edges right above, below and beside it."""
    p = RenderParams(FaceRef(str(FONTS / face)), size, color=(20, 20, 20), blur_sigma=0.35)
    img = np.full((60, 130, 3), 253, np.uint8)
    if rules:
        for y in (18, 33, 48):
            img[y], img[y + 1] = 30, 205
        img[:, 24:26] = 90
    r = render(text, p)
    img = composite(img, r, p, (29.0, 30.0))
    ends = [29 + x for x in (*r.char_x[:len(text)], r.advance)]
    chars = tuple((c, (ends[i], 19.0, ends[i + 1], 33.0), 0.99) for i, c in enumerate(text))
    quad = ((29, 19), (ends[-1], 19), (ends[-1], 33), (29, 33))
    return img, _geometry(quad, chars), p, ends


def _geometry(quad, chars):
    from reglyph_core.render.raster_edit import LineGeometry

    return LineGeometry(quad, chars)


@pytest.mark.parametrize("new", ["4,269.43", "2,555.43", "2,807.43"])
def test_small_print_in_a_tight_white_cell_is_not_a_complex_background(new):
    """The rules and letters leave a few dozen clean pixels beside the text: the
    edit was refused as if the paper were a photo."""
    from reglyph_core.render.raster_edit import apply

    img, geo, p, ends = _small_cell("2,269.43", "TW-Sung-98_1.ttf")
    o, out = apply(img, geo, "2,269.43", new, p, (29.0, 30.0), "align_left", span=True)
    assert o.status == "ok", o
    for y in (18, 19, 33, 34, 48, 49):  # the rules keep their soft edges too
        assert np.abs(out[y].astype(int) - img[y]).max() <= 2, y


def test_wider_background_is_taken_only_from_plain_paper_of_the_same_colour():
    from reglyph_core.render.inpaint import _wider_samples

    ring = np.zeros((60, 120), np.uint8)
    ring[25:35, 50:60] = 255
    near = np.zeros_like(ring)
    near[25:27, 50:60] = 255
    busy = cv2.bitwise_and(ring, cv2.bitwise_not(near))
    paper = np.full((60, 120, 3), 250, np.uint8)
    assert (_wider_samples(paper, near, ring, busy, 12.0) > 0).sum() > 100
    shaded = np.full((60, 120, 3), 180, np.uint8)  # the next cell has another colour
    shaded[25:35, 50:60] = 250
    assert np.array_equal(_wider_samples(shaded, near, ring, busy, 12.0), near)


def test_new_digits_take_the_face_that_draws_the_lines_own_digits_best():
    """Fitted as a whole, a Song line can come out in a bold sans face; its
    digits say otherwise."""
    from reglyph_core.render.raster_edit import apply

    img, geo, p, ends = _small_cell("2,269.43", "TW-Sung-98_1.ttf", 16, rules=False)
    sans = p.with_(face=FaceRef(str(FONTS / "SourceHanSansTC-Bold.otf")))
    sans = sans.with_(h_scale=(ends[-1] - ends[0]) / render("2,269.43", sans).advance)
    ideal = _small_cell("2,555.43", "TW-Sung-98_1.ttf", 16, rules=False)[0].astype(np.float32)
    err = []
    for faces in (None, [p.face]):
        o, out = apply(img, geo, "2,269.43", "2,555.43", sans, (29.0, 30.0), "align_left", span=True, digit_faces=faces)
        assert o.status == "ok", o
        err.append(float(np.abs(out.astype(np.float32) - ideal).sum()))
    assert err[1] < 0.6 * err[0], err


def _at_amount(size: int, fit: str, scale: float = 1.0, noise: float = 0.0):
    """@9999.99 -> @10000.00, fitted with another face ``scale`` times as wide,
    in an OCR box that leans because the @ hangs below the line."""
    from reglyph_core.render.raster_edit import LineGeometry, apply

    old, new = "@9999.99", "@10000.00"
    p = RenderParams(FaceRef(str(SANS)), size, color=(20, 20, 20), blur_sigma=0.4)
    r = render(old, p)
    x0, y = size * 3.0, size * 3.0
    img = np.full((size * 6, size * 14, 3), 252, np.uint8)
    if noise:  # grain too strong for the line to be moved as it is
        img = np.clip(img - 20 + np.random.default_rng(0).normal(0, noise, img.shape), 0, 255).astype(np.uint8)
    img = composite(img, r, p, (x0, y))
    ends = [x0 + v for v in (*r.char_x[:len(old)], r.advance)]
    top, bottom, lean = y - 0.85 * size, y + 0.2 * size, 0.1 * size
    chars = tuple((c, (ends[i], top, ends[i + 1], bottom), 0.99) for i, c in enumerate(old))
    quad = ((x0, top), (ends[-1], top - lean), (ends[-1], bottom - lean), (x0, bottom))
    q = p.with_(face=FaceRef(str(FONTS / fit)))
    q = q.with_(h_scale=scale * r.advance / render(old, q).advance)
    o, out = apply(img, LineGeometry(quad, chars), old, new, q, (x0, y), "align_left", span=True)
    assert o.status == "ok", o
    return img, out, ends, y


@pytest.mark.parametrize("size", [14, 20, 36])
def test_an_amount_after_an_at_sign_does_not_run_into_it(size):
    img, out, ends, y = _at_amount(size, "SourceHanSansTC-Bold.otf")
    at = slice(int(ends[0]), int(ends[1]) - 1)
    assert np.abs(img[:, at].astype(int) - out[:, at]).max() <= 3  # the @ is the print itself
    ink = cv2.cvtColor(out, cv2.COLOR_BGR2GRAY) < 150
    # the digits stand on one line, whatever the OCR box says
    pitch = ends[2] - ends[1]
    cells = [(ends[k] + pitch if k > 4 else ends[k], ends[k + 1] + pitch if k > 4 else ends[k + 1])
             for k in range(1, 8)]
    feet = [np.nonzero(ink[:, int(a) + 1:int(b)].any(axis=1))[0][-1] for a, b in cells]
    assert max(feet) - min(feet) <= 1 and abs(feet[0] - y) <= 2, feet


@pytest.mark.parametrize("scale", [1.0, 1.3])
def test_a_redrawn_amount_starts_after_the_at_sign(scale):
    """Too grainy to move: redrawn by a fit wider than the print, which used to
    be centred on the old digits and so began on top of the @."""
    img, out, ends, _ = _at_amount(24, "SourceHanSansTC-Bold.otf", scale, noise=14.0)
    at = slice(int(ends[0]), int(ends[1]) - 1)
    a, b = (cv2.cvtColor(v[:, at], cv2.COLOR_BGR2GRAY) < 120 for v in (img, out))
    assert int((a != b).sum()) <= 2


def test_an_at_sign_touching_the_digits_is_told_apart():
    from reglyph_core.render.raster_edit import _token_boxes

    for wide, pitch in ((18, 10), (10, 10)):  # proportional and fixed-pitch faces
        ink = np.zeros((30, 120), np.uint8)
        edges = [10, 10 + wide, *(10 + wide + pitch * k for k in range(1, 5))]
        for a, b in zip(edges, edges[1:]):
            ink[8:24, a:b - 1] = 255
            ink[15:17, b - 1:b] = 255  # a thin bridge to the next one
        ink[15:17, edges[-1] - 1:] = 0
        boxes = [(float(a), 8.0, float(b), 24.0) for a, b in zip(edges, edges[1:])]
        seg = _token_boxes(ink, boxes, "@9999", [1], (0, 30), 20.0)
        assert seg is not None
        for k, (a, b) in enumerate(zip(edges, edges[1:])):
            assert abs(seg[k][0] - a) <= 1 and abs(seg[k][1] - b) <= 1, (wide, k, seg)


def test_a_han_character_in_two_pieces_is_not_taken_for_tight_digits():
    from reglyph_core.render.raster_edit import _merge_broken

    runs = [[10, 18], [20, 28], [30, 38], [50, 57], [59, 67]]
    boxes = [(10, 0, 18, 1), (20, 0, 28, 1), (30, 0, 38, 1), (50, 0, 67, 1)]
    assert _merge_broken(runs, boxes) == [[10, 18], [20, 28], [30, 38], [50, 67]]


def test_amount_at_the_right_edge_grows_left(client, tmp_path):
    """@999.10 at the edge of the picture: @2222.10 keeps its end and the @ moves."""
    p = RenderParams(FaceRef(str(SANS)), 30, color=(20, 20, 20), blur_sigma=0.4)
    r = render("@999.10", p)
    at = (694 - r.advance, 100.0)
    img = composite(np.full((200, 700, 3), 250, np.uint8), r, p, at)
    png = write_png(tmp_path / "edge.png", img)
    doc = ok(client.call("session.open", path=str(png)))["doc_id"]
    line = ocr_line(client, doc)
    assert "999.10" in line["text"]
    args = dict(doc_id=doc, page=0, line=line, text=line["text"].replace("999.10", "2222.10"),
                fonts=["SourceHanSansTC-Regular"], timeout=180)
    pv = ok(client.call("raster.preview", **args))
    assert pv["status"] == "ok"
    res = ok(client.call("raster.commit", **args))
    assert res["status"] == "ok"
    assert res["changes"]["history"]["edits"][0]["layout"] == "align_right"
    out = tmp_path / "out.png"
    ok(client.call("session.save_as", doc_id=doc, path=str(out), timeout=120))

    def ends(a):
        xs = np.nonzero((a[..., 1] < 130).any(0))[0]
        return int(xs[0]), int(xs[-1])

    (a0, a1), (b0, b1) = ends(img), ends(cv2.imread(str(out)))
    assert abs(a1 - b1) <= 1 and 12 <= a0 - b0 <= 22
    assert "2222.10" in norm(ocr_line(client, doc)["text"])


def _on_a_pattern(text: str, spoilt: str, size: int = 34):
    """A line of a faxed form: rows of dashes, the pattern behind it, run through some characters
    and past their heads and feet. (picture, geometry, where each character is)"""
    p = RenderParams(FaceRef(str(FONTS / "SourceHanSansTC-Medium.otf")), size, color=(20, 20, 20), blur_sigma=0.7)
    img, x, chars, at = np.full((110, 700, 3), 250, np.uint8), 40.0, [], []
    for c in text:
        r = render(c, p)
        img = composite(img, r, p, (x, 70.0))
        chars.append((c, (x, 40.0, x + r.advance, 74.0), 0.97))
        at.append((x, x + r.advance))
        x += r.advance + 2
    for i, c in enumerate(text):
        if c in spoilt:
            for y in range(36, 80, 4):
                img[y:y + 2, int(at[i][0]) + 1:int(at[i][1]) - 1] = 40
    quad = ((40, 32), (x, 32), (x, 82), (40, 82))
    return img, _geometry(quad, tuple(chars)), at, p


def _rows(img, x0, x1):
    on = np.nonzero((img[20:100, int(x0) + 2:int(x1) - 2].min(axis=2) < 130).any(axis=1))[0]
    return 20 + int(on[0]), 20 + int(on[-1])


def test_a_digit_beside_a_pattern_is_as_large_as_the_letters():
    """On a faxed form the pattern behind some digits was counted into their height, and the new
    digit came out half as tall again as the rest of the line."""
    from reglyph_core.render.raster_edit import apply

    old, new = "ROAD NO.5 FL 24", "ROAD NO.8 FL 24"
    img, geo, at, p = _on_a_pattern(old, "5")
    fit = p.with_(size_px=50, face=FaceRef(str(FONTS / "SourceHanSansTC-Light.otf")))  # fitted to the box, too large
    o, out = apply(img, geo, old, new, fit, (40.0, 74.0), "align_left", span=True)
    assert o.status == "ok", o
    top, foot = _rows(out, *at[8])
    head, base = _rows(img, *at[6])
    assert abs(top - head) <= 4 and abs(foot - base) <= 4, ((top, foot), (head, base))


def test_a_character_is_changed_in_place_though_others_of_its_word_run_together():
    """NON-NEGOTIABLE on a fax: some letters could not be told apart, and the whole rest of the word
    was drawn again in the fitted font."""
    from reglyph_core.render.raster_edit import _slot_boxes

    ink = np.zeros((60, 300), np.uint8)
    ink[10:50, 20:44] = ink[10:50, 60:82] = ink[10:50, 82:104] = ink[10:50, 104:150] = 255
    boxes = [(20, 8, 44, 52), (60, 8, 75, 52), (75, 8, 96, 52), (96, 8, 122, 52), (122, 8, 150, 52)]
    assert _slot_boxes(ink, boxes, "ONMWN", [0], (5, 55), 45.0) == {0: (20.0, 44.0)}
    assert _slot_boxes(ink, boxes, "ONMWN", [0, 2], (5, 55), 45.0) is None  # that one is cut through a stroke


def test_a_letter_cut_with_a_piece_of_another_line_is_not_copied():
    from reglyph_core.render.raster_edit import apply

    old, new = "NEGOTIABLE", "NEGETIABLE"
    img, geo, at, p = _on_a_pattern(old, "")
    for i in (1, 9):  # the foot of the line above reaches the heads of both E
        img[33:47, int(at[i][0]) + 4:int(at[i][0]) + 9] = 20
    fit = p.with_(size_px=45, face=FaceRef(str(FONTS / "TW-Sung-98_1.ttf")))
    o, out = apply(img, geo, old, new, fit, (40.0, 70.0), "align_left", span=True)
    assert o.status == "ok", o
    cell = out[20:100, int(at[3][0]) + 2:int(at[3][1]) - 2].min(axis=2) < 130
    bars = 20 + np.nonzero(cell.sum(axis=1) >= 0.7 * cell.any(axis=0).sum())[0]  # of the new E
    head, base = _rows(img, *at[0])
    assert abs(bars[0] - head) <= 4 and abs(bars[-1] - base) <= 4, (bars, (head, base))


@pytest.mark.parametrize("new, i", [("TERMS NO.31.396", 14), ("TERES NO.31.392", 3)])
def test_a_rule_below_the_line_does_not_move_the_new_character(new, i):
    """The box of a line in a faxed form took in the rule printed below it: the line was fitted
    twice too large, and the new character stood on the rule or above the line."""
    from reglyph_core.render.raster_edit import apply

    old = "TERMS NO.31.392"
    img, geo, at, p = _on_a_pattern(old, "", 26)
    img[84:87, 30:int(at[-1][1]) + 10] = 30
    x1 = at[-1][1]
    quad = ((40, 44), (x1, 44), (x1, 92), (40, 92))
    geo = _geometry(quad, tuple((c, (b[0], 44.0, b[2], 92.0), 0.97) for c, b, _ in geo.chars))
    fit = p.with_(size_px=56, h_scale=0.5)
    for foot in (86.0, 60.0):  # the fitted line too low, or too high
        o, out = apply(img, geo, old, new, fit, (40.0, foot), "align_left", span=True)
        assert o.status == "ok", o
        cell = slice(int(at[i][0]) + 2, int(at[i][1]) - 2)
        on = np.nonzero((out[30:82, cell].min(axis=2) < 130).any(axis=1))[0] + 30
        head, base = _rows(img[:84], *at[0])
        assert abs(on[0] - head) <= 4 and abs(on[-1] - base) <= 4, ((on[0], on[-1]), (head, base))
