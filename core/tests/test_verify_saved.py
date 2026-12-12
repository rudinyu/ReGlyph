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
        missing = c.call("session.verify", doc_id=doc, path=str(tmp_path / "nope.png"))
        assert "error" in missing
    finally:
        c.close()
