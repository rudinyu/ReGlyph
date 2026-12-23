"""The OCR worker's queue: one job at a time, the most urgent first.

A process pool takes jobs in the order they come and hands some to its worker
before it is free, where they can no longer be cancelled. On a computer with
two cores a whole page or the boxes of a page take minutes, so a click had to
wait for all of that, and clicks cancelled meanwhile still ran first. Here the
pool gets a job only when it has nothing to do: a cancelled job leaves the queue
without running, and the newest click goes before everything else.
"""

from __future__ import annotations

import concurrent.futures as cf
import heapq
import threading

CLICK, PAGE, BACKGROUND = 0, 1, 2  # what the user waits for; a page asked for; work done ahead


class OcrQueue:
    def __init__(self, pool: cf.Executor, workers: int = 1):
        self.pool = pool
        self._cv = threading.Condition()
        self._heap: list = []
        self._seq = 0
        self._closed = False
        for k in range(max(1, workers)):
            threading.Thread(target=self._feed, name=f"ocr-queue-{k}", daemon=True).start()

    def submit(self, fn, *args, priority: int = BACKGROUND) -> cf.Future:
        """``fn(*args)`` in the worker. Clicks: the newest first; the rest in turn."""
        fut: cf.Future = cf.Future()
        with self._cv:
            if self._closed:
                raise RuntimeError("the OCR queue is closed")
            self._seq += 1
            heapq.heappush(self._heap, ((priority, -self._seq if priority == CLICK else self._seq), fut, fn, args))
            self._cv.notify()
        return fut

    def waiting(self) -> int:
        with self._cv:
            return len(self._heap)

    def _feed(self) -> None:
        while True:
            with self._cv:
                while not self._heap and not self._closed:
                    self._cv.wait()
                if self._closed:
                    return
                _key, fut, fn, args = heapq.heappop(self._heap)
            if not fut.set_running_or_notify_cancel():
                continue  # cancelled while it waited: it never runs
            try:
                result = self.pool.submit(fn, *args).result()
            except BaseException as e:  # noqa: BLE001  whoever waits gets it, as from the pool
                fut.set_exception(e)
            else:
                fut.set_result(result)

    def shutdown(self, wait: bool = False, cancel_futures: bool = True) -> None:
        """Without ``wait`` the job being done is dropped and its worker ended: Python
        waits for a pool's workers before it exits, and loading the models or reading
        a page kept a core that was told to leave for 2 to more than 10 seconds. A
        worker writes only what the next start can do without (the models' cache)."""
        with self._cv:
            self._closed = True
            left, self._heap = self._heap, []
            self._cv.notify_all()
        if cancel_futures:
            for _key, fut, _fn, _args in left:
                fut.cancel()
        workers = list((getattr(self.pool, "_processes", None) or {}).values())  # gone after the shutdown
        self.pool.shutdown(wait=wait, cancel_futures=cancel_futures)
        if not wait:
            for p in workers:
                p.terminate()
