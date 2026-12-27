"""Checking a saved copy against its original (session.verify, edit --verify, compare)."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pymupdf
import pytest

from reglyph_core.session.edit_session import EditSession
from reglyph_core.session.verify import Band, compare


@pytest.fixture(params=["cff_identity_h", "truetype_simple"])
def edited(request, testset, tmp_path):
    """A session with every "Price" replaced, saved to a new file."""
    path, _ = testset[request.param]
    s = EditSession(path, tmp_path / "work")
    s.replace_all([m.selection for m in s.find("Price")[0]], "Item")
    out = tmp_path / "saved.pdf"
    s.save_as(out)
    yield s, path, out
    s.close()


def test_a_clean_save_passes(edited):
    s, _, out = edited
    v = s.verify_saved(out)
    assert v["ok"], v
    assert v["changed_pages"] and v["outside"] == [] and v["text"] == []


def test_a_change_outside_the_edits_is_found(edited, tmp_path):
    s, _, out = edited
    d = pymupdf.open(str(out))
    d[0].draw_rect(pymupdf.Rect(300, 500, 320, 520), color=(0, 0, 0), fill=(0, 0, 0))  # MuPDF space, top-left
    bad = tmp_path / "tampered.pdf"
    d.save(str(bad))
    d.close()
    v = s.verify_saved(bad)
    assert not v["ok"] and [o["page"] for o in v["outside"]] == [0]
    x0, y0, x1, y1 = v["outside"][0]["rect"]  # user space: y measured from the bottom
    h = pymupdf.open(str(out))[0].rect.height
    assert x0 < 300 < 320 < x1 and y0 < h - 520 < h - 500 < y1


def test_text_that_did_not_change_is_found(edited):
    s, original, _ = edited
    v = s.verify_saved(original)  # as if nothing had been written
    issues = {(t["issue"], t["text"]) for t in v["text"]}
    assert ("old_remains", "Price") in issues and ("new_missing", "Item") in issues
    assert v["outside"] == [] and not v["ok"]


def test_a_band_is_its_area_with_a_margin():
    r = Band(0, 50, 100, 90, 112).padded()  # 12 pt line: 3 pt up and down, 6 pt sideways
    assert (r.x0, r.y0, r.x1, r.y1) == (44, 97, 96, 115)
    r = Band(0, 50, 100, 90, 104).padded()  # at least 2 pt
    assert (r.x0, r.y0, r.x1, r.y1) == (48, 98, 92, 106)


def _price_rect(path):
    with pymupdf.open(str(path)) as d:
        return d[0].search_for("Price")[0]


@pytest.mark.parametrize("where", ["column through the row", "same row, far right", "pale box"])
def test_changes_near_an_edit_are_still_found(edited, tmp_path, where):
    """Only the edit's own area is expected to change, not its whole row or
    anything that merely touches it; faint changes count too."""
    s, original, out = edited
    p = _price_rect(original)
    rect, colour = {
        "column through the row": (pymupdf.Rect(p.x1 + 30, 0, p.x1 + 40, 842), (0, 0, 0)),
        "same row, far right": (pymupdf.Rect(p.x1 + 40, p.y0, p.x1 + 90, p.y1), (0, 0, 0)),
        "pale box": (pymupdf.Rect(100, 600, 400, 700), (0.9, 0.9, 0.9)),
    }[where]
    d = pymupdf.open(str(out))
    d[0].draw_rect(rect, color=colour, fill=colour)
    bad = tmp_path / "tampered.pdf"
    d.save(str(bad))
    d.close()
    v = s.verify_saved(bad)
    assert not v["ok"] and v["outside"], v


def test_the_check_uses_the_edits_of_the_save(edited):
    """An undo after Save As does not make the saved copy look wrong."""
    s, _, out = edited
    s.undo()
    v = s.verify_saved(out)
    assert v["ok"] and v["edits"] > 0, v


def test_no_edits_is_reported_as_such(testset, tmp_path):
    path, _ = testset["truetype_simple"]
    s = EditSession(path, tmp_path / "work")
    try:
        out = tmp_path / "same.pdf"
        s.save_as(out)
        v = s.verify_saved(out)
        assert v["ok"] and v["edits"] == 0 and v["outside"] == [], v
    finally:
        s.close()


def test_an_unreadable_copy_is_unchecked_not_mismatched(testset, tmp_path):
    path, _ = testset["truetype_simple"]
    junk = tmp_path / "junk.webp"
    junk.write_bytes(b"not an image")
    rep = compare(path, junk)
    assert rep.unchecked and not rep.mismatch and not rep.ok


def test_compare_refuses_another_page_count(testset, tmp_path):
    path, _ = testset["truetype_simple"]
    d = pymupdf.open(str(path))
    d.delete_page(-1)
    short = tmp_path / "short.pdf"
    d.save(str(short))
    rep = compare(path, short)
    assert "pages" in rep.mismatch and not rep.ok


# ---------------------------------------------------------------- CLI


def run_cli(*args):
    return subprocess.run([sys.executable, "-m", "reglyph_core.cli", *args], capture_output=True, text=True)


def test_cli_edit_verify_and_compare(testset, tmp_path):
    path, _ = testset["truetype_simple"]
    out = tmp_path / "out.pdf"
    r = run_cli("edit", str(path), "--find", "Price", "--replace", "Cost", "-o", str(out), "--verify")
    assert r.returncode == 0, r.stderr
    assert "checked: only the edited lines changed" in r.stderr
    r = run_cli("compare", str(path), str(path))
    assert r.returncode == 0 and "0 of 3 pages differ" in r.stderr
    r = run_cli("compare", str(path), str(out), "--json")
    assert r.returncode == 2 and '"changed_pages"' in r.stdout


# ---------------------------------------------------------------- an image document, through the core


@pytest.mark.parametrize("turned", [0, 90])
def test_a_coloured_scan_encoded_again_shows_only_what_changed(tmp_path, turned):
    """Encoding a JPEG again moves pixels all over the page, most beside coloured strokes (a
    stamp): no change outside the edit. A pale smudge elsewhere is one."""
    import cv2
    import numpy as np

    from reglyph_core.document.raster import encode_jpeg

    img = np.full((700, 900, 3), 250, np.uint8)
    for r in range(40, 170, 9):
        cv2.circle(img, (620, 420), r, [(20, 20, 220), (190, 40, 20)][r % 2], 2, cv2.LINE_AA)
    img = np.clip(img + np.random.default_rng(0).normal(0, 3, img.shape), 0, 255).astype(np.uint8)

    def write(name, data):
        d = pymupdf.open()
        page = d.new_page(width=450, height=350)
        page.insert_image(page.rect, stream=data)
        page.set_rotation(turned)
        d.save(str(tmp_path / name))
        return tmp_path / name

    def read(data):  # as the app reads a page's image
        pix = pymupdf.Pixmap(data)
        return np.frombuffer(pix.samples, np.uint8).reshape(pix.h, pix.w, 3)[:, :, ::-1].copy()

    stored = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 80])[1].tobytes()  # as scanners do, colour halved
    before = write("scan.pdf", stored)
    now = read(stored)
    for _ in range(3):  # edited, saved, and edited again
        now = read(encode_jpeg(now))
    cv2.putText(now, "1234", (60, 100), 0, 1.2, (20, 20, 20), 3)
    band = [Band(0, 28, 34, 80, 52)]
    assert compare(before, write("saved.pdf", encode_jpeg(now)), band).ok
    now[600:640, 100:160] -= 28
    r = compare(before, write("smudged.pdf", encode_jpeg(now)), band)
    assert len(r.outside) == 1 and not r.ok
    x0, y0, x1, y1 = r.outside[0]["rect"]
    assert x0 <= 51 and x1 >= 79 and y0 <= 301 and y1 >= 319 and x1 - x0 < 36 and y1 - y0 < 26


def test_a_glyph_larger_than_its_font_says_is_the_edits_own(tmp_path, monkeypatch):
    """A scanning program's font holds traced strokes, some far larger than their boxes."""
    def write(name, texts):
        d = pymupdf.open()
        page = d.new_page(width=300, height=200)
        for at, size, t in texts:
            page.insert_text(at, t, fontsize=size)
        d.save(str(tmp_path / name))
        return tmp_path / name

    a = write("a.pdf", [((40, 100), 60, "S"), ((200, 100), 60, "O")])
    b = write("b.pdf", [((200, 100), 60, "O")])
    small = (45, 74, 70, 94)  # what the font says of the "S"
    assert not compare(a, b, [Band(0, *small)]).ok
    assert compare(a, b, [Band(0, *small, True)]).ok
    c = write("c.pdf", [])
    assert not compare(a, c, [Band(0, *small, True)]).ok  # the other letter is not the edit's


def test_verify_an_edited_image_over_rpc(tmp_path):
    from .test_raster_phase6 import OLD, SANS, find_models, ocr_line, scene, write_png
    from .test_rpc import Client

    if find_models() is None or not SANS.exists():
        pytest.skip("models or test fonts missing")
    d = tmp_path / "fonts"
    d.mkdir()
    (d / SANS.name).symlink_to(SANS)
    c = Client(tmp_path / "cache" / "tiles", {"REGLYPH_FONT_DIRS": str(d)})
    try:
        c.wait(lambda m: m.get("method") == "core.ready")
        c.call("fonts.rebuild", timeout=120)
        png = write_png(tmp_path / "scan.png", scene())
        doc = c.call("session.open", path=str(png))["result"]["doc_id"]
        line = ocr_line(c, doc)
        r = c.call("raster.commit", doc_id=doc, page=0, line=line, text=OLD.replace("12,345.67", "45,678.90"),
                    fonts=["SourceHanSansTC-Regular"], timeout=180)
        assert "result" in r, r
        for name in ("edited.png", "edited.jpg", "edited.pdf", "edited.webp"):
            out = tmp_path / name
            assert "result" in c.call("session.save_as", doc_id=doc, path=str(out))
            v = c.call("session.verify", doc_id=doc, path=str(out), timeout=60)["result"]
            assert v["ok"] and v["changed_pages"] == [0], (name, v)
        r = c.call("raster.commit", doc_id=doc, page=0, line=ocr_line(c, doc), text=OLD + "9999",
                    fonts=["SourceHanSansTC-Regular"], timeout=180)
        assert "result" in r, r  # a longer line: past where the old one ended, and the check knows
        out = tmp_path / "longer.png"
        assert "result" in c.call("session.save_as", doc_id=doc, path=str(out))
        v = c.call("session.verify", doc_id=doc, path=str(out), timeout=60)["result"]
        assert v["ok"], v
        missing = c.call("session.verify", doc_id=doc, path=str(tmp_path / "nope.png"))
        assert "error" in missing
    finally:
        c.close()


# ---------------------------------------------------------------- a line of a scan


BUNDLED = Path(__file__).resolve().parents[2] / "fonts" / "bundled"


def _scan_edit(tmp_path, old, new, layout, font, transform=None):
    """A scanned page (300 dpi) with one line, and that line changed; the session and the saved copy."""
    import cv2
    import numpy as np

    from reglyph_core.render.text_renderer import FaceRef, RenderParams, composite, render

    img = np.full((600, 1500, 3), 250, np.uint8)
    p = RenderParams(FaceRef(str(BUNDLED / font)), 60.0, color=(20, 20, 20))
    r = render(old, p)
    img = composite(img, r, p, (600.0, 300.0))
    ys, xs = np.nonzero(img.min(axis=2) < 200)
    x0, y0, x1, y1 = (float(v) for v in (xs.min(), ys.min(), xs.max() + 1, ys.max() + 1))  # as OCR's: the ink's box
    ends = [*r.char_x, r.advance]
    chars = [(c, (max(x0, 600 + a), y0, min(x1, 600 + b), y1), 0.99) for c, a, b in zip(old, ends, ends[1:])]
    d = pymupdf.open()
    page = d.new_page(width=360, height=144)
    page.insert_image(page.rect, stream=cv2.imencode(".png", img)[1].tobytes())
    src, out = tmp_path / "scan.pdf", tmp_path / "scan-out.pdf"
    d.save(str(src))
    rec = {"quad": [(x0, y0), (x1, y0), (x1, y1), (x0, y1)], "chars": chars, "origin": (600.0, 300.0), "span": True,
           "params": {"path": p.face.path, "index": 0, "size_px": 60.0, "h_scale": 1.0, "tracking_px": 0.0,
                      "rotation_deg": 0.0, "skew_deg": 0.0, "color": (20, 20, 20), "opacity": 1.0, "blur_sigma": 0.0}}
    if transform:
        rec["transform"] = transform
    s = EditSession(src, tmp_path / "work-scan")
    res, _ = s.raster_commit(0, rec, old, new, layout, True)
    assert res["status"] == "ok", res
    s.save_as(out)
    return s, out


@pytest.mark.parametrize("old, new, layout, font", [
    ("件數（１）", "件數（１件", "align_left", "NotoSansCJKtc-Regular.otf"),  # a bracket's ink fills a third of its cell
    ("（１）件", "件１）件", "align_right", "NotoSansCJKtc-Regular.otf"),
    ("till", "WMWM", "align_left", "LiberationSans-Regular.ttf"),  # as many letters, three times as wide
    ("till", "WMWM", "align_right", "LiberationSans-Regular.ttf"),
    ("till", "WMWM", "align_center", "LiberationSans-Regular.ttf"),
    ("till", "WMWM", "moved", "LiberationSans-Regular.ttf"),
])
def test_wider_characters_in_a_scan_are_no_change_elsewhere(tmp_path, old, new, layout, font):
    moved = {"width": 1.2, "height": 1.2, "dx": -40.0, "dy": 90.0} if layout == "moved" else None
    s, out = _scan_edit(tmp_path, old, new, "align_left" if moved else layout, font, moved)
    try:
        v = s.verify_saved(out)
        assert v["ok"] and v["edits"] == 1, v
        d = pymupdf.open(str(out))  # and a mark a little farther on the line is still one
        d[0].draw_rect(pymupdf.Rect(300, 60, 306, 72), color=(0, 0, 0), fill=(0, 0, 0))
        d.save(str(tmp_path / "bad.pdf"))
        assert not s.verify_saved(tmp_path / "bad.pdf")["ok"]
    finally:
        s.close()
