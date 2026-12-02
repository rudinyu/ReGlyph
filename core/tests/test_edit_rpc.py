"""Phase 2 over JSON-RPC: the flow the UI uses."""

from __future__ import annotations

from pathlib import Path

import pymupdf
import pytest

from reglyph_core.rpc.protocol import ErrorCode

from .conftest import char_point
from .test_rpc import Client

TOTAL = "合計金額 NT$ 12,345.67 元"


@pytest.fixture
def client(tmp_path):
    c = Client(tmp_path / "cache" / "tiles")
    c.wait(lambda m: m.get("method") == "core.ready")
    yield c
    c.close()


def ok(m):
    assert "result" in m, m
    return m["result"]


def test_edit_flow(client, testset, tmp_path):
    path, ann = testset["cff_identity_h"]
    info = ok(client.call("session.open", path=str(path)))
    doc = info["doc_id"]
    x, y = char_point(ann, 0, TOTAL, "3")
    sel = ok(client.call("edit.select", doc_id=doc, page=0, x=x, y=y, mode="word"))["selection"]
    assert sel["text"] == "NT$ 12,345.67 元" and sel["kind"] == "number"

    pv = ok(client.call("edit.preview", doc_id=doc, selection=sel, text="2,000"))
    assert pv["status"] == "ok" and pv["text"] == "NT$ 2,000.00 元" and Path(pv["file"]).exists()

    bad = ok(client.call("edit.commit", doc_id=doc, selection=sel, text="NT$ 99 元"))
    assert bad["status"] == "missing_glyph" and bad["changes"]["page_revs"] == {}

    res = ok(client.call("edit.commit", doc_id=doc, selection=sel, text="2,000"))
    assert res["status"] == "ok" and res["changes"]["page_revs"] == {"0": 1}
    assert res["changes"]["history"]["edits"][0]["new_text"] == "NT$ 2,000.00 元"

    # tiles: the old revision is stale, the new one renders the edit
    client.call("view.set_visible", doc_id=doc, first=0, last=0)
    assert client.call("page.render_tile", doc_id=doc, page=0, scale=1.0, rev=0)["error"]["code"] == ErrorCode.STALE
    t = ok(client.call("page.render_tile", doc_id=doc, page=0, scale=1.0, rev=1))
    assert "_r1_" in t["file"]

    # a new run restarts revisions at 1: it must not be served the tiles of this run's edit
    other = Client(tmp_path / "cache" / "tiles")
    try:
        other.wait(lambda m: m.get("method") == "core.ready")
        doc2 = ok(other.call("session.open", path=str(path)))["doc_id"]
        sel2 = ok(other.call("edit.select", doc_id=doc2, page=0, x=x, y=y, mode="word"))["selection"]
        assert ok(other.call("edit.commit", doc_id=doc2, selection=sel2, text="3,000"))["changes"]["page_revs"] == {"0": 1}
        other.call("view.set_visible", doc_id=doc2, first=0, last=0)
        t2 = ok(other.call("page.render_tile", doc_id=doc2, page=0, scale=1.0, rev=1))
        assert t2["file"] != t["file"] and not t2.get("cached")
    finally:
        other.close()

    out = tmp_path / "out.pdf"
    rep = ok(client.call("session.save_as", doc_id=doc, path=str(out)))
    assert rep["edits"] == 1 and rep["xmp"]
    assert "NT$ 2,000.00 元" in pymupdf.open(str(out))[0].get_text()
    refused = client.call("session.save_as", doc_id=doc, path=str(path))
    assert refused["error"]["code"] == ErrorCode.REFUSED

    proj = ok(client.call("project.save", doc_id=doc, path=str(tmp_path / "p")))["path"]
    undo = ok(client.call("edit.undo", doc_id=doc))
    assert undo["page_revs"] == {"0": 2} and undo["history"]["edits"] == [] and undo["history"]["can_redo"]

    opened = ok(client.call("project.open", path=proj))
    assert opened["info"]["doc_id"] == doc
    assert [e["new_text"] for e in opened["changes"]["history"]["edits"]] == ["NT$ 2,000.00 元"]


def test_signed_document_needs_acknowledgement(client, testset, tmp_path):
    path, ann = testset["truetype_simple"]
    signed = tmp_path / "signed.pdf"
    with pymupdf.open(str(path)) as d:
        d.xref_set_key(d.pdf_catalog(), "AcroForm", "<< /Fields [] /SigFlags 3 >>")
        d.save(str(signed))
    info = ok(client.call("session.open", path=str(signed)))
    assert info["is_signed"]
    x, y = char_point(ann, 0, TOTAL, "3")
    sel = ok(client.call("edit.select", doc_id=info["doc_id"], page=0, x=x, y=y))["selection"]
    m = client.call("edit.commit", doc_id=info["doc_id"], selection=sel, text="1,000")
    assert m["error"]["code"] == ErrorCode.SIGNATURE_NOT_ACKNOWLEDGED
    res = ok(client.call("edit.commit", doc_id=info["doc_id"], selection=sel, text="1,000",
                         acknowledge_signature=True))
    assert res["status"] == "ok"


def test_project_with_modified_source_is_refused(client, testset, tmp_path):
    path, ann = testset["truetype_simple"]
    src = tmp_path / "src.pdf"
    src.write_bytes(path.read_bytes())
    doc = ok(client.call("session.open", path=str(src)))["doc_id"]
    x, y = char_point(ann, 0, TOTAL, "3")
    sel = ok(client.call("edit.select", doc_id=doc, page=0, x=x, y=y))["selection"]
    ok(client.call("edit.commit", doc_id=doc, selection=sel, text="1,000"))
    proj = ok(client.call("project.save", doc_id=doc, path=str(tmp_path / "p.reglyph")))["path"]
    src.write_bytes(src.read_bytes() + b"\n% changed\n")
    m = client.call("project.open", path=proj)
    assert m["error"]["code"] == ErrorCode.SOURCE_CHANGED and m["error"]["data"]["reason"] == "modified"


def test_images_have_no_native_text_selection(client, tmp_path):
    # image text is selected through OCR (ocr.at) and edited with raster.* (phase 6)
    pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 50, 50), False)
    pix.clear_with(255)
    pix.save(str(tmp_path / "a.png"))
    doc = ok(client.call("session.open", path=str(tmp_path / "a.png")))["doc_id"]
    assert ok(client.call("edit.select", doc_id=doc, page=0, x=10, y=10))["selection"] is None


def test_unsaved_edits_survive_a_core_that_was_killed(testset, tmp_path):
    """A quit that bypasses the app (AppleScript, logout, crash) must not lose edits:
    the next run offers them back."""
    import signal

    path, ann = testset["truetype_simple"]
    cache = tmp_path / "cache" / "tiles"
    c = Client(cache)
    c.wait(lambda m: m.get("method") == "core.ready")
    doc = ok(c.call("session.open", path=str(path)))["doc_id"]
    x, y = char_point(ann, 0, TOTAL, "3")
    sel = ok(c.call("edit.select", doc_id=doc, page=0, x=x, y=y))["selection"]
    ok(c.call("edit.commit", doc_id=doc, selection=sel, text="1,000"))
    c.p.send_signal(signal.SIGKILL)  # no chance to save anything
    c.p.wait(5)

    c2 = Client(cache)
    try:
        c2.wait(lambda m: m.get("method") == "core.ready")
        info = ok(c2.call("session.open", path=str(path)))
        assert info["recovery_edits"] == 1
        ch = ok(c2.call("project.recover", doc_id=info["doc_id"]))
        assert [e["new_text"] for e in ch["history"]["edits"]] == ["NT$ 1,000.00 元"]
        out = tmp_path / "recovered.pdf"
        ok(c2.call("session.save_as", doc_id=info["doc_id"], path=str(out)))
        assert "NT$ 1,000.00 元" in pymupdf.open(str(out))[0].get_text()
        # saved: nothing left to recover
        again = ok(c2.call("session.open", path=str(path)))
        assert again["recovery_edits"] == 0
    finally:
        c2.close()


def test_discarding_recovery(testset, tmp_path):
    path, ann = testset["truetype_simple"]
    cache = tmp_path / "cache" / "tiles"
    c = Client(cache)
    c.wait(lambda m: m.get("method") == "core.ready")
    doc = ok(c.call("session.open", path=str(path)))["doc_id"]
    x, y = char_point(ann, 0, TOTAL, "3")
    sel = ok(c.call("edit.select", doc_id=doc, page=0, x=x, y=y))["selection"]
    ok(c.call("edit.commit", doc_id=doc, selection=sel, text="1,000"))
    c.close()
    c2 = Client(cache)
    try:
        c2.wait(lambda m: m.get("method") == "core.ready")
        info = ok(c2.call("session.open", path=str(path)))
        assert info["recovery_edits"] == 1
        ok(c2.call("project.discard_recovery", doc_id=info["doc_id"]))
    finally:
        c2.close()
    c3 = Client(cache)
    try:
        c3.wait(lambda m: m.get("method") == "core.ready")
        assert ok(c3.call("session.open", path=str(path)))["recovery_edits"] == 0
    finally:
        c3.close()
