"""A worker ends when the core that started it is gone, however the core ended.

The Windows core always leaves with ``os._exit`` (packaging/windows_cross/
sitecustomize.py), so its pools never shut down, and Windows does not reparent
an orphan, so ``os.getppid`` cannot tell. Here the parent likewise leaves with
``os._exit`` while its pool is running.
"""

import os
import subprocess
import sys
import time

import pytest

PARENT = """
import concurrent.futures as cf, multiprocessing as mp, os, sys
from reglyph_core.rpc.server import _worker_init
from reglyph_core.workers.ocr import init_worker

init = {"render": _worker_init, "ocr": init_worker}[sys.argv[1]]
if __name__ == "__main__":
    pool = cf.ProcessPoolExecutor(max_workers=1, mp_context=mp.get_context("spawn"), initializer=init)
    print(pool.submit(os.getpid).result(), flush=True)
    os._exit(0)
"""


def alive(pid: int) -> bool:
    if os.name == "nt":  # os.kill(pid, 0) would end the process on Windows
        import _winapi

        try:
            h = _winapi.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        except OSError:
            return False
        try:
            return _winapi.GetExitCodeProcess(h) == 259  # STILL_ACTIVE
        finally:
            _winapi.CloseHandle(h)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


@pytest.mark.parametrize("pool", ["render", "ocr"])
def test_worker_exits_when_its_core_leaves_with_os_exit(tmp_path, pool):
    script = tmp_path / "parent.py"
    script.write_text(PARENT)
    out, err = tmp_path / "out.txt", tmp_path / "err.txt"
    # Files, not pipes: a leftover worker holds its copies of them, and reading a
    # pipe would wait for that worker instead of reporting it.
    with out.open("wb") as o, err.open("wb") as e:
        r = subprocess.run([sys.executable, str(script), pool], stdout=o, stderr=e, timeout=120)
    assert r.returncode == 0, err.read_text(errors="replace")
    worker = int(out.read_text().split()[0])
    end = time.monotonic() + 15
    while alive(worker) and time.monotonic() < end:
        time.sleep(0.1)
    if alive(worker):
        if os.name == "nt":
            subprocess.run(["taskkill", "/F", "/PID", str(worker)], capture_output=True)
        else:
            os.kill(worker, 9)
        pytest.fail(f"the {pool} worker {worker} outlived its core")


REGEX_PARENT = """
import os, threading, time
from reglyph_core.text import regex_worker

if __name__ == "__main__":
    # a search that backtracks without end, cut off after 2 s; the core leaves before that
    threading.Thread(target=regex_worker.search, args=(r"(a+)+$", 0, ["a" * 60 + "b"], 10),
                     kwargs={"timeout": 2}, daemon=True).start()
    while regex_worker._worker._proc is None:
        time.sleep(0.05)
    time.sleep(0.5)  # the child is matching now, holding its interpreter lock
    print(regex_worker._worker._proc.pid, flush=True)
    os._exit(0)
"""


def test_regex_worker_exits_when_its_core_leaves_mid_search(tmp_path):
    # A thread in the child cannot watch for the core while re matches, so the
    # child ends another way: a job object on Windows (at once), an alarm on
    # POSIX (a few seconds after the search's limit).
    script = tmp_path / "parent.py"
    script.write_text(REGEX_PARENT)
    out, err = tmp_path / "out.txt", tmp_path / "err.txt"
    with out.open("wb") as o, err.open("wb") as e:
        r = subprocess.run([sys.executable, str(script)], stdout=o, stderr=e, timeout=120)
    assert r.returncode == 0, err.read_text(errors="replace")
    worker = int(out.read_text().split()[0])
    end = time.monotonic() + (5 if os.name == "nt" else 15)
    while alive(worker) and time.monotonic() < end:
        time.sleep(0.1)
    if alive(worker):
        if os.name == "nt":
            subprocess.run(["taskkill", "/F", "/PID", str(worker)], capture_output=True)
        else:
            os.kill(worker, 9)
        pytest.fail(f"the regex worker {worker} outlived its core: {err.read_text(errors='replace')}")
