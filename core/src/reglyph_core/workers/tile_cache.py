"""Size-capped tile cache directory with least-recently-used eviction.

Spike B filled ~235 MB for one 300-page document, so the cache must be
bounded (architecture plan section 2). Recency is the file mtime: the server
touches a tile when it serves it from the cache, and eviction removes the
oldest files until the total is under the low-water mark.

Layout: <root>/<doc_key>/<tile file>. Temporary files (*.tmp) written by
workers are never counted or evicted while young.
"""

from __future__ import annotations

import os
import threading
import time
from pathlib import Path

DEFAULT_LIMIT = 2 * 1024**3  # 2 GiB
LOW_WATER = 0.8  # evict down to 80 % of the limit


def default_limit() -> int:
    mb = os.environ.get("REGLYPH_TILE_CACHE_MB")
    return int(mb) * 1024**2 if mb else DEFAULT_LIMIT


class TileCache:
    def __init__(self, root: Path, limit_bytes: int | None = None, protect=None):
        self.root = Path(root)
        self._protect = protect  # () -> set of doc keys to evict last (open documents)
        self.root.mkdir(parents=True, exist_ok=True)
        self.limit = limit_bytes if limit_bytes is not None else default_limit()
        self._lock = threading.Lock()
        self._bytes = self._scan_total()
        self._evicting = False

    @property
    def total_bytes(self) -> int:
        return self._bytes

    def _files(self):
        for d in self.root.iterdir():
            if d.is_dir():
                for f in d.iterdir():
                    if f.is_file() and not f.name.endswith(".tmp"):
                        yield f

    def _scan_total(self) -> int:
        return sum(f.stat().st_size for f in self._files())

    def path(self, file_name: str) -> Path:
        return self.root / file_name

    def hit(self, file_name: str) -> Path | None:
        """Return the cached tile and mark it recently used, or None."""
        p = self.root / file_name
        try:
            os.utime(p)
        except FileNotFoundError:
            return None
        return p

    def added(self, nbytes: int) -> None:
        """Account for a newly written tile; evict in the background when over the limit."""
        with self._lock:
            self._bytes += nbytes
            if self._bytes <= self.limit or self._evicting:
                return
            self._evicting = True
        threading.Thread(target=lambda: self.evict(self._protect() if self._protect else None),
                         name="tile-cache-evict", daemon=True).start()

    def evict(self, protect: set[str] | None = None) -> int:
        """Remove least-recently-used tiles until under the low-water mark.

        ``protect`` holds doc keys whose tiles are kept if possible (open
        documents); they are evicted only after every other tile is gone.
        Returns the number of bytes freed.
        """
        try:
            target = int(self.limit * LOW_WATER)
            entries = []
            for f in self._files():
                try:
                    st = f.stat()
                except FileNotFoundError:
                    continue
                keep = protect is not None and f.parent.name in protect
                entries.append((keep, st.st_mtime, st.st_size, f))
            total = sum(e[2] for e in entries)
            freed = 0
            for keep, _, size, f in sorted(entries, key=lambda e: (e[0], e[1])):
                if total - freed <= target:
                    break
                try:
                    f.unlink()
                    freed += size
                except FileNotFoundError:
                    pass
            for d in self.root.iterdir():
                if d.is_dir() and not any(d.iterdir()):
                    d.rmdir()
            with self._lock:
                self._bytes = total - freed
            return freed
        finally:
            with self._lock:
                self._evicting = False

    def sweep_tmp(self, older_than_s: float = 3600) -> None:
        """Delete leftover temporary files from crashed workers."""
        cutoff = time.time() - older_than_s
        for d in self.root.iterdir():
            if d.is_dir():
                for f in d.glob("*.tmp"):
                    try:
                        if f.stat().st_mtime < cutoff:
                            f.unlink()
                    except FileNotFoundError:
                        pass
