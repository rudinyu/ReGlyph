"""Whether this computer reads text quickly enough to do it ahead of time.

On a computer without AVX2 (an Intel Core of 2010) or with two logical CPUs (a small
virtual machine), finding the text of a scanned page took one to five minutes and
reading it longer; done unasked, it held up the clicks made meanwhile. There the app
reads a page only when asked. ``REGLYPH_READ_AHEAD=1`` or ``0`` overrides the guess.
"""

from __future__ import annotations

import os
import platform
import subprocess
import sys
from functools import lru_cache


def has_avx2() -> bool | None:
    """None when it cannot be told (then it is not held against the computer)."""
    machine = platform.machine().lower()
    if machine not in ("x86_64", "amd64", "x86", "i386", "i686"):
        return None  # ARM and others: not the question
    try:
        if os.name == "nt":
            import ctypes

            return bool(ctypes.windll.kernel32.IsProcessorFeaturePresent(40))  # PF_AVX2_INSTRUCTIONS_AVAILABLE
        if sys.platform == "darwin":
            out = subprocess.run(["sysctl", "-n", "machdep.cpu.leaf7_features"], capture_output=True, text=True,
                                 timeout=5).stdout
            return "AVX2" in out.upper().split()
        with open("/proc/cpuinfo", encoding="ascii", errors="replace") as f:
            for line in f:
                if line.startswith("flags"):
                    return "avx2" in line.split()
    except Exception:  # noqa: BLE001  a guess only
        return None
    return None


@lru_cache(maxsize=1)
def read_ahead() -> bool:
    forced = os.environ.get("REGLYPH_READ_AHEAD", "").strip()
    if forced in ("0", "1"):
        return forced == "1"
    return has_avx2() is not False and (os.cpu_count() or 1) > 2
