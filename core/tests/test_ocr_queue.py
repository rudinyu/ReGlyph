"""The OCR worker's queue: clicks first, the newest first; a cancelled job never runs."""

from __future__ import annotations

import concurrent.futures as cf
import subprocess
import sys
import threading

import pytest

from reglyph_core.rpc.ocr_queue import BACKGROUND, CLICK, PAGE, OcrQueue
from reglyph_core.rpc.server import WAITS_FOR_OCR
from reglyph_core.rpc import protocol as P


def _blocked_queue():
    gate, ran = threading.Event(), []
    q = OcrQueue(cf.ThreadPoolExecutor(1))
    first = q.submit(gate.wait, priority=BACKGROUND)  # the worker is busy with this one
    for _ in range(100):
        if q.waiting() == 0:
            break
        threading.Event().wait(0.01)
    return q, gate, ran, first


def test_clicks_go_first_and_the_newest_click_before_older_ones():
    q, gate, ran, first = _blocked_queue()
    futs = [q.submit(ran.append, name, priority=pri) for name, pri in
            [("boxes", BACKGROUND), ("page 1", PAGE), ("click 1", CLICK), ("page 2", PAGE), ("click 2", CLICK)]]
    gate.set()
    for f in [first, *futs]:
        f.result(timeout=10)
    assert ran == ["click 2", "click 1", "page 1", "page 2", "boxes"]
    q.shutdown()


def test_a_job_cancelled_while_it_waits_never_runs():
    q, gate, ran, first = _blocked_queue()
    gone = q.submit(ran.append, "gone", priority=CLICK)
    kept = q.submit(ran.append, "kept", priority=CLICK)
    assert gone.cancel()
    gate.set()
    kept.result(timeout=10)
    assert ran == ["kept"] and gone.cancelled()
    q.shutdown()


def test_an_error_reaches_whoever_waits():
    q = OcrQueue(cf.ThreadPoolExecutor(1))
    with pytest.raises(ZeroDivisionError):
        q.submit(divmod, 1, 0, priority=CLICK).result(timeout=10)
    q.shutdown()


def test_shutting_down_cancels_what_waits():
    q, gate, ran, first = _blocked_queue()
    left = q.submit(ran.append, "left")
    q.shutdown(cancel_futures=True)
    gate.set()
    assert left.cancelled() and ran == []
    with pytest.raises(RuntimeError):
        q.submit(ran.append, "late")


def test_shutting_down_does_not_wait_for_the_job_being_done(tmp_path):
    """A core told to leave while the models load, or a page is read, leaves at once."""
    script = tmp_path / "core.py"
    script.write_text("""
import concurrent.futures as cf, multiprocessing as mp, time
from reglyph_core.rpc.ocr_queue import OcrQueue

if __name__ == "__main__":
    q = OcrQueue(cf.ProcessPoolExecutor(max_workers=1, mp_context=mp.get_context("spawn")))
    q.submit(time.monotonic).result()  # the worker runs
    job = q.submit(time.sleep, 60)
    while not job.running():
        time.sleep(0.01)
    time.sleep(0.5)
    q.shutdown()
    print("told to leave", flush=True)
""")
    r = subprocess.run([sys.executable, str(script)], capture_output=True, text=True, timeout=30)
    assert r.returncode == 0 and "told to leave" in r.stdout, r.stderr


def test_the_requests_that_wait_for_ocr_exist():
    assert WAITS_FOR_OCR <= set(P.METHODS)


@pytest.mark.parametrize("avx2, cpus, forced, expected", [
    (True, 8, "", True), (None, 8, "", True),   # ARM, or cannot be told: not held against it
    (False, 8, "", False), (True, 2, "", False),  # an Intel Core of 2010; a small virtual machine
    (False, 2, "1", True), (True, 8, "0", False),
])
def test_a_slow_computer_reads_a_page_only_when_asked(monkeypatch, avx2, cpus, forced, expected):
    from reglyph_core.ocr import machine

    monkeypatch.setattr(machine, "has_avx2", lambda: avx2)
    monkeypatch.setattr(machine.os, "cpu_count", lambda: cpus)
    monkeypatch.setenv("REGLYPH_READ_AHEAD", forced)
    machine.read_ahead.cache_clear()
    try:
        assert machine.read_ahead() is expected
    finally:
        machine.read_ahead.cache_clear()


@pytest.mark.parametrize("avx2, forced, has_mobile, expected", [
    (True, "", True, "PP-OCRv5_server_rec.onnx"),
    (None, "", True, "PP-OCRv5_server_rec.onnx"),     # ARM, or cannot be told
    (False, "", True, "PP-OCRv5_mobile_rec.onnx"),    # an Intel Core of 2010
    (False, "", False, "PP-OCRv5_server_rec.onnx"),   # a build without it
    (False, "server", True, "PP-OCRv5_server_rec.onnx"),
    (True, "mobile", True, "PP-OCRv5_mobile_rec.onnx"),
])
def test_a_computer_without_avx2_reads_with_the_mobile_recogniser(tmp_path, monkeypatch, avx2, forced, has_mobile, expected):
    from reglyph_core.ocr import machine, models

    for f in (models.DET, models.REC, models.DICT) + ((models.MOBILE_REC,) if has_mobile else ()):
        (tmp_path / f).write_bytes(b"x")
    monkeypatch.setenv("REGLYPH_MODEL_DIR", str(tmp_path))
    monkeypatch.setenv("REGLYPH_OCR_REC", forced)
    monkeypatch.setattr(machine, "has_avx2", lambda: avx2)
    assert models.find_models().rec.name == expected
