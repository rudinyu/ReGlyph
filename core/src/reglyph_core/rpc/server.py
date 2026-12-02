"""JSON-RPC 2.0 server over stdio (newline-delimited JSON), run as the Tauri sidecar.

Threads:
* dispatch (main): reads stdin, validates params against ``protocol.METHODS``,
  answers ``inline`` methods directly and hands everything else off. It never
  renders, hashes files or does other heavy work (architecture plan, hard rule).
* request pool: ``thread`` methods (file I/O, opening documents). They can
  report progress (``rpc.progress``) and be cancelled (``rpc.cancel``).
* scheduler: feeds tile requests to the render process pool, nearest to the
  visible range first, and drops requests for pages that scrolled away.

stdout carries only JSON-RPC messages; logs go to stderr.
"""

from __future__ import annotations

import concurrent.futures as cf
import json
import multiprocessing as mp
import os
import sys
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

from pydantic import ValidationError

from .. import __version__
from ..document.opener import content_key, probe
from ..workers.tile_cache import TileCache
from ..workers.tiles import TileSpec, render_tile, warm
from . import protocol as P
from .protocol import ErrorCode, RpcFailure


def default_cache_dir() -> Path:
    if sys.platform == "darwin":
        base = Path.home() / "Library" / "Caches"
    elif os.name == "nt":
        base = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local"))
    else:
        base = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache"))
    return base / "ReGlyph" / "tiles"


def default_render_workers() -> int:
    env = os.environ.get("REGLYPH_RENDER_WORKERS") or os.environ.get("REGLYPH_WORKERS")
    if env:
        return max(1, int(env))
    # Spike B: more than ~4 render processes only costs memory (section 2).
    return max(1, min(4, (os.cpu_count() or 2) - 1))


@dataclass
class _Doc:
    doc_id: str
    path: str
    key: str
    pages: list[tuple[float, float]]
    visible: tuple[int, int] = (0, 0)


@dataclass(order=True)
class _TileReq:
    prio: tuple
    seq: int
    msg_id: object = field(compare=False)
    spec: TileSpec = field(compare=False)
    doc_id: str = field(compare=False)


class RequestContext:
    """Passed to ``thread`` handlers: cancellation flag and progress reporting."""

    def __init__(self, server: Server, msg_id):
        self._server, self.id = server, msg_id
        self._cancel = threading.Event()
        self._last = 0.0

    def cancelled(self) -> bool:
        return self._cancel.is_set()

    def check(self) -> None:
        if self._cancel.is_set():
            raise RpcFailure(ErrorCode.CANCELLED, "cancelled")

    def progress(self, done: int, total: int, stage: str = "") -> None:
        now = time.monotonic()
        if self.id is None or (now - self._last < 0.1 and done < total):
            return  # at most 10 notifications per second
        self._last = now
        self._server.notify("rpc.progress", P.Progress(id=self.id, done=done, total=total, stage=stage))


class Server:
    def __init__(self, cache_dir: Path | None = None, workers: int | None = None, out=None,
                 cache_limit_bytes: int | None = None):
        self._out = out or sys.stdout
        root = Path(cache_dir or os.environ.get("REGLYPH_CACHE_DIR") or default_cache_dir())
        self.docs: dict[str, _Doc] = {}
        self.cache = TileCache(root, cache_limit_bytes, protect=lambda: {d.key for d in self.docs.values()})
        self.cache.sweep_tmp()
        self.n_workers = workers or default_render_workers()
        self.pool = cf.ProcessPoolExecutor(max_workers=self.n_workers, mp_context=mp.get_context("spawn"),
                                           initializer=_worker_init)
        self.requests = cf.ThreadPoolExecutor(max_workers=4, thread_name_prefix="rpc-request")
        self._contexts: dict[object, RequestContext] = {}
        self._out_lock = threading.Lock()
        self._cv = threading.Condition()
        self._queue: list[_TileReq] = []
        self._inflight = 0
        self._seq = 0
        self.margin = 2  # pages beyond the visible range that are still worth rendering
        self.stats = {"rendered": 0, "cached": 0, "dropped": 0}
        threading.Thread(target=self._schedule, name="tile-scheduler", daemon=True).start()
        if self.cache.total_bytes > self.cache.limit:
            self.cache.added(0)  # start a background eviction

    # ------------------------------------------------------------ transport

    def send(self, obj: dict) -> None:
        line = json.dumps(obj, ensure_ascii=False, separators=(",", ":"))
        with self._out_lock:
            self._out.write(line + "\n")
            self._out.flush()

    def notify(self, method: str, params: P.Model) -> None:
        self.send({"jsonrpc": "2.0", "method": method, "params": params.model_dump(mode="json")})

    def reply(self, msg_id, result: P.Model | dict | None = None,
              error: tuple[int, str] | tuple[int, str, dict | None] | None = None) -> None:
        if msg_id is None:
            return
        msg: dict = {"jsonrpc": "2.0", "id": msg_id}
        if error:
            msg["error"] = {"code": int(error[0]), "message": error[1]}
            if len(error) > 2 and error[2]:
                msg["error"]["data"] = error[2]
        else:
            msg["result"] = result.model_dump(mode="json") if isinstance(result, P.Model) else result
        self.send(msg)

    def serve(self, stream=None) -> None:
        stream = stream or sys.stdin
        self.notify("core.ready", P.CoreReady(pid=os.getpid(), version=__version__,
                                              render_workers=self.n_workers))
        for line in stream:
            line = line.strip()
            if not line:
                continue
            try:
                msg = json.loads(line)
            except json.JSONDecodeError as e:
                self.send({"jsonrpc": "2.0", "id": None,
                           "error": {"code": int(ErrorCode.PARSE), "message": str(e)}})
                continue
            self.dispatch(msg)
        # stdin closed: the shell is gone or shutting us down.
        self.requests.shutdown(wait=False, cancel_futures=True)
        self.pool.shutdown(wait=False, cancel_futures=True)

    # ------------------------------------------------------------ dispatch

    def dispatch(self, msg: dict) -> None:
        mid, name = msg.get("id"), msg.get("method")
        method = P.METHODS.get(str(name))
        if method is None:
            self.reply(mid, error=(ErrorCode.METHOD_NOT_FOUND, f"method not found: {name}"))
            return
        try:
            params = method.params.model_validate(msg.get("params") or {})
        except ValidationError as e:
            self.reply(mid, error=(ErrorCode.INVALID_PARAMS, _short(e)))
            return
        handler = getattr(self, "rpc_" + method.name.replace(".", "_"))
        if method.kind == "inline":
            self._run(mid, handler, params)
        elif method.kind == "thread":
            ctx = RequestContext(self, mid)
            if mid is not None:
                self._contexts[mid] = ctx
            self.requests.submit(self._run, mid, handler, params, ctx)
        else:  # tile
            self._run(mid, handler, params)

    def _run(self, mid, handler, params, ctx: RequestContext | None = None) -> None:
        try:
            result = handler(params, ctx) if ctx is not None else handler(mid, params)
        except RpcFailure as e:
            self.reply(mid, error=(e.code, e.message, e.data))
        except Exception as e:  # noqa: BLE001
            print(f"[core] {type(e).__name__} in {handler.__name__}: {e}", file=sys.stderr, flush=True)
            self.reply(mid, error=(ErrorCode.INTERNAL, f"{type(e).__name__}: {e}"))
        else:
            if result is not _DEFERRED:
                self.reply(mid, result)
        finally:
            if ctx is not None:
                self._contexts.pop(mid, None)

    def _doc(self, doc_id: str) -> _Doc:
        d = self.docs.get(doc_id)
        if d is None:
            raise RpcFailure(ErrorCode.NOT_FOUND, f"unknown document: {doc_id}")
        return d

    # ------------------------------------------------------------ inline methods

    def rpc_ping(self, mid, p: P.Empty):
        return P.Pong(pong=True, t=time.time())

    def rpc_core_stats(self, mid, p: P.Empty):
        with self._cv:
            return P.CoreStats(**self.stats, queued=len(self._queue), inflight=self._inflight,
                               open_documents=len(self.docs), tile_cache_bytes=self.cache.total_bytes,
                               tile_cache_limit_bytes=self.cache.limit)

    def rpc_rpc_cancel(self, mid, p: P.CancelParams):
        ctx = self._contexts.get(p.id)
        if ctx is not None:
            ctx._cancel.set()
            return P.Cancelled(cancelled=True)
        with self._cv:
            for r in self._queue:
                if r.msg_id == p.id:
                    self._queue.remove(r)
                    break
            else:
                return P.Cancelled(cancelled=False)
        self.reply(p.id, error=(ErrorCode.CANCELLED, "cancelled"))
        return P.Cancelled(cancelled=True)

    def rpc_ui_log(self, mid, p: P.LogParams):
        print(f"[ui:{p.level}] {p.message}", file=sys.stderr, flush=True)
        return P.Ok()

    def rpc_session_close(self, mid, p: P.DocParams):
        with self._cv:
            self.docs.pop(p.doc_id, None)
            self._cv.notify()
        return P.Ok()

    def rpc_view_set_visible(self, mid, p: P.VisibleParams):
        with self._cv:
            self._doc(p.doc_id).visible = (p.first, p.last)
            self._cv.notify()
        return P.Ok()

    def rpc_page_render_tile(self, mid, p: P.TileParams):
        d = self._doc(p.doc_id)
        if p.page >= len(d.pages):
            raise RpcFailure(ErrorCode.INVALID_PARAMS, f"page {p.page} out of range")
        spec = TileSpec(d.path, d.key, p.page, p.scale, p.tx, p.ty, p.tile_px, p.fmt)
        hit = self.cache.hit(spec.file_name())
        if hit is not None:  # cheap stat + utime, answer inline
            self.stats["cached"] += 1
            return P.TileResult(file=str(hit), cached=True)
        with self._cv:
            self._seq += 1
            self._queue.append(_TileReq((), self._seq, mid, spec, p.doc_id))
            self._cv.notify()
        return _DEFERRED

    # ------------------------------------------------------------ thread methods

    def rpc_session_open(self, p: P.OpenParams, ctx: RequestContext):
        path = Path(p.path).expanduser().resolve()
        info = probe(path)
        ctx.check()
        size = path.stat().st_size
        key = content_key(path, lambda done, total: ctx.progress(done, total, "hash"), ctx.cancelled)
        key += "_v0"  # edit version; bumps once documents can be edited (phase 2)
        doc_id = key
        with self._cv:
            self.docs[doc_id] = _Doc(doc_id, str(path), key, info["pages"])
        for _ in range(self.n_workers):  # open the document in every render worker up front
            self.pool.submit(warm, str(path))
        return P.DocumentInfo(doc_id=doc_id, name=path.name, kind=info["kind"],
                              page_count=len(info["pages"]),
                              pages=[P.PageSize(w=w, h=h) for w, h in info["pages"]],
                              is_signed=info["is_signed"], file_bytes=size)

    def rpc_bench_write_report(self, p: P.BenchReportParams, ctx: RequestContext):
        report = dict(p.report, core_stats=self.rpc_core_stats(None, P.Empty()).model_dump())
        Path(p.path).write_text(json.dumps(report, ensure_ascii=False, indent=1), "utf-8")
        return P.Ok()

    # ------------------------------------------------------------ scheduler

    def _priority(self, r: _TileReq) -> tuple | None:
        d = self.docs.get(r.doc_id)
        if d is None:
            return None  # document closed
        first, last = d.visible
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
                self.reply(r.msg_id, error=(ErrorCode.STALE, "tile scrolled out of view"))
            if nxt is None:
                continue
            fut = self.pool.submit(render_tile, nxt.spec, str(self.cache.root))
            fut.add_done_callback(lambda f, r=nxt: self._done(r, f))

    def _done(self, r: _TileReq, fut: cf.Future) -> None:
        with self._cv:
            self._inflight -= 1
            self._cv.notify()
        try:
            res = fut.result()
        except Exception as e:  # noqa: BLE001
            self.reply(r.msg_id, error=(ErrorCode.INTERNAL, f"{type(e).__name__}: {e}"))
            return
        self.stats["rendered"] += 1
        if not res.get("cached"):
            self.cache.added(res.get("bytes", 0))
        self.reply(r.msg_id, P.TileResult(file=res["file"], cached=bool(res.get("cached")),
                                          w=res.get("w"), h=res.get("h")))


_DEFERRED = object()


def _short(e: ValidationError) -> str:
    return "; ".join(f"{'.'.join(map(str, x['loc'])) or 'params'}: {x['msg']}" for x in e.errors()[:5])


def _worker_init() -> None:
    # Workers inherit fd 1; point it at stderr so nothing a worker (or MuPDF)
    # prints can corrupt the JSON-RPC stream.
    os.dup2(2, 1)
    _exit_with_parent()


def _exit_with_parent(poll_s: float = 0.5) -> None:
    """Exit when the core that started this worker is gone.

    A crashed or SIGKILLed core cannot stop its pool; without this the
    workers (each holding open documents) would linger as orphans.
    """
    parent = os.getppid()

    def watch() -> None:
        while True:
            time.sleep(poll_s)
            if os.getppid() != parent:
                os._exit(0)

    threading.Thread(target=watch, name="parent-watch", daemon=True).start()


def main() -> None:
    mp.freeze_support()  # packaged (PyInstaller) builds start workers through this entry point
    # Move the real stdout to a private fd used only for JSON-RPC, then point
    # fd 1 (and sys.stdout) at stderr for anything else that prints.
    rpc_fd = os.dup(1)
    os.dup2(2, 1)
    sys.stdout = sys.stderr
    out = os.fdopen(rpc_fd, "w", encoding="utf-8", buffering=1)
    Server(out=out).serve()


if __name__ == "__main__":
    main()
