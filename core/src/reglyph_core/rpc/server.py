"""JSON-RPC 2.0 server over stdio (newline-delimited JSON), run as the Tauri sidecar.

Threads:
* dispatch (main): reads stdin, answers cheap methods inline, queues renders.
  It never renders or does other heavy work (architecture plan, hard rule).
* scheduler: feeds tile requests to the worker process pool, nearest to the
  visible range first, and drops requests for pages that scrolled away.

stdout carries only JSON-RPC messages; logs go to stderr.
"""

from __future__ import annotations

import concurrent.futures as cf
import hashlib
import json
import multiprocessing as mp
import os
import sys
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

from ..workers.tiles import TileSpec, render_tile, warm

ERR_PARSE, ERR_METHOD, ERR_PARAMS, ERR_INTERNAL = -32700, -32601, -32602, -32603
ERR_STALE = -32001  # tile no longer near the viewport; dropped without rendering


def default_cache_dir() -> Path:
    if sys.platform == "darwin":
        base = Path.home() / "Library" / "Caches"
    elif os.name == "nt":
        base = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local"))
    else:
        base = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache"))
    return base / "ReGlyph" / "tiles"


@dataclass
class _Doc:
    doc_id: str
    path: str
    key: str
    pages: list[tuple[float, float]]
    visible: tuple[int, int] = (0, 0)


@dataclass(order=True)
class _Req:
    prio: tuple
    seq: int
    msg_id: object = field(compare=False)
    spec: TileSpec = field(compare=False)
    doc_id: str = field(compare=False)


class Server:
    def __init__(self, cache_dir: Path | None = None, workers: int | None = None, out=None):
        self._out = out or sys.stdout
        self.cache_dir = Path(cache_dir or os.environ.get("REGLYPH_CACHE_DIR") or default_cache_dir())
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        n = workers or int(os.environ.get("REGLYPH_WORKERS", 0)) or max(1, min(8, (os.cpu_count() or 2) - 1))
        self.n_workers = n
        self.pool = cf.ProcessPoolExecutor(max_workers=n, mp_context=mp.get_context("spawn"),
                                           initializer=_worker_init)
        self.docs: dict[str, _Doc] = {}
        self._out_lock = threading.Lock()
        self._cv = threading.Condition()
        self._queue: list[_Req] = []
        self._inflight = 0
        self._seq = 0
        self.margin = 2  # pages beyond the visible range that are still worth rendering
        self.stats = {"rendered": 0, "cached": 0, "dropped": 0}
        threading.Thread(target=self._schedule, name="tile-scheduler", daemon=True).start()

    # ------------------------------------------------------------ transport

    def send(self, obj: dict) -> None:
        line = json.dumps(obj, ensure_ascii=False, separators=(",", ":"))
        with self._out_lock:
            self._out.write(line + "\n")
            self._out.flush()

    def reply(self, msg_id, result=None, error: tuple[int, str] | None = None) -> None:
        if msg_id is None:
            return
        msg = {"jsonrpc": "2.0", "id": msg_id}
        if error:
            msg["error"] = {"code": error[0], "message": error[1]}
        else:
            msg["result"] = result
        self.send(msg)

    def serve(self, stream=None) -> None:
        stream = stream or sys.stdin
        self.send({"jsonrpc": "2.0", "method": "core.ready",
                   "params": {"pid": os.getpid(), "workers": self.n_workers}})
        for line in stream:
            line = line.strip()
            if not line:
                continue
            try:
                msg = json.loads(line)
            except json.JSONDecodeError as e:
                self.reply(None, error=(ERR_PARSE, str(e)))
                continue
            self.dispatch(msg)
        self.pool.shutdown(wait=False, cancel_futures=True)

    # ------------------------------------------------------------ dispatch

    def dispatch(self, msg: dict) -> None:
        mid, method, params = msg.get("id"), msg.get("method"), msg.get("params") or {}
        handler = getattr(self, "rpc_" + str(method).replace(".", "_"), None)
        if handler is None:
            self.reply(mid, error=(ERR_METHOD, f"method not found: {method}"))
            return
        try:
            result = handler(mid, **params)
        except TypeError as e:
            self.reply(mid, error=(ERR_PARAMS, str(e)))
            return
        except Exception as e:  # noqa: BLE001
            self.reply(mid, error=(ERR_INTERNAL, f"{type(e).__name__}: {e}"))
            return
        if result is not _DEFERRED:
            self.reply(mid, result)

    # ------------------------------------------------------------ methods

    def rpc_ping(self, mid):
        return {"pong": True, "t": time.time()}

    def rpc_session_open(self, mid, path: str):
        import pymupdf

        p = Path(path).resolve()
        h = hashlib.sha256()
        with open(p, "rb") as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                h.update(chunk)
        key = h.hexdigest()[:16] + "_v0"  # _v0 = edit version (no edits yet)
        with pymupdf.open(str(p)) as d:
            pages = [(round(pg.rect.width, 3), round(pg.rect.height, 3)) for pg in d]
            signed = d.get_sigflags() > 0
        doc_id = key
        self.docs[doc_id] = _Doc(doc_id, str(p), key, pages)
        for _ in range(self.n_workers):  # open the document in every worker up front
            self.pool.submit(warm, str(p))
        return {"doc_id": doc_id, "page_count": len(pages),
                "pages": [{"w": w, "h": h} for w, h in pages], "is_signed": signed}

    def rpc_view_set_visible(self, mid, doc_id: str, first: int, last: int):
        with self._cv:
            self.docs[doc_id].visible = (first, last)
            self._cv.notify()
        return {"ok": True}

    def rpc_page_render_tile(self, mid, doc_id: str, page: int, scale: float,
                             tx: int = -1, ty: int = -1, tile_px: int = 1024, fmt: str = "png"):
        d = self.docs[doc_id]
        if not 0 <= page < len(d.pages):
            raise ValueError(f"page {page} out of range")
        spec = TileSpec(d.path, d.key, page, float(scale), int(tx), int(ty), int(tile_px), fmt)
        cached = self.cache_dir / spec.file_name()
        if cached.exists():  # cheap stat, answer inline
            self.stats["cached"] += 1
            return {"file": str(cached), "cached": True}
        with self._cv:
            self._seq += 1
            self._queue.append(_Req((), self._seq, mid, spec, doc_id))
            self._cv.notify()
        return _DEFERRED

    def rpc_ui_log(self, mid, message: str):
        print(f"[ui] {message}", file=sys.stderr, flush=True)
        return {"ok": True}

    def rpc_core_stats(self, mid):
        with self._cv:
            return dict(self.stats, queued=len(self._queue), inflight=self._inflight)

    def rpc_bench_write_report(self, mid, path: str, report: dict):
        report = dict(report, core_stats=self.rpc_core_stats(None))
        Path(path).write_text(json.dumps(report, ensure_ascii=False, indent=1), "utf-8")
        return {"ok": True}

    # ------------------------------------------------------------ scheduler

    def _priority(self, r: _Req) -> tuple | None:
        first, last = self.docs[r.doc_id].visible
        p = r.spec.page
        if p < first - self.margin or p > last + self.margin:
            return None  # stale
        dist = 0 if first <= p <= last else min(abs(p - first), abs(p - last))
        thumb_first = 0 if r.spec.tx < 0 else 1
        return (dist, thumb_first, r.seq)

    def _schedule(self) -> None:
        while True:
            with self._cv:
                while not self._queue or self._inflight >= self.n_workers * 2:
                    self._cv.wait()
                keep, stale = [], []
                for r in self._queue:
                    pr = self._priority(r)
                    (stale if pr is None else keep).append((pr, r))
                keep.sort(key=lambda x: x[0])
                self._queue = [r for _, r in keep[1:]]
                nxt = keep[0][1] if keep else None
                if nxt:
                    self._inflight += 1
                self.stats["dropped"] += len(stale)
            for _, r in stale:
                self.reply(r.msg_id, error=(ERR_STALE, "tile scrolled out of view"))
            if nxt is None:
                continue
            fut = self.pool.submit(render_tile, nxt.spec, str(self.cache_dir))
            fut.add_done_callback(lambda f, r=nxt: self._done(r, f))

    def _done(self, r: _Req, fut: cf.Future) -> None:
        with self._cv:
            self._inflight -= 1
            self._cv.notify()
        try:
            res = fut.result()
            self.stats["rendered"] += 1
            self.reply(r.msg_id, res)
        except Exception as e:  # noqa: BLE001
            self.reply(r.msg_id, error=(ERR_INTERNAL, f"{type(e).__name__}: {e}"))


_DEFERRED = object()


def _worker_init() -> None:
    # Workers inherit fd 1; point it at stderr so nothing a worker (or MuPDF)
    # prints can corrupt the JSON-RPC stream.
    os.dup2(2, 1)


def main() -> None:
    # Move the real stdout to a private fd used only for JSON-RPC, then point
    # fd 1 (and sys.stdout) at stderr for anything else that prints.
    rpc_fd = os.dup(1)
    os.dup2(2, 1)
    sys.stdout = sys.stderr
    out = os.fdopen(rpc_fd, "w", encoding="utf-8", buffering=1)
    Server(out=out).serve()


if __name__ == "__main__":
    main()
