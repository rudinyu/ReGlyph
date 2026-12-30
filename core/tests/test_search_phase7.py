"""Phase 7: find (native text, normalised matching), batch replace, CLI."""

from __future__ import annotations

import subprocess
import sys

import pymupdf
import pytest

from reglyph_core.session.edit_session import EditSession
from reglyph_core.text.normalize import for_matching


def test_normalisation_is_one_to_one_and_matching_only():
    s = "NT$ 12,345‑０９ＡＢ　Ｃ"
    n = for_matching(s)
    assert for_matching("\u00ad338") == "-338"  # what some fonts call their hyphen
    assert len(n) == len(s)
    assert n == "nt$ 12,345-09ab c"
    assert for_matching("AbC", case_sensitive=True) == "AbC"


@pytest.fixture(params=["cff_identity_h", "truetype_simple"])
def sess(request, testset, tmp_path):
    path, _ = testset[request.param]
    s = EditSession(path, tmp_path / "work")
    yield s
    s.close()


def test_find_across_pages_case_insensitive(sess):
    matches, truncated = sess.find("qty")
    assert not truncated and len(matches) >= 1
    m = matches[0]
    assert m.selection.text == "Qty" and "數量" in m.context
    x0, y0, x1, y1 = m.selection.rect
    assert x1 > x0 and y1 > y0
    assert sess.find("qty", case_sensitive=True)[0] == []
    # the generated test document repeats its first page layout on later pages
    pages = {m.selection.page for m in sess.find("NT$")[0]}
    assert 0 in pages
    assert sess.find("no such text")[0] == []


def test_a_hyphen_the_font_calls_a_soft_one_is_found_and_typed(tmp_path):
    from reglyph_core.fonts.index import bundled_font_dir

    font = bundled_font_dir() / "LiberationSans-Regular.ttf"
    if not font.exists():
        pytest.skip("bundled fonts not fetched")
    doc = pymupdf.open()
    page = doc.new_page(width=300, height=120)
    page.insert_font(fontname="F0", fontfile=str(font))
    page.insert_text((30, 50), "-338,993.10", fontname="F0", fontsize=14)
    doc.subset_fonts()
    glyph = pymupdf.Font(fontfile=str(font)).has_glyph
    names = "\n".join(f"<{glyph(ord(c)):04x}> <{0xAD if c == '-' else ord(c):04x}>" for c in "-389,.10")
    doc.update_stream(int(doc.xref_get_key(doc[0].get_fonts()[0][0], "ToUnicode")[1].split()[0]),
                      f"begincmap\n1 begincodespacerange\n<0000> <ffff>\nendcodespacerange\n8 beginbfchar\n{names}\n"
                      "endbfchar\nendcmap".encode())
    doc.save(tmp_path / "a.pdf")
    assert pymupdf.open(tmp_path / "a.pdf")[0].get_text().strip() == "\u00ad338,993.10"
    s = EditSession(tmp_path / "a.pdf", tmp_path / "work")
    try:
        (m,), _ = s.find("-338")
        whole = s.select(0, *[(a + b) / 2 for a, b in zip(m.selection.rect[:2], m.selection.rect[2:])], mode="line")
        r, _ = s.commit(whole, "-331,993.10")
        assert r["status"] == "ok" and not r.get("fallback_font")  # drawn with the page's own hyphen
        (m,), _ = s.find("-331,993.10")
        r, _ = s.commit(m.selection, "-331,993.80")
        assert r["status"] == "ok" and len(s.history()["edits"]) == 1  # the same edit, changed
        s.save_as(tmp_path / "b.pdf")
        report = s.verify_saved(tmp_path / "b.pdf")
        assert report["ok"], report
    finally:
        s.close()


def test_replace_all_previews_then_applies_as_one_undo_step(sess, tmp_path):
    matches, _ = sess.find("Price")
    sels = [m.selection for m in matches]
    # "Item": every letter exists in both test subsets (they only hold the glyphs the document uses)
    preview, rep = sess.replace_all(sels, "Item", dry_run=True)
    assert len(preview) == len(sels) and not rep.page_revs
    assert all(r["status"] in ("ok", "missing_glyph", "overflow") for r in preview)
    assert "Price" in sess.doc[0].get_text()  # dry run changed nothing
    ok = [r for r in preview if r["status"] == "ok"]
    results, rep = sess.replace_all(sels, "Item")
    assert sum(r["status"] == "ok" for r in results) == len(ok) >= 1
    assert "單價 Item" in sess.doc[0].get_text()
    assert len(sess.history()["edits"]) == len(ok)
    sess.undo()  # the whole batch at once
    assert "單價 Price" in sess.doc[0].get_text() and sess.history()["edits"] == []
    sess.redo()
    assert "單價 Item" in sess.doc[0].get_text()


def test_several_matches_in_one_operator(sess):
    # "A-20251107" holds three "0"s in one operator
    matches, _ = sess.find("0")
    same_op = {}
    for m in matches:
        same_op.setdefault((m.selection.page, m.selection.op), []).append(m.selection)
    sels = max(same_op.values(), key=len)
    if len(sels) < 2:
        pytest.skip("no operator with two matches in this test file")
    before = sess.editor.op_text(sels[0].page, sels[0].op)
    results, _ = sess.replace_all(sels, "0")  # same glyph: exercises the anchors, changes nothing visible
    assert all(r["status"] == "ok" for r in results)
    assert sess.editor.op_text(sels[0].page, sels[0].op) == before


def test_missing_glyph_matches_are_reported_not_applied(testset, tmp_path):
    path, _ = testset["cff_identity_h"]
    s = EditSession(path, tmp_path / "work")
    sels = [m.selection for m in s.find("Qty")[0]]
    results, rep = s.replace_all(sels, "Q9")  # no "9" in this subset (and no font index)
    assert all(r["status"] == "missing_glyph" for r in results) and not rep.page_revs
    s.close()


# ---------------------------------------------------------------- CLI


def run_cli(*args):
    return subprocess.run([sys.executable, "-m", "reglyph_core.cli", *args], capture_output=True, text=True)


def test_cli_find_and_replace(testset, tmp_path):
    path, _ = testset["truetype_simple"]
    r = run_cli("find", str(path), "price")
    assert r.returncode == 0 and "Price" in r.stdout
    out = tmp_path / "out.pdf"
    r = run_cli("edit", str(path), "--find", "Price", "--replace", "Cost", "-o", str(out))
    assert r.returncode == 0, r.stderr
    assert "單價 Cost" in pymupdf.open(str(out))[0].get_text()
    # never the original
    r = run_cli("edit", str(path), "--find", "Price", "--replace", "Cost", "-o", str(path))
    assert r.returncode == 1 and "original" in r.stderr
    # dry run writes nothing
    out2 = tmp_path / "dry.pdf"
    r = run_cli("edit", str(path), "--find", "Price", "--replace", "Cost", "-o", str(out2), "--dry-run")
    assert r.returncode == 0 and not out2.exists() and "ok" in r.stdout


def test_cli_reports_skipped_matches(testset, tmp_path):
    path, _ = testset["cff_identity_h"]
    out = tmp_path / "out.pdf"
    r = run_cli("edit", str(path), "--find", "Qty", "--replace", "Q9", "-o", str(out), "--no-font-index")
    assert r.returncode == 2 and "missing_glyph" in r.stdout and not out.exists()


def test_find_and_replace_over_rpc(testset, tmp_path):
    from .test_rpc import Client

    path, _ = testset["truetype_simple"]
    c = Client(tmp_path / "cache" / "tiles")
    try:
        c.wait(lambda m: m.get("method") == "core.ready")
        doc = c.call("session.open", path=str(path))["result"]["doc_id"]
        found = c.call("edit.find", doc_id=doc, query="price")["result"]
        sels = [m["selection"] for m in found["matches"]]
        assert sels and all(s["text"] == "Price" for s in sels)
        dry = c.call("edit.replace_all", doc_id=doc, selections=sels, text="Cost")["result"]
        assert dry["changes"] is None and all(r["status"] == "ok" for r in dry["results"])
        done = c.call("edit.replace_all", doc_id=doc, selections=sels, text="Cost", dry_run=False)["result"]
        assert len(done["changes"]["history"]["edits"]) == len(sels)
        assert all(r["edit_id"] for r in done["results"])
        undo = c.call("edit.undo", doc_id=doc)["result"]
        assert undo["history"]["edits"] == []
    finally:
        c.close()
