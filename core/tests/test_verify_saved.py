"""Checking a saved copy against its original (session.verify, edit --verify, compare)."""

from __future__ import annotations

import subprocess
import sys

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


def test_a_band_covers_its_own_rows_only():
    b = Band(0, 100, 112)
    assert b.covers((10, 98, 50, 105)) and b.covers((10, 110, 50, 114))
    assert not b.covers((10, 120, 50, 130)) and not b.covers((10, 80, 50, 95))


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
        for name in ("edited.png", "edited.jpg", "edited.pdf"):
            out = tmp_path / name
            assert "result" in c.call("session.save_as", doc_id=doc, path=str(out))
            v = c.call("session.verify", doc_id=doc, path=str(out), timeout=60)["result"]
            assert v["ok"] and v["changed_pages"] == [0], (name, v)
        missing = c.call("session.verify", doc_id=doc, path=str(tmp_path / "nope.png"))
        assert "error" in missing
    finally:
        c.close()
