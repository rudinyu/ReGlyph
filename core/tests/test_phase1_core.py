"""Phase 1: protocol validation, open errors, cancellation, tile cache cap."""

from __future__ import annotations

import os
import time
from pathlib import Path

import pymupdf
import pytest

from reglyph_core.document.opener import content_key
from reglyph_core.rpc import protocol as P
from reglyph_core.workers.tile_cache import TileCache

from .test_rpc import Client


@pytest.fixture
def client(tmp_path):
    c = Client(tmp_path / "cache")
    ready = c.wait(lambda m: m.get("method") == "core.ready")
    assert ready["params"]["version"] and ready["params"]["render_workers"] == 2
    yield c
    c.close()


def _pdf(path: Path, pages: int = 2, **save) -> Path:
    d = pymupdf.open()
    for i in range(pages):
        d.new_page(width=300, height=400).insert_text((40, 60), f"page {i + 1}")
    d.save(str(path), **save)
    d.close()
    return path


def err(m):
    return m.get("error", {}).get("code")


# ---------------------------------------------------------------- protocol


def test_every_method_has_a_handler_and_models():
    from reglyph_core.rpc.server import Server

    for name, m in P.METHODS.items():
        assert hasattr(Server, "rpc_" + name.replace(".", "_")), name
        assert issubclass(m.params, P.Model) and issubclass(m.result, P.Model)


def test_params_are_validated(client, tmp_path):
    assert err(client.call("session.open", nope=1)) == P.ErrorCode.INVALID_PARAMS
    doc = client.call("session.open", path=str(_pdf(tmp_path / "a.pdf")))["result"]["doc_id"]
    bad = client.call("page.render_tile", doc_id=doc, page=0, scale=-1)
    assert err(bad) == P.ErrorCode.INVALID_PARAMS and "scale" in bad["error"]["message"]
    assert err(client.call("page.render_tile", doc_id=doc, page=9, scale=1)) == P.ErrorCode.INVALID_PARAMS
    assert err(client.call("view.set_visible", doc_id="nope", first=0, last=1)) == P.ErrorCode.NOT_FOUND


# ---------------------------------------------------------------- open


def test_open_reports_document_info(client, tmp_path):
    info = client.call("session.open", path=str(_pdf(tmp_path / "doc.pdf", 3)))["result"]
    assert info["name"] == "doc.pdf" and info["kind"] == "pdf" and info["page_count"] == 3
    assert (info["pages"][0]["w"], info["pages"][0]["h"]) == (300.0, 400.0) and info["is_signed"] is False
    assert info["file_bytes"] == (tmp_path / "doc.pdf").stat().st_size
    # the same file again -> the same document; a copy (same bytes, another
    # file) -> a document of its own, so neither takes over the other's edits
    assert client.call("session.open", path=str(tmp_path / "doc.pdf"))["result"]["doc_id"] == info["doc_id"]
    (tmp_path / "copy.pdf").write_bytes((tmp_path / "doc.pdf").read_bytes())
    again = client.call("session.open", path=str(tmp_path / "copy.pdf"))["result"]
    assert again["doc_id"] != info["doc_id"] and again["name"] == "copy.pdf"
    assert again["doc_id"].split("_")[0] == info["doc_id"].split("_")[0]  # same content key (shared tile cache)


def test_open_image(client, tmp_path):
    pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 200, 100), False)
    pix.clear_with(255)
    pix.save(str(tmp_path / "scan.png"))
    m = client.call("session.open", path=str(tmp_path / "scan.png"))
    assert "result" in m, m
    info = m["result"]
    assert info["kind"] == "image" and info["page_count"] == 1
    r = client.call("page.render_tile", doc_id=info["doc_id"], page=0, scale=1.0)["result"]
    assert Path(r["file"]).exists()


def test_open_errors(client, tmp_path):
    assert err(client.call("session.open", path=str(tmp_path / "missing.pdf"))) == P.ErrorCode.NOT_FOUND
    (tmp_path / "notes.txt").write_text("hello")
    m = client.call("session.open", path=str(tmp_path / "notes.txt"))
    assert err(m) == P.ErrorCode.UNSUPPORTED and m["error"]["data"] == {"suffix": ".txt"}
    (tmp_path / "broken.pdf").write_bytes(b"%PDF-1.7\nnot really a pdf")
    assert err(client.call("session.open", path=str(tmp_path / "broken.pdf"))) == P.ErrorCode.UNSUPPORTED
    locked = _pdf(tmp_path / "locked.pdf", encryption=pymupdf.PDF_ENCRYPT_AES_256,
                  user_pw="u", owner_pw="o")
    assert err(client.call("session.open", path=str(locked))) == P.ErrorCode.NEEDS_PASSWORD


def test_close_drops_queued_tiles(client, tmp_path):
    doc = client.call("session.open", path=str(_pdf(tmp_path / "a.pdf", 3)))["result"]["doc_id"]
    client.call("view.set_visible", doc_id=doc, first=0, last=2)
    ids = [client.send("page.render_tile", doc_id=doc, page=p, scale=8.0, tx=0, ty=0) for p in range(3)
           for _ in range(1)] + [client.send("page.render_tile", doc_id=doc, page=2, scale=8.0, tx=k, ty=1)
                                for k in range(4)]
    client.call("session.close", doc_id=doc)
    codes = [err(client.wait(lambda m, i=i: m.get("id") == i)) for i in ids]
    assert all(c in (None, P.ErrorCode.STALE) for c in codes)
    assert err(client.call("view.set_visible", doc_id=doc, first=0, last=0)) == P.ErrorCode.NOT_FOUND


# ---------------------------------------------------------------- cancel / progress


def test_cancel_queued_tile(client, tmp_path):
    doc = client.call("session.open", path=str(_pdf(tmp_path / "a.pdf")))["result"]["doc_id"]
    client.call("view.set_visible", doc_id=doc, first=0, last=1)
    busy = [client.send("page.render_tile", doc_id=doc, page=0, scale=12.0, tx=k, ty=0) for k in range(4)]
    victim = client.send("page.render_tile", doc_id=doc, page=1, scale=12.0, tx=3, ty=3)
    res = client.call("rpc.cancel", id=victim)["result"]
    m = client.wait(lambda m: m.get("id") == victim)
    if res["cancelled"]:
        assert err(m) == P.ErrorCode.CANCELLED
    else:  # it reached a worker first; then it must have rendered normally
        assert "result" in m
    for i in busy:
        client.wait(lambda m, i=i: m.get("id") == i)
    assert client.call("rpc.cancel", id=99999)["result"]["cancelled"] is False


def test_content_key_progress_and_cancel(tmp_path):
    f = tmp_path / "big.bin"
    f.write_bytes(os.urandom(70 * 1024 * 1024))
    seen = []
    key = content_key(f, lambda d, t: seen.append((d, t)))
    assert len(key) == 16 and seen and seen[-1][1] == f.stat().st_size
    assert all(a[0] < b[0] for a, b in zip(seen, seen[1:]))
    with pytest.raises(P.RpcFailure) as e:
        content_key(f, cancelled=lambda: True)
    assert e.value.code == P.ErrorCode.CANCELLED


# ---------------------------------------------------------------- tile cache


def _tile(cache: TileCache, doc: str, name: str, size: int, age: float) -> Path:
    p = cache.root / doc / name
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(b"x" * size)
    t = time.time() - age
    os.utime(p, (t, t))
    return p


def test_tile_cache_evicts_least_recently_used(tmp_path):
    cache = TileCache(tmp_path, limit_bytes=10_000)
    old = _tile(cache, "a", "old.png", 4000, age=300)
    mid = _tile(cache, "a", "mid.png", 4000, age=200)
    new = _tile(cache, "b", "new.png", 4000, age=100)
    assert cache.hit("a/old.png") == old  # touching makes it the most recent
    freed = cache.evict()  # 12 000 bytes -> low-water mark 8 000: one tile goes
    assert freed == 4000 and old.exists() and not mid.exists() and new.exists()
    assert cache.total_bytes == 8000
    cache.limit = 4000
    cache.evict()  # -> 3 200: both remaining tiles go, empty doc folders are removed
    assert not old.exists() and not new.exists() and not (tmp_path / "a").exists()


def test_tile_cache_keeps_open_documents_longest(tmp_path):
    cache = TileCache(tmp_path, limit_bytes=10_000)
    open_doc = _tile(cache, "open", "t.png", 4000, age=900)
    other1 = _tile(cache, "x", "t1.png", 4000, age=10)
    other2 = _tile(cache, "x", "t2.png", 4000, age=5)
    cache.evict(protect={"open"})
    assert open_doc.exists() and not other1.exists() and other2.exists()


def test_tile_cache_background_eviction_and_tmp_sweep(tmp_path):
    cache = TileCache(tmp_path, limit_bytes=10_000, protect=lambda: set())
    for i in range(3):
        _tile(cache, "d", f"{i}.png", 4000, age=100 - i)
    stale_tmp = _tile(cache, "d", "x.png.123.tmp", 50, age=7200)
    cache.added(12_000)
    for _ in range(100):
        if cache.total_bytes <= 8000:
            break
        time.sleep(0.02)
    assert cache.total_bytes <= 8000 and stale_tmp.exists()  # tmp files are not counted
    cache.sweep_tmp()
    assert not stale_tmp.exists()


def test_worker_closes_least_recent_documents(tmp_path):
    from reglyph_core.workers import tiles

    tiles._docs.clear()
    paths = [str(_pdf(tmp_path / f"{i}.pdf", 1)) for i in range(tiles.MAX_OPEN_DOCS + 2)]
    for p in paths:
        tiles.warm(p)
    tiles.warm(paths[2])  # recently used again
    kept = [k[0] for k in tiles._docs]
    assert kept[-1] == paths[2] and len(tiles._docs) == tiles.MAX_OPEN_DOCS
    assert paths[0] not in kept and paths[1] not in kept
    for d in tiles._docs.values():
        d.close()
    tiles._docs.clear()


# ---------------------------------------------------------------- process lifetime


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


def _children(pid: int) -> list[int]:
    import subprocess

    out = subprocess.run(["pgrep", "-P", str(pid)], capture_output=True, text=True).stdout
    return [int(x) for x in out.split()]


@pytest.mark.skipif(os.name == "nt", reason="uses pgrep and SIGKILL")
def test_render_workers_exit_when_the_core_is_killed(tmp_path):
    import signal

    c = Client(tmp_path / "cache")
    c.wait(lambda m: m.get("method") == "core.ready")
    doc = c.call("session.open", path=str(_pdf(tmp_path / "a.pdf")))["result"]["doc_id"]
    c.call("view.set_visible", doc_id=doc, first=0, last=0)
    assert "result" in c.call("page.render_tile", doc_id=doc, page=0, scale=1.0)
    kids = _children(c.p.pid)
    assert len(kids) >= 2  # render workers (+ multiprocessing resource tracker)
    os.kill(c.p.pid, signal.SIGKILL)  # a crash: the core cannot clean up
    c.p.wait(5)
    deadline = time.time() + 5
    while time.time() < deadline and any(_alive(k) for k in kids):
        time.sleep(0.1)
    assert not [k for k in kids if _alive(k)], "orphaned core processes"


@pytest.mark.skipif(os.name == "nt", reason="uses pgrep")
def test_core_exits_cleanly_when_stdin_closes(tmp_path):
    c = Client(tmp_path / "cache")
    c.wait(lambda m: m.get("method") == "core.ready")
    doc = c.call("session.open", path=str(_pdf(tmp_path / "a.pdf")))["result"]["doc_id"]
    c.call("view.set_visible", doc_id=doc, first=0, last=0)
    c.call("page.render_tile", doc_id=doc, page=0, scale=1.0)
    kids = _children(c.p.pid)
    t = time.time()
    c.p.stdin.close()  # what the shell does on quit
    assert c.p.wait(2) == 0 and time.time() - t < 2
    deadline = time.time() + 3
    while time.time() < deadline and any(_alive(k) for k in kids):
        time.sleep(0.1)
    assert not [k for k in kids if _alive(k)]


def test_tile_png_is_lossless_gray_and_color():
    import numpy as np
    import pymupdf

    from reglyph_core.workers.tiles import encode_png

    doc = pymupdf.open()
    page = doc.new_page(width=200, height=100)
    page.insert_text((10, 40), "Gray text 123", fontsize=18)
    gray = page.get_pixmap(alpha=False)
    data = encode_png(gray)
    back = pymupdf.Pixmap(data)
    assert back.n == 1  # written as 8-bit gray
    a = np.frombuffer(gray.samples, np.uint8).reshape(gray.h, gray.w, 3)[:, :, 0]
    assert np.array_equal(np.frombuffer(back.samples, np.uint8).reshape(back.h, back.w), a)

    page.draw_rect(pymupdf.Rect(150, 10, 190, 50), color=(1, 0, 0), fill=(1, 0, 0))
    color = page.get_pixmap(alpha=False)
    back = pymupdf.Pixmap(encode_png(color))
    assert back.n == 3 and back.samples == color.samples
