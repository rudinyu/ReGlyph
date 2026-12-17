"""Spike B: the sidecar speaks JSON-RPC 2.0 over stdio and renders tiles off the dispatch thread."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from reglyph_core.rpc.protocol import ErrorCode


class Client:
    def __init__(self, cache_dir: Path, extra_env: dict | None = None):
        env = {"REGLYPH_CACHE_DIR": str(cache_dir), "REGLYPH_WORKERS": "2",
               "PATH": "/usr/bin:/bin", "REGLYPH_FONT_SCAN": "0", **(extra_env or {})}
        if os.name == "nt":  # a Windows process needs these to start at all
            keep = ("SYSTEMROOT", "WINDIR", "PATH", "TEMP", "TMP", "USERPROFILE", "LOCALAPPDATA", "APPDATA")
            env.update({k: os.environ[k] for k in keep if k in os.environ})
        self.p = subprocess.Popen([sys.executable, "-m", "reglyph_core.rpc"], stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env,
                                  text=True, encoding="utf-8", errors="replace", bufsize=1)
        self.msgs: list[dict] = []
        self.raw: list[str] = []
        self._id = 0
        self._cv = threading.Condition()
        threading.Thread(target=self._read, daemon=True).start()
        self.log: list[str] = []
        threading.Thread(target=self._read_log, daemon=True).start()

    def _read_log(self):
        # drained so a talkative core cannot fill the pipe and stop; shown on a timeout
        for line in self.p.stderr:
            self.log.append(line)
            del self.log[:-200]

    def _read(self):
        for line in self.p.stdout:
            self.raw.append(line)
            with self._cv:
                self.msgs.append(json.loads(line))
                self._cv.notify_all()

    def send(self, method, **params) -> int:
        self._id += 1
        self.p.stdin.write(json.dumps({"jsonrpc": "2.0", "id": self._id, "method": method,
                                       "params": params}) + "\n")
        self.p.stdin.flush()
        return self._id

    def wait(self, pred, timeout=30):
        end = time.time() + timeout
        with self._cv:
            while True:
                for m in self.msgs:
                    if pred(m):
                        return m
                left = end - time.time()
                if left <= 0:
                    raise TimeoutError(f"no reply in {timeout} s (core exit code {self.p.poll()}); core log:\n"
                                       + "".join(self.log[-40:]))
                self._cv.wait(left)

    def call(self, method, timeout=30, **params):
        i = self.send(method, **params)
        return self.wait(lambda m: m.get("id") == i, timeout)

    def close(self):
        self.p.stdin.close()
        self.p.wait(10)


@pytest.fixture
def client(tmp_path):
    c = Client(tmp_path / "cache")
    c.wait(lambda m: m.get("method") == "core.ready")
    yield c
    c.close()


@pytest.fixture
def pdf(testset):
    return str(testset["cff_identity_h"][0])


def test_ping_and_errors(client):
    assert client.call("ping")["result"]["pong"] is True
    assert client.call("no.such")["error"]["code"] == -32601
    assert client.call("session.open", nope=1)["error"]["code"] == -32602


def test_open_and_render_tile_to_cache_file(client, pdf):
    info = client.call("session.open", path=pdf)["result"]
    assert info["page_count"] == 3 and (info["pages"][0]["w"], info["pages"][0]["h"]) == (595.0, 842.0)
    assert info["pages"][0]["to_user"] == [1.0, 0.0, 0.0, -1.0, 0.0, 842.0]  # view (top-left) -> user (bottom-left)
    doc = info["doc_id"]
    client.call("view.set_visible", doc_id=doc, first=0, last=0)
    r = client.call("page.render_tile", doc_id=doc, page=0, scale=2.0, tx=0, ty=0)["result"]
    data = Path(r["file"]).read_bytes()
    assert data[:8] == b"\x89PNG\r\n\x1a\n" and r["w"] == 1024 and r["h"] == 1024
    again = client.call("page.render_tile", doc_id=doc, page=0, scale=2.0, tx=0, ty=0)["result"]
    assert again["cached"] is True and again["file"] == r["file"]
    # tile at the page edge is clipped to the page
    edge = client.call("page.render_tile", doc_id=doc, page=0, scale=2.0, tx=1, ty=0)["result"]
    assert abs(edge["w"] - (1190 - 1024)) <= 1 and abs(edge["h"] - 1024) <= 1
    corner = client.call("page.render_tile", doc_id=doc, page=0, scale=2.0, tx=1, ty=1)["result"]
    assert abs(corner["w"] - 166) <= 1 and abs(corner["h"] - (1684 - 1024)) <= 1


def test_dispatch_stays_responsive_while_rendering(client, pdf):
    doc = client.call("session.open", path=pdf)["result"]["doc_id"]
    client.call("view.set_visible", doc_id=doc, first=0, last=2)
    ids = [client.send("page.render_tile", doc_id=doc, page=p % 3, scale=6.0, tx=k, ty=0)
           for k in range(3) for p in range(3)]
    t = time.perf_counter()
    client.call("ping")
    ping_ms = (time.perf_counter() - t) * 1000
    for i in ids:
        client.wait(lambda m, i=i: m.get("id") == i)
    assert ping_ms < 50, f"ping took {ping_ms:.1f} ms while renders were queued"


def test_tiles_for_pages_scrolled_away_are_dropped(client, pdf):
    doc = client.call("session.open", path=pdf)["result"]["doc_id"]
    client.call("view.set_visible", doc_id=doc, first=0, last=0)
    # saturate the 2 workers (at most 4 in flight) so later requests wait in the queue
    near = [client.send("page.render_tile", doc_id=doc, page=0, scale=8.0, tx=k, ty=0)
            for k in range(6)]
    far = client.send("page.render_tile", doc_id=doc, page=2, scale=8.0, tx=3, ty=0)
    # the user scrolls away before the far tile reaches a worker
    client.call("view.set_visible", doc_id=doc, first=-10, last=-8)
    m = client.wait(lambda m: m.get("id") == far)
    assert m.get("error", {}).get("code") == -32001
    for i in near:
        client.wait(lambda m, i=i: m.get("id") == i)


def test_stdout_carries_only_json(client, pdf):
    doc = client.call("session.open", path=pdf)["result"]["doc_id"]
    client.call("page.render_tile", doc_id=doc, page=0, scale=1.0)
    for line in client.raw:
        json.loads(line)


HOSTILE_LINES = {
    "array": b"[]",
    "number": b"42",
    "null": b"null",
    "string": b'"x"',
    "deep nesting": b"[" * 200_000,
    "number of 5000 digits": b'{"jsonrpc":"2.0","id":1,"method":"ping","params":{"n":' + b"9" * 5000 + b"}}",
    "id is an object": b'{"jsonrpc":"2.0","id":{"a":1},"method":"session.open","params":{"path":"/x.pdf"}}',
    "id is a list": b'{"jsonrpc":"2.0","id":[1],"method":"session.open","params":{"path":"/x.pdf"}}',
    "id is a float": b'{"jsonrpc":"2.0","id":1.5,"method":"ping","params":{}}',
    "id is a boolean": b'{"jsonrpc":"2.0","id":true,"method":"ping","params":{}}',
    "bytes that are not UTF-8": b'{"jsonrpc":"2.0","id":3,"method":"ui.log","params":{"message":"\xff\xfe"}}',
    "method is a number": b'{"jsonrpc":"2.0","id":2,"method":5}',
    "params is a string": b'{"jsonrpc":"2.0","id":2,"method":"ping","params":"x"}',
}


@pytest.mark.parametrize("name", sorted(HOSTILE_LINES))
def test_malformed_requests_get_an_error_and_the_core_keeps_serving(client, name):
    """Found by exploit testing: each of these used to end the core process."""
    client.p.stdin.buffer.write(HOSTILE_LINES[name] + b"\n")
    client.p.stdin.buffer.flush()
    pong = client.call("ping")
    assert pong.get("result", {}).get("pong") is True, pong
    assert client.p.poll() is None
    # a request that is not valid is answered with an error that has no id to match
    answers = [m for m in client.msgs if m.get("id") is None and "error" in m]
    if name in ("array", "number", "null", "string", "deep nesting", "number of 5000 digits",
                "id is an object", "id is a list", "id is a float", "id is a boolean"):
        assert answers and answers[-1]["error"]["code"] in (ErrorCode.PARSE, ErrorCode.INVALID_REQUEST)



def test_slow_requests_are_timed_without_saying_what_they_were_about(tmp_path, monkeypatch, capfd):
    import time

    from reglyph_core.rpc import protocol as P
    from reglyph_core.rpc import server as srv

    monkeypatch.setenv("REGLYPH_FONT_SCAN", "0")
    s = srv.Server(cache_dir=tmp_path / "cache" / "tiles", workers=1)
    try:
        ctx = srv.RequestContext(s, None)

        def handler(p, c):
            time.sleep(0.12)
            raise srv.RpcFailure(P.ErrorCode.NOT_FOUND, "secret.pdf")

        s._timed("session.open", time.perf_counter() - 0.2, None, handler, P.OpenParams(path="secret.pdf"), ctx)
        s._timed("ping", time.perf_counter(), None, lambda p, c: P.Ok(), P.Empty(), ctx)
    finally:
        s.pool.shutdown(wait=False, cancel_futures=True)
        s.requests.shutdown(wait=False)
    lines = [ln for ln in capfd.readouterr().err.splitlines() if ln.startswith("[time]")]
    assert len(lines) == 1 and " session.open 1" in lines[0] and "waited 2" in lines[0] and "secret" not in lines[0]
