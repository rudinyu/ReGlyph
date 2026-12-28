"""The OCR result cache: bounded, kept when a request is cancelled, and pages of a
mixed PDF judged one by one. None of these needs the OCR models."""

from __future__ import annotations

import concurrent.futures as cf
import os
import threading
import time
from types import SimpleNamespace

import pymupdf
import pytest

from reglyph_core.ocr.choose import LanguageTally
from reglyph_core.rpc import protocol as P
from reglyph_core.rpc.protocol import RpcFailure
from reglyph_core.rpc.server import RequestContext, Server, _Doc, prune_ocr_cache
from reglyph_core.workers.ocr import _char


def _file(folder, name: str, size: int, age_s: float):
    f = folder / name
    f.write_bytes(b"x" * size)
    t = time.time() - age_s
    os.utime(f, (t, t))
    return f


def test_the_least_recently_used_results_go_first(tmp_path):
    old = _file(tmp_path, "a" * 20 + ".json", 400, 300)
    mid = _file(tmp_path, "b" * 20 + ".json", 400, 200)
    new = _file(tmp_path, "c" * 20 + ".json", 400, 100)
    tmp = _file(tmp_path, "d" * 20 + ".tmp", 10, 50)  # a write cut short
    other = _file(tmp_path, "notes.json", 5000, 999)  # not the core's: never touched
    assert prune_ocr_cache(tmp_path, 900) == 2
    assert not old.exists() and not tmp.exists()
    assert mid.exists() and new.exists() and other.exists()
    assert prune_ocr_cache(tmp_path, 10_000) == 0


@pytest.fixture
def server(tmp_path, monkeypatch):
    monkeypatch.setenv("REGLYPH_FONT_SCAN", "0")
    s = Server(cache_dir=tmp_path / "cache" / "tiles", workers=1, ocr_cache_limit_bytes=1 << 20)
    yield s
    s.pool.shutdown(wait=False, cancel_futures=True)
    s.requests.shutdown(wait=False)
    s.ocr_requests.shutdown(wait=False)


class _Pool:
    """Stands in for the OCR process pool: the test decides when the page is read."""

    def __init__(self):
        self.future: cf.Future = cf.Future()

    def submit(self, fn, *args, priority=None):
        return self.future


def _cancelled_ctx(server) -> RequestContext:
    ctx = RequestContext(server, None)
    ctx._cancel.set()
    return ctx


def _doc(path: str) -> _Doc:
    return _Doc("d", path, "k" * 16, [(612.0, 792.0, [1, 0, 0, 1, 0, 0], [1, 0, 0, 1, 0, 0])])


def test_a_cancelled_page_is_still_kept_when_it_arrives(server, tmp_path):
    pool = _Pool()
    server._read_page = lambda *args: pool.future
    d = _doc(str(tmp_path / "a.pdf"))
    cache = server._ocr_cache_path(d, 0, "m")
    with pytest.raises(RpcFailure):
        server._ocr_page_to(d, d.path, 0, cache, _cancelled_ctx(server))
    assert not cache.exists()
    pool.future.set_result({"lines": [{"text": "hello"}]})
    assert server._read_ocr_cache(SimpleNamespace(script=LanguageTally(), script_from=set()), cache) == {"lines": [{"text": "hello"}]}


def test_a_page_being_read_is_not_queued_again(server, tmp_path):
    """Typing cancels the last preview and asks again: the page was read once per letter."""
    pool = _Pool()
    asked = []
    server._read_page = lambda *args: asked.append(args) or pool.future
    d = _doc(str(tmp_path / "a.pdf"))
    cache = server._ocr_cache_path(d, 0, "m")
    for _ in range(4):
        with pytest.raises(RpcFailure):
            server._ocr_page_to(d, d.path, 0, cache, _cancelled_ctx(server))
    assert len(asked) == 1
    pool.future.set_result({"lines": []})
    server._ocr_page_to(d, d.path, 0, cache, RequestContext(server, None))
    assert len(asked) == 2  # that one is over: asked for again, the page is read again


def test_a_cancelled_click_leaves_the_queue(server):
    pool = _Pool()
    server._ocr = lambda: pool
    with pytest.raises(RpcFailure):
        server._ocr_click(_cancelled_ctx(server), print)
    assert pool.future.cancelled()


def test_a_cancelled_result_is_dropped_when_the_page_changed_meanwhile(server, tmp_path):
    class Session:  # an edit session whose page 0 gets edited while OCR runs
        work_path = tmp_path / "work.pdf"
        page_rev = {0: 1}
        token = "t"

        def page_state(self, page):
            return f"edits {self.page_rev[page]}"

    pool = _Pool()
    server._read_page = lambda *args: pool.future
    d = _doc(str(tmp_path / "a.pdf"))
    d.session = Session()
    cache = server._ocr_cache_path(d, 0, "m")
    with pytest.raises(RpcFailure):
        server._ocr_page_to(d, d.render_path, 0, cache, _cancelled_ctx(server))
    Session.page_rev = {0: 2}
    pool.future.set_result({"lines": []})
    assert not cache.exists()


def test_pages_of_a_mixed_pdf_are_judged_one_by_one(server, tmp_path):
    png = tmp_path / "scan.png"
    pymupdf.Pixmap(pymupdf.csRGB, 200, 100, b"\xf0" * (200 * 100 * 3), False).save(str(png))
    doc = pymupdf.open()
    doc.new_page().insert_text((72, 72), "Native text", fontname="helv")
    doc.new_page().insert_image(pymupdf.Rect(0, 0, 595, 842), filename=str(png))
    src = tmp_path / "mixed.pdf"
    doc.save(src)
    d = _doc(str(src))
    assert server._image_page(d, 0) is False
    assert server._image_page(d, 1) is True


def test_the_pipelines_own_flags_reach_the_cache():
    assert _char("、", [], 0.5, ("restored_punctuation",), ("，",)) == {
        "char": "、", "quad": [], "confidence": 0.5, "flags": ["restored_punctuation"], "alternatives": ["，"]}
    assert _char("a", [], 0.9, (), ()) == {"char": "a", "quad": [], "confidence": 0.9}


def test_quick_requests_do_not_wait_behind_requests_that_wait_for_ocr(server):
    gate, replies = threading.Event(), {}
    server.rpc_ocr_at = lambda p, ctx: gate.wait(30) and None
    server.rpc_edit_select = lambda p, ctx: P.SelectResult(selection=None)
    server.reply = lambda mid, result=None, error=None: replies.__setitem__(mid, error or result)
    for i in range(8):  # more than the threads quick requests have
        server.dispatch({"jsonrpc": "2.0", "id": f"ocr{i}", "method": "ocr.at",
                         "params": {"doc_id": "d", "page": 0, "x": 1, "y": 1}})
    server.dispatch({"jsonrpc": "2.0", "id": "quick", "method": "edit.select",
                     "params": {"doc_id": "d", "page": 0, "x": 1, "y": 1}})
    for _ in range(200):
        if "quick" in replies:
            break
        time.sleep(0.01)
    gate.set()
    assert "quick" in replies


def test_a_page_read_before_tells_what_the_document_is_written_in(server, tmp_path):
    """Opened again, its script was unknown, and fonts of every language were compared."""
    pool = _Pool()
    server._read_page = lambda *args: pool.future
    page = {"lines": [{"text": "請於三個月內辦理報關與貨物驗收"}, {"text": "發票號碼與訂單"}]}
    first = _doc(str(tmp_path / "a.pdf"))
    cache = server._ocr_cache_path(first, 0, "m")
    pool.future.set_result(page)
    server._ocr_page_to(first, first.path, 0, cache, RequestContext(server, None))
    again = _doc(str(tmp_path / "a.pdf"))
    assert again.script.script == "und"
    for _ in range(2):  # counted once, however often it is asked for
        server._read_ocr_cache(again, cache)
    assert again.script == first.script and again.script.script == "zh-Hant"
