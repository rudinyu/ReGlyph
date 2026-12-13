"""Regular-expression searches in a child process, with a time limit.

Python's ``re`` cannot be interrupted, and while it matches it holds the
interpreter lock: a pattern that backtracks catastrophically (``(a+)+$`` on a
long run of a's) would freeze the whole core, cancellation and all. The
search therefore runs in one long-lived child process; when it takes longer
than the limit, or the request is cancelled, the child is killed and a new
one is started for the next search.

The child only matches. It gets the pattern source, the flags and the
normalised texts, and returns for each match the text's index and the spans
of every group; expanding replacements stays with the caller, which has the
original texts.

The child must not outlive the core, even in the middle of a search. While
``re`` matches it holds the interpreter lock, so a watcher thread in the
child (what the render and OCR workers use) never gets to run. On POSIX an
alarm a few seconds after the search's limit ends the child; on Windows the
child is put in a job object that kills it when the core's handle to the job
closes, which happens however the core ends.
"""

from __future__ import annotations

import multiprocessing as mp
import os
import re
import sys
import threading
import time

TIMEOUT_S = 5.0  # for one search over a whole document


class RegexTimeout(Exception):
    """The search took longer than the limit."""


class RegexCancelled(Exception):
    """The request was cancelled while the search ran."""


def _serve(conn) -> None:
    """The child's loop: one search per message until the parent goes away."""
    import signal

    alarm = getattr(signal, "alarm", None)  # POSIX: a stuck child dies even if its parent did
    while True:
        try:
            src, flags, texts, limit, budget_s = conn.recv()
        except (EOFError, OSError):
            return
        if alarm:
            alarm(int(budget_s) + 5)
        try:
            rx = re.compile(src, flags)
            hits: list[tuple[int, list[tuple[int, int]]]] = []
            truncated = False
            for i, text in enumerate(texts):
                for m in rx.finditer(text):
                    if m.end() > m.start():  # matches of no characters select nothing
                        if len(hits) >= limit:
                            truncated = True
                            break
                        hits.append((i, [m.span(g) for g in range(rx.groups + 1)]))
                if truncated:
                    break
            conn.send(("ok", (hits, truncated)))
        except Exception as e:  # a pattern compile_pattern let through: report, keep serving
            conn.send(("error", str(e)))
        finally:
            if alarm:
                alarm(0)


_job = None  # Windows: the job object that ends every regex child with the core


def _kill_with_core(pid: int) -> None:
    """Windows: put the child in a job object that is killed when the core goes."""
    global _job
    import ctypes
    from ctypes import wintypes

    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateJobObjectW.restype = wintypes.HANDLE
    k32.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
    k32.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
    k32.OpenProcess.restype = wintypes.HANDLE
    k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    k32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    k32.CloseHandle.argtypes = [wintypes.HANDLE]

    def fail(what: str):
        return OSError(ctypes.get_last_error(), f"{what} failed")

    if _job is None:
        class Basic(ctypes.Structure):
            _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64), ("PerJobUserTimeLimit", ctypes.c_int64),
                        ("LimitFlags", wintypes.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
                        ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", wintypes.DWORD),
                        ("Affinity", ctypes.c_size_t), ("PriorityClass", wintypes.DWORD),
                        ("SchedulingClass", wintypes.DWORD)]

        class Extended(ctypes.Structure):
            _fields_ = [("BasicLimitInformation", Basic), ("IoInfo", ctypes.c_uint64 * 6),
                        ("ProcessMemoryLimit", ctypes.c_size_t), ("JobMemoryLimit", ctypes.c_size_t),
                        ("PeakProcessMemoryUsed", ctypes.c_size_t), ("PeakJobMemoryUsed", ctypes.c_size_t)]

        job = k32.CreateJobObjectW(None, None)
        if not job:
            raise fail("CreateJobObject")
        info = Extended()
        info.BasicLimitInformation.LimitFlags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        if not k32.SetInformationJobObject(job, 9, ctypes.byref(info), ctypes.sizeof(info)):  # extended limits
            err = fail("SetInformationJobObject")
            k32.CloseHandle(job)
            raise err
        _job = job  # never closed: it closes when the core ends, and takes the child with it
    h = k32.OpenProcess(0x0101, False, pid)  # PROCESS_SET_QUOTA | PROCESS_TERMINATE
    if not h:
        raise fail("OpenProcess")
    try:
        if not k32.AssignProcessToJobObject(_job, h):
            raise fail("AssignProcessToJobObject")
    finally:
        k32.CloseHandle(h)


class _Worker:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._proc = None
        self._conn = None

    def _start(self) -> None:
        ctx = mp.get_context("spawn")
        parent, child = ctx.Pipe()
        proc = ctx.Process(target=_serve, args=(child,), name="reglyph-regex", daemon=True)
        proc.start()
        child.close()
        self._proc, self._conn = proc, parent
        if os.name == "nt":
            try:
                _kill_with_core(proc.pid)
            except OSError as e:  # the search still works; only a core killed mid-search could leave it
                print(f"regex worker: cannot tie the search process to the core: {e}", file=sys.stderr)

    def _kill(self) -> None:
        if self._proc is not None:
            self._proc.kill()
            self._proc.join(2)
        if self._conn is not None:
            self._conn.close()
        self._proc = self._conn = None

    def search(self, src: str, flags: int, texts: list[str], limit: int,
               timeout: float = TIMEOUT_S, cancelled=None):
        """Matches of ``src`` in ``texts``: ``([(text index, group spans)], truncated)``.
        Raises RegexTimeout, RegexCancelled, or ValueError for a pattern the
        child cannot compile."""
        with self._lock:  # one search at a time; the child serves them in order
            if self._proc is None or not self._proc.is_alive():
                self._kill()
                self._start()
            deadline = time.monotonic() + timeout
            try:
                self._conn.send((src, flags, texts, limit, timeout))
                while not self._conn.poll(0.05):
                    if cancelled and cancelled():
                        self._kill()
                        raise RegexCancelled()
                    if time.monotonic() > deadline or not self._proc.is_alive():
                        self._kill()
                        raise RegexTimeout()
                status, value = self._conn.recv()
            except (EOFError, OSError, BrokenPipeError):
                self._kill()
                raise RegexTimeout() from None
        if status == "error":
            raise ValueError(value)
        return value


_worker = _Worker()


def search(src: str, flags: int, texts: list[str], limit: int, timeout: float = TIMEOUT_S, cancelled=None):
    return _worker.search(src, flags, texts, limit, timeout, cancelled)
