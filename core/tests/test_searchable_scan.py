"""Searchable scans: a page that is one scanned image under an invisible OCR
text layer (render mode 3), as Acrobat or a scanner's software write it.

Editing that layer as PDF text used to report success while the picture kept
showing the old text, so search and copy disagreed with what the page shows.
Now invisible text over an image is never edited as text: the CLI and the
app's find / replace refuse it with the reason, clicking it in the app edits
the line in the image (the raster path), and a raster edit there also changes
the hidden text, so search finds what the image now shows."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pymupdf
import pytest

from reglyph_core.document.opener import page_is_scan
from reglyph_core.ocr.models import find_models
from reglyph_core.session.edit_session import HIDDEN_ON_MIXED, HIDDEN_ON_SCAN, EditSession, _changed_words

from .test_rpc import Client

LINE = "Total amount 21,950 NTD"
OTHER = "Thank you"
FONTS = Path(os.environ.get("REGLYPH_TEST_FONT_DIR", Path.home() / "Library" / "Fonts"))
SANS = FONTS / "SourceHanSansTC-Regular.otf"


def _scan_png(tmp_path: Path) -> bytes:
    """A 300-dpi picture of the two lines (what a scanner sees)."""
    d = pymupdf.open()
    p = d.new_page(width=595, height=300)
    p.insert_text((72, 120), LINE, fontsize=16, fontname="helv")
    p.insert_text((72, 180), OTHER, fontsize=16, fontname="helv")
    return p.get_pixmap(dpi=300).tobytes("png")


def searchable_scan(tmp_path: Path, visible: str = "", name: str = "searchable.pdf") -> Path:
    """The picture over the whole page, the same lines over it in render mode 3
    (invisible: only searched and copied), and ``visible`` text drawn below
    them if given (a page that mixes drawn text and a scan)."""
    d = pymupdf.open()
    p = d.new_page(width=595, height=300)
    p.insert_image(p.rect, stream=_scan_png(tmp_path))
    p.insert_text((72, 120), LINE, fontsize=16, fontname="helv", render_mode=3)
    p.insert_text((72, 180), OTHER, fontsize=16, fontname="helv", render_mode=3)
    if visible:
        p.insert_text((72, 260), visible, fontsize=12, fontname="helv")
    out = tmp_path / name
    d.save(out)
    return out


def hidden_only(tmp_path: Path) -> Path:
    """Invisible text with no image under it: nothing on the page shows the
    old text, so it is edited as usual."""
    d = pymupdf.open()
    p = d.new_page(width=595, height=300)
    p.insert_text((72, 120), LINE, fontsize=16, fontname="helv", render_mode=3)
    out = tmp_path / "hidden.pdf"
    d.save(out)
    return out


def pixels(path: Path) -> bytes:
    with pymupdf.open(path) as d:
        return d[0].get_pixmap(dpi=72).samples


def cli(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, "-m", "reglyph_core.cli", *args], capture_output=True, text=True,
                          encoding="utf-8", timeout=120, stdin=subprocess.DEVNULL)


def test_a_searchable_scan_counts_as_a_scan(tmp_path):
    with pymupdf.open(searchable_scan(tmp_path)) as d:
        assert page_is_scan(d[0])
    with pymupdf.open(searchable_scan(tmp_path, visible="Printed note", name="mixed.pdf")) as d:
        assert not page_is_scan(d[0])  # drawn text: a native page
    with pymupdf.open(hidden_only(tmp_path)) as d:
        assert not page_is_scan(d[0])  # no image
    r = cli("info", str(searchable_scan(tmp_path)))
    assert r.returncode == 0 and json.loads(r.stdout)["scanned_pages"] == [1]


def test_cli_refuses_to_edit_only_the_hidden_text(tmp_path):
    src = searchable_scan(tmp_path)
    out = tmp_path / "out.pdf"
    r = cli("edit", str(src), "--find", "21,950", "--replace", "22,950", "-o", str(out), "--json",
            "--no-font-index")
    assert r.returncode == 2, r.stderr
    rep = json.loads(r.stdout)
    assert rep["ok"] == 0 and rep["skipped"] == 1 and rep["output"] is None
    row = rep["rows"][0]
    assert row["status"] == "unsupported" and row["detail"] == HIDDEN_ON_SCAN
    assert not out.exists()
    # the plain report says why too
    r = cli("edit", str(src), "--find", "21,950", "--replace", "22,950", "-o", str(out), "--no-font-index")
    assert r.returncode == 2 and "invisible" in r.stdout and not out.exists()


def test_cli_still_edits_invisible_text_with_no_image_under_it(tmp_path):
    out = tmp_path / "out.pdf"
    r = cli("edit", str(hidden_only(tmp_path)), "--find", "21,950", "--replace", "22,950", "-o", str(out),
            "--no-font-index")
    assert r.returncode == 0, r.stderr + r.stdout
    with pymupdf.open(out) as d:
        assert "22,950" in d[0].get_text()


def test_cli_edits_drawn_text_beside_a_searchable_scan(tmp_path):
    src = searchable_scan(tmp_path, visible="Printed note", name="mixed.pdf")
    out = tmp_path / "out.pdf"
    r = cli("edit", str(src), "--find", "Printed", "--replace", "Typed", "-o", str(out), "--no-font-index")
    assert r.returncode == 0, r.stderr + r.stdout
    r = cli("edit", str(src), "--find", "21,950", "--replace", "22,950", "-o", str(out), "--json",
            "--no-font-index")
    assert r.returncode == 2 and json.loads(r.stdout)["rows"][0]["detail"] == HIDDEN_ON_MIXED


@pytest.mark.parametrize("old,new,want", [
    (LINE, LINE.replace("21,950", "22,950"), ("21,950", "22,950")),
    (LINE, LINE.replace("21,950 NTD", "9,000 USD"), ("21,950 NTD", "9,000 USD")),
    ("A 12 B", "A 123 B", ("12", "123")),
    ("A 12 B", "A 1 B", ("12", "1")),
    ("Total", "Total due", ("Total", "Total due")),
    (LINE, LINE, None),
])
def test_the_changed_words_of_a_line(old, new, want):
    got = _changed_words(old, new)
    assert (got and (old[got[0]:got[1]], new[got[0]:got[2]])) == want


def _line_quad(s: EditSession, y0: float, y1: float):
    """The line's box (MuPDF page space) as image pixels, as a raster record holds it."""
    im = s.page_image(0)
    pts = [pymupdf.Point(x, y) * im.to_pixel for x, y in ((60, y0), (400, y0), (400, y1), (60, y1))]
    return im, {"quad": [[p.x, p.y] for p in pts]}


def test_the_hidden_text_over_the_edited_line_is_found(tmp_path):
    s = EditSession(searchable_scan(tmp_path), tmp_path / "work")
    try:
        im, rec = _line_quad(s, 104, 124)
        layer, note = s._text_layer_edit(0, im, rec, LINE, LINE.replace("21,950", "22,950"))
        assert note == "" and layer["old"] == "21,950" and layer["new"] == "22,950"
        assert s.editor.op_text(0, layer["op"])[layer["start"]:layer["end"]] == "21,950"
        # over the other line the layer reads something else: not changed, and said so
        im, rec = _line_quad(s, 164, 184)
        layer, note = s._text_layer_edit(0, im, rec, LINE, LINE.replace("21,950", "22,950"))
        assert layer is None and "21,950" in note
        # where there is no text layer at all, nothing to say
        im, rec = _line_quad(s, 220, 240)
        assert s._text_layer_edit(0, im, rec, LINE, LINE.replace("21,950", "22,950")) == (None, "")
    finally:
        s.close()


@pytest.mark.parametrize("read,new,want_old,want_new,result", [
    # the recogniser left out the spaces the layer has: only the changed characters go in
    ("Total amount21,950NTD", "Total amount22,950NTD", "1", "2", "Total amount 22,950 NTD"),
    ("Totalamount21,950NTD", "Totalamount21,950USD", "NT", "US", "Total amount 21,950 USD"),
    # characters only added or only removed: one neighbour goes along
    ("Total amount21,950NTD", "Total amount21,9500NTD", "0", "00", "Total amount 21,9500 NTD"),
    ("Total amount21,950NTD", "Total amount21,95NTD", "50", "5", "Total amount 21,95 NTD"),
])
def test_the_hidden_text_follows_when_the_reading_has_no_spaces(tmp_path, read, new, want_old, want_new, result):
    s = EditSession(searchable_scan(tmp_path), tmp_path / "work")
    try:
        im, rec = _line_quad(s, 104, 124)
        layer, note = s._text_layer_edit(0, im, rec, read, new)
        assert note == "" and (layer["old"], layer["new"]) == (want_old, want_new), (layer, note)
        text = s.editor.op_text(0, layer["op"])
        assert text[layer["start"]:layer["end"]] == want_old
        assert text[:layer["start"]] + layer["new"] + text[layer["end"]:] == result
    finally:
        s.close()


def test_only_spaces_changed_leaves_the_layer_alone(tmp_path):
    s = EditSession(searchable_scan(tmp_path), tmp_path / "work")
    try:
        im, rec = _line_quad(s, 104, 124)
        layer, _note = s._text_layer_edit(0, im, rec, "Total amount21,950NTD", "Total amount 21,950 NTD")
        assert layer is None
    finally:
        s.close()


def test_words_the_layer_splits_are_followed(tmp_path):
    d = pymupdf.open()
    p = d.new_page(width=595, height=300)
    p.insert_image(p.rect, stream=_scan_png(tmp_path))
    w = pymupdf.get_text_length("Total amount 21,", fontname="helv", fontsize=16)
    p.insert_text((72, 120), "Total amount 21,", fontsize=16, fontname="helv", render_mode=3)
    p.insert_text((72 + w, 120), "950 NTD", fontsize=16, fontname="helv", render_mode=3)
    src = tmp_path / "split.pdf"
    d.save(src)
    s = EditSession(src, tmp_path / "work")
    try:
        im, rec = _line_quad(s, 104, 124)
        layer, note = s._text_layer_edit(0, im, rec, LINE, LINE.replace("21,950", "22,950"))
        assert note == "" and s.editor.op_text(0, layer["op"])[layer["start"]:layer["end"]] == "1"
        assert layer["new"] == "2" and "also" not in layer
        # a change across both pieces: written in the first, taken out of the second
        layer, note = s._text_layer_edit(0, im, rec, LINE, LINE.replace("21,950", "38,640"))
        assert note == "" and (layer["old"], layer["new"]) == ("21,", "38,640"), layer
        assert [(d["old"], d["new"]) for d in layer["also"]] == [("950", "")], layer
    finally:
        s.close()


@pytest.fixture
def client(tmp_path):
    c = Client(tmp_path / "cache")
    c.wait(lambda m: m.get("method") == "core.ready")
    yield c
    c.close()


def ok(m):
    assert "result" in m, m
    return m["result"]


def _point_in(rect):
    return (rect[0] + rect[2]) / 2, (rect[1] + rect[3]) / 2


def test_app_treats_a_searchable_scan_as_an_image(client, tmp_path):
    doc = ok(client.call("session.open", path=str(searchable_scan(tmp_path))))["doc_id"]
    assert ok(client.call("page.kind", doc_id=doc, page=0))["scanned"] is True  # "Recognise page" is offered
    hits = ok(client.call("edit.find", doc_id=doc, query="21,950"))["matches"]
    assert len(hits) == 1  # search still finds the hidden text
    sel = hits[0]["selection"]
    assert sel["editable"] is False and sel["reason"] == HIDDEN_ON_SCAN
    # a click on it selects no PDF text: the app reads the line from the image instead (ocr.at)
    x, y = _point_in(sel["rect"])
    assert ok(client.call("edit.select", doc_id=doc, page=0, x=x, y=y))["selection"] is None
    # replace all and a direct commit refuse it, and change nothing
    res = ok(client.call("edit.replace_all", doc_id=doc, selections=[sel], text="22,950", dry_run=False))
    assert res["results"][0]["status"] == "unsupported" and res["results"][0]["detail"] == HIDDEN_ON_SCAN
    m = ok(client.call("edit.commit", doc_id=doc, selection=sel, text="22,950"))
    assert m["status"] == "unsupported" and m["edit_id"] is None
    pv = ok(client.call("edit.preview", doc_id=doc, selection=sel, text="22,950", scale=2.0))
    assert pv["status"] == "unsupported" and pv["file"] is None
    assert ok(client.call("edit.history", doc_id=doc))["edits"] == []


def test_app_explains_hidden_text_on_a_page_that_also_has_drawn_text(client, tmp_path):
    doc = ok(client.call("session.open", path=str(searchable_scan(tmp_path, visible="Printed note",
                                                                    name="mixed.pdf"))))["doc_id"]
    assert ok(client.call("page.kind", doc_id=doc, page=0))["scanned"] is False
    sel = ok(client.call("edit.find", doc_id=doc, query="21,950"))["matches"][0]["selection"]
    x, y = _point_in(sel["rect"])
    got = ok(client.call("edit.select", doc_id=doc, page=0, x=x, y=y))["selection"]
    assert got["editable"] is False and got["reason"] == HIDDEN_ON_MIXED
    drawn = ok(client.call("edit.find", doc_id=doc, query="Printed"))["matches"][0]["selection"]
    assert drawn["editable"] is True


@pytest.mark.skipif(find_models() is None or not SANS.exists(), reason="models or test fonts missing")
def test_editing_the_image_keeps_the_hidden_text_in_step(tmp_path):
    d = tmp_path / "fonts"
    d.mkdir()
    (d / SANS.name).symlink_to(SANS)
    c = Client(tmp_path / "cache", {"REGLYPH_FONT_DIRS": str(d)})
    try:
        c.wait(lambda m: m.get("method") == "core.ready")
        c.call("fonts.rebuild", timeout=120)
        src = searchable_scan(tmp_path)
        before = pixels(src)
        doc = ok(c.call("session.open", path=str(src)))["doc_id"]
        sel = ok(c.call("edit.find", doc_id=doc, query="21,950"))["matches"][0]["selection"]
        x, y = _point_in(sel["rect"])
        r = ok(c.call("ocr.at", doc_id=doc, page=0, x=x, y=y, timeout=180))
        assert r["reason"] == "ok", r
        line = r["line"]
        assert "21,950" in line["text"], line["text"]
        new = line["text"].replace("21,950", "22,950")
        assert new != line["text"]
        res = ok(c.call("raster.commit", doc_id=doc, page=0, line=line, text=new,
                        fonts=["SourceHanSansTC-Regular"], timeout=180))
        assert res["status"] == "ok" and res["detail"] == "", res
        # search now finds what the picture shows, and the old figure is gone from it
        assert len(ok(c.call("edit.find", doc_id=doc, query="22,950"))["matches"]) == 1
        assert ok(c.call("edit.find", doc_id=doc, query="21,950"))["matches"] == []
        out = tmp_path / "out.pdf"
        saved = ok(c.call("session.save_as", doc_id=doc, path=str(out), timeout=120))
        assert saved["edits"] == 1
        with pymupdf.open(out) as o:
            text = o[0].get_text()
            assert "22,950" in text and "21,950" not in text and OTHER in text
            assert all(s["type"] == 3 for s in o[0].get_texttrace())  # the layer stays invisible
        assert pixels(out) != before  # ... and the picture changed
        v = ok(c.call("session.verify", doc_id=doc, path=str(out), timeout=180))
        assert v["ok"], v
        # undo puts both back
        ok(c.call("edit.undo", doc_id=doc, timeout=120))
        assert len(ok(c.call("edit.find", doc_id=doc, query="21,950"))["matches"]) == 1
        assert ok(c.call("edit.find", doc_id=doc, query="22,950"))["matches"] == []
    finally:
        c.close()
