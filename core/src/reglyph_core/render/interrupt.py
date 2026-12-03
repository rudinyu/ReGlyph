"""Cancelling image-edit work part-way, and draft quality (per thread).

An image-edit preview can take a second or more on textured paper
(PatchMatch). While the user types, each keystroke cancels the previous
preview (``rpc.cancel``); the long loops call ``check()`` so a cancelled
preview stops within a few tens of milliseconds and releases the document
lock, instead of running to the end while newer previews queue behind it.

``draft()`` asks for a quicker, slightly rougher result while typing (fewer
PatchMatch passes). Commits and replays never run in a draft scope, so what
is saved is always the full-quality result.

The scope is per thread: a preview sets it on its request thread, and the
code it calls checks it without every function taking extra arguments.
"""

from __future__ import annotations

import threading
from contextlib import contextmanager
from typing import Callable

_local = threading.local()


@contextmanager
def scope(cancelled: Callable[[], bool] | None = None, draft: bool = False):
    prev = (getattr(_local, "cancelled", None), getattr(_local, "draft", False))
    _local.cancelled, _local.draft = cancelled, draft
    try:
        yield
    finally:
        _local.cancelled, _local.draft = prev


def check() -> None:
    """Raise InterruptedError when the work in this thread was cancelled."""
    f = getattr(_local, "cancelled", None)
    if f is not None and f():
        raise InterruptedError("cancelled")


def draft() -> bool:
    return getattr(_local, "draft", False)
