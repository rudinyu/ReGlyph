"""Scratch folders of one running core, apart from those of the others.

Several cores can share one cache folder: two ReGlyph windows, the Glyph Library
app, a test run. Each used to clear ``work/``, ``previews/`` and ``unlocked/`` when
it started, as leftovers of a run that had ended, and so deleted the working
copy of a document still open in another: its next edit failed with "no such
file". Now each core keeps its scratch files in a folder of its own
(``work/<run>/``) and holds a lock (``runs/<run>.lock``) for as long as it runs.
A core that starts clears only the folders whose lock nobody holds: their core
has ended, however it ended (the system drops the lock of a process that dies).
"""

from __future__ import annotations

import os
import re
import secrets
import time
from pathlib import Path
from typing import IO

from .files import remove_scratch

RUN = re.compile(r"[0-9a-f]{8,32}")
# Scratch files of versions up to 0.1.56 lay in the folders themselves. One may still be
# running; its files go once they are a day old.
OLD_LAYOUT_KEEP_S = 24 * 3600


def _lock(f: IO) -> bool:
    """Lock an open file for this process, without waiting; False when another holds it."""
    try:
        if os.name == "nt":
            import msvcrt

            f.seek(0)
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        return True
    except OSError:
        return False


def _unlock(f: IO) -> None:
    try:
        if os.name == "nt":
            import msvcrt

            f.seek(0)
            msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl

            fcntl.flock(f.fileno(), fcntl.LOCK_UN)
    except OSError:
        pass


def is_running(lock: Path) -> bool:
    """Whether the core that made this lock still runs (it holds the lock)."""
    try:
        f = open(lock, "a+b")  # noqa: SIM115 - closed below
    except OSError:
        return lock.exists()  # cannot be opened (Windows: being deleted): leave it
    try:
        if _lock(f):
            _unlock(f)
            return False
        return True
    finally:
        f.close()


class RunDirs:
    """The scratch folders of this core: ``folder(name)`` is ``<base>/<name>/<run>``."""

    def __init__(self, base: Path):
        self.base = Path(base)
        self.runs = self.base / "runs"
        self.runs.mkdir(parents=True, exist_ok=True)
        while True:
            self.run = f"{os.getpid():x}{secrets.token_hex(4)}"
            lock = self.runs / f"{self.run}.lock"
            if not lock.exists():
                break
        self._held = open(lock, "a+b")  # noqa: SIM115 - held for the life of the process
        if not _lock(self._held):  # cannot happen for a new name; never run without one
            raise OSError(f"cannot lock {lock}")

    def folder(self, name: str) -> Path:
        d = self.base / name / self.run
        d.mkdir(parents=True, exist_ok=True)
        return d

    def sweep(self, kinds: dict[str, re.Pattern | None], now: float | None = None) -> int:
        """Delete what cores that ended left in the folders named in ``kinds``: in each,
        only the files the core names (the pattern; None: any file of the folder of a run).
        Returns how many files went."""
        now = time.time() if now is None else now
        gone = 0
        dead = {p.stem for p in self.runs.glob("*.lock")
                if RUN.fullmatch(p.stem) and p.stem != self.run and not is_running(p)}
        for name, mine in kinds.items():
            folder = self.base / name
            if not folder.is_dir():
                continue
            for entry in folder.iterdir():
                if entry.is_symlink():
                    continue
                if entry.is_file():  # the old layout: files in the folder itself
                    if mine is not None and not mine.fullmatch(entry.name):
                        continue
                    if mine is None or now - entry.stat().st_mtime > OLD_LAYOUT_KEEP_S:
                        gone += remove_scratch(entry)
                elif entry.is_dir() and RUN.fullmatch(entry.name) and entry.name != self.run and (
                        entry.name in dead or not (self.runs / f"{entry.name}.lock").exists()):
                    for f in entry.iterdir():
                        if f.is_file() and not f.is_symlink() and (mine is None or mine.fullmatch(f.name)):
                            gone += remove_scratch(f)
                    try:
                        entry.rmdir()  # only when nothing else is in it
                    except OSError:
                        pass
        for run in dead:
            if not any((self.base / name / run).exists() for name in kinds):
                (self.runs / f"{run}.lock").unlink(missing_ok=True)
        return gone

    def end(self, kinds: dict[str, re.Pattern | None]) -> None:
        """This core is ending: delete its scratch files (what a render worker still holds
        on Windows goes the next time a core starts), then give the folders up."""
        for name, mine in kinds.items():
            d = self.base / name / self.run
            if not d.is_dir():
                continue
            for f in d.iterdir():
                if f.is_file() and not f.is_symlink() and (mine is None or mine.fullmatch(f.name)):
                    remove_scratch(f)
            try:
                d.rmdir()
            except OSError:
                pass
        self.close()

    def close(self) -> None:
        """Give the folders up (the process ending does the same)."""
        if self._held.closed:
            return
        _unlock(self._held)
        self._held.close()
        (self.runs / f"{self.run}.lock").unlink(missing_ok=True)

