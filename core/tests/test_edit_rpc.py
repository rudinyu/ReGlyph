"""Phase 2 over JSON-RPC: the flow the UI uses."""

from __future__ import annotations

import json
import zipfile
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
        # the second core left the first one's scratch files alone: its preview is still
        # there, and its edited page still draws (it failed with "no such file … work/w…_1.pdf")
        assert Path(pv["file"]).exists()
        assert "_r1_" in ok(client.call("page.render_tile", doc_id=doc, page=0, scale=1.5, rev=1))["file"]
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


def test_project_moved_with_its_source_opens(client, testset, tmp_path):
    path, ann = testset["truetype_simple"]
    before = tmp_path / "before"
    before.mkdir()
    src = before / "src.pdf"
    src.write_bytes(path.read_bytes())
    doc = ok(client.call("session.open", path=str(src)))["doc_id"]
    x, y = char_point(ann, 0, TOTAL, "3")
    sel = ok(client.call("edit.select", doc_id=doc, page=0, x=x, y=y))["selection"]
    ok(client.call("edit.commit", doc_id=doc, selection=sel, text="1,000"))
    proj = Path(ok(client.call("project.save", doc_id=doc, path=str(before / "p.reglyph")))["path"])
    ok(client.call("session.close", doc_id=doc))
    with zipfile.ZipFile(proj) as z:
        assert json.loads(z.read("manifest.json"))["source_path"] == "src.pdf"
    after = tmp_path / "after"
    before.rename(after)  # the folder with both files moves (another machine, a renamed folder)
    opened = ok(client.call("project.open", path=str(after / "p.reglyph")))
    assert [e["new_text"] for e in opened["changes"]["history"]["edits"]] == ["NT$ 1,000.00 元"]
    # the source given explicitly (the "locate the moved file" flow) wins over the manifest
    m = client.call("project.open", path=str(after / "p.reglyph"), source_path=str(tmp_path / "gone.pdf"))
    assert m["error"]["code"] == ErrorCode.SOURCE_CHANGED and m["error"]["data"]["reason"] == "missing"


def test_project_without_a_valid_source_hash_is_refused(client, testset, tmp_path):
    """An empty hash used to match every file: a shared project could be pointed at any document."""
    path, ann = testset["truetype_simple"]
    src = tmp_path / "src.pdf"
    src.write_bytes(path.read_bytes())
    other = tmp_path / "other.pdf"
    other.write_bytes(path.read_bytes() + b"\n% another document\n")
    doc = ok(client.call("session.open", path=str(src)))["doc_id"]
    x, y = char_point(ann, 0, TOTAL, "3")
    sel = ok(client.call("edit.select", doc_id=doc, page=0, x=x, y=y))["selection"]
    ok(client.call("edit.commit", doc_id=doc, selection=sel, text="1,000"))
    proj = ok(client.call("project.save", doc_id=doc, path=str(tmp_path / "p.reglyph")))["path"]
    with zipfile.ZipFile(proj) as z:
        manifest, edits = json.loads(z.read("manifest.json")), z.read("edits.jsonl")
    aimed = dict(manifest, source_path="other.pdf")  # same folder, a different file
    for bad in ("", "0" * 16, manifest["source_sha256"][:16], "G" * 64, None, 7, [], manifest["source_sha256"].upper()):
        evil = tmp_path / "evil.reglyph"
        with zipfile.ZipFile(evil, "w") as z:
            z.writestr("manifest.json", json.dumps(dict(aimed, source_sha256=bad)))
            z.writestr("edits.jsonl", edits)
        m = client.call("project.open", path=str(evil))
        assert m["error"]["code"] in (ErrorCode.UNSUPPORTED, ErrorCode.SOURCE_CHANGED), (bad, m)
    gone = {k: v for k, v in aimed.items() if k != "source_sha256"}
    with zipfile.ZipFile(tmp_path / "evil.reglyph", "w") as z:
        z.writestr("manifest.json", json.dumps(gone))
        z.writestr("edits.jsonl", edits)
    assert client.call("project.open", path=str(tmp_path / "evil.reglyph"))["error"]["code"] == ErrorCode.UNSUPPORTED
    # the right hash for the wrong file is the "modified" refusal, never an open
    with zipfile.ZipFile(tmp_path / "evil.reglyph", "w") as z:
        z.writestr("manifest.json", json.dumps(aimed))
        z.writestr("edits.jsonl", edits)
    m = client.call("project.open", path=str(tmp_path / "evil.reglyph"))
    assert m["error"]["code"] == ErrorCode.SOURCE_CHANGED and m["error"]["data"]["reason"] == "modified"
    # the file opened only for that check is closed again: the UI never got its doc_id
    other_id = ok(client.call("session.open", path=str(other)))["doc_id"]
    ok(client.call("session.close", doc_id=other_id))
    m = client.call("project.open", path=str(tmp_path / "evil.reglyph"))
    assert m["error"]["data"]["reason"] == "modified"
    assert client.call("view.set_visible", doc_id=other_id, first=0, last=0)["error"]["code"] == ErrorCode.NOT_FOUND
    # a document the user already had open stays open
    still = ok(client.call("session.open", path=str(other)))["doc_id"]
    assert client.call("project.open", path=str(tmp_path / "evil.reglyph"))["error"]["data"]["reason"] == "modified"
    ok(client.call("view.set_visible", doc_id=still, first=0, last=0))
    # the cache key's 16-digit prefix right, the rest of the hash wrong: still "modified"
    with zipfile.ZipFile(tmp_path / "evil.reglyph", "w") as z:
        z.writestr("manifest.json", json.dumps(dict(manifest, source_sha256=manifest["source_sha256"][:16] + "0" * 48)))
        z.writestr("edits.jsonl", edits)
    m = client.call("project.open", path=str(tmp_path / "evil.reglyph"))
    assert m["error"]["code"] == ErrorCode.SOURCE_CHANGED and m["error"]["data"]["reason"] == "modified", m
    with zipfile.ZipFile(tmp_path / "evil.reglyph", "w") as z:
        z.writestr("manifest.json", "[1, 2]")
        z.writestr("edits.jsonl", edits)
    assert client.call("project.open", path=str(tmp_path / "evil.reglyph"))["error"]["code"] == ErrorCode.UNSUPPORTED


def test_a_reply_holding_a_lone_surrogate_is_still_sent(client, tmp_path):
    """A PDF font name with an invalid UTF-8 byte reached the strict UTF-8 pipe as a lone surrogate:
    the reply was never written and edit.select waited for ever."""
    d = pymupdf.open()
    d.new_page().insert_text((72, 100), "Total 12,345.67", fontsize=14)
    raw = tmp_path / "raw.pdf"
    d.save(str(raw), deflate=False, garbage=0)
    d.close()
    data = raw.read_bytes()
    assert b"/BaseFont/Helv" in data
    bad = tmp_path / "badname.pdf"
    bad.write_bytes(data.replace(b"/BaseFont/Helv", b"/BaseFont/Hel\xf2"))
    info = ok(client.call("session.open", path=str(bad)))
    doc, page_h = info["doc_id"], info["pages"][0]["h"]
    m = client.call("edit.select", doc_id=doc, page=0, x=76, y=page_h - 100, mode="word", timeout=20)
    assert "result" in m, m  # answered, not left waiting
    assert client.call("ping")["result"]["pong"]


def test_a_lone_surrogate_is_sent_as_the_replacement_character():
    import io
    import threading

    from reglyph_core.rpc.server import Server

    raw = io.BytesIO()
    out = io.TextIOWrapper(raw, encoding="utf-8", newline="\n")
    fake = type("S", (), {"_out": out, "_out_lock": threading.Lock()})()
    Server.send(fake, {"font": "Hel\udcf2", "ok": "é"})
    assert json.loads(raw.getvalue()) == {"font": "Hel\ufffd", "ok": "é"}


def test_save_as_never_overwrites_another_open_document(client, testset, tmp_path):
    path, ann = testset["truetype_simple"]
    a, b = tmp_path / "a.pdf", tmp_path / "b.pdf"
    a.write_bytes(path.read_bytes())
    b.write_bytes(path.read_bytes() + b"\n% the other document\n")
    doc_a = ok(client.call("session.open", path=str(a)))["doc_id"]
    ok(client.call("session.open", path=str(b)))
    x, y = char_point(ann, 0, TOTAL, "3")
    sel = ok(client.call("edit.select", doc_id=doc_a, page=0, x=x, y=y))["selection"]
    ok(client.call("edit.commit", doc_id=doc_a, selection=sel, text="1,000"))
    before = b.read_bytes()
    link = tmp_path / "link.pdf"
    link.symlink_to(b)
    for target in (b, tmp_path / "x" / ".." / "b.pdf", link):
        m = client.call("session.save_as", doc_id=doc_a, path=str(target))
        assert m["error"]["code"] == ErrorCode.REFUSED, m
    assert b.read_bytes() == before
    assert ok(client.call("session.save_as", doc_id=doc_a, path=str(tmp_path / "fine.pdf")))["edits"] == 1


def test_startup_deletes_only_the_cores_own_leftovers(tmp_path):
    """REGLYPH_CACHE_DIR may sit beside the user's own files; a folder inside work/ stopped the core.
    Another core may be running on the same cache: what it uses stays."""
    import os

    from reglyph_core.run_dirs import RunDirs

    (tmp_path / "work").mkdir()
    (tmp_path / "previews").mkdir()
    day_old = os.stat(tmp_path).st_mtime - 2 * 24 * 3600
    old = [tmp_path / "work" / "w7f3a_12.pdf", tmp_path / "work" / "w7f3a_3.png",
           tmp_path / "previews" / "preview_0123456789ab.png"]  # left by a version up to 0.1.56
    recent = tmp_path / "work" / "w7f3b_1.pdf"  # such a version may still be running
    theirs = [tmp_path / "work" / "notes.txt", tmp_path / "work" / "thesis.pdf", tmp_path / "previews" / "photo.png"]
    for f in old + theirs + [recent]:
        f.write_bytes(b"x")
    for f in old:
        os.utime(f, (day_old, day_old))
    (tmp_path / "work" / "folder").mkdir()
    (tmp_path / "work" / "folder" / "inside.txt").write_bytes(b"x")
    ended = tmp_path / "work" / "1234abcd5678"  # a run that ended: nobody holds its lock
    ended.mkdir()
    (ended / "w99_2.pdf").write_bytes(b"x")
    (tmp_path / "runs").mkdir()
    (tmp_path / "runs" / "1234abcd5678.lock").write_bytes(b"")
    running = RunDirs(tmp_path)  # another core, still running
    in_use = running.folder("work") / "w55_4.pdf"
    in_use.write_bytes(b"x")
    c = Client(tmp_path / "cache")
    try:
        assert c.wait(lambda m: m.get("method") == "core.ready", 30)
        assert c.call("ping")["result"]["pong"]
    finally:
        c.close()
    assert not any(f.exists() for f in old) and recent.exists()
    assert not ended.exists() and not (tmp_path / "runs" / "1234abcd5678.lock").exists()
    assert in_use.exists()  # the running core's working copy
    assert all(f.exists() for f in theirs) and (tmp_path / "work" / "folder" / "inside.txt").exists()
    running.close()
    from reglyph_core.run_dirs import is_running

    assert not any(is_running(p) for p in (tmp_path / "runs").iterdir())  # every core has ended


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
