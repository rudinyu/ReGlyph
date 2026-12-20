"""The glyph library (plan B1, ADR 0019): sure letters of scanned pages kept by
style, and lent to a line whose page lacks a character."""

from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np
import pytest

from reglyph_core.render import glyph_library as gl
from reglyph_core.render.glyph_copy import MissingGlyphs, apply_ops, plan
from reglyph_core.render.glyph_library import GlyphLibrary, cut_samples, line_glyphs, line_style, page_key

PITCH, H = 24, 40


def _typed(page, text, x0, base, scale=0.9, pitch=PITCH, conf=0.99, ink=(30, 30, 30), thick=2,
           font=cv2.FONT_HERSHEY_SIMPLEX, taller=1.0):
    """A typewriter line: one character per cell, and its OCR-like boxes (``taller``:
    a box taller than the letters, as Han characters make it)."""
    k = scale / 0.9
    chars = []
    for i, c in enumerate(text):
        x = x0 + i * pitch
        if c != " ":
            cv2.putText(page, c, (int(x + 3 * k), base), font, scale, ink, thick)
        chars.append((c, (x + 6 * k, base - 22 * k, x + 18 * k, base), conf))
    top, bottom = base - 26 * k * taller, base + 6 * k
    quad = [(x0, top), (x0 + len(text) * pitch, top), (x0 + len(text) * pitch, bottom), (x0, bottom)]
    return quad, chars


def _page(*lines):
    page = np.full((60 + 70 * len(lines), 600, 3), 236, np.uint8)
    out = [_typed(page, t, 20, 60 + 70 * i, **kw) for i, (t, kw) in enumerate(lines)]
    return page, out


def test_sure_letters_are_kept_with_their_line_and_baseline():
    page, lines = _page(("2468 ACE", {}), ("13579 BDF", {}))
    got = cut_samples(page, lines)
    assert len(got) == 2
    style, samples = got[0]
    assert {s["char"] for s in samples} == set("2468ACE")
    assert 30 <= style.line_h <= 34 and style.pitch == pytest.approx(PITCH, abs=1)
    for s in samples:  # letters sit on the baseline
        assert abs(s["drop"]) < 0.1, s


def test_unsure_readings_and_light_print_on_dark_are_not_kept():
    page, lines = _page(("2468 ACE", {"conf": 0.9}))
    assert cut_samples(page, lines) == []
    dark = np.full((120, 600, 3), 40, np.uint8)
    line = _typed(dark, "2468 ACE", 20, 60, ink=(230, 230, 230))
    assert cut_samples(dark, [line]) == []


def test_one_style_one_group_another_size_another(tmp_path):
    lib = GlyphLibrary(tmp_path)
    small, s_lines = _page(("2468 ACE", {}), ("13579 BDF", {}))
    big, b_lines = _page(("2468 ACE", {"scale": 1.4, "pitch": 36, "thick": 3}))
    lib.add("a", cut_samples(small, s_lines))
    lib.add("b", cut_samples(big, b_lines))
    info = lib.info()
    assert info["groups"] == 2 and info["pages"] == 2
    groups = lib.groups()
    assert set(groups[0]["chars"]) == set("2468ACE13579BDF")
    assert lib.add("a", cut_samples(small, s_lines)) == 0  # a page is collected once


def test_at_most_five_samples_of_a_character(tmp_path):
    lib = GlyphLibrary(tmp_path)
    for k in range(8):
        page, lines = _page(("2468 ACE", {"conf": 0.95 + k * 0.005}))
        lib.add(f"p{k}", cut_samples(page, lines))
    g = lib._load()["groups"]
    assert len(g) == 1
    (only,) = g.values()
    assert all(len(v) == gl.PER_CHAR for v in only["chars"].values())
    assert min(e["conf"] for e in only["chars"]["2"]) >= 0.96  # the surest stayed
    files = list((tmp_path / "glyphs").rglob("*.png"))
    assert len(files) == gl.PER_CHAR * 7


def test_lookup_finds_the_same_style_only(tmp_path):
    lib = GlyphLibrary(tmp_path)
    page, lines = _page(("13579 BDF", {}))
    lib.add("a", cut_samples(page, lines))
    target, (t,) = _page(("24681 ABCE", {}))
    found = lib.lookup("79Z", line_style(target, *t), line_glyphs(target, *t))
    assert set(found) == {"7", "9"}
    big, (b,) = _page(("24681 ABCE", {"scale": 1.4, "pitch": 36, "thick": 3}))
    assert lib.lookup("79", line_style(big, *b), line_glyphs(big, *b)) == {}
    # nothing in common: nothing tells whether it is the same typeface
    other, (o,) = _page(("2468 ACE", {}))
    assert lib.lookup("79", line_style(other, *o), line_glyphs(other, *o)) == {}


def test_another_typeface_of_the_same_size_is_not_used(tmp_path):
    lib = GlyphLibrary(tmp_path)
    page, lines = _page(("13579 BDF", {"font": cv2.FONT_HERSHEY_SIMPLEX}))
    lib.add("sans", cut_samples(page, lines))
    serif, (s,) = _page(("24681 ABCE", {"font": cv2.FONT_HERSHEY_TRIPLEX}))
    assert lib.lookup("79", line_style(serif, *s), line_glyphs(serif, *s)) == {}
    again, lines2 = _page(("13579 BDF", {"font": cv2.FONT_HERSHEY_TRIPLEX}))
    lib.add("serif", cut_samples(again, lines2))
    assert lib.info()["groups"] == 2  # kept apart
    found = lib.lookup("79", line_style(serif, *s), line_glyphs(serif, *s))
    assert set(found) == {"7", "9"} and found["7"]["group"] != next(iter(lib._load()["groups"]))


def test_size_and_baseline_come_from_the_letters_not_the_box(tmp_path):
    lib = GlyphLibrary(tmp_path)
    page, lines = _page(("13579 BDF", {}))
    lib.add("a", cut_samples(page, lines))
    target = np.full((140, 400, 3), 236, np.uint8)
    quad, chars = _typed(target, "1,358", 20, 90, taller=1.5)  # a box half as tall again
    ops = plan(target, quad, chars, "1,358", "9,358", library=lib.lookup)
    o, out = apply_ops(target, ops)
    ink = np.nonzero((cv2.cvtColor(out[:, 20:20 + PITCH], cv2.COLOR_BGR2GRAY) < 120).any(axis=1))[0]
    three = np.nonzero((cv2.cvtColor(target[:, 20 + 2 * PITCH:20 + 3 * PITCH], cv2.COLOR_BGR2GRAY) < 120)
                       .any(axis=1))[0]
    assert abs(ink[-1] - three[-1]) <= 1 and abs(ink[0] - three[0]) <= 2  # as tall as the 3, on its baseline


def test_a_missing_digit_comes_from_the_library_and_replays_without_it(tmp_path):
    lib = GlyphLibrary(tmp_path)
    other, o_lines = _page(("13579 BDF", {}))
    lib.add("other", cut_samples(other, o_lines))
    page = np.full((120, 400, 3), 236, np.uint8)
    quad, chars = _typed(page, "1,358", 20, 60)
    with pytest.raises(MissingGlyphs):
        plan(page, quad, chars, "1,358", "9,358")  # without the library: as before
    ops = plan(page, quad, chars, "1,358", "9,358", library=lib.lookup)
    assert ops["library"] == "9"
    (paste,) = ops["paste"]
    assert "png" in paste and "src" not in paste
    o, out = apply_ops(page, ops)
    assert o.status == "ok"
    cell = cv2.cvtColor(out[30:70, 20:20 + PITCH], cv2.COLOR_BGR2GRAY)
    assert (cell < 100).sum() > 30  # a 9 where the 1 was
    nine = cv2.cvtColor(other[30:70, 20 + 4 * PITCH:20 + 5 * PITCH], cv2.COLOR_BGR2GRAY)
    assert abs(int((cell < 100).sum()) - int((nine < 100).sum())) < 0.35 * (nine < 100).sum()
    # the rest of the line is untouched
    x = 20 + 2 * PITCH
    assert np.array_equal(out[30:70, x:x + 3 * PITCH], page[30:70, x:x + 3 * PITCH])
    lib.clear()
    o2, again = apply_ops(page, ops)  # the edit carries its letter
    assert np.array_equal(out, again)


def test_the_page_comes_before_the_library(tmp_path):
    lib = GlyphLibrary(tmp_path)
    other, o_lines = _page(("13579 BDF", {}))
    lib.add("other", cut_samples(other, o_lines))
    page = np.full((220, 400, 3), 236, np.uint8)
    quad, chars = _typed(page, "1,358", 20, 60)
    elsewhere = _typed(page, "JUNE 9", 20, 160)
    ops = plan(page, quad, chars, "1,358", "9,358", page_lines=[elsewhere], library=lib.lookup)
    assert "library" not in ops and "src" in ops["paste"][0]


def test_settings_clear_and_merge(tmp_path):
    a = GlyphLibrary(tmp_path / "a")
    assert not a.enabled
    a.set_enabled(True)
    assert GlyphLibrary(tmp_path / "a").enabled
    page, lines = _page(("13579 BDF", {}))
    a.add("p", cut_samples(page, lines))
    b = GlyphLibrary(tmp_path / "b")
    assert b.merge(a) == a.info()["samples"]
    assert b.info()["groups"] == 1 and b.seen("p")
    a.clear()
    assert a.info()["samples"] == 0 and a.enabled
    assert not list((tmp_path / "a" / "glyphs").rglob("*.png"))


def test_the_size_limit_drops_the_group_used_longest_ago(tmp_path, monkeypatch):
    lib = GlyphLibrary(tmp_path)
    small, s_lines = _page(("2468 ACE", {}))
    lib.add("a", cut_samples(small, s_lines))
    first = next(iter(lib._load()["groups"]))
    lib._load()["groups"][first]["used"] = 1
    big, b_lines = _page(("2468 ACE", {"scale": 1.4, "pitch": 36, "thick": 3}))
    alone = GlyphLibrary(tmp_path / "alone")
    alone.add("b", cut_samples(big, b_lines))
    monkeypatch.setattr(gl, "LIMIT_BYTES", lib.info()["bytes"] + alone.info()["bytes"] - 1)
    lib.add("b", cut_samples(big, b_lines))
    assert first not in lib._load()["groups"] and lib.info()["groups"] == 1


# ---------------------------------------------------------------- through the core

def test_through_the_core(tmp_path):
    import time

    import pymupdf

    from .test_ocr_search import SANS, Client, find_models, ok, scan_page

    if find_models() is None or not SANS.exists():
        pytest.skip("needs the OCR models and test font")
    fonts = tmp_path / "fonts"
    fonts.mkdir()
    (fonts / SANS.name).symlink_to(SANS)
    core = Client(tmp_path / "cache" / "tiles", {"REGLYPH_FONT_DIRS": str(fonts)})
    try:
        core.wait(lambda m: m.get("method") == "core.ready")
        for name, text in (("a", "Receipt 13579 paid"), ("b", "Receipt 2468 paid")):
            d = pymupdf.open()
            scan_page(d, text)
            d.save(tmp_path / f"{name}.pdf")
        info = ok(core.call("glyphs.info"))
        assert not info["enabled"] and info["samples"] == 0
        # off: a page read lends nothing
        a = ok(core.call("session.open", path=str(tmp_path / "a.pdf")))["doc_id"]
        ok(core.call("ocr.page", doc_id=a, page=0, timeout=240))
        assert ok(core.call("glyphs.info"))["samples"] == 0
        # on: the page read before is collected when asked for again, in the background
        assert ok(core.call("glyphs.set", enabled=True))["enabled"]
        ok(core.call("ocr.page", doc_id=a, page=0, timeout=240))
        for _ in range(100):
            info = ok(core.call("glyphs.info"))
            if info["samples"]:
                break
            time.sleep(0.1)
        assert info["groups"] == 1 and info["pages"] == 1 and info["samples"] >= 5
        # a 9 that page b lacks comes from page a's letters
        b = ok(core.call("session.open", path=str(tmp_path / "b.pdf")))["doc_id"]
        line = ok(core.call("ocr.at", doc_id=b, page=0, x=150, y=842 - 180, timeout=240))["line"]
        assert "2468" in line["text"]
        new = line["text"].replace("2468", "2469")
        r = ok(core.call("raster.preview", doc_id=b, page=0, line=line, text=new, copy_glyphs=True, timeout=240))
        assert r["status"] == "ok" and r["library"] == "9"
        c = ok(core.call("raster.commit", doc_id=b, page=0, line=line, text=new, copy_glyphs=True, timeout=240))
        assert c["status"] == "ok"
        # off again: as before, the page has no 9
        ok(core.call("glyphs.set", enabled=False))
        line = ok(core.call("ocr.at", doc_id=a, page=0, x=150, y=842 - 180, timeout=240))["line"]
        m = core.call("raster.preview", doc_id=a, page=0, line=line, text=line["text"].replace("13579", "13570"),
                      copy_glyphs=True, timeout=240)
        assert "error" in m and "has no 0 to copy" in m["error"]["message"]
        assert ok(core.call("glyphs.clear"))["samples"] == 0
    finally:
        core.close()


def test_find_documents(tmp_path):
    import cv2
    import pymupdf

    from reglyph_core.render.glyph_library import find_documents

    docs = tmp_path / "docs"
    (docs / "sub").mkdir(parents=True)
    (docs / ".hidden").mkdir()
    page = np.full((900, 700), 255, np.uint8)
    cv2.putText(page, "Receipt 13579", (40, 200), cv2.FONT_HERSHEY_SIMPLEX, 1.2, 0, 2)
    cv2.imwrite(str(docs / "sub" / "fax.png"), page)
    cv2.imwrite(str(docs / ".hidden" / "skip.png"), page)
    cv2.imwrite(str(docs / "icon.png"), page[:64, :64])  # too small to be a page
    d = pymupdf.open()
    d.new_page().insert_text((72, 72), "typed text")
    d.save(docs / "native.pdf")
    d = pymupdf.open()
    p = d.new_page(width=700, height=900)
    p.insert_image(p.rect, filename=str(docs / "sub" / "fax.png"))
    d.save(docs / "scan.pdf")
    d.save(docs / "locked.pdf", encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw="pw", owner_pw="pw")
    (docs / "notes.txt").write_text("not a document")

    seen = []
    lib = GlyphLibrary(tmp_path / "lib")
    r = find_documents(lib, [docs], lambda done, total: seen.append((done, total)))
    assert sorted(Path(f["path"]).name for f in r["files"]) == ["fax.png", "scan.pdf"]
    assert all(f["pages"] == 1 and f["new"] == 1 for f in r["files"])
    assert r["skipped"] == {"native": 1, "locked": 1, "small": 1, "unreadable": 0}
    assert seen[-1] == (5, 5)
    # a page collected before is no longer new
    from reglyph_core.render.glyph_library import doc_key

    lib.add(page_key(doc_key(docs / "scan.pdf"), 0), [])
    r = find_documents(lib, [docs / "scan.pdf"])
    assert r["files"][0]["new"] == 0


def test_folders_through_the_core(tmp_path):
    import pymupdf

    from .test_ocr_search import SANS, Client, find_models, ok, scan_page

    if find_models() is None or not SANS.exists():
        pytest.skip("needs the OCR models and test font")
    docs = tmp_path / "docs"
    docs.mkdir()
    for name, text in (("a", "Receipt 13579 paid"), ("b", "Receipt 2468 paid")):
        d = pymupdf.open()
        scan_page(d, text)
        d.save(docs / f"{name}.pdf")
    core = Client(tmp_path / "cache" / "tiles")
    try:
        core.wait(lambda m: m.get("method") == "core.ready")
        m = core.call("glyphs.find", folders=[str(tmp_path / "nowhere")])
        assert m["error"]["code"] == -32003
        info = ok(core.call("glyphs.set", folders=[str(docs), str(docs)]))
        assert info["folders"] == [str(docs)] and not info["enabled"]  # kept once; the switch untouched
        assert ok(core.call("glyphs.set", enabled=True))["folders"] == [str(docs)]
        found = ok(core.call("glyphs.find", folders=info["folders"]))
        assert [f["new"] for f in found["files"]] == [1, 1]
        r = ok(core.call("glyphs.scan", files=[f["path"] for f in found["files"]], timeout=480))
        assert r["pages"] == 2 and r["failed"] == 0 and r["kept"] >= 10
        assert r["info"]["pages"] == 2 and r["info"]["samples"] == r["kept"]
        # read already: nothing to do the second time
        assert [f["new"] for f in ok(core.call("glyphs.find", folders=[str(docs)]))["files"]] == [0, 0]
        assert ok(core.call("glyphs.scan", files=[str(docs / "a.pdf")]))["pages"] == 0
    finally:
        core.close()


def test_batch_tool_prints_any_file_name(tmp_path):
    # a Windows pipe or an old code page (cp1252) cannot print Chinese file names
    import os
    import subprocess
    import sys

    docs = tmp_path / "傳真"
    docs.mkdir()
    page = np.full((900, 700), 255, np.uint8)
    cv2.putText(page, "Receipt 13579", (40, 200), cv2.FONT_HERSHEY_SIMPLEX, 1.2, 0, 2)
    # cv2.imwrite cannot open a Chinese path on Windows, and fails without a word
    (docs / "報價單.png").write_bytes(cv2.imencode(".png", page)[1].tobytes())
    tool = Path(__file__).resolve().parents[2] / "tools" / "glyph-library" / "build_glyphs.py"
    env = {**os.environ, "PYTHONIOENCODING": "cp1252"}
    r = subprocess.run([sys.executable, str(tool), "--find", "--library", str(tmp_path / "lib"), str(docs)],
                       capture_output=True, env=env, timeout=120)
    assert r.returncode == 0, r.stderr.decode("utf-8", "replace")
    out = r.stdout.decode("utf-8")
    assert "報價單.png" in out and "1 files with scanned pages" in out


FONT_LINES = ("0123456789", "ABCDEFGHIJ", "KLMNOPQRST", "UVWXYZ")


def _font_library(tmp_path) -> tuple[GlyphLibrary, str]:
    lib = GlyphLibrary(tmp_path)
    for k in range(2):  # two pages: two samples of each letter
        page, lines = _page(*((t, {"pitch": 30}) for t in FONT_LINES))
        lib.add(f"p{k}", cut_samples(page, lines))
    (g,) = lib.groups()
    return lib, g["id"]


def _ink(gray: np.ndarray) -> np.ndarray:
    a = (255 - gray.astype(np.float32)) / 255
    on = a > 0.5
    rows, cols = np.nonzero(on.any(axis=1))[0], np.nonzero(on.any(axis=0))[0]
    return a[rows[0]:rows[-1] + 1, cols[0]:cols[-1] + 1]


def test_a_style_becomes_a_font_of_its_own_letters(tmp_path):
    import pymupdf
    from fontTools.ttLib import TTFont

    from reglyph_core.render.glyph_font import MIN_CHARS, build_font, personal_fonts, readiness
    from reglyph_core.render.glyph_library import similarity

    lib, gid = _font_library(tmp_path / "lib")
    r = readiness(lib.groups()[0]["chars"])
    assert r["ready"] and r["digits"] >= 8 and r["upper"] >= 20
    out = tmp_path / "fonts"
    made = build_font(lib, gid, out)
    font = TTFont(made["path"])
    cmap = font.getBestCmap()
    assert set(made["chars"]) <= {chr(u) for u in cmap} and {"0", "9", "A", "H"} <= set(made["chars"])
    assert font["name"].getDebugName(1).startswith("ReGlyph Personal") and font["OS/2"].fsType == 0
    # typewriter letters: one advance for all
    advances = {font["hmtx"][cmap[ord(c)]][0] for c in made["chars"]}
    assert len(advances) == 1 and font["post"].isFixedPitch == 1
    assert [f["group"] for f in personal_fonts(out)] == [gid]

    # the font draws the letters as they were printed
    def drawn(c, fontfile=None):
        d = pymupdf.open()
        p = d.new_page(width=200, height=200)
        if fontfile:
            p.insert_font(fontname="mine", fontfile=fontfile)
            p.insert_text((40, 140), c, fontname="mine", fontsize=100)
            pix = p.get_pixmap(dpi=72, colorspace=pymupdf.csGRAY)
            return _ink(np.frombuffer(pix.samples, np.uint8).reshape(pix.height, pix.width))
        img = np.full((120, 120), 255, np.uint8)
        cv2.putText(img, c, (20, 90), cv2.FONT_HERSHEY_SIMPLEX, 2.5, 0, 5)
        return _ink(img)

    for c in "H8KR":
        assert similarity(drawn(c, made["path"]), drawn(c)) > 0.8, c

    with pytest.raises(ValueError):
        build_font(lib, "0000", out)
    few = GlyphLibrary(tmp_path / "few")
    page, lines = _page(("2468 ACE", {}), ("13579 BDF", {}))
    few.add("a", cut_samples(page, lines))
    with pytest.raises(ValueError, match=str(MIN_CHARS)):
        build_font(few, few.groups()[0]["id"], out)


def test_personal_fonts_through_the_core(tmp_path):
    from .test_ocr_search import Client, ok

    _lib, gid = _font_library(tmp_path / "cache")  # the core's data folder: cache/glyphs
    fonts = tmp_path / "system-fonts"
    fonts.mkdir()
    core = Client(tmp_path / "cache" / "tiles", {"REGLYPH_FONT_DIRS": str(fonts)})
    try:
        core.wait(lambda m: m.get("method") == "core.ready")
        ok(core.call("fonts.rebuild", timeout=120))
        assert ok(core.call("fonts.status"))["faces"] == 0
        r = ok(core.call("glyphs.fonts"))
        assert [s["id"] for s in r["styles"]] == [gid] and r["styles"][0]["ready"] and r["fonts"] == []
        r = ok(core.call("glyphs.make_font", group=gid, timeout=120))
        (made,) = r["fonts"]
        assert made["group"] == gid and made["path"].startswith(r["folder"])
        assert ok(core.call("fonts.status"))["faces"] == 1  # font matching can choose it now
        assert core.call("glyphs.make_font", group="ffff")["error"]["code"] == -32602
        assert core.call("glyphs.delete_font", path=str(fonts / "x.ttf"))["error"]["code"] == -32602
        assert ok(core.call("glyphs.delete_font", path=made["path"]))["fonts"] == []
        assert ok(core.call("fonts.status"))["faces"] == 0
    finally:
        core.close()
