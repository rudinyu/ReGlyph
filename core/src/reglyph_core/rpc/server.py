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
import hashlib
import json
import math
import multiprocessing as mp
import os
import re
import statistics
import sys
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

from pydantic import ValidationError

from ..files import imwrite, remove_scratch
from ..run_dirs import RunDirs
from .. import __version__
from ..document.opener import content_key, probe, unlock
from ..session.edit_session import EditSession, SessionError
from ..text.script import CROSS_SCRIPT_MAX_CONF, FLAG, ScriptTally, counterparts
from ..ocr.corrections import LIMIT_BYTES as CORRECTIONS_LIMIT
from ..ocr.corrections import Corrections
from ..ocr.choose import LanguageTally, choose, foreign, language
from ..ocr.corrections import apply as apply_corrections
from ..ocr.corrections import apply_line as correct_line
from ..ocr.user_lexicon import UserLexicon
from ..render.glyph_library import LIMIT_BYTES as GLYPHS_LIMIT
from ..render.glyph_library import GlyphLibrary
from ..ocr.user_lexicon import apply as apply_lexicon
from ..plugins import PluginError, Plugins
from ..workers import file_state
from ..workers import ocr as ocr_worker
from ..fonts.index import FontIndex, default_font_dirs
from ..render.glyph_font import personal_dir
from ..workers.tile_cache import TileCache
from ..workers.tiles import TileSpec, changed_areas, render_tile, warm
from . import protocol as P
from .ocr_queue import BACKGROUND, CLICK, PAGE, OcrQueue
from .protocol import ErrorCode, RpcFailure


# The files the core writes into its work and preview folders. A cache folder chosen by the user
# (REGLYPH_CACHE_DIR) can sit beside other files; nothing else in them is the core's to delete.
_WORK_FILE = re.compile(r"w[0-9a-f]+_\d+\.(pdf|png)")
_PREVIEW_FILE = re.compile(r"preview_[0-9a-f]{12}\.png")
# the scratch folders of a run (run_dirs); unlocked: every file in it is the core's
SCRATCH: dict = {"work": _WORK_FILE, "previews": _PREVIEW_FILE, "unlocked": None}
_OCR_FILE = re.compile(r"[0-9a-f]{20}\.(json|tmp)")
# Bump when the cached OCR result holds different fields for the same reading (2: the
# pipeline's lexicon and restored-punctuation flags and their alternatives are kept).
SLOW_S = 0.1  # requests that take longer are noted in the log
# requests that may wait for the OCR worker: they run on threads of their own
PDF_PERM_MODIFY = 8  # pymupdf.PDF_PERM_MODIFY: may change the document

WAITS_FOR_OCR = frozenset({"page.rebuild", "session.save_as", "ocr.at", "ocr.boxes", "ocr.page", "ocr.find", "insert.fields", "insert.suggest",
                           "raster.preview", "raster.commit", "raster.replace_all", "glyphs.scan"})
_OCR_CACHE_FORMAT = 4  # 3: places on pages with /Rotate; 4: the model's other readings
_SURROGATE = re.compile("[\ud800-\udfff]")


CONVERTED_KEEP_S = 7 * 86400


def prune_converted(folder: Path, keep_s: float = CONVERTED_KEEP_S) -> int:
    """Drop the PDFs made from images that were not touched for a week (the copies
    the user meant to keep were saved elsewhere with Save As)."""
    gone, now = 0, time.time()
    for f in folder.glob("*/*.pdf") if folder.is_dir() else ():
        try:
            if now - f.stat().st_mtime > keep_s:
                f.unlink()
                gone += 1
                if not any(f.parent.iterdir()):
                    f.parent.rmdir()
        except OSError:
            pass
    return gone


def default_cache_dir() -> Path:
    if sys.platform == "darwin":
        base = Path.home() / "Library" / "Caches"
    elif os.name == "nt":
        base = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local"))
    else:
        base = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache"))
    return base / "ReGlyph" / "tiles"


def default_data_dir() -> Path:
    """Where what the user installed is kept, which no clean-up of caches takes away."""
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "ReGlyph"
    if os.name == "nt":
        return Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local")) / "ReGlyph"
    return Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share")) / "ReGlyph"


def _turned_and_cropped(page: tuple) -> bool:
    """Whether the page has both /Rotate and a crop box: up to 0.1.71 its places were read off
    by the margin that is cropped, so what was read then is not used again."""
    w, h, _to_user, (a, _b, _c, _d, x, y) = page
    at_corner = min(abs(x), abs(x - w)) < 0.01 and min(abs(y), abs(y - h)) < 0.01  # where user space starts
    return a <= 0 and not at_corner


def default_ocr_cache_bytes() -> int:
    # Recognised text of every page read, kept between runs; the oldest unused results go first.
    return int(os.environ.get("REGLYPH_OCR_CACHE_MB", "256")) * 1024 * 1024


def prune_ocr_cache(folder: Path, limit_bytes: int) -> int:
    """Delete the least recently used OCR results until ``folder`` holds at most
    ``limit_bytes``; leftover temporary files go always. Only files the core names
    are touched. Returns the number of files deleted."""
    files = []
    for f in folder.iterdir():
        if not _OCR_FILE.fullmatch(f.name) or f.is_symlink() or not f.is_file():
            continue
        try:
            st = f.stat()
        except OSError:
            continue
        files.append((st.st_mtime, st.st_size, f))
    gone = 0
    total = sum(size for _m, size, f in files if f.suffix == ".json")
    for _m, size, f in sorted(files):
        if f.suffix == ".json":
            if total <= limit_bytes:
                continue
            total -= size
        f.unlink(missing_ok=True)
        gone += 1
    return gone


def default_render_workers() -> int:
    env = os.environ.get("REGLYPH_RENDER_WORKERS") or os.environ.get("REGLYPH_WORKERS")
    if env:
        return max(1, int(env))
    # Spike B: more than ~4 render processes only costs memory (section 2).
    return max(1, min(4, (os.cpu_count() or 2) - 1))


@dataclass
class _Doc:
    doc_id: str
    path: str  # the original file (never written)
    key: str
    pages: list[tuple]
    kind: str = "pdf"
    visible: tuple[int, int] = (0, 0)
    session: EditSession | None = None
    lock: threading.Lock = field(default_factory=threading.Lock)
    image_pages: dict[int, bool] = field(default_factory=dict)  # page -> one image, no text layer
    look_fonts: dict[int, list[str]] = field(default_factory=dict)  # page -> fonts given to text added beside its lines
    # (page, its rev, the line, the script) -> fonts.match's answer: a preview and a text added
    # beside a line ask again for the line just matched, a second on a fast computer
    font_matches: dict[tuple, P.FontMatchResult] = field(default_factory=dict)
    fields: dict[tuple, dict] = field(default_factory=dict)  # (page, its state) -> workers.ocr.blanks
    ocr_search: dict[int, str] = field(default_factory=dict)  # page -> "scan" | "pictures" | "" (``_searched_by_ocr``)
    script: LanguageTally = field(default_factory=LanguageTally)  # from OCR results (plan section 5)
    script_from: set[Path] = field(default_factory=set)  # the page readings counted in it, by their cache file
    # a PDF that needs a password: ``path`` is an unlocked copy of ``shown`` (the user's
    # file), removed when the document is closed; the password stays in memory only
    shown: str = ""
    password: str | None = None
    permissions: int = -1
    opened_state: tuple | None = None  # ``workers.file_state`` of ``path`` when it was opened

    def __post_init__(self) -> None:
        self.opened_state = self._state()

    def _state(self) -> tuple | None:
        try:
            return file_state(self.path)
        except OSError:  # moved or deleted
            return None

    def is_as_opened(self) -> bool:
        return self.opened_state is not None and self._state() == self.opened_state

    def original_path(self) -> str:
        """The file as opened, to draw an edited page as it was. Refused when it
        is no longer that file: something else would be shown as the original."""
        if not self.is_as_opened():
            raise RpcFailure(ErrorCode.SOURCE_CHANGED, "the original file was changed, moved or deleted after it was opened")
        return self.path

    @property
    def render_path(self) -> str:
        return str(self.session.work_path) if self.session else self.path

    def rev(self, page: int) -> int:
        return self.session.page_rev.get(page, 0) if self.session else 0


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
                 cache_limit_bytes: int | None = None, ocr_cache_limit_bytes: int | None = None):
        self._out = out or sys.stdout
        root = Path(cache_dir or os.environ.get("REGLYPH_CACHE_DIR") or default_cache_dir())
        self.docs: dict[str, _Doc] = {}
        self.cache = TileCache(root, cache_limit_bytes, protect=lambda: {d.key for d in self.docs.values()})
        self.cache.sweep_tmp()
        # beside the caches only when those were put somewhere else: a cache may be emptied
        own = cache_dir is not None or os.environ.get("REGLYPH_CACHE_DIR")
        data = root.parent if own else default_data_dir()
        # fonts made from the user's own scans (glyph_font) are read like any other folder of fonts
        self.personal_fonts = personal_dir(data)
        self.fonts = FontIndex(root.parent / "fonts.sqlite", default_font_dirs() + [self.personal_fonts])
        self.plugins = Plugins(root.parent / "plugins" if own else default_data_dir() / "plugins")
        self.lexicon = UserLexicon((root.parent if own else default_data_dir()) / "lexicon.txt")
        self.corrections = Corrections(root.parent if own else default_data_dir())
        self.glyphs = GlyphLibrary(root.parent if own else default_data_dir())
        # letters of pages read are collected one page at a time, behind everything else
        self._glyph_pool = cf.ThreadPoolExecutor(max_workers=1, thread_name_prefix="glyph-library")
        self._cache_keys: dict[Path, tuple[str, ...]] = {}  # OCR cache file -> its corrected readings' keys
        self._fonts_state = {"building": False, "last_ms": 0, "error": ""}
        self._fonts_lock = threading.Lock()
        if os.environ.get("REGLYPH_FONT_SCAN", "1") != "0":
            threading.Thread(target=self._build_fonts, name="font-index", daemon=True).start()
        self.recovery_dir = root.parent / "recovery"  # kept across runs (unlike work/ and previews/)
        self.recovery_dir.mkdir(parents=True, exist_ok=True)
        self.ocr_dir = root.parent / "ocr"
        self.ocr_dir.mkdir(parents=True, exist_ok=True)
        self.converted_dir = root.parent / "converted"  # images turned into PDFs to edit
        # Scratch folders of this core alone (run_dirs): another core on the same cache (a second
        # window, the Glyph Library app, a test run) clears only what cores that ended left.
        self.run_dirs = RunDirs(root.parent)
        self.run_dirs.sweep(SCRATCH)
        # copies of password-protected PDFs without their encryption: only while open
        self.unlocked_dir = root.parent / "unlocked" / self.run_dirs.run
        prune_converted(self.converted_dir)
        self.ocr_cache_limit = default_ocr_cache_bytes() if ocr_cache_limit_bytes is None else ocr_cache_limit_bytes
        self._ocr_writes = 0
        prune_ocr_cache(self.ocr_dir, self.ocr_cache_limit)
        self._ocr_pool: OcrQueue | None = None
        self._ocr_lock = threading.Lock()
        self._ocr_pages: dict[Path, cf.Future] = {}  # whole pages being read, by cache file
        self._ocr_warm_future: cf.Future | None = None
        self.work_dir = self.run_dirs.folder("work")
        self.preview_dir = self.run_dirs.folder("previews")
        self.n_workers = workers or default_render_workers()
        self.pool = cf.ProcessPoolExecutor(max_workers=self.n_workers, mp_context=mp.get_context("spawn"),
                                           initializer=_worker_init)
        self.requests = cf.ThreadPoolExecutor(max_workers=4, thread_name_prefix="rpc-request")
        # Requests that wait for OCR have threads of their own: on two cores a page
        # takes minutes, and quick requests (a selection) waited behind them.
        self.ocr_requests = cf.ThreadPoolExecutor(max_workers=8, thread_name_prefix="rpc-ocr")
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
        line = json.dumps(obj, ensure_ascii=False, separators=(",", ":")) + "\n"
        with self._out_lock:
            try:
                self._out.write(line)
            except UnicodeEncodeError:
                # A string taken from a hostile file can hold a lone surrogate (a PDF name with an
                # invalid UTF-8 byte). The strict UTF-8 pipe refuses it, and the reply, never sent,
                # left the request waiting for ever. Send it with U+FFFD in its place; the pipe
                # encoded nothing of this line, so the stream stays in step.
                self._out.write(_SURROGATE.sub("\ufffd", line))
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
        print(f"[time] {time.strftime('%Y-%m-%d %H:%M:%S')} ReGlyph {__version__} on {sys.platform}, "
              f"{os.cpu_count()} CPUs", file=sys.stderr, flush=True)
        self.notify("core.ready", P.CoreReady(pid=os.getpid(), version=__version__,
                                              render_workers=self.n_workers))
        for line in stream:
            line = line.strip()
            if not line:
                continue
            # Whatever arrives on this pipe, the core answers with an error and keeps serving:
            # a request that ends the process also ends every open document's edits in progress.
            try:
                msg = json.loads(line)
            except (ValueError, RecursionError) as e:  # bad JSON, nesting too deep, a number of 5000 digits
                self.send({"jsonrpc": "2.0", "id": None,
                           "error": {"code": int(ErrorCode.PARSE), "message": type(e).__name__}})
                continue
            if not isinstance(msg, dict) or isinstance(msg.get("id"), (bool, float, list, dict)):
                self.send({"jsonrpc": "2.0", "id": None,
                           "error": {"code": int(ErrorCode.INVALID_REQUEST),
                                     "message": "a request is an object whose id is a string, an integer or null"}})
                continue
            try:
                self.dispatch(msg)
            except Exception as e:  # noqa: BLE001  nothing a request holds may stop the loop
                import traceback

                print(f"[core] {type(e).__name__} dispatching a request: {e}\n{traceback.format_exc()}",
                      file=sys.stderr, flush=True)
                self.reply(msg.get("id"), error=(ErrorCode.INTERNAL, type(e).__name__))
        # stdin closed: the shell is gone or shutting us down.
        self.requests.shutdown(wait=False, cancel_futures=True)
        self.ocr_requests.shutdown(wait=False, cancel_futures=True)
        self._glyph_pool.shutdown(wait=False, cancel_futures=True)
        self.pool.shutdown(wait=False, cancel_futures=True)
        if self._ocr_pool is not None:
            self._ocr_pool.shutdown(wait=False, cancel_futures=True)
        self.run_dirs.end(SCRATCH)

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
            pool = self.ocr_requests if method.name in WAITS_FOR_OCR else self.requests
            pool.submit(self._timed, method.name, time.perf_counter(), mid, handler, params, ctx)
        else:  # tile
            self._run(mid, handler, params)

    def _timed(self, name: str, asked: float, mid, handler, params, ctx: RequestContext) -> None:
        """Run a request and note in the local log how long it took, so that nobody has to
        time a slow computer by hand. Only the kind of request: no text, no file names."""
        start = time.perf_counter()
        try:
            self._run(mid, handler, params, ctx)
        finally:
            end = time.perf_counter()
            if end - asked >= SLOW_S:
                waited = f", waited {(start - asked) * 1000:.0f} ms" if start - asked >= 0.05 else ""
                gone = ", cancelled" if ctx._cancel.is_set() else ""
                print(f"[time] {time.strftime('%H:%M:%S')} {name} {(end - start) * 1000:.0f} ms{waited}{gone}",
                      file=sys.stderr, flush=True)

    def _run(self, mid, handler, params, ctx: RequestContext | None = None) -> None:
        try:
            result = handler(params, ctx) if ctx is not None else handler(mid, params)
        except RpcFailure as e:
            self.reply(mid, error=(e.code, e.message, e.data))
        except Exception as e:  # noqa: BLE001
            import traceback

            # the local log only (stderr); never sent anywhere
            print(f"[core] {type(e).__name__} in {handler.__name__}: {e}\n{traceback.format_exc()}",
                  file=sys.stderr, flush=True)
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

    def rpc_core_paths(self, mid, p: P.Empty):
        return P.CorePaths(tile_dir=str(self.cache.root), preview_dir=str(self.preview_dir),
                           work_dir=str(self.work_dir))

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
            d = self.docs.pop(p.doc_id, None)
            self._cv.notify()
        if d is not None and (d.session is not None or d.shown):
            def close(d=d) -> None:
                if d.session is not None:
                    d.session.close()
                if d.shown:  # the unlocked copy (a render worker may still hold it on Windows:
                    try:     # then it goes at the next start)
                        Path(d.path).unlink(missing_ok=True)
                    except OSError:
                        pass
            self.requests.submit(close)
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
        rev = d.rev(p.page)
        original = p.rev == 0 and rev > 0  # an edited page as it was, beside it (the compare view)
        if p.rev < rev and not original:
            raise RpcFailure(ErrorCode.STALE, "page changed; request the new revision")
        if original or (not rev and d.is_as_opened()):
            # not the working copy: an edit being made may be in it before the revision
            # says so, and revision 0 must never show an edit
            spec = TileSpec(d.original_path(), d.key, p.page, p.scale, p.tx, p.ty, p.tile_px, p.fmt)
        else:
            spec = TileSpec(d.render_path, d.key, p.page, p.scale, p.tx, p.ty, p.tile_px, p.fmt, rev,
                            d.session.token if d.session and rev else "")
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
        info = probe(path, p.password)
        ctx.check()
        size = path.stat().st_size
        key = content_key(path, lambda done, total: ctx.progress(done, total, "hash"), ctx.cancelled)
        key += "_v0"  # edit version; bumps once documents can be edited (phase 2)
        # One document per file: two files with the same bytes (a copy) are two
        # documents with their own edits and recovery. The content key still
        # shares the tile cache for unedited pages.
        doc_id = f"{key}_{hashlib.sha1(str(path).encode()).hexdigest()[:8]}"
        with self._cv:
            known = doc_id in self.docs
        unlocked = None
        if info["locked"] and not known:
            self.unlocked_dir.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            self.unlocked_dir.mkdir(mode=0o700, exist_ok=True)
            unlocked = self.unlocked_dir / f"{doc_id}.pdf"
            unlock(path, p.password or "", unlocked)
        with self._cv:
            if doc_id not in self.docs:
                if unlocked is not None:
                    self.docs[doc_id] = _Doc(doc_id, str(unlocked), key, info["pages"], info["kind"], shown=str(path),
                                             password=p.password, permissions=info["permissions"])
                else:
                    self.docs[doc_id] = _Doc(doc_id, str(path), key, info["pages"], info["kind"])
                self._adopt_legacy_recovery(self.docs[doc_id])
            d = self.docs[doc_id]
        if d.kind == "image" or info["first_page_scan"]:  # a hint only: OCR is likely needed soon
            self._ocr_warm()
        for _ in range(self.n_workers):  # open the document in every render worker up front
            self.pool.submit(warm, d.render_path)
        return self._info(d, path, info["is_signed"], size)

    def _recovery_path(self, d: _Doc) -> Path:
        return self.recovery_dir / f"{d.doc_id}.reglyph"

    def _adopt_legacy_recovery(self, d: _Doc) -> None:
        """Recovery files were once named by content only. One left from an
        earlier version goes to the first file opened with that content.
        Called with ``_cv`` held."""
        old = self.recovery_dir / f"{d.key}.reglyph"
        new = self._recovery_path(d)
        if old.exists() and not new.exists():
            try:
                old.rename(new)
            except OSError:
                pass

    def _recovery_edits(self, d: _Doc) -> int:
        # Only offered for a document not yet being edited in this run of the core.
        f = self._recovery_path(d)
        if d.session is not None or not f.exists():
            return 0
        try:
            _manifest, records = EditSession.read_project(f)
        except SessionError:
            f.unlink(missing_ok=True)
            return 0
        return len(records)

    def _info(self, d: _Doc, path: Path, is_signed: bool, size: int) -> P.DocumentInfo:
        return P.DocumentInfo(doc_id=d.doc_id, name=path.name, kind=d.kind, page_count=len(d.pages),
                              pages=[P.PageSize(w=w, h=h, to_user=tu, to_view=tv) for w, h, tu, tv in d.pages],
                              is_signed=is_signed, file_bytes=size,
                              recovery_edits=self._recovery_edits(d))

    def rpc_project_recover(self, p: P.DocParams, ctx: RequestContext):
        d = self._doc(p.doc_id)
        f = self._recovery_path(d)
        if not f.exists():
            raise RpcFailure(ErrorCode.NOT_FOUND, "no unsaved edits to restore")
        manifest, records = EditSession.read_project(f)
        d, s = self._session(p.doc_id)
        rep = s.load_records(records, manifest.get("signature_warning_acknowledged", False))
        return self._changes(d, s, rep.page_revs)

    def rpc_project_discard_recovery(self, p: P.DocParams, ctx: RequestContext):
        d = self._doc(p.doc_id)
        if d.session is not None:
            d.session.discard_recovery()
        else:
            self._recovery_path(d).unlink(missing_ok=True)
        return P.Ok()

    # ------------------------------------------------------------ edit methods (phase 2)

    def _session(self, doc_id: str, write: bool = True) -> tuple[_Doc, EditSession]:
        """``write``: the request may change the document (refused for one that allows no changes)."""
        d = self._doc(doc_id)
        if write and d.shown and not d.permissions & PDF_PERM_MODIFY:
            # opened with the password for reading: its "no changes" is respected (plan section 13)
            raise RpcFailure(ErrorCode.REFUSED, f"{Path(d.shown).name} does not allow changes: "
                             "open it with the owner password to edit it")
        with d.lock:
            if d.session is None:
                try:
                    d.session = EditSession(Path(d.path), self.work_dir, font_index=self.fonts,
                                            recovery_path=self._recovery_path(d), plugins=self.plugins,
                                            shown=Path(d.shown) if d.shown else None, password=d.password,
                                            permissions=d.permissions)
                except SessionError as e:
                    raise _failure(e) from e
        return d, d.session

    def _changes(self, d: _Doc, s: EditSession, page_revs: dict[int, int]) -> P.Changes:
        if page_revs:
            for _ in range(self.n_workers):
                self.pool.submit(warm, d.render_path)
        return P.Changes(page_revs={str(k): v for k, v in page_revs.items()}, history=_history(s))

    def rpc_edit_select(self, p: P.SelectParams, ctx: RequestContext):
        d, s = self._session(p.doc_id, write=False)
        try:
            added = s.added_at(p.page, p.x, p.y)
            if added is not None:
                return P.SelectResult(selection=None, added=P.AddedText(**added))
            sel = s.select(p.page, p.x, p.y, p.mode)
            covers = s.covers_at(p.page, p.x, p.y)
            obj = s.object_at(p.page, p.x, p.y) if sel is None and not covers else None
        except SessionError as e:
            raise _failure(e) from e
        return P.SelectResult(selection=P.Selection(**_sel_dict(sel)) if sel else None,
                              covers=[P.Cover(**c) for c in covers],
                              object=P.SplitObject(**{**obj, "rect": list(obj["rect"])}) if obj else None)

    def rpc_objects_list(self, p: P.TextObjectsParams, ctx: RequestContext):
        _, s = self._session(p.doc_id, write=False)
        try:
            found = s.objects_on(p.page)
        except SessionError as e:
            raise _failure(e) from e
        return P.SplitObjects(objects=[P.SplitObject(**{**o, "rect": list(o["rect"])}) for o in found])

    def rpc_objects_edit(self, p: P.ObjectEditParams, ctx: RequestContext):
        d, s = self._session(p.doc_id)
        if s.is_signed and not (p.acknowledge_signature or s.signature_warning_acknowledged):
            raise RpcFailure(ErrorCode.SIGNATURE_NOT_ACKNOWLEDGED,
                             "this document is digitally signed; editing invalidates the signature")
        if s.is_signed:
            s.signature_warning_acknowledged = True
        try:
            res, rep = s.object_edit(p.page, p.edit_id, p.part, p.dx, p.dy, p.remove)
        except SessionError as e:
            raise _failure(e) from e
        return P.ObjectEditResult(**res, changes=self._changes(d, s, rep.page_revs))

    def rpc_edit_objects(self, p: P.TextObjectsParams, ctx: RequestContext):
        _, s = self._session(p.doc_id, write=False)
        try:
            found = s.text_objects(p.page)
        except SessionError as e:
            raise _failure(e) from e
        return P.TextObjects(objects=[P.TextObject(rect=list(r), editable=ok) for r, ok in found])

    # ------------------------------------------------------------ added text (ADR 0009)

    def _page_fields(self, d: _Doc, s: EditSession, page: int, ctx: RequestContext) -> dict:
        """The blanks and seals of a page (``workers.ocr.blanks``), found once for each state of it."""
        from ..ocr.models import find_models

        if d.kind != "pdf":
            raise RpcFailure(ErrorCode.UNSUPPORTED, "text can be added to PDF pages only, not to image files yet")
        key = (page, s.page_state(page))
        hit = d.fields.get(key)
        if hit is None:
            job = ocr_worker.OcrJob(d.render_path, page, None, None)
            if not self._image_page(d, page):
                texts = [list(t["rect"]) for t in s.text_looks(page)]
                fut = self.pool.submit(ocr_worker.blanks, job, texts)
                hit = self._wait(fut, ctx)
            elif find_models() is None:
                hit = {"fields": [], "seals": [], "texts": []}
            else:
                hit = self._ocr_click(ctx, ocr_worker.blanks, job, priority=BACKGROUND)
            while len(d.fields) >= 64:
                d.fields.pop(next(iter(d.fields)))
            d.fields[key] = hit
        return hit

    def _insert_page(self, p) -> tuple[_Doc, EditSession]:
        d, s = self._session(p.doc_id, write=False)
        if p.page >= len(d.pages):
            raise RpcFailure(ErrorCode.INVALID_PARAMS, f"page {p.page} out of range")
        return d, s

    def rpc_insert_fields(self, p: P.TextObjectsParams, ctx: RequestContext):
        d, s = self._insert_page(p)
        blanks = [(f["kind"], _bounds(f["quad"])) for f in self._page_fields(d, s, p.page, ctx)["fields"]]
        filled = [a["rect"] for a in s.added_on(p.page)]
        return P.InsertFields(fields=[P.InsertField(kind=k, rect=b) for k, b in blanks if not any(
            min(a[2], b[2]) > max(a[0], b[0]) and b[1] <= (a[1] + a[3]) / 2 <= b[3] for a in filled)])

    def rpc_insert_suggest(self, p: P.InsertSuggestParams, ctx: RequestContext):
        d, s = self._insert_page(p)
        found = self._page_fields(d, s, p.page, ctx)
        _w, _h, to_user, to_view = d.pages[p.page]

        def seen(rect) -> list[float]:  # as the page is seen: points, y down
            return _bounds([_apply(to_view, *q) for q in ((rect[0], rect[1]), (rect[2], rect[3]))])

        x, y = _apply(to_view, p.x, p.y)
        near = [dict(t, seen=seen(t["rect"])) for t in s.text_looks(p.page)]
        if not near:
            near = [{"rect": r, "seen": seen(r)} for r in (_bounds(q) for q in found["texts"] or [])]
        at = suggest_place((x, y), [(f["kind"], seen(_bounds(f["quad"]))) for f in found["fields"]], near,
                           lambda t: _apply(to_view, *t["base"])[1] if "base" in t else None)
        side = at["beside"] or {}
        look = {"font": side.get("font", ""), "size": at["size"], "color": side.get("color", [0.0, 0.0, 0.0])}
        if p.look and side and "font" not in side:
            look.update(self._look_of(d, p.page, side["rect"], ctx) or {})
            look["font"] = look["font"] or next(iter(d.look_fonts.get(p.page, ())), "")
            at = suggest_place((x, y), [(f["kind"], seen(_bounds(f["quad"]))) for f in found["fields"]], near,
                               lambda t: None, look["size"])
        ux, uy = _apply(to_user, at["x"], at["y"])
        field = at["field"]
        return P.InsertSuggestion(
            box=P.AddedBox(x=round(ux, 2), y=round(uy, 2), size=round(look["size"] * 2) / 2 or 1, font=look["font"],
                           color=look["color"]),
            field=_bounds([_apply(to_user, *q) for q in ((field[0], field[1]), (field[2], field[3]))]) if field else None,
            seal=self._on_seal(d, p.page, [p.x, p.y, p.x, p.y], ctx))

    def _look_of(self, d: _Doc, page: int, rect, ctx: RequestContext) -> dict | None:
        """Font, size and colour of the line of a scan at ``rect``, as far as they can be told."""
        import cv2
        import numpy as np

        line = self.rpc_ocr_at(P.OcrAtParams(doc_id=d.doc_id, page=page, x=(rect[0] + rect[2]) / 2,
                                             y=(rect[1] + rect[3]) / 2), ctx).line
        if line is None or not line.chars or line.orientation:
            return None
        out: dict = {}
        img, _clip, _chars, _scale = self._line_crop(d, page, line)
        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
        t, _ = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
        core = gray <= np.percentile(gray[gray <= t], 30) if (gray <= t).any() else None
        if core is not None:
            b, g, r = (float(v) / 255 for v in np.median(img[core], axis=0))
            # the grey of scanned black print is the scanner's: new print is black
            out["color"] = [0.0, 0.0, 0.0] if max(r, g, b) - min(r, g, b) < 0.12 else [round(v, 3) for v in (r, g, b)]
        try:
            m = self.rpc_fonts_match(P.FontMatchParams(doc_id=d.doc_id, page=page, line=line), ctx)
        except RpcFailure as e:
            if e.code == ErrorCode.CANCELLED:
                raise
            return out
        # the lines of a page match now this copy of a face, now that: stay with the first
        usable = [c.postscript_name for c in m.candidates if c.embeddable]
        before = d.look_fonts.setdefault(page, [])
        font = next((f for f in before if f in usable), None) or next(iter(usable), None)
        if font is not None:
            out["font"] = font
            if font not in before:
                before.append(font)
            if 4 <= m.size_pt <= 200:
                out["size"] = m.size_pt
        return out

    def _on_seal(self, d: _Doc, page: int, rect, ctx: RequestContext) -> bool:
        """Whether a text at ``rect`` (or a point) would stand on a seal: what a seal
        says is never changed (ADR 0004)."""
        _w, _h, _to_user, to_view = d.pages[page]
        quad = [[rect[0], rect[3]], [rect[2], rect[3]], [rect[2], rect[1]], [rect[0], rect[1]]]
        xs = {rect[0], (rect[0] + rect[2]) / 2, rect[2]}
        jobs = [ocr_worker.OcrJob(d.render_path, page, None, None, _apply(to_view, x, (rect[1] + rect[3]) / 2)) for x in xs]
        futs = [self.pool.submit(ocr_worker.seal_check, j, quad if rect[2] > rect[0] else None) for j in jobs]
        return any([self._wait(f, ctx) for f in futs])

    def rpc_insert_preview(self, p: P.InsertPreviewParams, ctx: RequestContext):
        d, s = self._insert_page(p)
        ctx.check()
        try:
            r = s.insert_preview(p.page, p.box.model_dump(), p.text, p.scale, self.preview_dir, p.edit_id)
        except SessionError as e:
            raise _failure(e) from e
        ctx.check()
        self._prune_previews()
        return P.InsertPreviewResult(**{k: list(v) if isinstance(v, tuple) else v for k, v in r.items()})

    def rpc_insert_formula_for_picture(self, p: P.PictureFormulaParams, ctx: RequestContext):
        _d, s = self._insert_page(p)
        try:
            return P.PictureFormula(**s.formula_for_picture(p.page, p.line.quad, p.line.text))
        except SessionError as e:
            raise _failure(e) from e

    def rpc_plugins_list(self, p: P.Empty, ctx: RequestContext):
        return P.PluginList(plugins=[P.Plugin(**x) for x in self.plugins.listing()])

    def rpc_plugins_install(self, p: P.PluginInstallParams, ctx: RequestContext):
        try:
            self.plugins.install(Path(p.path).expanduser())
        except PluginError as e:
            raise RpcFailure(ErrorCode.REFUSED, str(e)) from e
        return self.rpc_plugins_list(P.Empty(), ctx)

    def rpc_plugins_remove(self, p: P.PluginParams, ctx: RequestContext):
        try:
            self.plugins.remove(p.name)
        except KeyError as e:
            raise RpcFailure(ErrorCode.NOT_FOUND, f"unknown plugin {p.name}") from e
        except PluginError as e:
            raise RpcFailure(ErrorCode.REFUSED, str(e)) from e
        return self.rpc_plugins_list(P.Empty(), ctx)

    def rpc_plugins_set_enabled(self, p: P.PluginToggleParams, ctx: RequestContext):
        try:
            self.plugins.set_enabled(p.name, p.enabled)
        except KeyError as e:
            raise RpcFailure(ErrorCode.NOT_FOUND, f"unknown plugin {p.name}") from e
        except OSError as e:
            raise RpcFailure(ErrorCode.INTERNAL, f"the setting could not be kept: {e}") from e
        return self.rpc_plugins_list(P.Empty(), ctx)

    def rpc_insert_commit(self, p: P.InsertCommitParams, ctx: RequestContext):
        d, s = self._insert_page(p)
        if s.is_signed and not (p.acknowledge_signature or s.signature_warning_acknowledged):
            raise RpcFailure(ErrorCode.SIGNATURE_NOT_ACKNOWLEDGED,
                             "this document is digitally signed; editing invalidates the signature")
        try:
            dry = s.insert_preview(p.page, p.box.model_dump(), p.text, 1.0, self.preview_dir, p.edit_id)
            if dry.get("text_rect") and self._on_seal(d, p.page, dry["text_rect"], ctx):
                return P.InsertCommitResult(status="seal", changes=self._changes(d, s, {}))
            if s.is_signed:
                s.signature_warning_acknowledged = True
            res, rep = s.insert_commit(p.page, p.box.model_dump(), p.text, p.edit_id, p.whole_page)
        except SessionError as e:
            raise _failure(e) from e
        return P.InsertCommitResult(**res, changes=self._changes(d, s, rep.page_revs))

    def rpc_edit_send_behind_preview(self, p: P.SendBehindPreviewParams, ctx: RequestContext):
        d, s = self._session(p.doc_id)
        ctx.check()
        try:
            r = s.send_behind_preview(p.page, p.target, p.scale, self.preview_dir)
        except SessionError as e:
            raise _failure(e) from e
        ctx.check()
        self._prune_previews()
        rect = r.pop("rect", None)
        return P.SendBehindPreview(**r, rect=list(rect) if rect else None)

    def rpc_edit_send_behind(self, p: P.SendBehindCommitParams, ctx: RequestContext):
        d, s = self._session(p.doc_id)
        if s.is_signed and not (p.acknowledge_signature or s.signature_warning_acknowledged):
            raise RpcFailure(ErrorCode.SIGNATURE_NOT_ACKNOWLEDGED,
                             "this document is digitally signed; editing invalidates the signature")
        if s.is_signed:
            s.signature_warning_acknowledged = True
        try:
            res, rep = s.send_behind(p.page, p.target)
        except SessionError as e:
            raise _failure(e) from e
        return P.SendBehindResult(**res, changes=self._changes(d, s, rep.page_revs))

    def rpc_edit_preview(self, p: P.PreviewParams, ctx: RequestContext):
        d, s = self._session(p.doc_id)
        ctx.check()
        r = s.preview(_to_sel(p.selection), p.text, _place(p), p.scale, self.preview_dir, p.allow_overflow,
                      p.preferred_font, p.style.model_dump() if p.style else None)
        ctx.check()
        self._prune_previews()
        rect = r.pop("rect", None)
        return P.PreviewResult(**r, rect=list(rect) if rect else None)

    def rpc_edit_commit(self, p: P.CommitParams, ctx: RequestContext):
        d, s = self._session(p.doc_id)
        if s.is_signed and not (p.acknowledge_signature or s.signature_warning_acknowledged):
            raise RpcFailure(ErrorCode.SIGNATURE_NOT_ACKNOWLEDGED,
                             "this document is digitally signed; editing invalidates the signature")
        if s.is_signed:
            s.signature_warning_acknowledged = True
        res, rep = s.commit(_to_sel(p.selection), p.text, _place(p), p.allow_overflow, p.preferred_font,
                            p.style.model_dump() if p.style else None)
        return P.CommitResult(**res if "edit_id" in res else dict(res, edit_id=None),
                              changes=self._changes(d, s, rep.page_revs))

    def rpc_edit_undo(self, p: P.DocParams, ctx: RequestContext):
        d, s = self._session(p.doc_id)
        return self._changes(d, s, s.undo().page_revs)

    def rpc_edit_redo(self, p: P.DocParams, ctx: RequestContext):
        d, s = self._session(p.doc_id)
        return self._changes(d, s, s.redo().page_revs)

    def rpc_edit_set_enabled(self, p: P.ToggleParams, ctx: RequestContext):
        d, s = self._session(p.doc_id)
        try:
            rep = s.set_enabled(p.edit_id, p.enabled)
        except SessionError as e:
            raise _failure(e) from e
        return self._changes(d, s, rep.page_revs)

    def rpc_edit_set_seal(self, p: P.SetSealParams, ctx: RequestContext):
        d, s = self._session(p.doc_id)
        try:
            rep = s.set_seal(p.edit_id, p.seal)
        except SessionError as e:
            raise _failure(e) from e
        return self._changes(d, s, rep.page_revs)

    def rpc_edit_find(self, p: P.FindParams, ctx: RequestContext):
        if not p.query and not p.convert:
            raise RpcFailure(ErrorCode.INVALID_PARAMS, "nothing to find")
        d, s = self._session(p.doc_id, write=False)
        try:
            matches, truncated = s.find(p.query, p.case_sensitive, p.pages, cancelled=ctx.cancelled,
                                        regex=p.regex, replacement=p.replacement if p.regex else None,
                                        convert=p.convert)
        except SessionError as e:
            raise _failure(e) from e
        ctx.check()
        return P.FindResult(matches=[P.FindMatch(selection=P.Selection(**_sel_dict(m.selection)), context=m.context, context_start=m.context_start,
                                                 replacement=m.replacement)
                                     for m in matches], truncated=truncated)

    def rpc_edit_replace_all(self, p: P.ReplaceAllParams, ctx: RequestContext):
        d, s = self._session(p.doc_id)
        if not p.dry_run and s.is_signed and not (p.acknowledge_signature or s.signature_warning_acknowledged):
            raise RpcFailure(ErrorCode.SIGNATURE_NOT_ACKNOWLEDGED,
                             "this document is digitally signed; editing invalidates the signature")
        if not p.dry_run and s.is_signed:
            s.signature_warning_acknowledged = True

        def progress(done: int, total: int) -> None:
            if done < len(p.selections):  # nothing has changed yet
                ctx.check()
            ctx.progress(done, total, "replace")

        try:
            results, rep = s.replace_all([_to_sel(x) for x in p.selections], p.text, p.layout, p.allow_overflow,
                                         p.dry_run, p.preferred_font, texts=p.texts, progress=progress)
        except SessionError as e:
            raise _failure(e) from e
        keys = P.ReplaceOutcome.model_fields
        outs = [P.ReplaceOutcome(**{k: v for k, v in r.items() if k in keys}) for r in results]
        changes = None if p.dry_run else self._changes(d, s, rep.page_revs)
        return P.ReplaceAllResult(results=outs, changes=changes)

    def rpc_edit_history(self, p: P.DocParams, ctx: RequestContext):
        d = self._doc(p.doc_id)
        if d.session is None:
            return P.History(edits=[], can_undo=False, can_redo=False)
        return _history(d.session)

    def rpc_session_save_as(self, p: P.SaveAsParams, ctx: RequestContext):
        d, s = self._session(p.doc_id)
        # The session refuses its own original; the other open documents' originals are
        # ReGlyph's to protect as well.
        target = Path(p.path).expanduser().resolve()
        with self._cv:
            others = [Path(x) for o in self.docs.values() if o is not d for x in (o.path, o.shown) if x]
        for src in others:
            if src.resolve() == target or (target.exists() and src.exists() and target.samefile(src)):
                raise RpcFailure(ErrorCode.REFUSED,
                                 f"{src.name} is open in ReGlyph; ReGlyph never overwrites an open document")
        lines = None
        if p.text_layer != "off" and d.kind == "image" and target.suffix.lower() == ".pdf":
            lines = self._text_layer_lines(d, p.text_layer == "read", ctx)
        try:
            return P.ExportReport(**s.save_as(Path(p.path), p.xmp, lines))
        except SessionError as e:
            raise _failure(e) from e

    def _text_layer_lines(self, d: _Doc, read: bool, ctx: RequestContext) -> list:
        """What OCR read on an image document, for its PDF's invisible text: from the
        page read before, or (``read``) by reading it now. None when there is nothing."""
        from ..ocr.models import find_models
        from ..render.text_layer import Line, column

        models = find_models()
        if models is None:
            if read:
                raise RpcFailure(ErrorCode.UNSUPPORTED, "OCR models are not installed")
            return None
        cache = self._ocr_cache_path(d, 0, models.id)
        res = self._read_ocr_cache(d, cache)
        if res is None:
            if not read:
                return None
            ctx.progress(0, 1, "ocr")
            res = self._ocr_page_to(d, d.render_path, 0, cache, ctx)
            ctx.progress(1, 1, "ocr")
        ctx.check()  # cancelled while reading: nothing is written
        lines, _script = self._flag(d, res["lines"])
        a, b, c, dd, e, f = d.pages[0][3]  # user space -> the page's MuPDF space

        def view(quad):
            return [[a * x + c * y + e, b * x + dd * y + f] for x, y in quad]

        return [(column if ln.orientation else Line)(
                    ln.text, view(ln.quad), [view(ch.quad) for ch in ln.chars] if len(ln.chars) == len(ln.text) else [])
                for ln in sorted(lines, key=lambda ln: ln.reading_order)]

    def rpc_session_to_pdf(self, p: P.ToPdfParams, ctx: RequestContext):
        d, s = self._session(p.doc_id)
        if d.kind != "image":
            raise RpcFailure(ErrorCode.INVALID_PARAMS, "only an image document is turned into a PDF")
        folder = self.converted_dir / d.key[:16]
        folder.mkdir(parents=True, exist_ok=True)
        target = folder / f"{Path(d.path).stem}.pdf"
        lines = self._text_layer_lines(d, False, ctx) if p.searchable else None
        try:
            s.save_as(target, True, lines)
        except SessionError as e:
            raise _failure(e) from e
        return P.PathResult(path=str(target))

    def rpc_session_verify(self, p: P.VerifyParams, ctx: RequestContext):
        d, s = self._session(p.doc_id, write=False)
        target = Path(p.path).expanduser()
        if not target.is_file():
            raise RpcFailure(ErrorCode.NOT_FOUND, f"no saved copy at {target.name}")
        r = s.verify_saved(target, cancelled=ctx.cancelled)
        ctx.check()
        return P.VerifyResult(**r)

    def rpc_project_save(self, p: P.ProjectSaveParams, ctx: RequestContext):
        d, s = self._session(p.doc_id)
        return P.PathResult(path=s.save_project(Path(p.path)))

    def rpc_project_open(self, p: P.ProjectOpenParams, ctx: RequestContext):
        project = Path(p.path).expanduser()
        try:
            manifest, records = EditSession.read_project(project)
        except (SessionError, FileNotFoundError) as e:
            raise RpcFailure(ErrorCode.UNSUPPORTED if isinstance(e, SessionError) else ErrorCode.NOT_FOUND,
                             str(e)) from e
        src = Path(p.source_path).expanduser().resolve() if p.source_path \
            else EditSession.project_source(project, manifest)
        if not src.exists():
            raise RpcFailure(ErrorCode.SOURCE_CHANGED, f"the original file is missing: {src.name}",
                             {"source_path": str(src), "reason": "missing"})
        with self._cv:
            open_before = set(self.docs)
        info = self.rpc_session_open(P.OpenParams(path=str(src), password=p.password), ctx)
        modified = RpcFailure(ErrorCode.SOURCE_CHANGED, f"{src.name} was modified after the project was saved",
                              {"source_path": str(src), "reason": "modified"})

        def refuse() -> RpcFailure:
            # the UI never learns this doc_id: a file opened only for the check must not stay open
            if info.doc_id not in open_before:
                self.rpc_session_close(None, P.DocParams(doc_id=info.doc_id))
            return modified

        d = self._doc(info.doc_id)
        if d.key[:16] != manifest["source_sha256"][:16]:
            raise refuse()
        d, s = self._session(info.doc_id)
        if s.project_sha256 != manifest["source_sha256"]:  # the whole hash, not only the cache key's prefix
            raise refuse()
        rep = s.load_records(records, manifest.get("signature_warning_acknowledged", False))
        return P.ProjectOpened(info=info, changes=self._changes(d, s, rep.page_revs))

    # ------------------------------------------------------------ fonts (phase 4)

    def _build_fonts(self, ctx: RequestContext | None = None) -> dict:
        with self._fonts_lock:  # one scan at a time
            self._fonts_state["building"] = True
            try:
                if ctx is None:
                    time.sleep(2.0)  # let the first document open first
                r = self.fonts.rebuild(ctx.progress if ctx else None, ctx.cancelled if ctx else None)
                self._fonts_state.update(last_ms=r["ms"], error="")
                return r
            except Exception as e:  # noqa: BLE001
                self._fonts_state["error"] = f"{type(e).__name__}: {e}"
                print(f"[core] font index: {e}", file=sys.stderr, flush=True)
                raise
            finally:
                self._fonts_state["building"] = False

    def rpc_fonts_status(self, mid, p: P.Empty):
        s = self._fonts_state
        return P.FontsStatus(faces=self.fonts.count(), building=s["building"], last_ms=s["last_ms"], error=s["error"])

    def rpc_fonts_rebuild(self, p: P.Empty, ctx: RequestContext):
        return P.FontsRebuilt(**self._build_fonts(ctx))

    def rpc_fonts_covering(self, p: P.FontCoveringParams, ctx: RequestContext):
        ctx.check()
        # Font discovery and the initial index build must stay off the RPC
        # dispatch thread. Waiting on this lock also avoids returning an empty
        # list while the startup scan is still populating a new index.
        with self._fonts_lock:
            faces = [f for f in self.fonts.covering(p.text) if f.embeddable]
        ctx.check()
        faces.sort(key=lambda f: (f.postscript_name, -f.glyph_count, f.family, f.style, f.path, f.index))
        unique: dict[str, P.FontChoice] = {}
        for face in faces:
            unique.setdefault(face.postscript_name, P.FontChoice(
                postscript_name=face.postscript_name, family=face.family, style=face.style))
        return P.FontsCoveringResult(faces=list(unique.values()))

    def rpc_fonts_document(self, p: P.DocParams, ctx: RequestContext):
        """The fonts of a PDF and which of them are not installed here."""
        from ..fonts.report import document_fonts

        d = self._doc(p.doc_id)
        if d.kind != "pdf":
            return P.DocFontsResult(fonts=[], kind=d.kind, scanned=True)
        ctx.check()
        with d.lock, self._fonts_lock:  # the work copy can change under an edit
            fonts = document_fonts(d.render_path, self.fonts)
        ctx.check()
        # Every page is read, whatever the first one is: the fonts of the native
        # pages of a mixed PDF are listed; a PDF with none is all pictures.
        return P.DocFontsResult(fonts=[P.DocFont(**vars(f)) for f in fonts], kind=d.kind, scanned=not fonts)

    def _line_crop(self, d: _Doc, page: int, line: P.OcrLine, scale: float = 300 / 72):
        """Gray + BGR crop around an OCR line, the clip (MuPDF space) and character
        boxes in crop pixels."""
        import numpy as np
        import pymupdf

        _w, _h, _to_user, to_view = d.pages[page]
        a, b, c, dd, e, f = to_view

        def mu(pt):
            return a * pt[0] + c * pt[1] + e, b * pt[0] + dd * pt[1] + f

        pts = [mu(q) for q in line.quad]
        xs, ys = [q[0] for q in pts], [q[1] for q in pts]
        pad = (max(ys) - min(ys)) * 0.3
        clip = pymupdf.Rect(min(xs) - pad, min(ys) - pad, max(xs) + pad, max(ys) + pad)
        with pymupdf.open(d.render_path) as doc:
            clip &= doc[page].rect
            pix = doc[page].get_pixmap(matrix=pymupdf.Matrix(scale, scale), clip=clip, alpha=False)
        img = np.frombuffer(pix.samples, np.uint8).reshape(pix.h, pix.w, pix.n)[:, :, ::-1].copy()  # RGB -> BGR
        chars = []
        for ch in line.chars:
            cp = [mu(q) for q in ch.quad]
            cx, cy = [q[0] for q in cp], [q[1] for q in cp]
            chars.append((ch.char, ((min(cx) - clip.x0) * scale, (min(cy) - clip.y0) * scale,
                                    (max(cx) - clip.x0) * scale, (max(cy) - clip.y0) * scale)))
        return img, clip, chars, scale

    def _clip_to_user(self, d: _Doc, page: int, clip) -> list[float]:
        _w, _h, to_user, _tv = d.pages[page]
        a, b, c, dd, e, f = to_user
        pts = [(a * x + c * y + e, b * x + dd * y + f) for x, y in
               ((clip.x0, clip.y0), (clip.x1, clip.y0), (clip.x0, clip.y1), (clip.x1, clip.y1))]
        return [round(min(p[0] for p in pts), 3), round(min(p[1] for p in pts), 3),
                round(max(p[0] for p in pts), 3), round(max(p[1] for p in pts), 3)]

    def _raster_fit(self, d: _Doc, page: int, line: P.OcrLine, fonts: list[str], ctx: RequestContext,
                    chosen: str = "", need: bool = False):
        """Fit a line at the own pixels of the image it is in: the page's image
        (image documents and scans), or the picture under it on a native page
        (a logo in a printed web page). Returns (session, record base, ranked,
        crop bbox, px per pt) or None when there is no image to edit; with
        ``need``, a picture that cannot be edited in place is refused saying
        why. Results are cached per line."""
        import cv2

        from ..document.raster import NO_PICTURE
        from ..fonts.match import CharBox, _binarize, _snap_to_gaps, trim_to_text
        from ..fonts.substitute import monospaced, typewriter_faces, usual_faces
        from ..render.inverse import NoInk, light_text, rerank
        from ..render.raster_edit import digit_aspect_error, params_to_dict
        from ..render.unread import around, better_apart, find

        _d, s = self._session(d.doc_id, write=False)
        xref = 0
        try:
            if not self._image_page(d, page):
                xref = s.picture_at(page, line.quad)
            im = s.page_image(page, xref=xref)
        except SessionError as e:
            if need and not self._image_page(d, page) and str(e) != NO_PICTURE:
                raise RpcFailure(ErrorCode.UNSUPPORTED, f"{PICTURE_REFUSED}: {e}") from None
            return None
        key = (page, tuple(tuple(round(v, 1) for v in q) for q in line.quad), line.text, chosen)
        if key in s.fits:
            return s.fits[key]
        if chosen:  # the user's own choice: fit that face and no other
            fonts = [chosen]
        elif not fonts:
            fonts = [c.postscript_name for c in self.rpc_fonts_match(
                P.FontMatchParams(doc_id=d.doc_id, page=page, line=line), ctx).candidates[:3]]
        faces = [f for f in (self.fonts.by_postscript_name(n) for n in fonts) if f is not None]
        geo = s.raster_geometry(page, line.quad, [(c.char, c.quad, c.confidence) for c in line.chars], xref)
        if not chosen:
            # the usual faces of Chinese documents compete too: matching small
            # print by outline alone often leaves them out of its first three
            faces += [f for f in usual_faces(self.fonts, line.text) if f.id not in {x.id for x in faces}]
            # and a typed line's typewriter faces, which it seldom ranks at all
            if monospaced([b for _c, b, _f in geo["chars"]]):
                faces += [f for f in typewriter_faces(self.fonts, line.text) if f.id not in {x.id for x in faces}]
        if not faces:
            raise RpcFailure(ErrorCode.NOT_FOUND, "no installed font matches this line")
        if line.orientation:
            out = self._column_fit(s, im, geo, line, faces, chosen, ctx)
            s.fits[key] = out
            return out
        H, W = im.pixels.shape[:2]
        whole = geo["quad"]
        # light text on a darker ground is fitted and edited on the negative
        # (the editor reads ink as darker than paper)
        inverted = _light_line(im.pixels, whole, light_text)
        pixels = 255 - im.pixels if inverted else im.pixels
        geo["quad"] = trim_to_text(cv2.cvtColor(pixels, cv2.COLOR_BGR2GRAY), whole,
                                   [CharBox(c, tuple(b)) for c, b, _ in geo["chars"]])
        qx = [q[0] for q in geo["quad"]]
        qy = [q[1] for q in geo["quad"]]
        lh = max(qy) - min(qy)
        # no margin on a side that was trimmed: what lies there is not the text
        pad_l = 0.3 * lh if min(qx) == min(q[0] for q in whole) else 0.0
        pad_r = 0.3 * lh if max(qx) == max(q[0] for q in whole) else 0.0
        x0, y0 = int(max(0, min(qx) - pad_l)), int(max(0, min(qy) - 0.3 * lh))
        x1, y1 = int(min(W, max(qx) + pad_r)), int(min(H, max(qy) + 0.3 * lh))
        crop = pixels[y0:y1, x0:x1]
        chars = [(c, (b[0] - x0, b[1] - y0, b[2] - x0, b[3] - y0)) for c, b, _ in geo["chars"]]
        snapped = _snap_to_gaps(_binarize(cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)), [CharBox(c, b) for c, b in chars])
        chars = [(c, box) for (c, _), box in zip(chars, snapped)]
        try:
            ranked = rerank(crop, line.text, chars, faces, self.fonts, top=len(faces), cancelled=ctx.cancelled,
                            weights=not chosen)[:3]
        except NoInk as e:  # a picture with the line's underline only, say, under text of the page's own
            if need:
                raise RpcFailure(ErrorCode.UNSUPPORTED, f"{PICTURE_REFUSED}: {PAGE_TEXT}" if xref else str(e)) from None
            return None
        except InterruptedError:
            raise RpcFailure(ErrorCode.CANCELLED, "cancelled") from None
        best = ranked[0].result
        if not chosen and len(ranked) > 1 and sum(ch.isdigit() for ch in line.text) >= 3:
            # A small whole-line residual advantage can come from the Han
            # characters and hide a much poorer digit fit (for example, a
            # narrow Song face for a line printed in sans figures). Use several
            # reliable source digits as shape evidence, then retain the normal
            # whole-line ranking when the digit shapes are close.
            digit_scores = []
            for candidate in ranked:
                if candidate.alike != ranked[0].alike:
                    continue  # the Chinese characters are plainly another face's
                error, count = digit_aspect_error(crop, line.text, chars, candidate.result.params)
                if count >= 3:
                    digit_scores.append((error, candidate))
            if len(digit_scores) > 1:
                baseline = next((score for score, item in digit_scores if item is ranked[0]), None)
                if baseline is not None:
                    digit_error, digit_fit = min(digit_scores, key=lambda item: item[0])
                    if (digit_fit is not ranked[0] and digit_error + 0.15 < baseline
                            and digit_error <= 0.75 * baseline
                            and digit_fit.appearance <= 1.8 * ranked[0].appearance):
                        ranked = [digit_fit, *(item for item in ranked if item is not digit_fit)]
                        best = ranked[0].result
        # snapped boxes back to page-image pixels (the glyph bank copies from them)
        geo["chars"] = [[c, [b[0] + x0, b[1] + y0, b[2] + x0, b[3] + y0], conf]
                        for (c, b), (_, _, conf) in zip(chars, geo["chars"])]
        base = dict(geo, params=params_to_dict(best.params), origin=[best.origin[0] + x0, best.origin[1] + y0],
                    bank=True, span=True, fine=True, ground=1)  # span: only the changed characters are redrawn
        # print the reading left out: the font is fitted to the longest stretch without any,
        # since a fit of the whole line would be spread over one cell too many
        fixed = [i for i, c in enumerate(line.chars) if "corrected" in c.flags]
        if len(geo["chars"]) == len(line.text):
            def left_out_of(chars) -> tuple[list, tuple | None]:
                found = find(pixels, whole, chars, best.params, fixed)
                fit = self._stretch_fit(pixels, chars, found, faces, chosen, ctx) if found else None
                return (find(pixels, whole, chars, fit[0][0].result.params, fixed), fit) if fit else (found, None)

            left_out, fit = left_out_of(geo["chars"])
            ways = [geo["chars"]]
            if not fixed and any(c.apart for c in line.chars):
                # the characters may stand elsewhere, with one between them that was not read
                moved = s.raster_geometry(page, line.quad, [(c.char, c.apart or c.quad, c.confidence)
                                                            for c in line.chars], xref)["chars"]
                moved = [m if c.apart else own for m, own, c in zip(moved, geo["chars"], line.chars)]
                ways.append(moved)
                other, fit2 = left_out_of(moved)
                p2 = fit2[0][0].result.params if fit2 else best.params
                if other and better_apart(geo["chars"], left_out, moved, other, p2):
                    geo["chars"], left_out, fit = moved, other, fit2
                    base["chars"] = moved
            if fit is not None and left_out:  # (with the better font there may be nothing left out)
                ranked, start = fit
                best = ranked[0].result
                base.update(params=params_to_dict(best.params), origin=start)
            if left_out:
                base.update(quad=around(geo["quad"], left_out), unread=[u.plain() for u in left_out])
            elif maybe := [u.plain() for w in ways for u in find(pixels, whole, w, best.params, fixed, sure=False)]:
                base["maybe_unread"] = maybe  # too little to go by, but the user is told (``_doubtful``)
        if inverted:
            base["inverted"] = True
        if not chosen:  # the line is fitted as a whole; its digits may be nearer to another candidate
            base["digit_faces"] = [[f.path, f.index] for f in faces]
        out = (s, base, ranked, (x0, y0, x1, y1), self._px_per_pt(im))
        s.fits[key] = out
        return out

    def _stretch_fit(self, pixels, chars, left_out, faces: list, chosen: str, ctx: RequestContext):
        """The fit of the longest stretch of ``chars`` with no unread print in it: the ranked
        fonts, and where its baseline starts in ``pixels``. None when it is too short to tell."""
        from ..render.inverse import NoInk, rerank
        from ..render.unread import longest

        a, b = longest(chars, left_out)
        while a < b and chars[a][0].isspace():
            a += 1
        while a < b and chars[b - 1][0].isspace():
            b -= 1
        some = chars[a:b]
        if sum(not c.isspace() for c, *_ in some) < 2:
            return None
        lh = max(q[3] - q[1] for _, q, _ in some)
        ends = [u.x1 for u in left_out if u.at <= a] + ([chars[a - 1][1][2]] if a else [])
        starts = [u.x0 for u in left_out if u.at >= b] + ([chars[b][1][0]] if b < len(chars) else [])
        x0, x1 = some[0][1][0], some[-1][1][2]
        x0 = int(max(0, x0 - 0.3 * lh, *((x0 + e) / 2 for e in ends)))  # not its neighbours' ink
        x1 = int(min(pixels.shape[1], x1 + 0.3 * lh, *((x1 + s) / 2 for s in starts)))
        y0 = int(max(0, min(q[1] for _, q, _ in some) - 0.3 * lh))
        y1 = int(min(pixels.shape[0], max(q[3] for _, q, _ in some) + 0.3 * lh))
        try:
            ranked = rerank(pixels[y0:y1, x0:x1], "".join(c for c, *_ in some),
                            [(c, (q[0] - x0, q[1] - y0, q[2] - x0, q[3] - y0)) for c, q, _ in some], faces, self.fonts,
                            top=len(faces), cancelled=ctx.cancelled, weights=not chosen)[:3]
        except NoInk:
            return None
        except InterruptedError:
            raise RpcFailure(ErrorCode.CANCELLED, "cancelled") from None
        best = ranked[0].result
        return ranked, [best.origin[0] + x0, best.origin[1] + y0]

    @staticmethod
    def _px_per_pt(im) -> float:
        return 1 / math.sqrt(abs(im.to_page.a * im.to_page.d - im.to_page.b * im.to_page.c))

    def _column_fit(self, s: EditSession, im, geo: dict, line: P.OcrLine, faces: list, chosen: str,
                    ctx: RequestContext):
        """``_raster_fit`` for a column of vertical text: its characters are fitted side by
        side, as a horizontal line (``render.column_edit``)."""
        import cv2

        from ..fonts.match import CharBox, _binarize, _snap_to_gaps
        from ..render.column_edit import measure, strip
        from ..render.inverse import light_text, rerank
        from ..render.raster_edit import params_to_dict

        inverted = _light_line(im.pixels, geo["quad"], light_text)
        pixels = 255 - im.pixels if inverted else im.pixels
        try:
            col = measure(pixels, geo["quad"], geo["chars"])
            st = strip(pixels, col, geo["chars"])
        except ValueError as e:
            raise _not_cells(e) from None
        side = int(0.7 * col.side)  # a third of a line of paper all around, as for a horizontal one
        crop = st.pixels[side:-side, side:-side]
        boxes = [CharBox(c, tuple(v - side for v in b)) for c, b, _ in st.chars]
        chars = [(b.char, box) for b, box in
                 zip(boxes, _snap_to_gaps(_binarize(cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)), boxes))]
        if not chosen:
            # the other weights of the best matches, each judged by how it looks: within a family
            # the ink alone prefers the bolder one on a scan
            near = [f for g in faces[:2] for f in self.fonts.faces() if f.family == g.family and f.italic == g.italic
                    and f.embeddable and abs(f.weight - g.weight) <= 300]
            faces = list({f.id: f for f in [*faces, *near]}.values())
        try:
            ranked = rerank(crop, st.text, chars, faces, self.fonts, top=len(faces), cancelled=ctx.cancelled,
                            weights=False, level=True)[:3]
        except InterruptedError:
            raise RpcFailure(ErrorCode.CANCELLED, "cancelled") from None
        best = ranked[0].result
        base = dict(geo, params=params_to_dict(best.params), origin=[best.origin[0] + side, best.origin[1] + side],
                    column=col.plain(), ground=1)
        if inverted:
            base["inverted"] = True
        xs, ys = [q[0] for q in geo["quad"]], [q[1] for q in geo["quad"]]
        H, W = pixels.shape[:2]
        pad = 0.3 * col.pitch
        box = (int(max(0, min(xs) - pad)), int(max(0, min(ys) - pad)), int(min(W, max(xs) + pad)),
               int(min(H, max(ys) + pad)))
        return s, base, ranked, box, self._px_per_pt(im)

    def rpc_render_fit(self, p: P.RenderFitParams, ctx: RequestContext):
        import uuid

        import cv2
        import numpy as np

        from ..fonts.match import CharBox, _binarize, _snap_to_gaps
        from ..render.inverse import rerank
        from ..render.text_renderer import composite, render

        d = self._doc(p.doc_id)
        if p.page >= len(d.pages):
            raise RpcFailure(ErrorCode.INVALID_PARAMS, f"page {p.page} out of range")
        faces = [f for f in (self.fonts.by_postscript_name(n) for n in p.fonts) if f is not None]
        if not faces:
            raise RpcFailure(ErrorCode.NOT_FOUND, "none of the fonts is installed")
        t = time.perf_counter()
        rf = self._raster_fit(d, p.page, p.line, p.fonts, ctx)
        if rf is not None:  # raster page: fitted at the image's own pixels
            from ..render.raster_edit import params_from_dict

            s, base, ranked, (x0, y0, x1, y1), scale = rf
            best = ranked[0].result
            bp = params_from_dict(base["params"])
            xref = base.get("xref", 0)
            img = s.page_image(p.page, xref=xref).pixels[y0:y1, x0:x1]
            org = (base["origin"][0] - x0, base["origin"][1] - y0)
            if base.get("column"):
                from ..render.column_edit import reproduced

                rep = reproduced(base, p.line.text, bp, (x0, y0, x1, y1), best.measured.bg_color)
            elif base.get("unread"):
                from ..render.unread import reproduced

                rep = reproduced(base, bp, (x0, y0, x1, y1), best.measured.bg_color)
            else:
                rep = composite(np.full_like(img, best.measured.bg_color), render(p.line.text, bp), bp, org)
            if base.get("inverted"):  # fitted on the negative: shown as the page has it
                rep = 255 - rep
            out = self.preview_dir / f"preview_{uuid.uuid4().hex[:12]}.png"
            imwrite(out, rep)
            self._prune_previews()
            return self._fit_result(out, list(s.px_rect_to_user(p.page, (x0, y0, x1, y1), xref)), rep, ranked, bp,
                                    best.residual, scale, t)
        _horizontal(p.line)
        img, clip, chars, scale = self._line_crop(d, p.page, p.line)
        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
        snapped = _snap_to_gaps(_binarize(gray), [CharBox(c, b) for c, b in chars])
        chars = [(c, box) for (c, _), box in zip(chars, snapped)]
        text = p.line.text
        try:
            ranked = rerank(img, text, chars, faces, self.fonts, top=3, cancelled=ctx.cancelled)
        except InterruptedError:
            raise RpcFailure(ErrorCode.CANCELLED, "cancelled") from None
        best = ranked[0].result
        bg = np.full_like(img, best.measured.bg_color)
        rep = composite(bg, render(text, best.params), best.params, best.origin)
        out = self.preview_dir / f"preview_{uuid.uuid4().hex[:12]}.png"
        imwrite(out, rep)
        self._prune_previews()
        return self._fit_result(out, self._clip_to_user(d, p.page, clip), rep, ranked, best.params,
                                best.residual, scale, t)

    def _fit_result(self, out, rect, rep, ranked, bp, residual, scale, t) -> P.RenderFitResult:
        by_id = {f.id: f for f in self.fonts.faces()}
        b_, g_, r_ = bp.color
        quality = "good" if residual < 0.08 else "fair" if residual < 0.15 else "poor"
        return P.RenderFitResult(
            file=str(out), rect=list(rect), w=rep.shape[1], h=rep.shape[0],
            font=by_id[ranked[0].face_id].postscript_name, size_pt=round(bp.size_px / scale, 2),
            h_scale=round(bp.h_scale, 3), tracking_pt=round(bp.tracking_px / scale, 3),
            rotation_deg=round(bp.rotation_deg, 2), blur_px=round(bp.blur_sigma, 2),
            color=f"#{r_:02x}{g_:02x}{b_:02x}", residual=residual, quality=quality,
            ranked=[P.RankedFont(postscript_name=by_id[r.face_id].postscript_name, residual=r.result.residual)
                    for r in ranked],
            ms=round((time.perf_counter() - t) * 1000, 1))

    def _with_donors(self, d: _Doc, s: EditSession, page: int, line: P.OcrLine, text: str, base: dict,
                     ctx: RequestContext, how: str = "read") -> tuple[dict, str]:
        """The edit record plus glyphs of characters this line lacks, cut from
        other lines of the page as first opened (original pixels and their
        OCR, from the cache, or read now: clicking a line reads only that
        line): on a dot-matrix or typewritten page the document's own glyphs
        match where no installed font does.

        ``how`` (``page_glyphs``): "read" reads the page first when it was not
        (a minute on a slow computer, which held up the preview); "auto" takes
        them only from a page read before; "off" never. Gives the record and
        "used", "available" (the page was not read: reading it might find them)
        or "none"."""
        from ..ocr.models import find_models
        from ..render.raster_edit import donor_glyphs, line_print

        wanted = {c for c in text if not c.isspace()} - set(line.text)
        xref = base.get("xref", 0)
        models = find_models()
        if not wanted or models is None or how == "off":
            return base, "none"
        f = self._ocr_cache_path(d, page, models.id, original=True)
        try:
            res = self._read_ocr_cache(d, f)
            if res is None:
                if how != "read":
                    return base, "available"
                # an edited page's working copy shows the edits: read the file as opened
                res = self._ocr_page_to(d, d.path if d.rev(page) else d.render_path, page, f, ctx)
            lines = res["lines"]
        except (OSError, ValueError, KeyError):
            return base, "none"
        im = s.page_image(page, xref=xref)
        H, W = im.original.shape[:2]
        if base.get("column"):
            return self._column_donors(s, page, lines, wanted, base, im, xref)
        cand = []
        for ln in lines:
            if ln.get("orientation") or not any(c["char"] in wanted for c in ln.get("chars", [])):
                continue
            geo = s.raster_geometry(page, ln["quad"], [(c["char"], c["quad"], c["confidence"]) for c in ln["chars"]],
                                    xref)
            if xref and not all(-1 <= x <= W + 1 and -1 <= y <= H + 1 for x, y in geo["quad"]):
                continue  # a line outside the picture: not its pixels
            cand.append((geo["quad"], [(c, b, conf) for c, b, conf in geo["chars"]]))
        source = 255 - im.original if base.get("inverted") else im.original  # glyphs as the edit sees them
        # only lines printed like this one lend it glyphs: not a heading's bold
        # digits, nor a footnote's small ones (the line as opened: its own print)
        geo = s.raster_geometry(page, line.quad, [(c.char, c.quad, c.confidence) for c in line.chars], xref)
        like = line_print(source, geo["quad"], geo["chars"], unsure=True)
        donors = donor_glyphs(source, cand, wanted, like=like) if cand and like is not None else {}
        return (dict(base, donors=donors), "used") if donors else (base, "none")

    @staticmethod
    def _column_donors(s: EditSession, page: int, lines: list[dict], wanted: set[str], base: dict, im,
                       xref: int) -> tuple[dict, str]:
        """``_with_donors`` for a column: from the page's other columns printed like it, then
        from its horizontal lines; marks from the columns only, where they stand as here."""
        from ..render.column_edit import Column, NotCells, fills_cell, lend_mark, measure, strip
        from ..render.raster_edit import donor_glyphs, line_print

        H, W = im.original.shape[:2]
        source = 255 - im.original if base.get("inverted") else im.original
        col = Column.of(base["column"])
        own = strip(source, col, base["chars"])  # (as opened: an edit before may have changed some of it)
        like = line_print(own.pixels, own.quad, own.chars, unsure=True)
        donors, marks, rows = {}, {}, []
        for ln in lines:
            lack = {c["char"] for c in ln.get("chars", [])} & (wanted - set(donors) - set(marks))
            if not lack:
                continue
            geo = s.raster_geometry(page, ln["quad"], [(c["char"], c["quad"], c["confidence"]) for c in ln["chars"]],
                                    xref)
            if xref and not all(-1 <= x <= W + 1 and -1 <= y <= H + 1 for x, y in geo["quad"]):
                continue
            if not ln.get("orientation"):
                rows.append((geo["quad"], [(c, b, conf) for c, b, conf in geo["chars"]]))
                continue
            try:
                other = measure(source, geo["quad"], geo["chars"])
                if abs(other.pitch / col.pitch - 1) > 0.08:
                    continue
                st = strip(source, other, geo["chars"])
            except NotCells:
                continue
            if like is not None:  # (without it any line would lend, whatever its ink)
                donors.update(donor_glyphs(st.pixels, [(st.quad, st.chars)], {c for c in lack if fills_cell(c)},
                                           like=like))
            for c in lack:
                if not fills_cell(c) and (m := lend_mark(source, other, geo["chars"], c)):
                    marks[c] = m
        lack = {c for c in wanted if fills_cell(c)} - set(donors)
        if rows and lack and like is not None:
            donors.update(donor_glyphs(source, rows, lack, like=like))
        if not donors and not marks:
            return base, "none"
        return dict(base, **({"donors": donors} if donors else {}), **({"marks": marks} if marks else {})), "used"

    def _glyph_rec(self, d: _Doc, s: EditSession, p, ctx: RequestContext) -> dict:
        """The plan of a copy_glyphs edit: where the line's cells are and which letters go
        in them, from this line, the user's picks, or other lines of the page (as read)."""
        from ..ocr.models import find_models
        from ..render.glyph_copy import MissingGlyphs

        if p.line.orientation:
            raise RpcFailure(ErrorCode.UNSUPPORTED, NO_COPY_COLUMN)
        xref = 0
        try:
            if not self._image_page(d, p.page):
                xref = s.picture_at(p.page, p.line.quad)
        except SessionError as e:
            raise RpcFailure(ErrorCode.UNSUPPORTED, f"{PICTURE_REFUSED}: {e}") from None
        geo = s.raster_geometry(p.page, p.line.quad, [(c.char, c.quad, c.confidence) for c in p.line.chars], xref)
        picked = {}
        for g in p.picked_glyphs:
            x0, y0, x1, y1 = g.rect
            pts = s.user_to_px(p.page, [(x0, y0), (x1, y0), (x0, y1), (x1, y1)], xref)
            picked[g.char] = [min(x for x, _ in pts), min(y for _, y in pts), max(x for x, _ in pts),
                              max(y for _, y in pts)]
        models = find_models()

        def page_lines(hit) -> list:
            out = []
            for ln in (hit or {}).get("lines", []):
                if ln["text"] == p.line.text or not ln.get("chars") or ln.get("orientation"):
                    continue
                g = s.raster_geometry(p.page, ln["quad"],
                                      [(c["char"], c["quad"], c["confidence"]) for c in ln["chars"]], xref)
                out.append((g["quad"], g["chars"]))
            return out

        cache = self._ocr_cache_path(d, p.page, models.id, original=True) if models else None
        hit = self._read_ocr_cache(d, cache) if cache else None
        anchor = None if p.cells == "auto" else p.cells
        # the glyph library comes after every line of this page: asked only once they were all looked at
        library = self.glyphs.lookup if self.glyphs.enabled else None
        try:
            try:
                ops = s.glyph_plan(p.page, geo, p.line.text, p.text, anchor, picked, page_lines(hit),
                                   library if hit is not None or cache is None else None)
            except MissingGlyphs:
                if hit is not None or cache is None:
                    raise
                # the other lines are needed after all: read the page as first opened, then look again
                hit = self._ocr_page_to(d, d.path if d.rev(p.page) else d.render_path, p.page, cache, ctx)
                ops = s.glyph_plan(p.page, geo, p.line.text, p.text, anchor, picked, page_lines(hit), library)
        except MissingGlyphs as e:
            raise RpcFailure(ErrorCode.INVALID_PARAMS, str(e) if library else e.library_hint()) from None
        except ValueError as e:
            raise RpcFailure(ErrorCode.INVALID_PARAMS, str(e)) from None
        return {"glyphs": ops, "quad": geo["quad"], "chars": geo["chars"], "ground": 1, **({"xref": xref} if xref else {})}

    @staticmethod
    def _with_colors(p, base: dict) -> dict:
        """The record plus the characters the user gave another colour (text colour of
        image edits), with the line's geometry they are found by."""
        if not p.colors:
            return base
        if base.get("transform"):
            raise RpcFailure(ErrorCode.UNSUPPORTED, RECOLOR_MOVED)
        n = len(p.text)
        runs = [[min(r.start, n), min(r.end, n), [round(min(max(v, 0.0), 1.0), 4) for v in r.color]]
                for r in p.colors]
        runs = [r for r in runs if r[1] > r[0]]
        if not runs:
            return base
        return dict(base, colors={"runs": runs, "quad": base["quad"], "chars": base["chars"]})

    def _with_picked(self, s: EditSession, p, base: dict) -> dict:
        """The record plus the glyphs the user framed on the page, cut from the image as
        first opened (and as the edit sees it, for light text on a dark ground)."""
        from ..render.raster_edit import glyph_from_box

        if not p.picked_glyphs:
            return base
        xref = base.get("xref", 0)
        im = s.page_image(p.page, xref=xref)
        source = 255 - im.original if base.get("inverted") else im.original
        q = base.get("quad") or s.raster_geometry(p.page, p.line.quad, [], xref)["quad"]
        line_h = base["column"]["pitch"] if base.get("column") else \
            max(abs(q[3][1] - q[0][1]), abs(q[2][1] - q[1][1]), 1.0)
        picked = {}
        for g in p.picked_glyphs:
            x0, y0, x1, y1 = g.rect
            pts = s.user_to_px(p.page, [(x0, y0), (x1, y0), (x0, y1), (x1, y1)], xref)
            box = (min(x for x, _ in pts), min(y for _, y in pts), max(x for x, _ in pts), max(y for _, y in pts))
            d = glyph_from_box(source, box, line_h)
            if d is None:
                raise RpcFailure(ErrorCode.INVALID_PARAMS, f"there is no character in the box chosen for {g.char}")
            picked[g.char] = d
        return dict(base, donors={**base.get("donors", {}), **picked})

    def _raster_args(self, p, ctx):
        d = self._doc(p.doc_id)
        if p.page >= len(d.pages):
            raise RpcFailure(ErrorCode.INVALID_PARAMS, f"page {p.page} out of range")
        if not p.line.text.strip() or not p.line.chars:
            raise RpcFailure(ErrorCode.INVALID_PARAMS, "the line has no recognised characters")
        rf = self._raster_fit(d, p.page, p.line, p.fonts, ctx, p.font, need=True)
        if rf is None:
            raise RpcFailure(ErrorCode.UNSUPPORTED, NO_IMAGE_TEXT)
        if not p.font:
            rf = self._with_the_glyphs(d, p, rf, ctx)
        return d, rf

    def _with_the_glyphs(self, d: _Doc, p, rf, ctx: RequestContext):
        """The fit, in a face that has the new Han characters: the one most like the line may
        not (one made for Simplified Chinese has no 關), and would leave them out."""
        from ..fonts.substitute import substitute, usual_faces

        new = "".join(dict.fromkeys(c for c in p.text if "\u3400" <= c <= "\u9fff" and c not in p.line.text))
        faces = {f.id: f for f in self.fonts.faces()}
        ranked = [faces[r.face_id] for r in rf[2] if r.face_id in faces]
        if not new or not ranked or self.fonts.covers(ranked[0], new):
            return rf
        face = next((f for f in ranked if self.fonts.covers(f, new)), None) \
            or substitute(self.fonts, ranked[0].postscript_name, new) \
            or next((f for f in usual_faces(self.fonts, new)), None)
        if face is None:
            return rf
        return self._raster_fit(d, p.page, p.line, p.fonts, ctx, face.postscript_name) or rf

    def rpc_raster_check(self, p: P.RasterCheckParams, ctx: RequestContext):
        """Whether the image a line is in can be edited, judged as ``_raster_fit``
        judges it before fitting (quick: no font is matched), so a popup can say
        why up front instead of offering an edit that can never be applied."""
        from ..document.pdf.outline_text import NO_SHAPES
        from ..document.raster import NO_PICTURE

        d = self._doc(p.doc_id)
        if p.page >= len(d.pages):
            raise RpcFailure(ErrorCode.INVALID_PARAMS, f"page {p.page} out of range")
        if not p.line.text.strip() or not p.line.chars:
            return P.RasterCheck(editable=False, reason="the line has no recognised characters")
        _d, s = self._session(d.doc_id)
        why = self._shapes_refused(d, s, p.page, p.line)
        if not why:
            return P.RasterCheck(editable=True)
        try:
            xref = 0
            if self._image_page(d, p.page):
                s.page_image(p.page)
            else:
                xref = s.picture_at(p.page, p.line.quad)
            if p.line.orientation:  # are its characters each in a cell of their own?
                from ..render.column_edit import measure, strip
                from ..render.inverse import light_text

                geo = s.raster_geometry(p.page, p.line.quad, [(c.char, c.quad, c.confidence) for c in p.line.chars],
                                        xref)
                pixels = s.page_image(p.page, xref=xref).pixels
                if _light_line(pixels, geo["quad"], light_text):
                    pixels = 255 - pixels
                try:
                    strip(pixels, measure(pixels, geo["quad"], geo["chars"]), geo["chars"])
                except ValueError as e:
                    return P.RasterCheck(editable=False, reason=_not_cells(e).message)
        except SessionError as e:
            if why != NO_SHAPES:
                reason = f"{SHAPES_REFUSED}: {why}"
            elif str(e) == NO_PICTURE or self._image_page(d, p.page):
                reason = NO_IMAGE_TEXT
            else:
                reason = f"{PICTURE_REFUSED}: {e}"
            return P.RasterCheck(editable=False, reason=reason)
        return P.RasterCheck(editable=True)

    @staticmethod
    def _outline_line(line: P.OcrLine) -> dict:
        return {"quad": line.quad, "chars": [[c.char, c.quad, c.confidence] for c in line.chars]}

    def _outline_args(self, p: P.RasterEditParams, ctx: RequestContext) -> tuple[_Doc, EditSession, dict] | None:
        """For a line the page draws as shapes: the document, its session and the
        record of an edit of them. None for a line in an image."""
        from ..document.pdf.outline_text import NO_SHAPES
        from ..fonts.substitute import usual_faces

        d = self._doc(p.doc_id)
        if p.page >= len(d.pages) or not p.line.text.strip() or not p.line.chars:
            return None  # (``_raster_args`` says what is wrong)
        _d, s = self._session(d.doc_id)
        why = self._shapes_refused(d, s, p.page, p.line)
        if why:
            check = self.rpc_raster_check(P.RasterCheckParams(doc_id=p.doc_id, page=p.page, line=p.line), ctx)
            if why == NO_SHAPES or check.editable:
                return None
            raise RpcFailure(ErrorCode.UNSUPPORTED, check.reason)
        rec = self._outline_line(p.line)
        names = [p.font] if p.font else (p.fonts or [c.postscript_name for c in self.rpc_fonts_match(
            P.FontMatchParams(doc_id=d.doc_id, page=p.page, line=p.line), ctx).candidates]) + OUTLINE_FACES
        faces = [f for f in (self.fonts.by_postscript_name(n) for n in dict.fromkeys(names)) if f is not None]
        if not p.font:
            faces += usual_faces(self.fonts, p.line.text)
        rec["faces"] = [[str(f.path), f.index, f.postscript_name] for f in faces if f.embeddable]
        return d, s, rec

    def _shapes_refused(self, d: _Doc, s: EditSession, page: int, line: P.OcrLine) -> str:
        """Why the line cannot be edited as shapes, or "" when it can. Asked before
        looking for a picture: shapes over a picture are what is seen."""
        from ..document.pdf.outline_text import NO_SHAPES

        if line.orientation and d.kind == "pdf":
            why = s.outline_check(page, self._outline_line(line))
            return why if why == NO_SHAPES else VERTICAL_SHAPES
        return s.outline_check(page, self._outline_line(line)) if d.kind == "pdf" else NO_SHAPES

    @staticmethod
    def _outline_failure(e: SessionError) -> RpcFailure:
        # about the text typed, not about the line: another text may well do
        return RpcFailure(ErrorCode.NOT_FOUND, str(e)) if e.code == "no_shapes" else _failure(e)

    @staticmethod
    def _with_transform(s, p: P.RasterEditParams, base: dict) -> dict:
        if p.style is None:
            return base
        if base.get("column"):
            raise RpcFailure(ErrorCode.UNSUPPORTED, NO_MOVE_COLUMN)
        t = s.raster_transform(p.page, p.style.model_dump(), base.get("xref", 0))
        return dict(base, transform=t) if t else base

    def rpc_raster_preview(self, p: P.RasterPreviewParams, ctx: RequestContext):
        shapes = self._outline_args(p, ctx)
        if shapes is not None:
            if p.colors:
                raise RpcFailure(ErrorCode.UNSUPPORTED, RECOLOR_SHAPES)
            _d, s, rec = shapes
            try:
                r = s.outline_preview(p.page, rec, p.line.text, p.text, _place(p), p.allow_overflow,
                                      p.style.model_dump() if p.style else None, self.preview_dir)
            except SessionError as e:
                raise self._outline_failure(e) from e
            self._prune_previews()
            rect = r.pop("rect", None)
            return P.RasterPreviewResult(**r, rect=list(rect) if rect else None)
        if p.copy_glyphs:
            d, s = self._session(p.doc_id)
            rec = self._with_colors(p, self._glyph_rec(d, s, p, ctx))
            r = s.glyph_preview(p.page, rec, p.line.text, p.text, self.preview_dir)
            self._prune_previews()
            rect = r.pop("rect", None)
            return P.RasterPreviewResult(**r, rect=list(rect) if rect else None)
        d, (s, base, _ranked, _bbox, _scale) = self._raster_args(p, ctx)
        ctx.check()
        glyphs = "none"
        if not p.font:  # a chosen font draws what the line lacks, not other lines' glyphs
            base, glyphs = self._with_donors(d, s, p.page, p.line, p.text, base, ctx, p.page_glyphs)
        base = self._with_picked(s, p, base)  # apart from page_glyphs: a commit sends the same picks
        if p.ignore_stamp:
            base = dict(base, ignore_stamp=True)
        if p.force:
            base = dict(base, force=1)
        base = self._with_colors(p, self._with_transform(s, p, base))
        # whether the lines after it could take part: told only from a page read before
        lines, para = (self._lines_read(d, p.page), None) if p.reflow == "off" and not p.style else (None, None)
        if lines is not None:
            para = self._paragraph(s, p, base, lines)
        base = self._with_reflow(d, s, p, base, ctx)
        try:
            r = s.raster_preview(p.page, base, p.line.text, p.text, _place(p), p.allow_overflow, self.preview_dir,
                                 cancelled=ctx.cancelled, draft=p.draft, paragraph=para,
                                 read_back=self._read_back(ctx))
        except InterruptedError:
            raise RpcFailure(ErrorCode.CANCELLED, "cancelled") from None
        self._prune_previews()
        rect, past = r.pop("rect", None), r.pop("past_edge", False)
        # (over the side of its cell, where nothing more is known: a table is no paragraph)
        unread = lines is None and p.reflow == "off" and not p.style and r["status"] == "overflow" \
            and not r["in_cell"]
        return P.RasterPreviewResult(
            **r, rect=list(rect) if rect else None, page_glyphs=glyphs,
            can_push=unread or past and (len(p.text) >= len(p.line.text) or r["status"] == "overflow"),
            can_pull=para is not None and len(para["lines"]) > 1 and len(p.text) < len(p.line.text))

    def _lines_read(self, d: _Doc, page: int) -> list | None:
        """The page's lines as they are now, when it was read before."""
        from ..ocr.models import find_models

        models = find_models()
        res = self._read_ocr_cache(d, self._ocr_cache_path(d, page, models.id)) if models else None
        return res and self._flag(d, res["lines"])[0]

    @staticmethod
    def _paragraph(s: EditSession, p: P.RasterEditParams, base: dict, lines: list) -> dict | None:
        """The line and those after it in its paragraph (``reflow`` in an edit record), or
        None when the lines around it do not make one."""
        from ..render.reflow import frame_of, row_of
        from ..text.paragraph import even, find, joined, pieces

        xref, column = base.get("xref", 0), bool(base.get("column"))
        im = s.page_image(p.page, xref=xref)
        pixels = 255 - im.pixels if base.get("inverted") else im.pixels
        H, W = pixels.shape[:2]
        mid = [sum(v) / 4 for v in zip(*base["quad"])]
        geos, at = [], None
        for ln in lines:
            if not ln.chars or bool(ln.orientation) != column:
                continue
            geo = s.raster_geometry(p.page, ln.quad, [(c.char, c.quad, c.confidence) for c in ln.chars], xref)
            xs, ys = [q[0] for q in geo["quad"]], [q[1] for q in geo["quad"]]
            if not (-1 <= min(xs) and max(xs) <= W + 1 and -1 <= min(ys) and max(ys) <= H + 1):
                continue
            if at is None and min(xs) <= mid[0] <= max(xs) and min(ys) <= mid[1] <= max(ys):
                at, geo = len(geos), base  # as the user has it
            geos.append(geo)
        if at is None:
            return None
        f = frame_of([g["quad"] for g in geos], column, W)
        turned = f.turn(pixels)
        def text(g: dict) -> str:
            return "".join(c for c, *_ in g["chars"])

        rows, around = [row_of(f, turned, g["quad"], text(g)) for g in geos], ("", "")
        if not column:  # OCR may give a line in pieces, parted at a bracket
            whole = []
            for part in pieces(rows):
                if at in part:
                    k = part.index(at)
                    around = "".join(text(geos[i]) for i in part[:k]), "".join(text(geos[i]) for i in part[k + 1:])
                    here = len(whole)
                whole.append({"quad": joined([geos[i]["quad"] for i in part]),
                              "chars": [c for i in part for c in geos[i]["chars"]]})
            geos, at = whole, here
            rows = [row_of(f, turned, g["quad"], text(g)) for g in geos]
        para = find(rows, at)
        if para is None:
            return None
        here = para.lines.index(at)
        after, mids = para.lines[here:], even([rows[i].mid for i in para.lines], rows[at].size)[here:]
        return {"lines": [[geos[i]["quad"], geos[i]["chars"]] for i in after], "left": round(para.left, 2),
                "right": round(para.right, 2), "pitch": round(para.pitch, 3), "angle": round(f.angle, 7),
                "mids": [round(m, 2) for m in mids], "before": around[0], "after": around[1]}

    def _with_reflow(self, d: _Doc, s: EditSession, p: P.RasterEditParams, base: dict, ctx: RequestContext) -> dict:
        """The record plus the lines after it that the edit may change (``reflow``). Reads the
        page when it was not. Refused where they do not make a paragraph."""
        from ..render.reflow import NO_PARAGRAPH

        if p.reflow == "off":
            return base
        if base.get("transform"):
            raise RpcFailure(ErrorCode.UNSUPPORTED, REFLOW_MOVED)
        lines = self._lines_read(d, p.page)
        if lines is None:
            lines = self.rpc_ocr_page(P.OcrPageParams(doc_id=p.doc_id, page=p.page), ctx).lines
        para = self._paragraph(s, p, base, lines)
        if para is None:
            raise RpcFailure(ErrorCode.UNSUPPORTED, NO_PARAGRAPH)
        return dict(base, reflow=dict(para, pull=p.reflow == "pull"))

    def rpc_raster_commit(self, p: P.RasterCommitParams, ctx: RequestContext):
        shapes = self._outline_args(p, ctx)
        if p.copy_glyphs:
            d, s = self._session(p.doc_id)
            if s.is_signed and not (p.acknowledge_signature or s.signature_warning_acknowledged):
                raise RpcFailure(ErrorCode.SIGNATURE_NOT_ACKNOWLEDGED,
                                 "this document is digitally signed; editing invalidates the signature")
            s.signature_warning_acknowledged = s.signature_warning_acknowledged or s.is_signed
            res, rep = s.glyph_commit(p.page, self._with_colors(p, self._glyph_rec(d, s, p, ctx)), p.line.text,
                                      p.text)
            return P.RasterCommitResult(status=res["status"], detail=res.get("detail", ""), edit_id=res.get("edit_id"),
                                        overflow_px=0.0, changes=self._changes(d, s, rep.page_revs))
        if shapes is not None:
            if p.colors:
                raise RpcFailure(ErrorCode.UNSUPPORTED, RECOLOR_SHAPES)
            d, s, rec = shapes
        else:
            d, (s, base, _ranked, _bbox, _scale) = self._raster_args(p, ctx)
        if s.is_signed and not (p.acknowledge_signature or s.signature_warning_acknowledged):
            raise RpcFailure(ErrorCode.SIGNATURE_NOT_ACKNOWLEDGED,
                             "this document is digitally signed; editing invalidates the signature")
        if s.is_signed:
            s.signature_warning_acknowledged = True
        if shapes is not None:
            try:
                res, rep = s.outline_commit(p.page, rec, p.line.text, p.text, _place(p), p.allow_overflow,
                                            p.style.model_dump() if p.style else None)
            except SessionError as e:
                raise self._outline_failure(e) from e
            return P.RasterCommitResult(status=res["status"], detail="", edit_id=res.get("edit_id"),
                                        overflow_px=res["overflow_px"], changes=self._changes(d, s, rep.page_revs))
        if not p.font:
            base, _glyphs = self._with_donors(d, s, p.page, p.line, p.text, base, ctx, p.page_glyphs)
        base = self._with_picked(s, p, base)
        if p.ignore_stamp:
            base = dict(base, ignore_stamp=True)
        if p.force:
            base = dict(base, force=1)
        base = self._with_reflow(d, s, p, self._with_colors(p, self._with_transform(s, p, base)), ctx)
        res, rep = s.raster_commit(p.page, base, p.line.text, p.text, _place(p), p.allow_overflow,
                                   p.style.model_dump() if p.style else None, read_back=self._read_back(ctx))
        return P.RasterCommitResult(status=res["status"], detail=res.get("detail", ""),
                                    edit_id=res.get("edit_id"), overflow_px=res.get("overflow_px", 0.0),
                                    doubtful=res.get("doubtful", False),
                                    changes=self._changes(d, s, rep.page_revs))

    def _read_back(self, ctx: RequestContext):
        """Reads an edited line again, for a session (``read_back.Reader``); None without OCR.
        The edit does not fail with it: a reading that fails says nothing."""
        from ..ocr.models import find_models

        def read(png: bytes, quad) -> str | None:
            try:
                return self._ocr_click(ctx, ocr_worker.read_pixels, png, quad)
            except Exception as e:
                if not ctx.cancelled():
                    print(f"[core] an edited line could not be read back: {e}", file=sys.stderr, flush=True)
                return None

        return read if find_models() else None

    def rpc_raster_replace_all(self, p: P.ImageReplaceParams, ctx: RequestContext):
        """Replace text found in images (``ocr.find``): the matches of one line
        become one edit of that line, checked as a single edit is (the characters
        it lacks taken only from a page read before), and those that pass are
        added together, as one undo step. Uncertain matches are skipped; so is a
        line drawn as shapes, and the stamp check is not waived."""
        d, s = self._session(p.doc_id)
        if not p.dry_run and s.is_signed and not (p.acknowledge_signature or s.signature_warning_acknowledged):
            raise RpcFailure(ErrorCode.SIGNATURE_NOT_ACKNOWLEDGED,
                             "this document is digitally signed; editing invalidates the signature")
        if p.texts is not None and len(p.texts) != len(p.matches):
            raise RpcFailure(ErrorCode.INVALID_PARAMS, "texts must give one new text per match")
        outs: list[P.ImageReplaceOutcome | None] = [None] * len(p.matches)
        lines: dict[tuple, list[int]] = {}
        for i, m in enumerate(p.matches):
            if m.uncertain:
                outs[i] = P.ImageReplaceOutcome(index=i, status="uncertain", detail="")
            elif not (0 <= m.start < m.end <= len(m.line.text)):
                raise RpcFailure(ErrorCode.INVALID_PARAMS, f"match {i} is outside its line")
            else:
                key = (m.page, json.dumps(m.line.quad), m.line.text)
                lines.setdefault(key, []).append(i)
        items, owners, fitted = [], [], []
        # each line is fitted, for a conversion fitted again in the font it shares, then tried and read back
        steps = len(lines) * (2 if p.texts is None else 3)
        for n, idx in enumerate(lines.values()):
            ctx.check()
            ctx.progress(n, steps, "fit")
            first = p.matches[idx[0]]
            text, taken, end = first.line.text, [], len(first.line.text) + 1
            for i in sorted(idx, key=lambda i: -p.matches[i].start):  # right to left: earlier offsets hold
                m = p.matches[i]
                if m.end > end:
                    outs[i] = P.ImageReplaceOutcome(index=i, status="overlap", detail="")
                    continue
                text, end = text[:m.start] + (p.text if p.texts is None else p.texts[i]) + text[m.end:], m.start
                taken.append(i)
            q = P.RasterCommitParams(doc_id=p.doc_id, page=first.page, line=first.line, text=text, page_glyphs="auto")
            try:
                if not self._shapes_refused(d, s, q.page, q.line):
                    raise RpcFailure(ErrorCode.UNSUPPORTED, "drawn as shapes")
                _d, (s, base, ranked, _bbox, _scale) = self._raster_args(q, ctx)
            except SessionError as e:
                for i in taken:
                    outs[i] = P.ImageReplaceOutcome(index=i, status="failed", detail=str(e))
                continue
            except RpcFailure as e:
                status = "shapes" if e.message == "drawn as shapes" else "vertical" if e.message == NOT_IN_CELLS else (
                    "unsupported" if e.code == ErrorCode.UNSUPPORTED else "failed")
                for i in taken:
                    outs[i] = P.ImageReplaceOutcome(index=i, status=status, detail=e.message)
                continue
            fitted.append((q, base, ranked[0]))
            owners.append(taken)
        bases = [base for _q, base, _f in fitted]
        if p.texts is not None:  # a conversion redraws whole pages: one font for lines printed alike
            to = ScriptTally()
            for t in p.texts:
                to.add(t)
            bases = self._one_font(s, fitted, ctx, to.hans > to.hant,
                                   progress=lambda n: ctx.progress(len(lines) + n, steps, "font"))
            for taken, base in zip(owners, bases):
                for i in taken if base is None else ():
                    outs[i] = P.ImageReplaceOutcome(index=i, status="failed", detail=NO_LIKE_FACE)
            owners = [taken for taken, base in zip(owners, bases) if base is not None]
        for (q, _base, _fit), base in zip(fitted, bases):
            ctx.check()
            if base is None:
                continue
            if p.texts is None:
                # (not for a conversion: a character of the other script that seems to be on
                # the page is mostly one misread, and would lend the form being replaced)
                base, _glyphs = self._with_donors(d, s, q.page, q.line, q.text, base, ctx, "auto")
            items.append((q.page, base, q.line.text, q.text))
        if not p.dry_run and s.is_signed:
            s.signature_warning_acknowledged = True
        try:
            results, rep = s.raster_commit_many(
                items, p.dry_run, read_back=lambda png, quad: self._ocr_click(ctx, ocr_worker.read_pixels, png, quad),
                progress=lambda n: ctx.progress(steps - len(items) + n, steps, "read"))
        except SessionError as e:
            raise _failure(e) from e
        for taken, r in zip(owners, results):
            for i in taken:
                outs[i] = P.ImageReplaceOutcome(index=i, status=r["status"], detail=r.get("detail", ""),
                                                edit_id=r.get("edit_id"))
        changes = None if p.dry_run or not any(r.get("edit_id") for r in results) else self._changes(d, s, rep.page_revs)
        return P.ImageReplaceResult(results=[o for o in outs if o is not None], changes=changes)

    def _one_font(self, s: EditSession, fitted: list, ctx: RequestContext, hans: bool = False,
                  progress=lambda n: None) -> list[dict | None]:
        """The records of several lines (commit parameters, record, its best fit) with
        those printed alike on a page in one font: each line is fitted on its own,
        and here and there one takes a bolder face or another style, which shows
        when a page is converted. The face most of their characters were fitted
        with is used, if it has the new text's characters, else one of its class (Kai
        for Kai: a Traditional face often lacks the Simplified forms), else a usual
        one that has them. Lines whose characters look like Kai one by one are Kai,
        though a whole line of it is often fitted best with the Song tried beside.
        Simplified text (``hans``) gets a face made for it where there is one: those made
        for Traditional have some of its characters in another form (关 in BiauKai).
        None for a line no usable face comes near (a name stamped in a hand of its
        own), where the new characters would stand out. ``progress``: how many lines
        are done."""
        from ..fonts.match import script_ok
        from ..fonts.substitute import is_kai, substitute, usual_faces
        from ..render.column_edit import Column, strip
        from ..render.raster_edit import line_print, printed_alike

        faces = {f.id: f for f in self.fonts.faces()}

        def squeezed(ns: list[int]) -> str:
            return "".join(dict.fromkeys(c for n in ns for c in fitted[n][0].text if not c.isspace()))

        def choose(ranking: list[int], text: str) -> int | None:
            """A face that has all of ``text``, as like the first of ``ranking`` as can be."""
            having = [f for f in ranking if self.fonts.covers(faces[f], text)]
            pick = next((f for f in having if not hans or script_ok(faces[f], "zh-Hans")), None)
            if pick is None and ranking:
                like = substitute(self.fonts, faces[ranking[0]].postscript_name, text, region="SC" if hans else None)
                pick = like.id if like is not None else None
            if pick is None:
                pick = next(iter(having), None)
            if pick is None:
                pick = next((f.id for f in usual_faces(self.fonts, text) if self.fonts.covers(f, text)), None)
            return pick

        groups: list[tuple[int, dict | None, list[int]]] = []
        for n, (q, base, _fit) in enumerate(fitted):
            im = s.page_image(q.page, xref=base.get("xref", 0))
            pixels = 255 - im.original if base.get("inverted") else im.original
            if base.get("column"):
                st = strip(pixels, Column.of(base["column"]), base["chars"])
                how = line_print(st.pixels, st.quad, st.chars)
            else:
                how = line_print(pixels, base["quad"], base["chars"])
            group = next((g for g in groups if g[0] == q.page and printed_alike(g[1], how)), None)
            if group is None:
                groups.append((q.page, how, [n]))
            else:
                group[2].append(n)
        out: list[dict | None] = [base for _q, base, _fit in fitted]
        error = [fit.appearance for *_, fit in fitted]
        done = 0
        for _page, _how, members in groups:
            votes: dict[int, int] = {}
            shapes: dict[int, int] = {}  # the same by the shapes of single characters
            likeness = 0.0  # of the characters to those of the best face, at most
            for n in members:
                q, own = fitted[n][0], fitted[n][2].face_id
                size = len(q.line.text)
                if own in faces:
                    votes[own] = votes.get(own, 0) + size
                found = self.rpc_fonts_match(P.FontMatchParams(doc_id=q.doc_id, page=q.page, line=q.line), ctx).candidates
                seen = self.fonts.by_postscript_name(found[0].postscript_name) if found else None
                if seen is not None:
                    shapes[seen.id] = shapes.get(seen.id, 0) + size
                    likeness = max(likeness, found[0].score)
            first = fitted[members[0]][1]
            ys = [y for _x, y in first["quad"]]
            high = first["column"]["pitch"] if first.get("column") else max(ys) - min(ys)
            if shapes and likeness < UNLIKE_ANY_SHAPE and high >= SHAPE_MIN_LINE_PX:
                error = [math.inf if n in members else e for n, e in enumerate(error)]
                continue
            kai = {f: v for f, v in shapes.items() if is_kai(faces[f].postscript_name)}
            if 2 * sum(kai.values()) > sum(shapes.values()):
                votes = kai
            ranking = sorted(votes, key=lambda f: -votes[f])
            progress(done)
            own_blur = statistics.median(fitted[n][1]["params"]["blur_sigma"] for n in members)
            tries: list[tuple[float, dict]] = []  # of each shared face: how much it is blurred to look like the print, fits
            while True:
                shared = choose(ranking, squeezed(members))
                refits: dict[int, tuple] = {}  # line -> record, error, face
                for i, n in enumerate(members):
                    ctx.check()
                    progress(done + (i if not tries else len(members)))
                    q, own = fitted[n][0], fitted[n][2].face_id
                    pick = shared if shared is not None else choose(ranking, squeezed([n]))
                    if pick is None or pick == own:
                        continue
                    try:
                        _d, (_s, base, ranked, *_rest) = self._raster_args(
                            q.model_copy(update={"font": faces[pick].postscript_name}), ctx)
                        refits[n] = (base, ranked[0].appearance, faces[pick])
                    except (SessionError, RpcFailure) as e:
                        if isinstance(e, RpcFailure) and e.code == ErrorCode.CANCELLED:
                            raise
                blur = statistics.median((refits[n][0] if n in refits else fitted[n][1])["params"]["blur_sigma"]
                                         for n in members)
                tries.append((blur, refits))
                # a face of another build is fitted blurred: its characters would come out as
                # smudges beside the print. The next face the lines were fitted with, then.
                if blur <= own_blur + BLUR_TOL or shared not in ranking or len(ranking) < 2 or len(tries) == 3:
                    break
                ranking = [f for f in ranking if f != shared]
            done += len(members)
            refits = min(tries, key=lambda t: t[0])[1] if tries[-1][0] > own_blur + BLUR_TOL else tries[-1][1]
            refitted = [(n, face) for n, (_base, _e, face) in refits.items()]
            for n, (base, e, _face) in refits.items():
                out[n], error[n] = base, e
            # lines printed alike are of one size: a fit far from the others' went wrong
            # (few characters, far apart). The size and place it was first fitted with
            # serve this face as well, as Han fill their em in every one.
            size = statistics.median(out[n]["params"]["size_px"] for n in members)
            for n, face in refitted if len(members) >= 3 else ():
                was = fitted[n][1]["params"]
                if abs(out[n]["params"]["size_px"] / size - 1) > FIT_SIZE_TOL >= abs(was["size_px"] / size - 1):
                    out[n] = dict(fitted[n][1], params=dict(was, path=face.path, index=face.index))
                    error[n] = fitted[n][2].appearance
        return [base if e <= UNLIKE_ANY_FACE else None for base, e in zip(out, error)]

    def _signature_ok(self, s, acknowledged: bool) -> None:
        if s.is_signed and not (acknowledged or s.signature_warning_acknowledged):
            raise RpcFailure(ErrorCode.SIGNATURE_NOT_ACKNOWLEDGED,
                             "this document is digitally signed; editing invalidates the signature")
        if s.is_signed:
            s.signature_warning_acknowledged = True

    def _clip_args(self, p: P.ClipParams):
        """The session and the clip in the pixels of the page's picture."""
        d, s = self._session(p.doc_id)
        if p.page >= len(d.pages):
            raise RpcFailure(ErrorCode.INVALID_PARAMS, f"page {p.page} out of range")
        try:
            s.page_image(p.page)
        except SessionError:
            raise RpcFailure(ErrorCode.UNSUPPORTED, NO_CLIP_IMAGE) from None

        def box(r):
            pts = s.user_to_px(p.page, [(r[0], r[1]), (r[2], r[1]), (r[0], r[3]), (r[2], r[3])])
            return [min(x for x, _ in pts), min(y for _, y in pts), max(x for x, _ in pts), max(y for _, y in pts)]

        src, dst = box(p.src), box(p.dst)
        if p.erase:
            return d, s, {"src": [round(v, 2) for v in src], "dst": [round(src[0], 2), round(src[1], 2)], "cut": True,
                          "erase": True}
        if p.replace:
            (ax, ay), (bx, by) = s.user_to_px(p.page, [(0.0, 0.0), (p.shift[0], p.shift[1])])
            return d, s, {"src": [round(v, 2) for v in src], "dst": [round(v, 2) for v in dst], "cut": p.cut,
                          "replace": True, "align": p.align, "shift": [round(bx - ax, 2), round(by - ay, 2)]}
        return d, s, {"src": [round(v, 2) for v in src], "dst": [round(dst[0], 2), round(dst[1], 2)], "cut": p.cut}

    def _clipboard(self, p: P.ClipParams):
        """The session and its clipboard when the part goes beyond a scan's own page
        (another page, or PDF text: ``session.clipboard``); None for a ``clip`` edit."""
        d, s = self._session(p.doc_id)
        if p.page >= len(d.pages) or (p.from_page is not None and p.from_page >= len(d.pages)):
            raise RpcFailure(ErrorCode.INVALID_PARAMS, f"page {max(p.page, p.from_page or 0)} out of range")
        if p.replace:
            return None
        from ..session.clipboard import Clipboard

        board = Clipboard(s)
        if p.upper:
            return d, s, board, p.page
        src = p.page if p.from_page is None else p.from_page
        with s._open():
            own = src == p.page and board.scanned(p.page)
            if own:  # a scan with text, lines or a picture drawn over the part: copied as the page shows it
                try:
                    own = not board.drawn_over(src, board._mu(src, p.src))
                except ValueError:
                    pass  # an empty part: the clip edit says so
        return None if own else (d, s, board, src)

    def _clipboard_call(self, fn):
        from ..session.clipboard import ClipError

        try:
            return fn()
        except ClipError as e:
            code = {"unsupported": ErrorCode.UNSUPPORTED, "invalid_params": ErrorCode.INVALID_PARAMS}.get(e.code)
            if code is None:
                status = e.code if e.code in ("no_colour", "security_pattern") else "complex_background"
                return {"status": status, "detail": str(e), "overflow_px": 0.0, "banked": 0}
            raise RpcFailure(code, str(e)) from None
        except ValueError as e:
            raise RpcFailure(ErrorCode.INVALID_PARAMS, str(e)) from None

    def rpc_raster_clip_preview(self, p: P.ClipParams, ctx: RequestContext):
        board = self._clipboard(p)
        if board is not None:
            _d, s, b, src = board
            r = self._clipboard_call(lambda: b.preview(p.page, src, p.src, p.dst, p.cut, p.erase, self.preview_dir,
                                                         p.lines, p.upper, p.force))
            self._prune_previews()
            rect = r.pop("rect", None)
            return P.RasterPreviewResult(**r, rect=list(rect) if rect else None)
        _d, s, clip = self._clip_args(p)
        try:
            r = s.clip_preview(p.page, clip, self.preview_dir)
        except ValueError as e:
            raise RpcFailure(ErrorCode.INVALID_PARAMS, str(e)) from None
        self._prune_previews()
        rect = r.pop("rect", None)
        return P.RasterPreviewResult(**r, rect=list(rect) if rect else None)

    def rpc_raster_clip_commit(self, p: P.ClipCommitParams, ctx: RequestContext):
        board = self._clipboard(p)
        if board is not None:
            d, s, b, src = board
            self._signature_ok(s, p.acknowledge_signature)
            res = self._clipboard_call(lambda: b.commit(p.page, src, p.src, p.dst, p.cut, p.erase, p.lines, p.upper, p.force))
            if isinstance(res, dict):  # it could not be made: nothing was added
                return P.RasterCommitResult(status=res["status"], detail=res["detail"], edit_id=None, overflow_px=0.0,
                                            changes=self._changes(d, s, {}))
            res, rep = res
            return P.RasterCommitResult(status=res["status"], detail=res["detail"], edit_id=res["edit_id"],
                                        overflow_px=0.0, changes=self._changes(d, s, rep.page_revs))
        d, s, clip = self._clip_args(p)
        if s.is_signed and not (p.acknowledge_signature or s.signature_warning_acknowledged):
            raise RpcFailure(ErrorCode.SIGNATURE_NOT_ACKNOWLEDGED,
                             "this document is digitally signed; editing invalidates the signature")
        if s.is_signed:
            s.signature_warning_acknowledged = True
        try:
            res, rep = s.clip_commit(p.page, clip)
        except ValueError as e:
            raise RpcFailure(ErrorCode.INVALID_PARAMS, str(e)) from None
        return P.RasterCommitResult(status=res["status"], detail=res.get("detail", ""), edit_id=res.get("edit_id"),
                                    overflow_px=0.0, changes=self._changes(d, s, rep.page_revs))

    MONO_FAMILIES = ("Courier New", "Courier", "Courier Prime", "Liberation Mono", "Nimbus Mono PS", "Nimbus Mono", "Cousine",
                     "DejaVu Sans Mono", "Menlo", "Consolas", "Monaco", "Andale Mono", "PT Mono", "Lucida Console",
                     "SF Mono", "Noto Sans Mono")

    def _mono_face(self) -> str:
        """An installed monospaced face for typewritten lines (regular, upright), or ""."""
        faces = [f for f in self.fonts.faces() if not f.italic and 350 <= (f.weight or 400) <= 500]
        for fam in self.MONO_FAMILIES:
            for f in faces:
                if f.family == fam:
                    return f.postscript_name
        return ""

    def _rebuilt_size(self, pixels, x: dict, text: str, font: str,
                      pt_per_px: float) -> tuple[float, float | None, float | None]:
        """The size (pt) of a rebuilt line, where its ink starts and ends below (pixels): as wide as
        the line's own letters in ``font``, and no taller than their ink. The box OCR
        gives is taller than the letters, and by a different share for Chinese and for
        Latin: sized from it, a table's Chinese lines grew out of their cells."""
        import cv2
        import numpy as np

        from ..fonts.embed import measure

        ink = _line_ink(pixels, x)
        if ink is None:
            return (x["bottom"] - x["top"]) * pt_per_px * 0.72, None, None
        x0, y0, x1, y1 = ink
        # ink height per em: a Chinese character fills about 0.88 of it, Latin capitals and figures 0.72
        tall = (y1 - y0) * pt_per_px / (0.88 if _mostly_han(list(text.replace(" ", ""))) else 0.72)
        face = self.fonts.by_postscript_name(font) if font else None
        widths = measure(face, text) if face is not None else None
        if widths:
            em = sum(widths[c] for c in text) / 1000
            if em > 0:
                wide = (x1 - x0) * pt_per_px / em
                return min(wide, tall * 1.15), x0, y1
        return tall, x0, y1

    def _line_fonts(self, pixels, plans: list[dict], script: str, ctx: RequestContext) -> None:
        """Each rebuilt line's font, as for an image edit: the font matcher's best
        candidate for the line (``x["font"]``, "" when none could be told); a typewritten
        line's among the monospaced families, so that its columns stay. A slow computer
        (ADR 0011) matches only the longest line and gives its font to the page."""
        import cv2

        from ..fonts.match import CharBox, match
        from ..ocr.machine import read_ahead

        def best(x: dict, allow=None) -> str:
            ctx.check()
            pad = (x["bottom"] - x["top"]) * 0.3
            x0 = max(0, int(min(b[0] for _c, b in x["boxes"]) - pad))
            x1 = min(pixels.shape[1], int(max(b[2] for _c, b in x["boxes"]) + pad))
            y0, y1 = max(0, int(x["top"] - pad)), min(pixels.shape[0], int(x["bottom"] + pad))
            if x1 - x0 < 8 or y1 - y0 < 8:
                return ""
            gray = cv2.cvtColor(pixels[y0:y1, x0:x1], cv2.COLOR_BGR2GRAY)
            chars = [CharBox(c, (b[0] - x0, b[1] - y0, b[2] - x0, b[3] - y0)) for c, b in x["boxes"]]
            try:
                r = match(self.fonts, cv2.GaussianBlur(gray, (3, 3), 0), chars, script,
                          embeddable_only=True, cancelled=ctx.cancelled, snap_boxes=True, allow=allow)
            except InterruptedError:
                raise RpcFailure(ErrorCode.CANCELLED, "cancelled") from None
            return r.candidates[0].face.postscript_name if r.candidates else ""

        mono = lambda f: f.family in self.MONO_FAMILIES  # noqa: E731
        todo = [x for x in plans if not x["tall"] or x["cols"] is not None]
        if not read_ahead():
            longest = max(todo, key=lambda x: len(x["boxes"]), default=None)
            prop = best(longest) if longest is not None and longest["cols"] is None else ""
            typed = next((best(x, mono) for x in todo if x["cols"] is not None), "")
            for x in todo:
                x["font"] = typed if x["cols"] is not None else prop
            return
        # the lines are matched side by side: about a second each, a minute for a full page in turn
        with cf.ThreadPoolExecutor(max(1, min(4, (os.cpu_count() or 2) - 1)), thread_name_prefix="rebuild-font") as pool:
            fonts = pool.map(lambda x: best(x, mono if x["cols"] is not None else None) if x["boxes"] else "", todo)
            for x, f in zip(todo, fonts):
                x["font"] = f

    def rpc_page_rebuild(self, p: P.RebuildParams, ctx: RequestContext):
        """ADR 0012: the page's body lines erased from the picture and added as PDF text."""
        import statistics

        import numpy as np
        import pymupdf

        from ..document.pdf.page_space import to_mupdf
        from ..ocr.models import find_models
        from ..render.glyph_copy import _baseline
        from ..render.raster_edit import _ink_box

        d, s = self._session(p.doc_id)
        if d.kind != "pdf":
            raise RpcFailure(ErrorCode.UNSUPPORTED, "text can be added to PDF pages only, not to image files yet")
        if p.page >= len(d.pages):
            raise RpcFailure(ErrorCode.INVALID_PARAMS, f"page {p.page} out of range")
        if s.is_signed and not (p.acknowledge_signature or s.signature_warning_acknowledged):
            raise RpcFailure(ErrorCode.SIGNATURE_NOT_ACKNOWLEDGED,
                             "this document is digitally signed; editing invalidates the signature")
        s.signature_warning_acknowledged = s.signature_warning_acknowledged or s.is_signed
        models = find_models()
        if models is None:
            raise RpcFailure(ErrorCode.UNSUPPORTED, "the OCR models are missing")
        cache = self._ocr_cache_path(d, p.page, models.id, original=True)
        res = self._read_ocr_cache(d, cache) or self._ocr_page_to(
            d, d.path if d.rev(p.page) else d.render_path, p.page, cache, ctx)
        # (a column of vertical text stays as it is, part of the picture)
        lines = [ln for ln in res["lines"] if ln["text"].strip() and ln.get("chars") and not ln.get("orientation")
                 and len(ln["chars"]) == len(ln["text"]) and ln.get("confidence", 1) >= 0.5]
        if not lines:
            raise RpcFailure(ErrorCode.INVALID_PARAMS, "no text was read on this page")
        h = lambda ln: max(q[1] for q in ln["quad"]) - min(q[1] for q in ln["quad"])  # noqa: E731
        med = statistics.median(h(ln) for ln in lines)
        # text already shown on the page (an added text, text drawn over the picture) is not rebuilt;
        # an invisible text layer (a searchable scan, ADR 0014) shows nothing and does not count
        with pymupdf.open(d.path) as src:  # OCR's quads are user space; spans are MuPDF's (y down)
            pg = src[p.page]
            words = [pymupdf.Rect(t["bbox"]) * ~to_mupdf(pg) for t in pg.get_texttrace()
                     if t["type"] != 3 and t.get("opacity", 1) > 0]

        def drawn_over(ln) -> bool:
            r = pymupdf.Rect(min(v[0] for v in ln["quad"]), min(v[1] for v in ln["quad"]),
                             max(v[0] for v in ln["quad"]), max(v[1] for v in ln["quad"]))
            return sum((r & w).get_area() for w in words) > 0.3 * max(r.get_area(), 1e-6)

        # headings and logos stay pictures; a tall line may be a skewed one, kept if typewritten
        body = [ln for ln in lines if 0.6 * med <= h(ln) <= 2.2 * med]
        if body and all(drawn_over(ln) for ln in body):
            raise RpcFailure(ErrorCode.UNSUPPORTED, ALREADY_TEXT)
        body = [ln for ln in body if not drawn_over(ln)]
        xref, why = 0, ""
        if not self._image_page(d, p.page):  # the picture the lines are on; lines with the page's own text over them stay
            kept = []
            for ln in body:
                try:
                    x = s.picture_at(p.page, ln["quad"])
                except SessionError as e:
                    why = why or str(e)
                    continue
                if xref in (0, x):
                    xref = x
                    kept.append(ln)
            body = kept
        if not body:
            raise RpcFailure(ErrorCode.UNSUPPORTED, ALREADY_TEXT if why else "no text was read on this page")
        try:
            pixels = s.page_image(p.page, xref=xref).pixels
        except SessionError as e:
            raise RpcFailure(ErrorCode.UNSUPPORTED, f"{PICTURE_REFUSED}: {e}") from None
        mono = self._mono_face()
        k0 = s.px_rect_to_user(p.page, (0, 0, 100, 100), xref)
        pt_per_px = abs(k0[2] - k0[0]) / 100.0
        plan, plans = [], []
        for ln in body:
            ctx.check()
            geo = s.raster_geometry(p.page, ln["quad"], [(c["char"], c["quad"], c["confidence"]) for c in ln["chars"]],
                                    xref)
            q = geo["quad"]
            top, bottom = min(v[1] for v in q), max(v[1] for v in q)
            centres = [(b[0] + b[2]) / 2 for _c, b, _f in geo["chars"]]
            steps = [b - a for a, b in zip(centres, centres[1:]) if b > a]
            pitch = statistics.median(steps) if steps else (bottom - top) * 0.6
            cs = [(c, (b[0] + b[2]) / 2) for c, b, _f in geo["chars"] if c.strip()]
            plans.append({"quad": q, "chars": [c for c, _x in cs], "xs": [x for _c, x in cs], "tall": h(ln) > 1.6 * med,
                          "boxes": [(c, b) for c, b, _f in geo["chars"] if c.strip()], "conf": ln.get("confidence", 1),
                          "text": "".join(c for c, _b, _f in geo["chars"]).strip(), "left": geo["chars"][0][1][0],
                          "base": _baseline(pixels, geo["chars"], centres, pitch, top, bottom) or bottom,
                          "top": top, "bottom": bottom})
        # a typewriter's pitch: the one step that puts the most letters of the page on whole columns
        unit = _page_pitch([x["xs"] for x in plans], statistics.median(x["bottom"] - x["top"] for x in plans))
        for x in plans:
            # full-width Chinese is evenly spaced by nature: it is not typewriting set in Courier
            x["cols"] = _on_grid(x["xs"], unit) if unit and mono and not _mostly_han(x["chars"]) else None
        # the font most like the page's own: a few of its longest lines matched (the same
        # matcher as an image edit), one font for the page so that the lines agree
        self._line_fonts(pixels, plans, d.script.script, ctx)
        for x in plans:
            cols = x["cols"]
            if cols is not None:  # one text, spaces where the typewriter left columns empty
                first, ks = cols
                row = [" "] * (max(ks) + 1)
                for c, k in zip(x["chars"], ks):
                    row[k] = c
                text, left = "".join(row).rstrip(), first - unit / 2
                font, size = x.get("font") or mono, unit * pt_per_px / 0.6  # monospaced: 0.6 em, the columns stay
            elif x["tall"]:
                continue
            else:
                text, left = _with_gaps(x["text"], x["chars"], x["xs"]), x["left"]
                font = x.get("font", "")
                size, ink_left, ink_bottom = self._rebuilt_size(pixels, x, text, font, pt_per_px)
                left = ink_left if ink_left is not None else left
                if ink_bottom is not None and _mostly_han(x["chars"]):
                    # a Chinese character reaches about 0.12 em below its baseline
                    x["base"] = ink_bottom - 0.12 * size / pt_per_px
            if not text:
                continue
            ux, uy = s.px_rect_to_user(p.page, (left, x["base"], left + 1, x["base"] + 1), xref)[:2]
            plan.append({"quad": x["quad"], "texts": [({"x": round(ux, 2), "y": round(uy, 2),
                                                        "size": round(max(1.0, size), 2), "font": font,
                                                        "color": [0.08, 0.08, 0.08]}, text)]})
        if not plan:
            raise RpcFailure(ErrorCode.UNSUPPORTED, ALREADY_TEXT)
        try:
            r, rep = s.rebuild_page(p.page, xref, plan, p.objects)
        except SessionError as e:
            raise RpcFailure(ErrorCode.UNSUPPORTED, str(e)) from None
        return P.RebuildResult(status=r["status"], lines=r["lines"], skipped=r["skipped"], font=mono,
                               objects=r.get("objects", 0),
                               changes=self._changes(d, s, rep.page_revs))

    def rpc_fonts_match(self, p: P.FontMatchParams, ctx: RequestContext):
        import cv2
        import numpy as np
        import pymupdf

        from ..fonts.match import CharBox, match

        d = self._doc(p.doc_id)
        if p.page >= len(d.pages):
            raise RpcFailure(ErrorCode.INVALID_PARAMS, f"page {p.page} out of range")
        if not p.line.text.strip() or not p.line.chars:
            raise RpcFailure(ErrorCode.INVALID_PARAMS, "the line has no recognised characters")
        key = (p.page, d.rev(p.page), str(d.render_path), d.script.script, p.line.text,
               tuple(tuple(round(v, 1) for v in q) for q in p.line.quad),
               tuple((c.char, tuple(tuple(round(v, 1) for v in q) for q in c.quad)) for c in p.line.chars))
        hit = d.font_matches.get(key)
        if hit is not None:
            return hit
        t = time.perf_counter()
        _w, _h, _to_user, to_view = d.pages[p.page]
        a, b, c, dd, e, f = to_view

        def mu(pt):  # user space -> MuPDF page space
            return a * pt[0] + c * pt[1] + e, b * pt[0] + dd * pt[1] + f

        pts = [mu(q) for q in p.line.quad]
        xs, ys = [q[0] for q in pts], [q[1] for q in pts]
        pad = min(max(ys) - min(ys), max(xs) - min(xs) if p.line.orientation else math.inf) * 0.3
        clip = pymupdf.Rect(min(xs) - pad, min(ys) - pad, max(xs) + pad, max(ys) + pad)
        scale = 300 / 72
        with pymupdf.open(d.render_path) as doc:
            pix = doc[p.page].get_pixmap(matrix=pymupdf.Matrix(scale, scale), clip=clip & doc[p.page].rect,
                                         alpha=False, colorspace=pymupdf.csGRAY)
        gray = np.frombuffer(pix.samples, np.uint8).reshape(pix.h, pix.w)
        chars = []
        for ch in p.line.chars:
            cp = [mu(q) for q in ch.quad]
            cx, cy = [q[0] for q in cp], [q[1] for q in cp]
            chars.append(CharBox(ch.char, ((min(cx) - clip.x0) * scale, (min(cy) - clip.y0) * scale,
                                           (max(cx) - clip.x0) * scale, (max(cy) - clip.y0) * scale)))
        if p.line.orientation:  # its characters side by side
            from ..render.column_edit import measure, strip
            from ..render.inverse import light_text

            crop = cv2.cvtColor(gray, cv2.COLOR_GRAY2BGR)
            quad = [((q[0] - clip.x0) * scale, (q[1] - clip.y0) * scale) for q in pts]
            boxes = [(c.char, c.box, 1.0) for c in chars]
            if _light_line(crop, quad, light_text):
                crop = 255 - crop
            try:
                st = strip(crop, measure(crop, quad, boxes), boxes)
            except ValueError as e:
                raise _not_cells(e) from None
            gray, chars = cv2.cvtColor(st.pixels, cv2.COLOR_BGR2GRAY), [CharBox(c, b) for c, b, _ in st.chars]
        script = d.script.script
        try:
            r = match(self.fonts, cv2.GaussianBlur(gray, (3, 3), 0) if min(gray.shape) > 8 else gray, chars,
                      script, cancelled=ctx.cancelled, snap_boxes=True)
        except InterruptedError:
            raise RpcFailure(ErrorCode.CANCELLED, "cancelled") from None
        cands = [P.FontCandidate(postscript_name=c.face.postscript_name, family=c.face.family, style=c.face.style,
                                 score=c.score, embeddable=c.face.embeddable) for c in r.candidates]
        out = P.FontMatchResult(candidates=cands, margin=r.margin, close=r.close, considered=r.considered,
                                size_pt=round(r.px_per_em / scale, 2), ms=round((time.perf_counter() - t) * 1000, 1))
        if len(d.font_matches) >= 256:  # the oldest go first
            d.font_matches.pop(next(iter(d.font_matches)))
        d.font_matches[key] = out
        return out

    # ------------------------------------------------------------ OCR (phase 3)

    def _ocr(self) -> OcrQueue:
        with self._ocr_lock:
            if self._ocr_pool is None:
                n = max(1, int(os.environ.get("REGLYPH_OCR_WORKERS", "1")))
                self._ocr_pool = OcrQueue(cf.ProcessPoolExecutor(max_workers=n, mp_context=mp.get_context("spawn"),
                                                                 initializer=ocr_worker.init_worker,
                                                                 initargs=(str(self.ocr_dir.parent / "models"),)), n)
            return self._ocr_pool

    def _ocr_warm(self) -> None:
        # Load the models and let Core ML compile before the first click needs them.
        from ..ocr.models import find_models

        with self._ocr_lock:
            if self._ocr_warm_future is not None or find_models() is None:
                return
        fut = self._ocr().submit(ocr_worker.warm, priority=CLICK)  # the first click needs the models
        with self._ocr_lock:
            self._ocr_warm_future = fut

    def _image_page(self, d: _Doc, page: int) -> bool:
        """Whether a page is a scanned image with no text layer, judged page by page:
        a PDF can mix native pages and scans, whatever its first page is."""
        if d.kind != "pdf":
            return True
        hit = d.image_pages.get(page)
        if hit is None:
            import pymupdf

            from ..document.opener import page_is_scan

            # the original, never written: edits do not change what kind a page
            # is, and the work copy can be rewritten under this read
            with pymupdf.open(d.path) as doc:
                hit = page_is_scan(doc[page])
            d.image_pages[page] = hit
        return hit

    def rpc_page_differences(self, p: P.PageParams, ctx: RequestContext):
        """The places an edited page looks different from the page as opened."""
        d = self._doc(p.doc_id)
        if p.page >= len(d.pages):
            raise RpcFailure(ErrorCode.INVALID_PARAMS, f"page {p.page} out of range")
        _w, _h, to_user, to_view = d.pages[p.page]
        while True:
            rev, edited = d.rev(p.page), d.render_path
            if not rev:
                return P.PageDifferences(rev=0, areas=[])
            try:
                lines = [_bounds([_apply(to_view, x0, y0), _apply(to_view, x1, y1)])
                         for x0, y0, x1, y1 in d.session.image_lines(p.page)] if d.session is not None else []
                areas = self._wait(self.pool.submit(changed_areas, d.original_path(), edited, p.page, lines), ctx)
            except RpcFailure:
                raise
            except Exception:  # an edit took the working copy away while it was compared: again
                if d.render_path == edited:
                    raise
                continue
            if d.rev(p.page) == rev:
                break
        return P.PageDifferences(rev=rev, areas=[
            [round(v, 2) for v in _bounds([_apply(to_user, x0, y0), _apply(to_user, x1, y1)])] for x0, y0, x1, y1 in areas])

    def rpc_page_kind(self, p: P.PageParams, ctx: RequestContext):
        """Whether one page is a scanned image (the UI offers "Recognise page" there)."""
        d = self._doc(p.doc_id)
        if p.page >= len(d.pages):
            raise RpcFailure(ErrorCode.INVALID_PARAMS, f"page {p.page} out of range")
        return P.PageKind(scanned=self._image_page(d, p.page))

    def _ocr_click(self, ctx: RequestContext, fn, *args, priority: int = CLICK):
        """Run a job of one click; when the click is cancelled before its turn, the
        job leaves the queue (there is one worker, and the next click waits for it).
        Work done ahead (boxes, blanks) passes ``BACKGROUND``: clicks go first."""
        fut = self._ocr().submit(fn, *args, priority=priority)
        try:
            return self._wait(fut, ctx)
        except RpcFailure:
            fut.cancel()
            raise

    def _wait(self, fut: cf.Future, ctx: RequestContext):
        while True:
            try:
                return fut.result(timeout=0.1)
            except cf.TimeoutError:
                ctx.check()  # cancelled: stop waiting (the caller decides what happens to the result)

    def _ocr_cache_path(self, d: _Doc, page: int, models: str, original: bool = False) -> Path:
        import hashlib

        from ..ocr.pipeline import PIPELINE_VERSION

        # an edited page is named by its edits, so that undoing one, or opening the
        # document again with the same ones, finds the result read before
        edit_tag = "0" if original or d.session is None or not d.rev(page) else d.session.page_state(page) or "0"
        key = hashlib.sha1((f"{d.key}|{page}|{edit_tag}|{models}|{PIPELINE_VERSION}|{_OCR_CACHE_FORMAT}"
                            + ("|crop" if _turned_and_cropped(d.pages[page]) else "")).encode()).hexdigest()[:20]
        path = self.ocr_dir / f"{key}.json"
        if len(self._cache_keys) > 4096:
            self._cache_keys.clear()
        self._cache_keys[path] = self._reading_keys(d, page, edit_tag)
        return path

    @staticmethod
    def _reading_keys(d: _Doc, page: int, edit_tag: str) -> tuple[str, ...]:
        """Where a page's corrected readings are kept: this state of it first, then
        the page as opened (a correction made before an edit holds for the lines it
        left alone: one is applied only where its reading still is)."""
        import hashlib

        tags = (edit_tag,) if edit_tag == "0" else (edit_tag, "0")
        return tuple(hashlib.sha1(f"{d.key}|{page}|{t}".encode()).hexdigest()[:20] for t in tags)

    def _read_ocr_cache(self, d: _Doc, cache: Path) -> dict | None:
        """A cached page result, marked as just used (the cache drops the least
        recently used), with the user's word list applied."""
        import json as _json

        try:
            res = _json.loads(cache.read_text("utf-8"))
        except (OSError, ValueError):
            return None
        try:
            os.utime(cache)
        except OSError:
            pass
        return self._page_served(d, res, cache)

    def _page_served(self, d: _Doc, res: dict, cache: Path) -> dict:
        """``_served`` for a whole page, whose text then tells what the document is
        written in. Also when it was read another day: with that unknown, a document
        opened again was matched against fonts of every language."""
        res = self._served(d, res, cache)
        if cache not in d.script_from:
            d.script_from.add(cache)
            for ln in res["lines"]:
                d.script.add(ln["text"])
        return res

    def _served(self, d: _Doc, res: dict | None, cache: Path | None) -> dict | None:
        """``res`` as the user sees it: with the readings that fit the page's language, the
        word list, then the user's corrected readings of the page ``cache`` holds (never
        the cached copy itself)."""
        res = apply_lexicon(choose(res, d.script.language), self.lexicon.current())
        keys = self._cache_keys.get(cache, ()) if cache is not None else ()
        return apply_corrections(res, [f for k in keys for f in self.corrections.fixes(k)])

    def _lexicon_info(self) -> dict:
        lex = self.lexicon.current()
        return dict(path=str(self.lexicon.path), exists=self.lexicon.path.exists(), words=lex.all_words,
                    pairs=len(lex.pairs), skipped=list(lex.skipped), error=self.lexicon.error)

    def rpc_lexicon_info(self, p: P.Empty, ctx: RequestContext):
        return P.LexiconInfo(**self._lexicon_info())

    def rpc_lexicon_open(self, p: P.Empty, ctx: RequestContext):
        import subprocess

        try:
            self.lexicon.ensure()
            path = str(self.lexicon.path)
            if sys.platform == "darwin":
                subprocess.Popen(["open", "-t", path])  # the default text editor
            elif os.name == "nt":
                os.startfile(path)  # type: ignore[attr-defined]  # noqa: S606
            else:
                subprocess.Popen(["xdg-open", path])
        except OSError as e:
            raise RpcFailure(ErrorCode.REFUSED, f"cannot open {self.lexicon.path}: {e}") from e
        return P.LexiconInfo(**self._lexicon_info())

    def rpc_lexicon_add(self, p: P.LexiconAddParams, ctx: RequestContext):
        try:
            added = self.lexicon.add(p.word)
        except ValueError as e:
            raise RpcFailure(ErrorCode.INVALID_PARAMS, str(e)) from e
        except OSError as e:
            raise RpcFailure(ErrorCode.REFUSED, f"cannot write {self.lexicon.path}: {e}") from e
        return P.LexiconAddResult(**self._lexicon_info(), added=added)


    # ---------------------------------------------------------------- corrections (plan A2, ADR 0018)
    def _corrections_info(self) -> P.CorrectionsInfo:
        return P.CorrectionsInfo(**self.corrections.info(), limit_bytes=CORRECTIONS_LIMIT)

    def rpc_ocr_correct(self, p: P.OcrCorrectParams, ctx: RequestContext):
        from ..ocr.models import find_models

        d = self._doc(p.doc_id)
        if p.page >= len(d.pages):
            raise RpcFailure(ErrorCode.INVALID_PARAMS, f"page {p.page} out of range")
        text = " ".join(p.text.split()) if "\n" in p.text else p.text.strip()
        line = p.line.model_dump()
        if not text:
            raise RpcFailure(ErrorCode.INVALID_PARAMS, "the reading is empty: delete the line to remove its text")
        models = find_models()
        if models is None:
            raise RpcFailure(ErrorCode.UNSUPPORTED, "OCR models are not installed")
        key = self._cache_keys[self._ocr_cache_path(d, p.page, models.id)][0]
        read = line["text"]
        try:
            self.corrections.correct(key, line["quad"], read, text)
        except OSError as e:
            raise RpcFailure(ErrorCode.REFUSED, f"cannot keep the correction: {e}") from e
        fix = {"quad": line["quad"], "read": read, "text": text}
        new = correct_line(line, [fix]) if text != read else line
        recorded = False
        if text != read and self.corrections.settings()["enabled"]:
            try:
                png, height, kind, dpi = self._line_picture(d, p.page, line["quad"])
                recorded = self.corrections.record(png, read, text, height, kind, dpi,
                                                   Path(d.path).name, p.page) is not None
            except Exception as e:  # noqa: BLE001 - the reading is kept; only its picture is missing
                print(f"[core] correction not recorded: {e}", file=sys.stderr, flush=True)
        lex = self.lexicon.current()
        known = {*lex.words, *(f"{a} => {b}" for a, b in lex.pairs)}
        sugg = self.corrections.suggestions(read, text, known) if text != read else []
        return P.OcrCorrectResult(line=P.OcrLine(**new), recorded=recorded,
                                  ask_record=not self.corrections.settings()["asked"],
                                  suggestions=[P.WordListSuggestion(**x) for x in sugg])

    def _line_picture(self, d: _Doc, page: int, quad) -> tuple[bytes, float, str, float]:
        """The line as OCR sees it (PNG at the page's reading scale, a little margin),
        its height in pixels, the page's kind (fax, scan, photo) and its resolution."""
        import cv2
        import numpy as np
        import pymupdf

        _w, _h, _to_user, to_view = d.pages[page]
        a, b, c, dd, e, f = to_view
        pts = [(a * x + c * y + e, b * x + dd * y + f) for x, y in quad]
        xs, ys = [q[0] for q in pts], [q[1] for q in pts]
        pad = 0.15 * min(max(ys) - min(ys), max(xs) - min(xs))
        with pymupdf.open(d.render_path) as doc:
            pg = doc[page]
            scale = ocr_worker._scale(doc, pg, ocr_worker.OcrJob(d.render_path, page, None, None))
            dpi, one_bit = scale * 72, None
            if doc.is_pdf:  # the page's picture: its resolution, and whether it is black and white only
                big = [(info["width"] / (r.width / 72), info.get("bpc") == 1)
                       for info in pg.get_image_info() for r in [pymupdf.Rect(info["bbox"])]
                       if r.width > 0.5 * pg.rect.width]
                if big:
                    dpi, one_bit = max(big)
            clip = pymupdf.Rect(min(xs) - pad, min(ys) - pad, max(xs) + pad, max(ys) + pad) & pg.rect
            pix = pg.get_pixmap(matrix=pymupdf.Matrix(scale, scale), clip=clip, alpha=False,
                                colorspace=pymupdf.csRGB)
        img = np.frombuffer(pix.samples, np.uint8).reshape(pix.h, pix.w, 3)
        gray = cv2.cvtColor(img, cv2.COLOR_RGB2GRAY)
        if one_bit is None:  # an image file: black and white when nearly every pixel is
            one_bit = float(np.mean((gray < 16) | (gray > 239))) > 0.99
        suffix = Path(d.path).suffix.lower()
        kind = ("photo" if d.kind != "pdf" and suffix in (".jpg", ".jpeg", ".heic", ".heif")
                else "fax" if dpi <= 210 and one_bit else "scan")
        ok, buf = cv2.imencode(".png", cv2.cvtColor(img, cv2.COLOR_RGB2BGR))
        if not ok:
            raise ValueError("the line's picture could not be written")
        return buf.tobytes(), (max(ys) - min(ys)) * scale, kind, dpi

    def rpc_corrections_info(self, p: P.Empty, ctx: RequestContext):
        return self._corrections_info()

    def rpc_corrections_set(self, p: P.CorrectionsSetParams, ctx: RequestContext):
        try:
            self.corrections.set_enabled(p.enabled)
        except OSError as e:
            raise RpcFailure(ErrorCode.REFUSED, f"cannot save the setting: {e}") from e
        return self._corrections_info()

    def rpc_corrections_clear(self, p: P.Empty, ctx: RequestContext):
        try:
            self.corrections.clear()
        except OSError as e:
            raise RpcFailure(ErrorCode.REFUSED, f"cannot delete the record: {e}") from e
        return self._corrections_info()

    # ---------------------------------------------------------------- glyph library (plan B1, ADR 0019)
    def _collect_glyphs(self, d: _Doc, page: int, res: dict) -> None:
        """Keep the sure letters of a scanned page read as opened, in the background
        (when the user keeps a glyph library). A page is collected once."""
        if not self.glyphs.enabled or not res or not res.get("lines"):
            return
        from ..render.glyph_library import page_key

        key = page_key(d.key, page)
        if self.glyphs.seen(key):
            return
        try:
            if not self._image_page(d, page):
                return  # a native page's letters are a font's, not print
        except Exception:  # noqa: BLE001  a page that cannot be judged lends nothing
            return
        lines, path = res["lines"], d.path

        def work() -> None:
            from ..render.glyph_library import collect_page

            try:
                collect_page(self.glyphs, key, path, page, lines)
            except Exception as e:  # noqa: BLE001  the library is a help, never a failure
                print(f"[core] glyph library: {type(e).__name__}: {e}", file=sys.stderr, flush=True)

        try:
            self._glyph_pool.submit(work)
        except RuntimeError:  # shutting down
            pass

    def _glyphs_info(self) -> P.GlyphsInfo:
        return P.GlyphsInfo(**self.glyphs.info(), limit_bytes=GLYPHS_LIMIT)

    def rpc_glyphs_info(self, p: P.Empty, ctx: RequestContext):
        return self._glyphs_info()

    def rpc_glyphs_set(self, p: P.GlyphsSetParams, ctx: RequestContext):
        try:
            if p.enabled is not None:
                self.glyphs.set_enabled(p.enabled)
            if p.folders is not None:
                self.glyphs.set_folders(p.folders)
        except OSError as e:
            raise RpcFailure(ErrorCode.REFUSED, f"cannot save the setting: {e}") from e
        return self._glyphs_info()

    def rpc_glyphs_clear(self, p: P.Empty, ctx: RequestContext):
        try:
            self.glyphs.clear()
        except OSError as e:
            raise RpcFailure(ErrorCode.REFUSED, f"cannot delete the glyph library: {e}") from e
        return self._glyphs_info()

    def rpc_glyphs_merge(self, p: P.GlyphsMergeParams, ctx: RequestContext):
        folder = Path(p.folder)
        other = GlyphLibrary(folder.parent if folder.name == "glyphs" else folder)
        if not (other.root / "index.json").is_file():
            raise RpcFailure(ErrorCode.INVALID_PARAMS, f"{p.folder} holds no glyph library")
        try:
            self.glyphs.merge(other)
        except OSError as e:
            raise RpcFailure(ErrorCode.REFUSED, f"cannot take in the glyph library: {e}") from e
        return self._glyphs_info()

    def _glyph_fonts(self) -> P.GlyphsFonts:
        from ..render.glyph_font import personal_fonts, readiness

        styles = [P.GlyphsStyle(id=g["id"], samples=g["samples"], **readiness(g["chars"])) for g in self.glyphs.groups()]
        return P.GlyphsFonts(styles=styles, fonts=[P.GlyphsFont(**f) for f in personal_fonts(self.personal_fonts)],
                             folder=str(self.personal_fonts))

    def rpc_glyphs_fonts(self, p: P.Empty, ctx: RequestContext):
        return self._glyph_fonts()

    def rpc_glyphs_make_font(self, p: P.GlyphsMakeFontParams, ctx: RequestContext):
        """Draw a style's letters again as a font file and add it to the font index,
        so font matching can choose it."""
        from ..render.glyph_font import build_font

        try:
            build_font(self.glyphs, p.group, self.personal_fonts)
        except ValueError as e:
            raise RpcFailure(ErrorCode.INVALID_PARAMS, str(e)) from e
        except OSError as e:
            raise RpcFailure(ErrorCode.REFUSED, f"cannot write the font: {e}") from e
        ctx.check()
        with self._fonts_lock:
            self.fonts.rebuild()
        return self._glyph_fonts()

    def rpc_glyphs_delete_font(self, p: P.GlyphsDeleteFontParams, ctx: RequestContext):
        path = Path(p.path)
        if path.parent.resolve() != self.personal_fonts.resolve() or not path.name.startswith("ReGlyphPersonal-"):
            raise RpcFailure(ErrorCode.INVALID_PARAMS, f"not a personal font: {p.path}")
        try:
            path.unlink(missing_ok=True)
        except OSError as e:
            raise RpcFailure(ErrorCode.REFUSED, f"cannot delete the font: {e}") from e
        with self._fonts_lock:
            self.fonts.rebuild()
        return self._glyph_fonts()

    def rpc_glyphs_find(self, p: P.GlyphsFindParams, ctx: RequestContext):
        from ..render.glyph_library import find_documents

        t = time.perf_counter()
        missing = [f for f in p.folders if not Path(f).expanduser().exists()]
        if missing:
            raise RpcFailure(ErrorCode.NOT_FOUND, f"not found: {', '.join(missing)}")
        r = find_documents(self.glyphs, p.folders, lambda done, total: ctx.progress(done, total, "find"),
                           ctx.cancelled)
        ctx.check()
        return P.GlyphsFindResult(files=[P.GlyphsFile(**f) for f in r["files"]], skipped=P.GlyphsSkipped(**r["skipped"]),
                                  ms=round((time.perf_counter() - t) * 1000, 1))

    def rpc_glyphs_scan(self, p: P.GlyphsScanParams, ctx: RequestContext):
        """Each page is read by the core's OCR behind any page the user asks for
        (``BACKGROUND``), so the app stays as quick while the library is built."""
        from ..ocr.models import find_models
        from ..render.glyph_library import collect_documents

        if find_models() is None:
            raise RpcFailure(ErrorCode.UNSUPPORTED, "OCR models are not installed")
        t = time.perf_counter()

        def read(path: str, page: int) -> dict:
            fut = self._ocr().submit(ocr_worker.run, ocr_worker.OcrJob(path, page, None, None), priority=BACKGROUND)
            try:
                return self._wait(fut, ctx)
            except RpcFailure:
                fut.cancel()
                raise

        try:
            r = collect_documents(self.glyphs, p.files, read, lambda done, total, _name: ctx.progress(done, total, "ocr"),
                                  ctx.cancelled)
        except OSError as e:
            raise RpcFailure(ErrorCode.REFUSED, f"cannot write the glyph library: {e}") from e
        ctx.check()
        return P.GlyphsScanResult(pages=r["pages"], kept=r["kept"], failed=r["failed"], info=self._glyphs_info(),
                                  ms=round((time.perf_counter() - t) * 1000, 1))

    def rpc_corrections_export(self, p: P.CorrectionsExportParams, ctx: RequestContext):
        try:
            return P.CorrectionsExportResult(lines=self.corrections.export(Path(p.path)))
        except ValueError as e:
            raise RpcFailure(ErrorCode.INVALID_PARAMS, str(e)) from e
        except OSError as e:
            raise RpcFailure(ErrorCode.REFUSED, f"cannot write {p.path}: {e}") from e

    def _write_ocr_cache(self, cache: Path, res: dict) -> None:
        import json as _json

        tmp = cache.with_suffix(".tmp")
        tmp.write_text(_json.dumps(res, ensure_ascii=False), "utf-8")
        os.replace(tmp, cache)
        self._ocr_writes += 1
        if self._ocr_writes % 16 == 0:
            prune_ocr_cache(self.ocr_dir, self.ocr_cache_limit)

    def _flag(self, d: _Doc, lines: list[dict]) -> tuple[list[P.OcrLine], str]:
        # Low-confidence and cross-script flags. Nothing is ever converted.
        page, own = d.script.language, language(ln["text"] for ln in lines)
        if page == "und" or own == "ja" or (page == "ja" and own != "und"):
            page = own  # a Japanese page in a Chinese document, or the reverse
        out = []
        for ln in lines:
            aligned = len(ln["chars"]) == len(ln["text"])
            cross = set(foreign(ln["text"], page)) if aligned else set()
            chars = []
            for i, c in enumerate(ln["chars"]):
                flags, alts, conf = list(c.get("flags") or []), list(c.get("alternatives") or []), c["confidence"]
                if i in cross:
                    flags.append(FLAG)
                    alts = counterparts(c["char"])
                    conf = min(conf, CROSS_SCRIPT_MAX_CONF)
                if conf < 0.8:
                    flags.insert(0, "low_confidence")
                chars.append(P.OcrChar(char=c["char"], quad=c["quad"], confidence=round(conf, 4),
                                       flags=flags, alternatives=alts, apart=c.get("apart")))
            out.append(P.OcrLine(text=ln["text"], quad=ln["quad"], confidence=ln["confidence"], chars=chars,
                                 orientation=ln["orientation"], reading_order=ln["reading_order"]))
        return out, "und" if page == "ja" else page

    def rpc_ocr_status(self, mid, p: P.Empty):
        from ..ocr.models import find_models

        m = find_models()
        f = self._ocr_warm_future
        warm = bool(f and f.done() and f.exception() is None)
        from ..ocr.machine import read_ahead

        return P.OcrStatus(available=m is not None, models=m.id if m else "",
                           providers=m.rec_providers if m else [], warm=warm, read_ahead=read_ahead())

    def _read_page(self, path: str, page: int) -> cf.Future:
        """Read a whole page part by part: the next part is queued when the last one
        is done, so a click made meanwhile has its turn in between."""
        out: cf.Future = cf.Future()

        def work() -> None:
            try:
                pool, res = self._ocr(), None
                for quads in pool.submit(ocr_worker.find_lines, ocr_worker.OcrJob(path, page, None, None),
                                         priority=PAGE).result() or [()]:
                    part = pool.submit(ocr_worker.run, ocr_worker.OcrJob(path, page, None, None, quads=quads),
                                       priority=PAGE).result()
                    if res is None:
                        res = part
                        continue
                    after = max((ln["reading_order"] for ln in res["lines"]), default=-1) + 1
                    res["lines"] += [dict(ln, reading_order=ln["reading_order"] + after) for ln in part["lines"]]
                    res["render_ms"] += part["render_ms"]
                    res["ocr_ms"] += part["ocr_ms"]
                out.set_result(res)
            except BaseException as e:  # noqa: BLE001  whoever waits gets it, as from the pool
                out.set_exception(e)

        threading.Thread(target=work, name="ocr-page", daemon=True).start()
        return out

    def _ocr_page_to(self, d: _Doc, path: str, page: int, cache: Path, ctx: RequestContext) -> dict:
        """OCR a whole page of ``path`` and keep the result in ``cache``.

        When the request is cancelled the page is still read to the end and kept,
        so asking again does not start over, unless the page changed meanwhile
        (``cache`` names one state of the page). A page being read already is
        waited for, not read twice: each letter typed cancels the last preview
        and asks again, which queued the page once per letter, until the shell
        gave up with "core timeout"."""
        with self._ocr_lock:
            fut = self._ocr_pages.get(cache)
            if fut is None or fut.done():
                fut = self._read_page(path, page)
                self._ocr_pages = {k: f for k, f in self._ocr_pages.items() if not f.done()} | {cache: fut}
        rev, session = d.rev(page), d.session
        try:
            res = self._wait(fut, ctx)
        except RpcFailure:
            def keep(f: cf.Future) -> None:
                if f.cancelled() or f.exception() is not None:
                    return
                if path != d.path and (d.rev(page) != rev or d.session is not session):
                    return  # the working copy changed: this result may show either state
                try:
                    self._write_ocr_cache(cache, f.result())
                except OSError:
                    pass

            fut.add_done_callback(keep)
            raise
        if path == d.path or (d.rev(page) == rev and d.session is session):  # else it may show either state
            self._write_ocr_cache(cache, res)
            if path == d.path or not rev:
                self._collect_glyphs(d, page, res)
        return self._page_served(d, res, cache)

    def rpc_ocr_boxes(self, p: P.OcrPageParams, ctx: RequestContext):
        from ..ocr.models import find_models

        d = self._doc(p.doc_id)
        if p.page >= len(d.pages):
            raise RpcFailure(ErrorCode.INVALID_PARAMS, f"page {p.page} out of range")
        models = find_models()
        if models is None:
            raise RpcFailure(ErrorCode.UNSUPPORTED, "OCR models are not installed")
        hit = self._read_ocr_cache(d, self._ocr_cache_path(d, p.page, models.id))
        if hit is not None:
            return P.OcrBoxesResult(quads=[ln["quad"] for ln in hit["lines"]])
        return P.OcrBoxesResult(quads=self._ocr_click(
            ctx, ocr_worker.boxes, ocr_worker.OcrJob(d.render_path, p.page, None, None), priority=BACKGROUND))

    def rpc_ocr_page(self, p: P.OcrPageParams, ctx: RequestContext):
        from ..ocr.models import find_models

        d = self._doc(p.doc_id)
        if p.page >= len(d.pages):
            raise RpcFailure(ErrorCode.INVALID_PARAMS, f"page {p.page} out of range")
        models = find_models()
        if models is None:
            raise RpcFailure(ErrorCode.UNSUPPORTED, "OCR models are not installed")
        t = time.perf_counter()
        cache = self._ocr_cache_path(d, p.page, models.id)
        res = self._read_ocr_cache(d, cache)
        cached = res is not None
        if res is None:
            ctx.progress(0, 1, "ocr")
            res = self._ocr_page_to(d, d.render_path, p.page, cache, ctx)
            ctx.progress(1, 1, "ocr")
        elif not d.rev(p.page):  # read before the library was turned on, maybe
            self._collect_glyphs(d, p.page, res)
        lines, script = self._flag(d, res["lines"])
        return P.OcrPageResult(lines=lines, script=script, cached=cached,
                               ms=round((time.perf_counter() - t) * 1000, 1))

    def rpc_ocr_at(self, p: P.OcrAtParams, ctx: RequestContext):
        import pymupdf

        from ..ocr.models import find_models

        d = self._doc(p.doc_id)
        if p.page >= len(d.pages):
            raise RpcFailure(ErrorCode.INVALID_PARAMS, f"page {p.page} out of range")
        t = time.perf_counter()

        def done(line, reason, cached=False, native_at=None):
            lines, script = self._flag(d, [line] if line else [])
            return P.OcrAtResult(line=lines[0] if lines else None, reason=reason, script=script, cached=cached,
                                 native_at=native_at,
                                 ms=round((time.perf_counter() - t) * 1000, 1))

        models = find_models()
        if models is None:
            return done(None, "models_missing")
        w, h, _to_user, to_view = d.pages[p.page]
        a, b, c, dd, e, f = to_view
        mx, my = a * p.x + c * p.y + e, b * p.x + dd * p.y + f  # user -> MuPDF page space
        if d.kind == "pdf":  # judged on this page: a PDF can mix native pages and scans
            with pymupdf.open(d.render_path) as doc:
                # plan section 5: no OCR on native PDF text
                if not doc[p.page].get_images() and not _shapes_near(doc[p.page], mx, my):
                    return done(None, "native_text")

        def answer(line, reason, cached=False):
            if line is not None and not self._image_page(d, p.page):
                # a click beside the page's own text reads that text: select it instead
                _d, s = self._session(p.doc_id, write=False)
                at = s.native_in(p.page, line["quad"], p.x, p.y)
                if at is not None:
                    return done(None, "native_text", cached, list(at))
            # a seal's own content is not edited: say so instead of offering the line (or nothing)
            check = ocr_worker.OcrJob(d.render_path, p.page, None, None, (mx, my))
            if self._ocr_click(ctx, ocr_worker.seal_check, check, line and line["quad"]):
                return done(None, "seal", cached)
            if line is not None and not cached:
                d.script.add(line["text"])
            return done(line, reason, cached)

        cache = self._ocr_cache_path(d, p.page, models.id)  # a whole-page result may exist
        hit = self._read_ocr_cache(d, cache)
        if hit is not None:
            line = _piece_at(hit["lines"], (p.x, p.y))
            if line is not None:
                return answer(line, "ok", cached=True)
        band = 72.0  # detect in a band one inch above and below; recognise only the clicked line
        job = ocr_worker.OcrJob(d.render_path, p.page, (0.0, my - band, w, my + band), None, (mx, my))
        res = self._served(d, self._ocr_click(ctx, ocr_worker.run, job), cache)
        line = _piece_at(res["lines"], (p.x, p.y), row_slack=0.0)
        if line is None or _tilt(line["quad"]) > AT_MAX_TILT_DEG:
            # a slanted line leaves the band and comes back cut short, or not at
            # all; a click beside the text (a leading comma read as nothing, the
            # edge between two rows) finds no piece of the detected line: look at
            # the whole page, but read only the row clicked (reading all of it took
            # 35 to 40 s without a GPU, for a click on blank paper). With the
            # page read before, its lines were already searched above.
            if hit is None:
                job = ocr_worker.OcrJob(d.render_path, p.page, None, None, (mx, my), row=True)
                row = self._served(d, self._ocr_click(ctx, ocr_worker.run, job), cache)["lines"]
                line = _piece_at(row, (p.x, p.y)) or line
        if line is None or not line["text"].strip():  # a mark read as nothing is not a line to edit
            return answer(None, "no_text")
        return answer(line, "ok")

    def _searched_by_ocr(self, d: _Doc, pages: list[int], ctx: RequestContext) -> dict[int, str]:
        """Pages whose text only OCR can find: "scan" for an image without a text
        layer (a searchable scan is found by its text), "pictures" for a native
        page with pictures large enough to hold text."""
        if d.kind != "pdf":
            return {q: "scan" for q in pages}
        todo = [q for q in pages if q not in d.ocr_search]
        if todo:
            import pymupdf

            with pymupdf.open(d.path) as doc:  # the original: edits do not change what kind a page is
                for q in todo:
                    ctx.check()
                    page, kind = doc[q], ""
                    if page.get_images():
                        if self._image_page(d, q):
                            kind = "" if page.get_text("text").strip() else "scan"
                        elif any(pymupdf.Rect(i["bbox"]).width >= 24 and pymupdf.Rect(i["bbox"]).height >= 8
                                 for i in page.get_image_info()):
                            kind = "pictures"
                    elif not page.get_text("text").strip() and len(_letter_shapes(page)) >= 5:
                        kind = "scan"  # a page whose text is drawn as shapes
                    d.ocr_search[q] = kind
        return {q: d.ocr_search[q] for q in pages if d.ocr_search[q]}

    def rpc_ocr_find(self, p: P.OcrFindParams, ctx: RequestContext):
        from ..ocr.models import find_models
        from ..text import conversion, regex_worker
        from ..text.normalize import for_matching
        from ..text.ocr_search import Span, find_spans, span_rect
        from ..text.pattern import PatternError, compile_pattern

        if not p.query and not p.convert:
            raise RpcFailure(ErrorCode.INVALID_PARAMS, "nothing to find")
        d = self._doc(p.doc_id)
        pages = sorted(set(p.pages)) if p.pages is not None else list(range(len(d.pages)))
        if any(not 0 <= q < len(d.pages) for q in pages):
            raise RpcFailure(ErrorCode.INVALID_PARAMS, "page out of range")
        rx = None
        if p.regex and not p.convert:
            try:
                rx = compile_pattern(p.query, p.case_sensitive)
            except PatternError as e:
                raise RpcFailure(ErrorCode.INVALID_PARAMS, str(e)) from None
        models = find_models()
        if models is None:
            if p.recognise:
                raise RpcFailure(ErrorCode.UNSUPPORTED, "OCR models are not installed")
            return P.OcrFindResult(matches=[], truncated=False, pending=[], pages=0, script="und")
        kinds = self._searched_by_ocr(d, pages, ctx)
        pending, found, script = [], [], "und"
        for k, (q, kind) in enumerate(kinds.items()):
            ctx.check()
            cache = self._ocr_cache_path(d, q, models.id)
            res = self._read_ocr_cache(d, cache)
            if res is None:
                if not p.recognise:
                    pending.append(q)
                    continue
                ctx.progress(k, len(kinds), "ocr")
                res = self._ocr_page_to(d, d.render_path, q, cache, ctx)
            lines, script = self._flag(d, res["lines"])
            if kind == "pictures" and lines:
                _d, s = self._session(p.doc_id, write=False)
                lines = [lines[i] for i in s.picture_lines(q, [ln.quad for ln in lines])]
            found += [(q, ln) for ln in lines]
        news: list[str | None] | None = None
        if p.convert:
            spans, news = [], []
            for i, (_, ln) in enumerate(found):
                doubtful = {k for k, c in enumerate(ln.chars) if {"low_confidence", "cross_script"} & set(c.flags)} \
                    if len(ln.chars) == len(ln.text) else set()
                for c in conversion.changes(ln.text, p.convert):
                    spans.append((i, Span(c.start, c.end, not doubtful.isdisjoint(range(c.start, c.end)))))
                    news.append(c.new)
            truncated = len(spans) > OCR_FIND_LIMIT
        elif rx is not None:
            try:
                hits, truncated = regex_worker.search(rx.pattern, rx.flags, [for_matching(ln.text, True) for _, ln in found],
                                                      OCR_FIND_LIMIT, cancelled=ctx.cancelled)
            except regex_worker.RegexTimeout:
                raise RpcFailure(ErrorCode.INVALID_PARAMS, "the regular expression takes too long on this document; "
                                 "make it more specific") from None
            except regex_worker.RegexCancelled:
                raise RpcFailure(ErrorCode.CANCELLED, "cancelled") from None
            except ValueError as e:
                raise RpcFailure(ErrorCode.INVALID_PARAMS, f"invalid regular expression: {e}") from None
            spans = [(i, Span(groups[0][0], groups[0][1], False)) for i, groups in hits]
        else:
            spans = [(i, sp) for i, (_, ln) in enumerate(found)
                     for sp in find_spans(ln.text, p.query, p.case_sensitive,
                                          [c.alternatives for c in ln.chars] if p.uncertain else None)]
            truncated = len(spans) > OCR_FIND_LIMIT
        out = []
        for (i, sp), new in zip(spans[:OCR_FIND_LIMIT], news or [None] * len(spans)):
            q, ln = found[i]
            chars = ln.chars[sp.start:sp.end] if len(ln.chars) == len(ln.text) else []
            out.append(P.OcrFindMatch(
                page=q, line=ln, start=sp.start, end=sp.end, uncertain=sp.uncertain, replacement=new,
                rect=span_rect([ln.quad[i] for i in (0, 3, 2, 1)] if ln.orientation else ln.quad, [c.quad for c in ln.chars], len(ln.text), sp.start, sp.end),
                confidence=min((c.confidence for c in chars if not c.char.isspace()), default=ln.confidence)))
        return P.OcrFindResult(matches=out, truncated=truncated, pending=pending, pages=len(kinds), script=script)

    def _prune_previews(self, keep: int = 40) -> None:
        files = sorted(self.preview_dir.glob("preview_*.png"), key=lambda f: f.stat().st_mtime)
        for f in files[:-keep]:
            remove_scratch(f)

    def rpc_bench_write_report(self, p: P.BenchReportParams, ctx: RequestContext):
        # Only the benchmark run asks for this, and only to the file named by
        # REGLYPH_BENCH_OUT when the app was started: any other path (an open
        # document above all) is refused, so this can never overwrite a file.
        allowed = os.environ.get("REGLYPH_BENCH_OUT")
        target = Path(p.path).expanduser().resolve()
        if not allowed or target != Path(allowed).expanduser().resolve():
            raise RpcFailure(ErrorCode.REFUSED, "benchmark reports are written only to REGLYPH_BENCH_OUT")
        with self._cv:
            sources = [Path(x) for d in self.docs.values() for x in (d.path, d.shown) if x]
        if target.exists() and any(target.samefile(src) for src in sources if src.exists()):
            raise RpcFailure(ErrorCode.REFUSED, "ReGlyph never overwrites an open document")
        report = dict(p.report, core_stats=self.rpc_core_stats(None, P.Empty()).model_dump())
        target.write_text(json.dumps(report, ensure_ascii=False, indent=1), "utf-8")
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


AT_MAX_TILT_DEG = 3.0  # a clicked line steeper than this is read again from the whole page


def _horizontal(line: P.OcrLine) -> None:
    """Refuse what is made for horizontal lines only."""
    if line.orientation:
        raise RpcFailure(ErrorCode.UNSUPPORTED, NOT_IN_CELLS)


def _not_cells(e: ValueError) -> RpcFailure:
    """Why a column cannot be edited, as a refusal."""
    from ..render.column_edit import TURNED

    return RpcFailure(ErrorCode.UNSUPPORTED, f"{PICTURE_REFUSED}: {e}" if str(e) == TURNED else NOT_IN_CELLS)


def _tilt(quad) -> float:
    """How far a line's top edge is from level, in degrees."""
    (x0, y0), (x1, y1) = quad[0], quad[1]
    return math.degrees(math.atan2(abs(y1 - y0), abs(x1 - x0)))


OCR_FIND_LIMIT = 2000


def _letter_shapes(page) -> list[tuple[float, float, float, float]]:
    """The boxes of painted paths that can hold letters: not a rule, nor a page's ground."""
    return [r for kind, r in page.get_bboxlog() if kind in ("fill-path", "stroke-path")
            and r[2] - r[0] > 1 and 3 < r[3] - r[1] and (r[3] - r[1] < 150 or r[2] - r[0] < 150)]


def _shapes_near(page, x: float, y: float, reach: float = 20.0) -> bool:
    """Whether a click may mean text drawn as shapes."""
    return any(r[0] - reach <= x <= r[2] + reach and r[1] - reach / 2 <= y <= r[3] + reach / 2
               for r in _letter_shapes(page))


def _piece_at(lines: list[dict], pt, row_slack: float = 0.25) -> dict | None:
    """The piece of text under ``pt``, from the clicked line or a whole page.
    Recognition splits a line at wide gaps (「，」「如」「《…》」…), and on a contract
    the leading comma was read as nothing. Blank pieces never count. Without a
    piece under the point, the nearest one on the same row (no farther than two
    character heights to the side, ``row_slack`` of one above or below; the row
    first, then the side): the box detected for a click can start after such a
    comma, and a whole page's pieces leave it out altogether. The pieces of one
    detected line cannot tell whether another row is nearer, so for those the
    point must lie within the row's height (``row_slack=0``)."""
    best = None
    for ln in lines:
        if not ln["text"].strip():
            continue
        if _contains(ln["quad"], pt):
            return ln
        xs, ys = [q[0] for q in ln["quad"]], [q[1] for q in ln["quad"]]
        dx = max(min(xs) - pt[0], pt[0] - max(xs), 0.0)
        dy = max(min(ys) - pt[1], pt[1] - max(ys), 0.0)
        if ln.get("orientation"):  # a column: its characters are as high as it is wide, and it runs down
            h, dx, dy = max(xs) - min(xs), dy, dx
        else:
            h = max(ys) - min(ys)
        if dx <= 2 * h and dy <= h * row_slack and (best is None or (dy, dx) < best[0]):
            best = ((dy, dx), ln)
    return best[1] if best else None


def _apply(m, x: float, y: float) -> tuple[float, float]:
    a, b, c, d, e, f = m
    return a * x + c * y + e, b * x + d * y + f


def _bounds(points) -> list[float]:
    xs, ys = [p[0] for p in points], [p[1] for p in points]
    return [min(xs), min(ys), max(xs), max(ys)]


def suggest_place(pt, fields: list[tuple[str, list[float]]], texts: list[dict], baseline, size: float | None = None) -> dict:
    """Where a text added at ``pt`` starts, and the text it stands beside. Places are as
    the page is seen (points, y down); ``baseline(text)`` is that of a text, when it is known.

    In a blank the text starts at its left end, just above the line or level with the
    text beside it; level with the row clicked otherwise, and else at the point itself."""
    x, y = pt

    def apart(t) -> tuple[float, float]:
        b = t["seen"]
        h = b[3] - b[1]
        up = max(b[1] - y, y - b[3], 0.0)
        return (0.0 if up <= 0.4 * h else up), max(b[0] - x, x - b[2], 0.0)

    field = next((f for f in sorted(fields, key=lambda f: f[0] != "rule")
                  if f[1][0] <= x <= f[1][2] and f[1][1] - 0.2 * (f[1][3] - f[1][1]) <= y <= f[1][3] + 0.15 * (f[1][3] - f[1][1])),
                 None)
    # a colon or a comma found apart from its line says little about the font and the size
    heights = sorted(t["seen"][3] - t["seen"][1] for t in texts)
    words = [t for t in texts if t["seen"][2] - t["seen"][0] >= 1.5 * heights[len(heights) // 2]]
    beside = min(words or texts, key=apart, default=None)
    if size is None:
        if beside is None:
            size = 12.0
        elif "size" in beside:
            size = beside["size"]
        else:  # Han characters fill about nine tenths of their size; a stray mark says nothing
            usual = heights[len(heights) // 2]
            own = beside["seen"][3] - beside["seen"][1]
            close = apart(beside) <= (0.0, 4 * usual)
            size = (own if close and 0.75 * usual <= own <= 2.5 * usual else usual) / 0.9
    size = min(200.0, max(4.0, size))
    level = None
    if beside is not None and apart(beside)[0] == 0:
        level = baseline(beside)
        if level is None:
            level = beside["seen"][3] - 0.08 * size
    if field is not None:
        kind, b = field
        return {"x": b[0] + 0.25 * size, "y": b[3] - 0.16 * size if kind == "rule" or level is None else level,
                "size": size, "field": b, "beside": beside}
    return {"x": x, "y": level if level is not None else y + 0.35 * size, "size": size, "field": None, "beside": beside}


def _contains(quad, pt) -> bool:
    # point inside a convex quad (either winding)
    sign = 0
    for i in range(4):
        (x0, y0), (x1, y1) = quad[i], quad[(i + 1) % 4]
        cross = (x1 - x0) * (pt[1] - y0) - (y1 - y0) * (pt[0] - x0)
        if cross:
            s = 1 if cross > 0 else -1
            if sign and s != sign:
                return False
            sign = s
    return True

_SESSION_ERRORS = {"refused": ErrorCode.REFUSED, "not_found": ErrorCode.NOT_FOUND,
                   "unsupported": ErrorCode.UNSUPPORTED, "invalid_params": ErrorCode.INVALID_PARAMS}


def _failure(e: SessionError) -> RpcFailure:
    return RpcFailure(_SESSION_ERRORS.get(e.code, ErrorCode.INTERNAL), str(e))


# reasons an image line cannot be edited (the UI translates them: ui/src/edit/rasterErrors.ts)
def _with_gaps(text: str, chars: list[str], xs: list[float]) -> str:
    """A line's text with a space where OCR left none but the letters stand well apart."""
    import statistics

    if " " in text.strip() or len(xs) < 4:
        return text
    steps = [b - a for a, b in zip(xs, xs[1:])]
    usual = statistics.median(steps)
    out = chars[0]
    for c, step in zip(chars[1:], steps):
        out += (" " if step > 1.8 * usual else "") + c
    return out


def _on_grid(xs: list[float], unit: float):
    """(the first column's middle, each letter's column) when a line's letters sit on a
    typewriter's grid of step ``unit``, else None. OCR places letters only roughly (a
    comma gets a narrow box), so a letter may be off its column by a fifth of a step;
    a grid where many columns stay empty is not the typewriter's (half its step fits too)."""
    if len(xs) < 3 or unit <= 0:
        return None
    ks = [round((x - xs[0]) / unit) for x in xs]
    if len(set(ks)) != len(ks) or ks != sorted(ks):
        return None
    a = sum(x - unit * k for x, k in zip(xs, ks)) / len(xs)
    if sum(abs(x - a - unit * k) for x, k in zip(xs, ks)) / len(xs) > (0.2 if len(xs) >= 8 else 0.1) * unit:
        return None
    if (ks[-1] + 1 - len(ks)) > 0.4 * (ks[-1] + 1):
        return None
    return a, ks


def _mostly_han(chars: list[str]) -> bool:
    """At least half of a line's characters are Chinese (or other full-width ones)."""
    wide = sum(1 for c in chars if "\u3000" <= c <= "\u9fff" or "\uff00" <= c <= "\uffef")
    return wide * 2 >= max(1, len(chars))


def _line_ink(pixels, x: dict) -> tuple[int, int, int, int] | None:
    """The box of a line's own ink (pixels): around its characters, without the table
    lines that run along or across it (rows or columns that are mostly ink)."""
    import cv2
    import numpy as np

    h = x["bottom"] - x["top"]
    pad = h * 0.5
    H, W = pixels.shape[:2]
    left = int(max(0, min(b[0] for _c, b in x["boxes"]) - pad))
    right = int(min(W, max(b[2] for _c, b in x["boxes"]) + pad))
    top, bottom = int(max(0, x["top"])), int(min(H, x["bottom"] + 1))
    if right - left < 4 or bottom - top < 4:
        return None
    gray = cv2.cvtColor(pixels[top:bottom, left:right], cv2.COLOR_BGR2GRAY).astype(np.float32)
    paper, dark = float(np.percentile(gray, 90)), float(np.percentile(gray, 2))
    if paper - dark < 40:
        return None
    on = gray < paper - 0.4 * (paper - dark)
    on[on.mean(axis=1) > 0.6, :] = False  # a table line along the text
    on[:, on.mean(axis=0) > 0.6] = False  # ... or across it
    ys, xs = np.nonzero(on)
    if not len(xs):
        return None
    return left + int(xs.min()), top + int(ys.min()), left + int(xs.max()) + 1, top + int(ys.max()) + 1


def _page_pitch(lines: list[list[float]], h: float) -> float:
    """The step of the typewriter grid most letters of the page sit on (each line at its own
    offset), or 0 when the page is not typewritten."""
    def misfit(u: float) -> float:  # how far the letters of the lines that fit lie off their columns
        out = 0.0
        for xs in lines:
            g = _on_grid(xs, u)
            if g is not None:
                out += sum(abs(x - g[0] - u * k) for x, k in zip(xs, g[1]))
        return out

    best, best_key = 0.0, (0, 0.0)
    u = 0.45 * h
    while u <= 1.1 * h:
        score = sum(len(xs) for xs in lines if _on_grid(xs, u) is not None)
        key = (score, -misfit(u)) if score else (0, 0.0)
        if key > best_key:
            best, best_key = u, key
        u += 0.05
    best_score = best_key[0]
    total = sum(len(xs) for xs in lines if len(xs) >= 3)
    return best if total and best_score >= 0.3 * total else 0.0


NO_IMAGE_TEXT = "this page has no image text to edit"
ALREADY_TEXT = "the text on this page is already PDF text: nothing to rebuild"
NO_CLIP_IMAGE = "only a scanned page or an image file has a picture to copy from"
NOT_IN_CELLS = "the characters of this column do not stand each in a cell of its own"
VERTICAL_SHAPES = "vertical text"  # (after ``SHAPES_REFUSED``)
NO_COPY_COLUMN = "letters cannot be copied into a column of vertical text yet"
NO_MOVE_COLUMN = "a column of vertical text cannot be moved or resized yet"
PICTURE_REFUSED = "this picture cannot be edited in place"
PAGE_TEXT = "the text there is the page's own text, drawn over the picture"  # as ``EditSession.picture_at`` says it
NO_LIKE_FACE = "no installed font looks like this line"
UNLIKE_ANY_FACE = 0.9  # appearance error of a line's best fit: print is under 0.3, a word spread wide 0.5
UNLIKE_ANY_SHAPE = 0.4  # likeness of single characters to the best face: print has 0.45 and more ...
SHAPE_MIN_LINE_PX = 30  # ... but small print, blurred, no more than lettering has
BLUR_TOL = 0.6  # px: a shared face fitted blurrier than this over the lines' own fits is not theirs
FIT_SIZE_TOL = 0.25  # of lines printed alike: a fitted size further off is a failed fit
SHAPES_REFUSED = "this text is drawn as shapes that cannot be edited"
RECOLOR_SHAPES = "text drawn as shapes cannot be given another colour yet"
RECOLOR_MOVED = "a moved or resized line cannot be given another colour yet"
REFLOW_MOVED = "a moved or resized line cannot push its text on to the next line"
# tried for text drawn as shapes besides the faces found by its look
OUTLINE_FACES = ["Helvetica", "ArialMT", "Helvetica-Bold", "Arial-BoldMT", "LiberationSans", "TimesNewRomanPSMT",
                 "TimesNewRomanPS-BoldMT", "Times-Roman", "CourierNewPSMT", "Calibri", "Verdana", "HelveticaNeue"]


def _light_line(pixels, quad, light_text) -> bool:
    """Whether the text of a line (its quad in image pixels) is lighter than the
    ground around it."""
    xs, ys = [q[0] for q in quad], [q[1] for q in quad]
    H, W = pixels.shape[:2]
    lh = max(ys) - min(ys)
    x0, y0 = int(max(0, min(xs))), int(max(0, min(ys) - 0.15 * lh))
    x1, y1 = int(min(W, max(xs))), int(min(H, max(ys) + 0.15 * lh))
    return x1 > x0 and y1 > y0 and light_text(pixels[y0:y1, x0:x1])


def _history(s: EditSession) -> P.History:
    h = s.history()
    keys = P.EditInfo.model_fields
    return P.History(edits=[P.EditInfo(**{k: v for k, v in e.items() if k in keys}) for e in h["edits"]],
                     can_undo=h["can_undo"], can_redo=h["can_redo"])


def _sel_dict(sel) -> dict:
    from dataclasses import asdict

    out = asdict(sel)
    out["rect"] = list(out["rect"])
    if out.get("color") is not None:
        out["color"] = list(out["color"])
    return out


def _place(p):
    from ..session.placing import Place

    return Place(p.layout, p.grow, p.align)


def _to_sel(m: P.Selection):
    from ..session.edit_session import Selection

    d = m.model_dump()
    d["rect"] = tuple(d["rect"])
    d["direction"] = tuple(d["direction"])
    if d.get("color") is not None:
        d["color"] = tuple(d["color"])
    return Selection(**d)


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
    workers (each holding open documents) would linger as orphans. The
    Windows core always ends that way: its start-up hook leaves with
    ``os._exit``, which skips the pool's own shutdown. Windows does not
    reparent a process whose parent dies, so ``os.getppid`` never changes
    there; the parent's sentinel from ``multiprocessing`` (a process handle
    on Windows, a pipe on POSIX) is what reports it.
    """
    parent = os.getppid()
    parent_process = mp.parent_process()

    def gone() -> bool:
        if os.getppid() != parent:
            return True
        return parent_process is not None and not parent_process.is_alive()

    def watch() -> None:
        while True:
            time.sleep(poll_s)
            if gone():
                os._exit(0)

    threading.Thread(target=watch, name="parent-watch", daemon=True).start()


def main() -> None:
    mp.freeze_support()  # a no-op unless frozen; the packaged cores run a plain interpreter
    # The shell writes and reads UTF-8. Without this Windows decodes the pipes
    # with the system code page, and a Chinese file name stops the core.
    sys.stderr.reconfigure(encoding="utf-8", errors="backslashreplace")
    # Move the real stdin to a private fd too, and point fd 0 at nothing. On
    # Windows a starting worker is handed the standard handles, and it hangs on
    # the pipe the main thread is blocked reading: a document never opens.
    # errors="replace": a byte that is not UTF-8 must not end the core; the line then fails as JSON or
    # reaches a handler with U+FFFD in it.
    rpc_in = os.fdopen(os.dup(0), "r", encoding="utf-8", errors="replace")
    null = os.open(os.devnull, os.O_RDONLY)
    os.dup2(null, 0)
    os.close(null)
    # Move the real stdout to a private fd used only for JSON-RPC, then point
    # fd 1 (and sys.stdout) at stderr for anything else that prints.
    rpc_fd = os.dup(1)
    os.dup2(2, 1)
    sys.stdout = sys.stderr
    out = os.fdopen(rpc_fd, "w", encoding="utf-8", buffering=1)
    Server(out=out).serve(rpc_in)


if __name__ == "__main__":
    main()
