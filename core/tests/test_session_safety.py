"""Design review 2026-12-03 (docs/design-review.md §4.6 #1-#3): edits are
never lost to a copy of the same file, closing waits for work in progress,
and no RPC method can write over a document."""

from __future__ import annotations

import shutil
import threading
import time

import pytest

from reglyph_core.rpc.protocol import ErrorCode
from reglyph_core.session.edit_session import EditSession, SessionError

from .conftest import char_point
from .test_edit_rpc import TOTAL, ok
from .test_rpc import Client


@pytest.fixture
def client(tmp_path):
    c = Client(tmp_path / "cache" / "tiles")
    c.wait(lambda m: m.get("method") == "core.ready")
    yield c
    c.close()


def _edit(c, doc, ann, text):
    x, y = char_point(ann, 0, TOTAL, "3")
    sel = ok(c.call("edit.select", doc_id=doc, page=0, x=x, y=y, mode="word"))["selection"]
    return ok(c.call("edit.commit", doc_id=doc, selection=sel, text=text))


def test_a_copy_of_the_same_file_is_a_document_of_its_own(client, testset, tmp_path):
    src, ann = testset["cff_identity_h"]
    a, b = tmp_path / "a.pdf", tmp_path / "b.pdf"
    shutil.copy(src, a)
    shutil.copy(src, b)
    doc_a = ok(client.call("session.open", path=str(a)))["doc_id"]
    _edit(client, doc_a, ann, "2,000")
    doc_b = ok(client.call("session.open", path=str(b)))["doc_id"]
    assert doc_b != doc_a
    # a's edit is still there and still a's alone
    hist_a = ok(client.call("edit.history", doc_id=doc_a))["edits"]
    assert [e["new_text"] for e in hist_a] == ["NT$ 2,000.00 元"]
    assert ok(client.call("edit.history", doc_id=doc_b))["edits"] == []
    _edit(client, doc_b, ann, "3,000")
    assert [e["new_text"] for e in ok(client.call("edit.history", doc_id=doc_a))["edits"]] == ["NT$ 2,000.00 元"]
    # opening a again finds the same document, with its edit
    assert ok(client.call("session.open", path=str(a)))["doc_id"] == doc_a
    out = tmp_path / "out_a.pdf"
    assert ok(client.call("session.save_as", doc_id=doc_a, path=str(out)))["edits"] == 1


def test_closing_waits_for_work_in_progress_then_refuses(testset, tmp_path):
    src, _ann = testset["cff_identity_h"]
    s = EditSession(src, tmp_path / "work")
    started, release = threading.Event(), threading.Event()

    def busy():
        with s._open():  # an edit, replay or save holding the document
            started.set()
            release.wait(5)

    t = threading.Thread(target=busy)
    t.start()
    started.wait(5)
    closer = threading.Thread(target=s.close)
    closer.start()
    time.sleep(0.2)
    assert closer.is_alive() and not s.closed  # waits for the work to finish
    release.set()
    t.join(5)
    closer.join(5)
    assert s.closed
    with pytest.raises(SessionError) as e:
        s.undo()
    assert e.value.code == "not_found"
    s.close()  # twice is harmless


def test_bench_report_never_overwrites_a_document(client, testset, tmp_path):
    src, _ann = testset["cff_identity_h"]
    doc = tmp_path / "quote.pdf"
    shutil.copy(src, doc)
    before = doc.read_bytes()
    ok(client.call("session.open", path=str(doc)))
    for target in (doc, tmp_path / "report.json"):
        r = client.call("bench.write_report", path=str(target), report={"x": 1})
        assert r["error"]["code"] == ErrorCode.REFUSED
    assert doc.read_bytes() == before and not (tmp_path / "report.json").exists()


def test_bench_report_goes_to_the_file_named_at_start(testset, tmp_path):
    out = tmp_path / "bench.json"
    c = Client(tmp_path / "cache" / "tiles", {"REGLYPH_BENCH_OUT": str(out)})
    try:
        c.wait(lambda m: m.get("method") == "core.ready")
        ok(c.call("bench.write_report", path=str(out), report={"frames": 3}))
        assert '"frames": 3' in out.read_text("utf-8")
    finally:
        c.close()
